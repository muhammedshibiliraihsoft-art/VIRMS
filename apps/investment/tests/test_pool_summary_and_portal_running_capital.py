from decimal import Decimal
from uuid import uuid4

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.audit import record_event
from apps.accounts.models import CompanyRoleGrant
from apps.accounts.tests.test_users import make_user
from apps.accounting.models import AccountMovement, AccountingAccount
from apps.investment.models import Investor
from apps.tenants.models import Branch, BranchAssignment, CompanyModuleState, Tenant
from apps.vehicles.models import Vehicle, VehiclePurchase


class InvestorPoolSummaryAndPortalRunningCapitalTests(TestCase):
    def setUp(self):
        self.company = Tenant.objects.create(name="Pool Co", slug="pool-co")
        self.other_company = Tenant.objects.create(name="Other Co", slug="other-co")
        self.accountant = make_user("pool-acct", role="accountant", tenant=self.company)
        self.owner = make_user("pool-owner", role="owner", tenant=self.company)
        self.investor_user = make_user("pool-inv-user", role="investor", tenant=self.company)
        self.branch = Branch.objects.create(tenant=self.company, name="Main")
        self.other_branch = Branch.objects.create(tenant=self.company, name="West")
        self.foreign_branch = Branch.objects.create(tenant=self.other_company, name="Foreign")

        self.branch_accountant = make_user("pool-branch-acct", tenant=self.company)
        ba_membership = self.branch_accountant.tenant_memberships.get(tenant=self.company)
        CompanyRoleGrant.objects.create(
            membership=ba_membership, role="accountant", branch=self.branch,
            assigned_by=self.accountant,
        )
        BranchAssignment.objects.create(
            membership=ba_membership, branch=self.branch, assigned_by=self.accountant,
        )

        self.investor = Investor.objects.create(
            tenant=self.company, name="Alpha Investor",
            created_by=self.accountant, updated_by=self.accountant,
        )
        record_event(
            action="investor.profile.create", actor=self.accountant, subject=self.accountant,
            company=self.company, resource=self.investor,
            metadata={"investor_id": str(self.investor.pk), "new_name": self.investor.name},
        )
        for code in ("investment", "investor_portal", "vehicle_management", "accounting"):
            CompanyModuleState.objects.create(
                tenant=self.company, module_code=code, state="enabled", version=1,
                effective_from=timezone.now(), changed_by=self.accountant,
            )
        self.cash = AccountingAccount.objects.create(
            tenant=self.company, account_type=AccountingAccount.AccountType.CASH,
            label="Pool Cash", created_by=self.accountant,
        )
        self.client = APIClient()

    def _inv_path(self, suffix):
        return f"/api/v1/tenants/{self.company.pk}/investment/{suffix}"

    def _veh_path(self, suffix):
        return f"/api/v1/tenants/{self.company.pk}/vehicles/{suffix}"

    def _post(self, url, body, actor=None):
        self.client.force_authenticate(user=actor or self.accountant)
        return self.client.post(url, body, format="json", HTTP_IDEMPOTENCY_KEY=str(uuid4()))

    def test_portal_exposes_running_capital_used_and_preserves_privacy(self):
        bind_res = self._post(
            self._inv_path(f"investors/{self.investor.pk}/portal-binding/"),
            {"account_id": str(self.investor_user.pk)},
        )
        self.assertEqual(bind_res.status_code, 201, bind_res.content)

        credit_res = self._post(
            self._inv_path("fund/credits/"),
            {
                "investor_id": str(self.investor.pk),
                "branch_id": str(self.branch.pk),
                "account_id": str(self.cash.pk),
                "amount": "2000.00",
                "reference": "CR-1",
                "effective_at": timezone.now().isoformat(),
            },
        )
        self.assertEqual(credit_res.status_code, 201, credit_res.content)

        veh_res = self._post(
            self._veh_path(""),
            {
                "branch_id": str(self.branch.pk),
                "registration": "KL01AB1234",
                "model": "Swift",
                "notes": "",
            },
        )
        self.assertEqual(veh_res.status_code, 201, veh_res.content)
        vehicle_id = veh_res.data["id"]

        purchase_res = self._post(
            self._veh_path(f"{vehicle_id}/purchase/"),
            {
                "branch_id": str(self.branch.pk),
                "seller_name": "Secret Seller",
                "seller_phone": "9999999999",
                "purchase_cost": "1250.00",
                "investor_id": str(self.investor.pk),
                "investor_fund_amount": "1000.00",
                "running_capital_amount": "250.00",
                "effective_at": timezone.now().isoformat(),
            },
        )
        self.assertEqual(purchase_res.status_code, 201, purchase_res.content)

        self.client.force_authenticate(user=self.investor_user)
        portal_res = self.client.get(self._inv_path("portal/self/"))
        self.assertEqual(portal_res.status_code, 200, portal_res.content)

        self.assertEqual(portal_res.data["fund_position"]["company_running_capital_on_vehicles"], "250.00")
        self.assertEqual(len(portal_res.data["vehicles"]), 1)
        pv = portal_res.data["vehicles"][0]
        self.assertEqual(pv["investor_fund_used"], "1000.00")
        self.assertEqual(pv["company_running_capital_used"], "250.00")
        for forbidden in ("sale_price", "buyer_receivable", "buyer_refund_payable", "seller", "seller_name", "calculated_result"):
            self.assertNotIn(forbidden, pv)

    def test_investor_pool_summary_returns_only_investor_pool_metrics_and_enforces_scope(self):
        self._post(
            self._inv_path("fund/credits/"),
            {
                "investor_id": str(self.investor.pk),
                "branch_id": str(self.branch.pk),
                "account_id": str(self.cash.pk),
                "amount": "5000.00",
                "reference": "CR-POOL-1",
                "effective_at": timezone.now().isoformat(),
            },
        )

        self.client.force_authenticate(user=self.owner)
        res = self.client.get(self._inv_path("pool-summary/"))
        self.assertEqual(res.status_code, 200, res.content)
        expected_keys = {
            "company_id",
            "branch_id",
            "credit_total",
            "principal_return_total",
            "used_total",
            "reserved_amount",
            "available_amount",
            "investor_share_total",
            "investor_profit_payable",
            "active_investor_count",
            "stock_vehicle_count",
            "unsold_stock_count",
            "sold_stock_count",
            "stock_buyer_receivable",
            "stock_refund_obligation",
            "interim_due_count",
            "interim_due_total",
        }
        self.assertEqual(set(res.data.keys()), expected_keys)
        self.assertEqual(res.data["credit_total"], "5000.00")
        self.assertEqual(res.data["available_amount"], "5000.00")
        self.assertEqual(res.data["active_investor_count"], 1)
        for forbidden in ("running_capital_contributed", "running_capital_recovered", "running_capital_outstanding"):
            self.assertNotIn(forbidden, res.data)

        # Branch-scoped accountant can read own branch, denied foreign branch
        self.client.force_authenticate(user=self.branch_accountant)
        own = self.client.get(self._inv_path(f"pool-summary/?branch_id={self.branch.pk}"))
        self.assertEqual(own.status_code, 200, own.content)
        self.assertEqual(own.data["credit_total"], "5000.00")
        other = self.client.get(self._inv_path(f"pool-summary/?branch_id={self.other_branch.pk}"))
        self.assertEqual(other.status_code, 404)

        # Investor role is denied
        self.client.force_authenticate(user=self.investor_user)
        denied = self.client.get(self._inv_path("pool-summary/"))
        self.assertEqual(denied.status_code, 403)
