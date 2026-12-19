from django.db import IntegrityError, connection, transaction
from django.db.models import F
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.audit import record_event
from apps.accounts.models import CompanyRoleGrant
from apps.accounts.tests.test_users import make_user
from apps.garage.models import LabourAttendance, LabourOvertime, LabourOvertimeRevision, LabourPerson, VehicleWorkDay, VehicleWorkMember, VehicleWorkRevision
from apps.tenants.models import Branch, BranchAssignment, CompanyModuleState, Tenant
from apps.vehicles.models import Vehicle


class VehicleWorkDayTests(TestCase):
    def setUp(self):
        self.company = Tenant.objects.create(name="Vehicle Work Co", slug="vehicle-work-co")
        self.branch = Branch.objects.create(tenant=self.company, name="Workshop")
        self.other_branch = Branch.objects.create(tenant=self.company, name="Other workshop")
        self.actor = make_user("vehicle-work-accountant", role="accountant", tenant=self.company)
        membership = self.actor.tenant_memberships.get(tenant=self.company)
        BranchAssignment.objects.create(membership=membership, branch=self.branch, assigned_by=self.actor)
        BranchAssignment.objects.create(membership=membership, branch=self.other_branch, assigned_by=self.actor)
        self.revisions = {}
        for module in ("labour", "vehicle_management"):
            self.revisions[module] = CompanyModuleState.objects.create(
                tenant=self.company, module_code=module, state="enabled", version=1,
                effective_from=timezone.now(), changed_by=self.actor,
            )
        self.vehicle = Vehicle.objects.create(
            tenant=self.company, current_branch=self.branch, registration="KL01AA1001",
            model="Car", created_by=self.actor, updated_by=self.actor,
        )
        record_event(
            action="vehicle.create", actor=self.actor, subject=self.actor,
            company=self.company, branch=self.branch, resource=self.vehicle,
            metadata={
                "vehicle_id": str(self.vehicle.pk), "new_registration": self.vehicle.registration,
                "new_model": self.vehicle.model, "branch_id": str(self.branch.pk),
            },
        )
        self.person = LabourPerson.objects.create(
            tenant=self.company, branch=self.other_branch, name="Worker",
            created_by=self.actor, module_revision=self.revisions["labour"],
        )
        self.client = APIClient()
        self.client.force_authenticate(self.actor)
        self.date = timezone.localdate()
        self.base = f"/api/v1/tenants/{self.company.pk}/labour/"
        self.url = f"{self.base}vehicles/{self.vehicle.pk}/work-day/"

    def mark(self, status, key):
        return self.client.post(
            f"{self.base}attendance/bulk-mark/",
            {"attendance_date": str(self.date), "entries": [{"person_id": str(self.person.pk), "status": status}]},
            format="json", HTTP_IDEMPOTENCY_KEY=key,
        )

    def save(self, ids, version, key):
        return self.client.post(
            self.url, {"work_date": str(self.date), "person_ids": ids, "expected_version": version},
            format="json", HTTP_IDEMPOTENCY_KEY=key,
        )

    def test_cross_branch_worker_edits_revisions_and_absence_guard(self):
        self.assertEqual(self.mark("PRESENT", "attendance-present").status_code, 200)
        response = self.save([str(self.person.pk)], 0, "work-add")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["version"], 1)
        read = self.client.get(self.url, {"date": str(self.date)})
        self.assertEqual(read.status_code, 200)
        self.assertEqual(read.data["workers"][0]["name"], "Worker")
        summary = self.client.get(f"{self.base}vehicles/{self.vehicle.pk}/work-summary/")
        self.assertEqual(summary.status_code, 200)
        self.assertEqual((summary.data["worker_count"], summary.data["work_days"], summary.data["worker_days"]), (1, 1, 1))
        history = self.client.get(f"{self.base}vehicles/{self.vehicle.pk}/work-history/")
        self.assertEqual(history.status_code, 200)
        self.assertEqual(history.data["results"][0]["workers"][0]["id"], str(self.person.pk))
        self.assertEqual(self.mark("ABSENT", "attendance-absent-blocked").status_code, 409)
        self.assertEqual(
            LabourAttendance.objects.get(person=self.person, attendance_date=self.date).status, "PRESENT",
        )
        stale = self.save([], 0, "work-stale")
        self.assertEqual(stale.status_code, 409)
        removed = self.save([], 1, "work-remove")
        self.assertEqual(removed.status_code, 200, removed.data)
        self.assertEqual(removed.data["version"], 2)
        self.assertEqual(VehicleWorkRevision.objects.count(), 2)
        self.assertEqual(self.mark("ABSENT", "attendance-absent-ok").status_code, 200)

    def test_worker_without_attendance_cannot_be_assigned(self):
        response = self.save([str(self.person.pk)], 0, "work-unmarked")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(VehicleWorkRevision.objects.count(), 0)

    def test_owner_cannot_change_worker_list_with_overtime_only_scope(self):
        self.assertEqual(self.mark("PRESENT", "attendance-owner").status_code, 200)
        owner = make_user("vehicle-work-owner", role="owner", tenant=self.company)
        self.client.force_authenticate(owner)
        response = self.save([str(self.person.pk)], 0, "work-owner-denied")
        self.assertEqual(response.status_code, 403)
        self.assertEqual(VehicleWorkRevision.objects.count(), 0)

    def test_database_rejects_absence_while_vehicle_work_exists(self):
        self.assertEqual(self.mark("PRESENT", "attendance-present-db").status_code, 200)
        self.assertEqual(self.save([str(self.person.pk)], 0, "work-add-db").status_code, 200)
        with self.assertRaises(IntegrityError), transaction.atomic():
            LabourAttendance.objects.filter(person=self.person, attendance_date=self.date).update(
                status="ABSENT", revision_version=F("revision_version") + 1,
            )
        self.assertEqual(LabourAttendance.objects.get(person=self.person, attendance_date=self.date).status, "PRESENT")

    def test_database_requires_matching_history_when_worker_changes(self):
        self.assertEqual(self.mark("PRESENT", "present-work-history").status_code, 200)
        self.assertEqual(self.save([str(self.person.pk)], 0, "work-history").status_code, 200)
        member = VehicleWorkMember.objects.get(person=self.person)
        with self.assertRaises(IntegrityError), transaction.atomic():
            VehicleWorkDay.objects.filter(pk=member.work_day_id).update(version=F("version") + 1)
            VehicleWorkMember.objects.filter(pk=member.pk).update(is_active=False, version=F("version") + 1)
            with connection.cursor() as cursor:
                cursor.execute("SET CONSTRAINTS vehicle_work_member_revision_required IMMEDIATE")
        member.refresh_from_db()
        self.assertTrue(member.is_active)
        self.assertEqual(member.version, 1)

    def test_confirmed_absence_removes_linked_vehicle_work_and_overtime_atomically(self):
        self.assertEqual(self.mark("PRESENT", "present-clear").status_code, 200)
        self.assertEqual(self.save([str(self.person.pk)], 0, "work-clear").status_code, 200)
        overtime_url = f"{self.base}people/{self.person.pk}/overtime/"
        overtime = self.client.post(
            overtime_url, {"work_date": str(self.date), "hours": "2.00", "hourly_rate": "100.00", "expected_version": 0},
            format="json", HTTP_IDEMPOTENCY_KEY="ot-clear",
        )
        self.assertEqual(overtime.status_code, 201, overtime.data)
        preview = self.client.get(f"{self.base}attendance/absence-preview/", {"date": str(self.date), "person_id": str(self.person.pk)})
        self.assertEqual(preview.status_code, 200, preview.data)
        self.assertEqual(len(preview.data["results"][0]["vehicles"]), 1)
        self.assertEqual(len(preview.data["results"][0]["overtime"]), 1)
        body = {
            "attendance_date": str(self.date),
            "entries": [{"person_id": str(self.person.pk), "status": "ABSENT",
                         "remove_linked_work_token": preview.data["results"][0]["token"]}],
        }
        saved = self.client.post(f"{self.base}attendance/bulk-mark/", body, format="json", HTTP_IDEMPOTENCY_KEY="clear-confirmed")
        self.assertEqual(saved.status_code, 200, saved.data)
        self.assertEqual(self.client.post(f"{self.base}attendance/bulk-mark/", body, format="json", HTTP_IDEMPOTENCY_KEY="clear-confirmed").data, saved.data)
        self.assertFalse(VehicleWorkMember.objects.get(person=self.person).is_active)
        self.assertTrue(LabourOvertime.objects.get(pk=overtime.data["id"]).is_void)
        self.assertEqual(LabourAttendance.objects.get(person=self.person, attendance_date=self.date).status, "ABSENT")
        self.assertEqual(VehicleWorkRevision.objects.count(), 2)
        self.assertEqual(LabourOvertimeRevision.objects.filter(overtime_id=overtime.data["id"]).count(), 2)

    def test_stale_absence_preview_leaves_attendance_and_work_unchanged(self):
        self.assertEqual(self.mark("PRESENT", "present-stale").status_code, 200)
        self.assertEqual(self.save([str(self.person.pk)], 0, "work-stale-preview").status_code, 200)
        preview = self.client.get(f"{self.base}attendance/absence-preview/", {"date": str(self.date), "person_id": str(self.person.pk)})
        overtime = self.client.post(
            f"{self.base}people/{self.person.pk}/overtime/",
            {"work_date": str(self.date), "hours": "1.00", "hourly_rate": "50.00", "expected_version": 0},
            format="json", HTTP_IDEMPOTENCY_KEY="ot-after-preview",
        )
        self.assertEqual(overtime.status_code, 201, overtime.data)
        saved = self.client.post(
            f"{self.base}attendance/bulk-mark/",
            {"attendance_date": str(self.date), "entries": [{"person_id": str(self.person.pk), "status": "ABSENT",
             "remove_linked_work_token": preview.data["results"][0]["token"]}]},
            format="json", HTTP_IDEMPOTENCY_KEY="stale-confirmation",
        )
        self.assertEqual(saved.status_code, 409)
        self.assertTrue(VehicleWorkMember.objects.get(person=self.person).is_active)
        self.assertFalse(LabourOvertime.objects.get(pk=overtime.data["id"]).is_void)
        self.assertEqual(LabourAttendance.objects.get(person=self.person, attendance_date=self.date).status, "PRESENT")

    def test_two_workers_on_same_vehicle_can_confirm_absence_together(self):
        second = LabourPerson.objects.create(
            tenant=self.company, branch=self.other_branch, name="Second worker",
            created_by=self.actor, module_revision=self.revisions["labour"],
        )
        self.assertEqual(self.mark("PRESENT", "multi-first-present").status_code, 200)
        marked = self.client.post(
            f"{self.base}attendance/bulk-mark/",
            {"attendance_date": str(self.date), "entries": [{"person_id": str(second.pk), "status": "PRESENT"}]},
            format="json", HTTP_IDEMPOTENCY_KEY="multi-second-present",
        )
        self.assertEqual(marked.status_code, 200, marked.data)
        self.assertEqual(self.save([str(self.person.pk), str(second.pk)], 0, "multi-work").status_code, 200)
        preview = self.client.get(
            f"{self.base}attendance/absence-preview/?date={self.date}&person_id={self.person.pk}&person_id={second.pk}"
        )
        self.assertEqual(preview.status_code, 200, preview.data)
        body = {"attendance_date": str(self.date), "entries": [
            {"person_id": row["person_id"], "status": "ABSENT", "remove_linked_work_token": row["token"]}
            for row in preview.data["results"]
        ]}
        saved = self.client.post(f"{self.base}attendance/bulk-mark/", body, format="json", HTTP_IDEMPOTENCY_KEY="multi-absence")
        self.assertEqual(saved.status_code, 200, saved.data)
        self.assertEqual(VehicleWorkMember.objects.filter(is_active=True).count(), 0)
        self.assertEqual(LabourAttendance.objects.filter(status="ABSENT").count(), 2)
        self.assertEqual(VehicleWorkRevision.objects.count(), 4)

    def test_absence_preview_does_not_expose_other_branch_vehicle_work(self):
        self.assertEqual(self.mark("PRESENT", "scoped-present").status_code, 200)
        self.assertEqual(self.save([str(self.person.pk)], 0, "scoped-work").status_code, 200)
        scoped = make_user("scoped-worker-accountant", role="accountant", tenant=self.company, scoped_grant=False)
        membership = scoped.tenant_memberships.get(tenant=self.company)
        CompanyRoleGrant.objects.create(
            membership=membership, role=CompanyRoleGrant.Role.ACCOUNTANT, branch=self.other_branch, assigned_by=self.actor,
        )
        BranchAssignment.objects.create(membership=membership, branch=self.other_branch, assigned_by=self.actor)
        self.client.force_authenticate(scoped)
        preview = self.client.get(f"{self.base}attendance/absence-preview/", {"date": str(self.date), "person_id": str(self.person.pk)})
        self.assertEqual(preview.status_code, 403)
        self.assertNotIn("KL01AA1001", preview.content.decode())

    def test_idempotent_replay_and_foreign_worker_rejected(self):
        self.assertEqual(self.mark("HALF_DAY", "attendance-half").status_code, 200)
        first = self.save([str(self.person.pk)], 0, "work-replay")
        second = self.save([str(self.person.pk)], 0, "work-replay")
        self.assertEqual(first.status_code, 200, first.data)
        self.assertEqual(second.data, first.data)
        self.assertEqual(VehicleWorkRevision.objects.count(), 1)
        other = Tenant.objects.create(name="Other Co", slug="vehicle-work-other")
        foreign_branch = Branch.objects.create(tenant=other, name="Other")
        foreign_revision = CompanyModuleState.objects.create(
            tenant=other, module_code="labour", state="enabled", version=1,
            effective_from=timezone.now(), changed_by=self.actor,
        )
        foreign_worker = LabourPerson.objects.create(
            tenant=other, branch=foreign_branch, name="Foreign",
            created_by=self.actor, module_revision=foreign_revision,
        )
        self.assertEqual(self.save([str(foreign_worker.pk)], 1, "work-foreign").status_code, 404)
