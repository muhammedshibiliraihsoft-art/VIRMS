from datetime import timedelta
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounting.models import AccountingAccount, AccountingEvent
from apps.accounts.tests.test_users import make_user
from apps.garage.models import (
    LabourAttendance,
    LabourAttendanceRevision,
    LabourPerson,
    LabourWageChange,
)
from apps.tenants.models import Branch, BranchAssignment, CompanyModuleState, Tenant


class LabourAttendanceAndSalaryTests(TestCase):
    def setUp(self):
        self.company = Tenant.objects.create(name="Labour Co", slug="labour-att-co")
        self.other = Tenant.objects.create(name="Other Co", slug="labour-other-co")
        self.branch = Branch.objects.create(tenant=self.company, name="Central")
        self.other_branch = Branch.objects.create(tenant=self.other, name="South")
        self.actor = make_user("labour-att-user", role="accountant", tenant=self.company)
        membership = self.actor.tenant_memberships.get(tenant=self.company)
        BranchAssignment.objects.create(membership=membership, branch=self.branch, assigned_by=self.actor)
        self.labour_rev = CompanyModuleState.objects.create(
            tenant=self.company,
            module_code="labour",
            state="enabled",
            version=1,
            effective_from=timezone.now(),
            changed_by=self.actor,
        )
        self.accounting_rev = CompanyModuleState.objects.create(
            tenant=self.company,
            module_code="accounting",
            state="enabled",
            version=1,
            effective_from=timezone.now(),
            changed_by=self.actor,
        )
        self.account = AccountingAccount.objects.create(
            tenant=self.company,
            account_type="CASH",
            label="Salary Cash",
            created_by=self.actor,
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.actor)
        self.base = f"/api/v1/tenants/{self.company.pk}/labour/"

    def test_daily_and_hourly_wage_attendance_and_rate_snapshot(self):
        today = timezone.localdate(timezone=timezone.get_default_timezone())
        yesterday = today - timedelta(days=1)

        daily = self.client.post(
            f"{self.base}people/",
            {
                "branch_id": str(self.branch.pk),
                "name": "Ramesh Mechanic",
                "phone": "9999900001",
                "role_label": "Mechanic",
                "wage_type": "DAILY",
                "wage_rate": "800.00",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="create-daily",
        )
        self.assertEqual(daily.status_code, 201, daily.content)
        self.assertEqual(daily.data["wage_type"], "DAILY")
        self.assertEqual(daily.data["wage_rate"], "800.00")

        hourly = self.client.post(
            f"{self.base}people/",
            {
                "branch_id": str(self.branch.pk),
                "name": "Suresh Painter",
                "role_label": "Painter",
                "wage_type": "HOURLY",
                "wage_rate": "150.00",
                "face_enrolled": True,
                "face_subject_ref": "FACE-SURESH-01",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="create-hourly",
        )
        self.assertEqual(hourly.status_code, 201, hourly.content)

        # Mark yesterday at old daily rate (800 -> PRESENT = 800.00) and hourly 8.5 hrs (= 1275.00)
        mark_y = self.client.post(
            f"{self.base}attendance/bulk-mark/",
            {
                "attendance_date": yesterday.isoformat(),
                "branch_id": str(self.branch.pk),
                "entries": [
                    {"person_id": daily.data["id"], "status": "PRESENT", "note": "Full day"},
                    {"person_id": hourly.data["id"], "status": "PRESENT", "worked_hours": "8.50"},
                ],
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="bulk-y",
        )
        self.assertEqual(mark_y.status_code, 200, mark_y.content)
        by_id = {row["person_id"]: row for row in mark_y.data["results"]}
        self.assertEqual(by_id[daily.data["id"]]["earned_amount"], "800.00")
        self.assertEqual(by_id[hourly.data["id"]]["earned_amount"], "1275.00")

        # Idempotent replay returns identical result
        replay = self.client.post(
            f"{self.base}attendance/bulk-mark/",
            {
                "attendance_date": yesterday.isoformat(),
                "branch_id": str(self.branch.pk),
                "entries": [
                    {"person_id": daily.data["id"], "status": "PRESENT", "note": "Full day"},
                    {"person_id": hourly.data["id"], "status": "PRESENT", "worked_hours": "8.50"},
                ],
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="bulk-y",
        )
        self.assertEqual(replay.status_code, 200, replay.content)
        self.assertEqual(replay.data, mark_y.data)

        # Raise daily wage to 1000.00 and mark today as HALF_DAY (= 500.00); yesterday MUST stay 800.00
        raised = self.client.patch(
            f"{self.base}people/{daily.data['id']}/",
            {
                "name": "Ramesh Mechanic",
                "wage_type": "DAILY",
                "wage_rate": "1000.00",
                "wage_note": "Annual increment",
                "expected_updated_at": daily.data["updated_at"],
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="raise-daily",
        )
        self.assertEqual(raised.status_code, 200, raised.content)
        self.assertEqual(LabourWageChange.objects.filter(person_id=daily.data["id"]).count(), 2)

        mark_today = self.client.post(
            f"{self.base}attendance/bulk-mark/",
            {
                "attendance_date": today.isoformat(),
                "entries": [{"person_id": daily.data["id"], "status": "HALF_DAY"}],
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="bulk-today",
        )
        self.assertEqual(mark_today.status_code, 200, mark_today.content)
        self.assertEqual(mark_today.data["results"][0]["earned_amount"], "500.00")

        # Daily worker total earned = 800 + 500 = 1300.00
        detail = self.client.get(f"{self.base}people/{daily.data['id']}/")
        self.assertEqual(detail.status_code, 200, detail.content)
        self.assertEqual(detail.data["earned_total"], "1300.00")
        self.assertEqual(detail.data["balance_due"], "1300.00")

    def test_face_recognition_check_in_out_and_attendance_correction(self):
        worker = self.client.post(
            f"{self.base}people/",
            {
                "branch_id": str(self.branch.pk),
                "name": "Face Worker",
                "wage_type": "HOURLY",
                "wage_rate": "100.00",
                "face_enrolled": True,
                "face_subject_ref": "CAM-EMP-42",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="face-worker",
        ).data

        now = timezone.now()
        t_in = now - timedelta(hours=6)
        t_date = timezone.localdate(t_in)
        ci = self.client.post(
            f"{self.base}attendance/check-in/",
            {
                "face_subject_ref": "CAM-EMP-42",
                "attendance_date": t_date.isoformat(),
                "action": "CHECK_IN",
                "check_in_at": t_in.isoformat(),
                "source": "FACE_RECOGNITION",
                "external_capture_ref": "kiosk-01-frame-88",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="face-in",
        )
        self.assertEqual(ci.status_code, 200, ci.content)
        self.assertEqual(ci.data["status"], "PRESENT")
        self.assertEqual(ci.data["worked_hours"], "0.00")
        self.assertEqual(ci.data["earned_amount"], "0.00")

        co = self.client.post(
            f"{self.base}attendance/check-in/",
            {
                "face_subject_ref": "CAM-EMP-42",
                "attendance_date": t_date.isoformat(),
                "action": "CHECK_OUT",
                "check_out_at": now.isoformat(),
                "source": "FACE_RECOGNITION",
                "external_capture_ref": "kiosk-01-frame-120",
                "expected_revision_version": ci.data["revision_version"],
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="face-out",
        )
        self.assertEqual(co.status_code, 200, co.content)
        self.assertEqual(co.data["worked_hours"], "6.00")
        self.assertEqual(co.data["earned_amount"], "600.00")

        # Manual correction with stale revision is blocked; latest revision succeeds and logs revision 3
        stale = self.client.post(
            f"{self.base}attendance/check-in/",
            {
                "person_id": worker["id"],
                "attendance_date": t_date.isoformat(),
                "action": "MARK",
                "status": "PRESENT",
                "worked_hours": "7.00",
                "reason": "Forgot extra hour",
                "expected_revision_version": 1,
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="att-stale",
        )
        self.assertEqual(stale.status_code, 409)

        fix = self.client.post(
            f"{self.base}attendance/check-in/",
            {
                "person_id": worker["id"],
                "attendance_date": t_date.isoformat(),
                "action": "MARK",
                "status": "PRESENT",
                "worked_hours": "7.00",
                "reason": "Verified extra hour",
                "expected_revision_version": 2,
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="att-fix",
        )
        self.assertEqual(fix.status_code, 200, fix.content)
        self.assertEqual(fix.data["earned_amount"], "700.00")
        self.assertEqual(fix.data["revision_version"], 3)
        self.assertEqual(LabourAttendanceRevision.objects.filter(attendance_id=fix.data["id"]).count(), 3)

    def test_salary_advance_auto_offset_and_payment_correction(self):
        worker = self.client.post(
            f"{self.base}people/",
            {
                "branch_id": str(self.branch.pk),
                "name": "Advance Worker",
                "wage_type": "DAILY",
                "wage_rate": "500.00",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="adv-worker",
        ).data

        # Advance Rs 1200 before any attendance -> balance_due = -1200.00 (Advance)
        pay1 = self.client.post(
            f"{self.base}people/{worker['id']}/payments/",
            {
                "account_id": str(self.account.pk),
                "amount": "1200.00",
                "effective_at": timezone.now().isoformat(),
                "note": "Festival advance",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="adv-pay-1",
        )
        self.assertEqual(pay1.status_code, 201, pay1.content)

        summary1 = self.client.get(f"{self.base}salary-summary/")
        self.assertEqual(summary1.status_code, 200, summary1.content)
        self.assertEqual(summary1.data["total_balance_due"], "0.00")
        self.assertEqual(summary1.data["total_advance_balance"], "1200.00")

        # Mark 2 days present (500 + 500 = 1000) -> advance drops to 200.00 (balance_due = -200.00)
        today = timezone.localdate()
        self.client.post(
            f"{self.base}attendance/bulk-mark/",
            {
                "attendance_date": (today - timedelta(days=1)).isoformat(),
                "entries": [{"person_id": worker["id"], "status": "PRESENT"}],
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="adv-att-1",
        )
        self.client.post(
            f"{self.base}attendance/bulk-mark/",
            {
                "attendance_date": today.isoformat(),
                "entries": [{"person_id": worker["id"], "status": "PRESENT"}],
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="adv-att-2",
        )

        summary2 = self.client.get(f"{self.base}salary-summary/")
        self.assertEqual(summary2.data["total_balance_due"], "0.00")
        self.assertEqual(summary2.data["total_advance_balance"], "200.00")

        # Correct payment from 1200 down to 700 -> net balance due becomes 1000 - 700 = +300.00
        corr = self.client.post(
            f"{self.base}people/{worker['id']}/payments/{pay1.data['id']}/corrections/",
            {
                "expected_event_id": pay1.data["event_id"],
                "outcome": "REVERSE_AND_REPLACE",
                "reason": "Entered 1200 instead of 700",
                "replacement": {
                    "account_id": str(self.account.pk),
                    "amount": "700.00",
                    "effective_at": pay1.data["effective_at"],
                },
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="adv-corr",
        )
        self.assertEqual(corr.status_code, 201, corr.content)

        summary3 = self.client.get(f"{self.base}salary-summary/")
        self.assertEqual(summary3.data["total_balance_due"], "300.00")
        self.assertEqual(summary3.data["total_advance_balance"], "0.00")
        self.assertEqual(
            AccountingEvent.objects.filter(tenant=self.company, event_type="LABOUR_PAYMENT").count(),
            3,
        )

    def test_permissions_branch_scope_future_date_and_sql_triggers(self):
        worker = self.client.post(
            f"{self.base}people/",
            {"branch_id": str(self.branch.pk), "name": "Scoped Worker", "wage_type": "DAILY", "wage_rate": "600.00"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="scoped-worker",
        ).data

        # Future date rejected
        tomorrow = timezone.localdate() + timedelta(days=1)
        future = self.client.post(
            f"{self.base}attendance/bulk-mark/",
            {"attendance_date": tomorrow.isoformat(), "entries": [{"person_id": worker["id"], "status": "PRESENT"}]},
            format="json",
            HTTP_IDEMPOTENCY_KEY="future-att",
        )
        self.assertEqual(future.status_code, 400)

        # Owner can read daily attendance & summary, cannot mark
        owner = make_user("labour-att-owner", role="owner", tenant=self.company)
        self.client.force_authenticate(user=owner)
        self.assertEqual(self.client.get(f"{self.base}attendance/").status_code, 200)
        self.assertEqual(self.client.get(f"{self.base}salary-summary/").status_code, 200)
        denied = self.client.post(
            f"{self.base}attendance/bulk-mark/",
            {"attendance_date": timezone.localdate().isoformat(), "entries": [{"person_id": worker["id"], "status": "PRESENT"}]},
            format="json",
            HTTP_IDEMPOTENCY_KEY="owner-att",
        )
        self.assertEqual(denied.status_code, 403)

        # Direct SQL / ORM bypass triggers: wrong branch & delete blocked
        self.client.force_authenticate(user=self.actor)
        person_obj = LabourPerson.objects.get(pk=worker["id"])
        with self.assertRaises(IntegrityError), transaction.atomic():
            LabourAttendance.objects.create(
                tenant=self.company,
                branch=self.other_branch,
                person=person_obj,
                attendance_date=timezone.localdate(),
                status="PRESENT",
                wage_type_snapshot="DAILY",
                wage_rate_snapshot=Decimal("600.00"),
                earned_amount=Decimal("600.00"),
                revision_version=1,
                created_by=self.actor,
                updated_by=self.actor,
                module_revision=self.labour_rev,
            )

        att_res = self.client.post(
            f"{self.base}attendance/bulk-mark/",
            {"attendance_date": timezone.localdate().isoformat(), "entries": [{"person_id": worker["id"], "status": "PRESENT"}]},
            format="json",
            HTTP_IDEMPOTENCY_KEY="valid-att",
        )
        self.assertEqual(att_res.status_code, 200, att_res.content)
        with self.assertRaises(IntegrityError), transaction.atomic():
            LabourAttendance.objects.filter(pk=att_res.data["results"][0]["id"]).delete()

    def test_labour_opening_balance_payable_receivable_and_safe_delete(self):
        events_before = AccountingEvent.objects.filter(tenant=self.company).count()

        # 1) Default (omitted) opening balance is 0.00
        plain = self.client.post(
            f"{self.base}people/",
            {"branch_id": str(self.branch.pk), "name": "Plain Worker"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="lab-ob-plain",
        )
        self.assertEqual(plain.status_code, 201, plain.content)
        self.assertEqual(plain.data["opening_balance"], "0.00")
        self.assertEqual(plain.data["balance_due"], "0.00")

        # 2) Positive opening balance (Payable / owed salary)
        pay_res = self.client.post(
            f"{self.base}people/",
            {
                "branch_id": str(self.branch.pk),
                "name": "Payable Worker",
                "opening_balance": "4000.00",
                "opening_balance_note": "Prior month salary due",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="lab-ob-payable",
        )
        self.assertEqual(pay_res.status_code, 201, pay_res.content)
        self.assertEqual(pay_res.data["opening_balance"], "4000.00")
        self.assertEqual(pay_res.data["opening_balance_note"], "Prior month salary due")
        self.assertEqual(pay_res.data["balance_due"], "4000.00")

        # 3) Negative opening balance (Receivable / advance owed by worker)
        adv_res = self.client.post(
            f"{self.base}people/",
            {
                "branch_id": str(self.branch.pk),
                "name": "Advance Worker",
                "opening_balance": "-2500.00",
                "opening_balance_note": "Old advance taken",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="lab-ob-adv",
        )
        self.assertEqual(adv_res.status_code, 201, adv_res.content)
        self.assertEqual(adv_res.data["opening_balance"], "-2500.00")
        self.assertEqual(adv_res.data["balance_due"], "-2500.00")

        # Salary summary includes opening balances in due/advance, NOT in period_earned/period_paid
        summary = self.client.get(f"{self.base}salary-summary/")
        self.assertEqual(summary.status_code, 200, summary.content)
        self.assertEqual(summary.data["total_balance_due"], "4000.00")
        self.assertEqual(summary.data["total_advance_balance"], "2500.00")
        self.assertEqual(summary.data["period_earned_total"], "0.00")
        self.assertEqual(summary.data["period_paid_total"], "0.00")

        # Update opening balance via PATCH
        upd = self.client.patch(
            f"{self.base}people/{adv_res.data['id']}/",
            {
                "name": "Advance Worker",
                "phone": "",
                "opening_balance": "-1500.00",
                "opening_balance_note": "Updated advance",
                "expected_updated_at": adv_res.data["updated_at"],
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="lab-ob-patch",
        )
        self.assertEqual(upd.status_code, 200, upd.content)
        self.assertEqual(upd.data["opening_balance"], "-1500.00")
        self.assertEqual(upd.data["balance_due"], "-1500.00")

        # Non-zero opening balance triggers safe deactivate instead of hard delete
        del_adv = self.client.delete(
            f"{self.base}people/{adv_res.data['id']}/",
            {"expected_version": upd.data["status_version"]},
            format="json",
            HTTP_IDEMPOTENCY_KEY="lab-ob-del-adv",
        )
        self.assertEqual(del_adv.status_code, 200, del_adv.content)
        self.assertEqual(del_adv.data["mode"], "deactivated")
        self.assertIn("advance balance", del_adv.data["message"].lower())

        # Zero Cash/Bank / AccountingEvent side effects
        self.assertEqual(AccountingEvent.objects.filter(tenant=self.company).count(), events_before)
