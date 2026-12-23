from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.tests.test_users import make_user
from apps.garage.models import LabourAttendance, LabourPerson, VehicleWorkDay, VehicleWorkMember
from apps.tenants.models import Branch, CompanyModuleState, Tenant
from apps.vehicles.models import Vehicle


class LabourRecentActivityTests(TestCase):
    def setUp(self):
        self.company = Tenant.objects.create(name="Recent Co", slug="labour-recent-co")
        self.branch = Branch.objects.create(tenant=self.company, name="Pandikkad")
        self.accountant = make_user("lr-accountant", role="accountant", tenant=self.company)
        self.labour_rev = CompanyModuleState.objects.create(
            tenant=self.company,
            module_code="labour",
            state=CompanyModuleState.State.ENABLED,
            version=1,
            effective_from=timezone.now(),
            changed_by=self.accountant,
        )
        CompanyModuleState.objects.create(
            tenant=self.company,
            module_code="vehicle_management",
            state=CompanyModuleState.State.ENABLED,
            version=1,
            effective_from=timezone.now(),
            changed_by=self.accountant,
        )
        self.worker_a = LabourPerson.objects.create(
            tenant=self.company,
            branch=self.branch,
            name="Sanny",
            wage_type=LabourPerson.WageType.DAILY,
            wage_rate=Decimal("1000.00"),
            created_by=self.accountant,
            module_revision=self.labour_rev,
        )
        self.worker_b = LabourPerson.objects.create(
            tenant=self.company,
            branch=self.branch,
            name="Javed",
            wage_type=LabourPerson.WageType.DAILY,
            wage_rate=Decimal("900.00"),
            created_by=self.accountant,
            module_revision=self.labour_rev,
        )
        self.vehicle = Vehicle.objects.create(
            tenant=self.company,
            current_branch=self.branch,
            registration="KL11AB1234",
            model="WagonR",
            created_by=self.accountant,
        )
        self.today = timezone.localdate()
        self.yesterday = self.today - timedelta(days=1)

        LabourAttendance.objects.create(
            tenant=self.company,
            branch=self.branch,
            person=self.worker_a,
            attendance_date=self.yesterday,
            status=LabourAttendance.Status.PRESENT,
            earned_amount=Decimal("1000.00"),
            actor=self.accountant,
            module_revision=self.labour_rev,
        )
        LabourAttendance.objects.create(
            tenant=self.company,
            branch=self.branch,
            person=self.worker_b,
            attendance_date=self.yesterday,
            status=LabourAttendance.Status.ABSENT,
            earned_amount=Decimal("0.00"),
            actor=self.accountant,
            module_revision=self.labour_rev,
        )
        wd = VehicleWorkDay.objects.create(
            tenant=self.company,
            branch=self.branch,
            vehicle=self.vehicle,
            work_date=self.yesterday,
            version=1,
            created_by=self.accountant,
            module_revision=self.labour_rev,
        )
        VehicleWorkMember.objects.create(work_day=wd, person=self.worker_a, is_active=True, version=1)
        VehicleWorkMember.objects.create(work_day=wd, person=self.worker_b, is_active=True, version=1)

        self.client = APIClient()
        self.client.force_authenticate(user=self.accountant)

    def test_recent_returns_separated_attendance_and_vehicle_work(self):
        resp = self.client.get(f"/api/v1/tenants/{self.company.pk}/labour/recent/")
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(len(resp.data["attendance_days"]), 1)
        att_day = resp.data["attendance_days"][0]
        self.assertEqual(att_day["date"], self.yesterday.isoformat())
        self.assertEqual(att_day["present_count"], 1)
        self.assertEqual(att_day["absent_count"], 1)

        self.assertEqual(len(resp.data["vehicle_work_days"]), 1)
        work_day = resp.data["vehicle_work_days"][0]
        self.assertEqual(work_day["vehicles"][0]["model"], "WagonR")
        self.assertEqual(work_day["vehicles"][0]["worker_count"], 2)

    def test_recent_search_matches_vehicle_model_and_worker_name(self):
        by_car = self.client.get(
            f"/api/v1/tenants/{self.company.pk}/labour/recent/?search=wagonr"
        )
        self.assertEqual(by_car.status_code, 200, by_car.content)
        self.assertEqual(len(by_car.data["vehicle_work_days"]), 1)
        self.assertEqual(len(by_car.data["attendance_days"]), 0)

        by_worker = self.client.get(
            f"/api/v1/tenants/{self.company.pk}/labour/recent/?search=sanny"
        )
        self.assertEqual(by_worker.status_code, 200, by_worker.content)
        self.assertEqual(by_worker.data["attendance_days"][0]["present_count"], 1)
        self.assertEqual(by_worker.data["attendance_days"][0]["absent_count"], 0)

    def test_recent_rejects_range_over_62_days(self):
        too_old = (self.today - timedelta(days=70)).isoformat()
        resp = self.client.get(
            f"/api/v1/tenants/{self.company.pk}/labour/recent/?from_date={too_old}&to_date={self.today.isoformat()}"
        )
        self.assertEqual(resp.status_code, 400, resp.content)
