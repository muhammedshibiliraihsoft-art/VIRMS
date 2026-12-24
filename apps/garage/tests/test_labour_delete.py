from decimal import Decimal

from django.db import DatabaseError, connection, transaction
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import AccountSecurityEvent
from apps.accounts.tests.test_users import make_user
from apps.garage.models import (
    LabourAttendance,
    LabourPerson,
    LabourStatusChange,
    LabourWageChange,
)
from apps.tenants.models import Branch, CompanyModuleState, Tenant


class LabourSafeDeleteTests(TestCase):
    def setUp(self):
        self.company = Tenant.objects.create(name="Delete Co", slug="labour-delete-co")
        self.branch = Branch.objects.create(tenant=self.company, name="Central")
        self.accountant = make_user("ld-accountant", role="accountant", tenant=self.company)
        self.labour_rev = CompanyModuleState.objects.create(
            tenant=self.company,
            module_code="labour",
            state=CompanyModuleState.State.ENABLED,
            version=1,
            effective_from=timezone.now(),
            changed_by=self.accountant,
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.accountant)

    def _delete_url(self, person_id):
        return f"/api/v1/companies/{self.company.pk}/labour/people/{person_id}/"

    def test_unreferenced_worker_is_permanently_deleted(self):
        worker = LabourPerson.objects.create(
            tenant=self.company,
            branch=self.branch,
            name="Temp Worker",
            wage_type=LabourPerson.WageType.NONE,
            wage_rate=Decimal("0.00"),
            created_by=self.accountant,
            module_revision=self.labour_rev,
        )
        resp = self.client.delete(
            self._delete_url(worker.pk),
            {"expected_version": 0},
            format="json",
            HTTP_IDEMPOTENCY_KEY="del-unreferenced-1",
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["mode"], "deleted")
        self.assertFalse(LabourPerson.objects.filter(pk=worker.pk).exists())
        self.assertTrue(
            AccountSecurityEvent.objects.filter(
                action="labour.person.delete",
                resource_id=worker.pk,
            ).exists()
        )

    def test_worker_with_only_initial_wage_row_is_permanently_deleted(self):
        worker = LabourPerson.objects.create(
            tenant=self.company,
            branch=self.branch,
            name="Wage Init Worker",
            wage_type=LabourPerson.WageType.DAILY,
            wage_rate=Decimal("800.00"),
            created_by=self.accountant,
            module_revision=self.labour_rev,
        )
        LabourWageChange.objects.create(
            person=worker,
            version=1,
            wage_type=LabourPerson.WageType.DAILY,
            wage_rate=Decimal("800.00"),
            note="Initial wage rate",
            actor=self.accountant,
            module_revision=self.labour_rev,
        )
        resp = self.client.delete(
            self._delete_url(worker.pk),
            {"expected_version": 0},
            format="json",
            HTTP_IDEMPOTENCY_KEY="del-initial-wage-1",
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["mode"], "deleted")
        self.assertFalse(LabourPerson.objects.filter(pk=worker.pk).exists())
        self.assertFalse(LabourWageChange.objects.filter(person_id=worker.pk).exists())

    def test_worker_with_attendance_history_is_safely_deactivated(self):
        worker = LabourPerson.objects.create(
            tenant=self.company,
            branch=self.branch,
            name="Active Worker",
            wage_type=LabourPerson.WageType.DAILY,
            wage_rate=Decimal("900.00"),
            created_by=self.accountant,
            module_revision=self.labour_rev,
        )
        LabourAttendance.objects.create(
            person=worker,
            attendance_date=timezone.localdate(),
            status=LabourAttendance.Status.PRESENT,
            wage_type_snapshot=LabourPerson.WageType.DAILY,
            wage_rate_snapshot=Decimal("900.00"),
            computed_salary=Decimal("900.00"),
            actor=self.accountant,
            module_revision=self.labour_rev,
        )
        resp = self.client.delete(
            self._delete_url(worker.pk),
            {"expected_version": 0},
            format="json",
            HTTP_IDEMPOTENCY_KEY="del-with-att-1",
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["mode"], "deactivated")
        worker.refresh_from_db()
        self.assertFalse(worker.is_active)
        self.assertEqual(worker.status_version, 1)
        self.assertEqual(LabourStatusChange.objects.filter(person=worker, is_active=False).count(), 1)

    def test_stale_expected_version_returns_conflict(self):
        worker = LabourPerson.objects.create(
            tenant=self.company,
            branch=self.branch,
            name="Versioned Worker",
            wage_type=LabourPerson.WageType.NONE,
            wage_rate=Decimal("0.00"),
            created_by=self.accountant,
            module_revision=self.labour_rev,
        )
        resp = self.client.delete(
            self._delete_url(worker.pk),
            {"expected_version": 5},
            format="json",
            HTTP_IDEMPOTENCY_KEY="del-stale-1",
        )
        self.assertEqual(resp.status_code, 409)
        self.assertTrue(LabourPerson.objects.filter(pk=worker.pk).exists())

    def test_raw_sql_delete_blocked_when_history_exists(self):
        worker = LabourPerson.objects.create(
            tenant=self.company,
            branch=self.branch,
            name="Protected Worker",
            wage_type=LabourPerson.WageType.DAILY,
            wage_rate=Decimal("500.00"),
            created_by=self.accountant,
            module_revision=self.labour_rev,
        )
        LabourStatusChange.objects.create(
            person=worker,
            version=1,
            is_active=False,
            actor=self.accountant,
            module_revision=self.labour_rev,
        )
        with self.assertRaises(DatabaseError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute("DELETE FROM garage_labourperson WHERE id = %s", [str(worker.pk)])
