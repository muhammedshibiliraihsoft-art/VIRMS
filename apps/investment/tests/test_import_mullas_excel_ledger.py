from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from django.utils import timezone

from apps.accounts.models import CompanyRoleGrant, RoleAssignment
from apps.accounting.models import AccountingAccount
from apps.investment.models import Investor
from apps.tenants.models import Branch, CompanyModuleState, Tenant, TenantMembership
from apps.vehicles.models import Vehicle

User = get_user_model()


class ImportMullasExcelLedgerTests(TestCase):
    def setUp(self):
        self.company = Tenant.objects.create(name="Mullas Garage", slug="mullas-garage", is_active=True)
        self.branch = Branch.objects.create(tenant=self.company, name="pandikkad", is_active=True)
        self.back_office = User.objects.create_user(
            login_id="back_office_test", email="bo@example.com", password="x", account_kind="platform", is_active=True,
            must_change_password=False,
        )
        self.accountant = User.objects.create_user(
            login_id="accountant_test", email="ac@example.com", password="x", account_kind="company", is_active=True,
            must_change_password=False,
        )
        RoleAssignment.objects.create(
            user=self.back_office, role=RoleAssignment.Role.BACK_OFFICE, effective_from=timezone.now() - timedelta(days=5),
            assigned_by=self.back_office,
        )
        TenantMembership.objects.create(
            tenant=self.company, user=self.back_office, effective_from=timezone.now() - timedelta(days=5),
            assigned_by=self.back_office,
        )
        RoleAssignment.objects.create(
            user=self.accountant, role=RoleAssignment.Role.ACCOUNTANT, effective_from=timezone.now() - timedelta(days=5),
            assigned_by=self.back_office,
        )
        membership = TenantMembership.objects.create(
            tenant=self.company, user=self.accountant, effective_from=timezone.now() - timedelta(days=5),
            assigned_by=self.back_office,
        )
        CompanyRoleGrant.objects.create(
            membership=membership, role=CompanyRoleGrant.Role.ACCOUNTANT, effective_from=timezone.now() - timedelta(days=5),
            assigned_by=self.back_office,
        )
        for mod in ("accounting", "audit_corrections", "investment", "vehicle_expense_management", "vehicle_management"):
            CompanyModuleState.objects.create(
                tenant=self.company, module_code=mod, state=CompanyModuleState.State.ENABLED, version=1,
                effective_from=timezone.now(), changed_by=self.back_office,
            )
        self.account = AccountingAccount.objects.create(
            tenant=self.company, account_type=AccountingAccount.AccountType.BANK, label="Federal Bank", created_by=self.accountant,
        )

    def test_dry_run_verifies_and_rolls_back(self):
        call_command("import_mullas_excel_ledger", company_name="Mullas Garage")
        self.assertEqual(Investor.objects.filter(tenant=self.company).count(), 0)
        self.assertEqual(Vehicle.objects.filter(tenant=self.company).count(), 0)

    def test_apply_requires_confirm_company_and_blocks_duplicate_rerun(self):
        with self.assertRaises(CommandError):
            call_command("import_mullas_excel_ledger", company_name="Mullas Garage", apply=True)

        call_command(
            "import_mullas_excel_ledger",
            company_name="Mullas Garage",
            apply=True,
            confirm_company="Mullas Garage",
        )
        self.assertEqual(Investor.objects.filter(tenant=self.company).count(), 3)
        self.assertEqual(Vehicle.objects.filter(tenant=self.company).count(), 13)

        with self.assertRaises(CommandError):
            call_command("import_mullas_excel_ledger", company_name="Mullas Garage")
