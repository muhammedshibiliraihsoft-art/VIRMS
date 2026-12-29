"""Tests for the unified read-only Pending Confirmations API endpoint."""

from decimal import Decimal

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import CompanyRoleGrant, RoleAssignment, User
from apps.accounting.models import AccountingAccount
from apps.garage.services import record_charge, write_customer_cost, create_job as create_garage_job
from apps.investment.models import Investor
from apps.investment.portal import bind_account
from apps.investment.services import (
    create_fund_credit,
    create_interim_configuration,
    create_investor,
    create_profit_share_agreement,
)
from apps.tenants.models import Branch, CompanyModuleCode, CompanyModuleState, Tenant, TenantMembership
from apps.vehicles.services import create_sale, create_stock_vehicle_with_purchase, create_vehicle


class PendingConfirmationsAPITests(TestCase):
    def setUp(self):
        past = timezone.now() - timezone.timedelta(days=60)
        self.admin = User.objects.create_user(
            login_id="pc_admin", email="pc_admin@example.com", password="Password123!",
            account_kind="platform", is_active=True, must_change_password=False,
        )
        self.accountant = User.objects.create_user(
            login_id="pc_acc", email="pc_acc@example.com", password="Password123!",
            account_kind="company", is_active=True, must_change_password=False,
        )
        self.investor_user = User.objects.create_user(
            login_id="pc_inv", email="pc_inv@example.com", password="Password123!",
            account_kind="company", is_active=True, must_change_password=False,
        )
        self.company = Tenant.objects.create(name="PC Motors", slug="pc-motors", is_active=True)
        self.branch = Branch.objects.create(tenant=self.company, name="Main", is_active=True)

        acc_mem = TenantMembership.objects.create(tenant=self.company, user=self.accountant, assigned_by=self.admin, effective_from=past)
        TenantMembership.objects.create(tenant=self.company, user=self.admin, assigned_by=self.admin, effective_from=past)
        RoleAssignment.objects.create(
            user=self.admin, role=RoleAssignment.Role.BACK_OFFICE, assigned_by=self.admin, effective_from=past,
        )
        CompanyRoleGrant.objects.create(
            membership=acc_mem, role=CompanyRoleGrant.Role.ACCOUNTANT,
            effective_from=past, assigned_by=self.admin,
        )
        inv_mem = TenantMembership.objects.create(tenant=self.company, user=self.investor_user, assigned_by=self.admin, effective_from=past)
        CompanyRoleGrant.objects.create(
            membership=inv_mem, role=CompanyRoleGrant.Role.INVESTOR,
            effective_from=past, assigned_by=self.admin,
        )
        for mod in (
            CompanyModuleCode.ACCOUNTING,
            CompanyModuleCode.AUDIT_CORRECTIONS,
            CompanyModuleCode.VEHICLE_MANAGEMENT,
            CompanyModuleCode.VEHICLE_EXPENSE_MANAGEMENT,
            CompanyModuleCode.INVESTMENT,
            CompanyModuleCode.INVESTOR_PORTAL,
            CompanyModuleCode.GARAGE,
        ):
            CompanyModuleState.objects.create(
                tenant=self.company, module_code=mod,
                state=CompanyModuleState.State.ENABLED, version=1,
                effective_from=past, changed_by=self.admin,
            )
        self.bank = AccountingAccount.objects.create(
            tenant=self.company, label="Bank", account_type=AccountingAccount.AccountType.BANK,
            created_by=self.accountant, is_active=True,
        )

    def _url(self):
        return f"/api/v1/tenants/{self.company.pk}/accounting/pending-confirmations/"

    def test_investor_only_user_is_denied(self):
        client = APIClient()
        client.force_authenticate(user=self.investor_user)
        res = client.get(self._url())
        self.assertEqual(res.status_code, 403)

    def test_aggregates_interim_profit_and_unbilled_garage_items(self):
        inv_res = create_investor(
            actor=self.accountant, company_id=self.company.pk, key="pc-inv-1", path="/inv/", name="PC INVESTOR",
        )
        inv = Investor.objects.get(pk=inv_res.body["id"])
        create_profit_share_agreement(
            actor=self.admin, company_id=self.company.pk, investor_id=inv.pk,
            share_percentage=Decimal("40.0000"),
            effective_at=timezone.now() - timezone.timedelta(days=30),
            key="pc-agr-1", path="/agr/",
        )
        bind_account(
            actor=self.accountant, company_id=self.company.pk, investor_id=inv.pk,
            key="pc-bind-1", path="/bind/", account_id=self.investor_user.pk,
        )
        create_fund_credit(
            actor=self.accountant, company_id=self.company.pk, key="pc-cred-1", path="/cred/",
            investor_id=inv.pk, branch_id=self.branch.pk, account_id=self.bank.pk,
            amount=Decimal("200000.00"), reference="PC-FUND-1",
            effective_at=timezone.now() - timezone.timedelta(days=15),
        )
        cur_month = timezone.localdate(timezone.now()).replace(day=1)
        create_interim_configuration(
            actor=self.accountant, company_id=self.company.pk, investor_id=inv.pk,
            amount=Decimal("5000.00"), effective_date=cur_month, cycle_day=1,
            key="pc-icfg-1", path="/icfg/",
        )

        # Fully paid profitable sale -> auto-recovers and confirms profit -> PROFIT_PAYOUT pending
        v = create_stock_vehicle_with_purchase(
            actor=self.accountant, company_id=self.company.pk, key="pc-veh-1", path="/veh/",
            branch_id=self.branch.pk, registration="KL10PC0001", model="Swift PC",
            purchase_cost="100000.00", seller_name="Seller", seller_phone="9999990001",
            investor_id=inv.pk, investor_fund_amount="100000.00", running_capital_amount="0.00",
            purchased_at=timezone.now() - timezone.timedelta(days=10),
            initial_payment_amount="100000.00", initial_payment_account_id=self.bank.pk,
            initial_payment_effective_at=timezone.now() - timezone.timedelta(days=10),
        )
        vid = v.body["vehicle"]["id"]
        create_sale(
            actor=self.accountant, company_id=self.company.pk, key="pc-sale-1", path="/sale/",
            vehicle_id=vid, branch_id=self.branch.pk, sale_price="120000.00",
            buyer_name="Buyer", buyer_phone="8888880001",
            sold_at=timezone.now() - timezone.timedelta(days=5),
            initial_receipt_amount="120000.00", initial_receipt_account_id=self.bank.pk,
            initial_receipt_reference="PC-REC-1",
        )

        # External customer vehicle with cost but no charge -> GARAGE_BILLING pending
        cv = create_vehicle(
            actor=self.accountant, company_id=self.company.pk, key="pc-cveh-1", path="/cveh/",
            branch_id=self.branch.pk, registration="KL10PC0002", model="Alto Cust",
        )
        job = create_garage_job(
            actor=self.accountant, company_id=self.company.pk, key="pc-job-1", path="/job/",
            vehicle_id=cv.body["id"], branch_id=self.branch.pk,
            contact_name="Cust", contact_phone="7777770001",
            context="EXTERNAL_CUSTOMER",
        )
        write_customer_cost(
            actor=self.accountant, company_id=self.company.pk, job_id=job.body["id"],
            key="pc-cost-1", path="/cost/", amount=Decimal("3500.00"),
            description="Oil service", reference="PC-COST-REF-1",
        )
        # Second external customer job with a charge and 0 receipts -> exercises unpaid charge branch
        cv2 = create_vehicle(
            actor=self.accountant, company_id=self.company.pk, key="pc-cveh-2", path="/cveh2/",
            branch_id=self.branch.pk, registration="KL10PC0003", model="Baleno Cust",
        )
        job2 = create_garage_job(
            actor=self.accountant, company_id=self.company.pk, key="pc-job-2", path="/job2/",
            vehicle_id=cv2.body["id"], branch_id=self.branch.pk,
            contact_name="Cust2", contact_phone="7777770002",
            context="EXTERNAL_CUSTOMER",
        )
        record_charge(
            actor=self.accountant, company_id=self.company.pk, job_id=job2.body["id"],
            key="pc-chg-2", path="/chg2/", amount=Decimal("17000.00"),
            expected_version=0, reason="Initial bill", reference="BILL-PC-2",
        )

        client = APIClient()
        client.force_authenticate(user=self.accountant)
        res = client.get(self._url())
        self.assertEqual(res.status_code, 200, res.content)
        cats = {item["category"] for item in res.data["items"]}
        self.assertIn("INTERIM_DUE", cats)
        self.assertIn("GARAGE_BILLING", cats)
        self.assertTrue(
            {"PROFIT_PAYOUT", "RESULT_CONFIRMATION", "CAPITAL_RECOVERY"} & cats,
            f"Expected sale confirmation/payout category in {cats}",
        )
        self.assertGreaterEqual(res.data["total_count"], 3)
        garage_item = next(item for item in res.data["items"] if item["category"] == "GARAGE_BILLING")
        self.assertEqual(garage_item["target_route"], "Customer Vehicles")
        self.assertEqual(garage_item["target_vehicle_id"], cv.body["id"])
