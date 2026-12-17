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
        return f"/api/v1/tenants/{self.company.pk}/vehicle-management/{suffix}"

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
            self._veh_path("vehicles/"),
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
            self._veh_path("purchases/"),
            {
                "vehicle_id": vehicle_id,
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
        for forbidden in ("buyer_receivable", "seller", "seller_name", "calculated_result"):
            self.assertNotIn(forbidden, pv)
        self.assertIn("sale_price", pv)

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
        self.assertEqual(other.status_code, 403)

        # Investor role is denied
        self.client.force_authenticate(user=self.investor_user)
        denied = self.client.get(self._inv_path("pool-summary/"))
        self.assertEqual(denied.status_code, 403)

    def test_owner_pool_breakdown_and_investor_portal_view_scope_and_parity(self):
        second_investor = Investor.objects.create(
            tenant=self.company, name="Beta Investor",
            created_by=self.accountant, updated_by=self.accountant,
        )
        record_event(
            action="investor.profile.create", actor=self.accountant, subject=self.accountant,
            company=self.company, resource=second_investor,
            metadata={"investor_id": str(second_investor.pk), "new_name": second_investor.name},
        )
        self._post(
            self._inv_path("fund/credits/"),
            {
                "investor_id": str(self.investor.pk),
                "branch_id": str(self.branch.pk),
                "account_id": str(self.cash.pk),
                "amount": "3000.00",
                "reference": "CR-OWN-1",
                "effective_at": timezone.now().isoformat(),
            },
        )
        self._post(
            self._inv_path("fund/credits/"),
            {
                "investor_id": str(second_investor.pk),
                "branch_id": str(self.other_branch.pk),
                "account_id": str(self.cash.pk),
                "amount": "1500.00",
                "reference": "CR-OWN-2",
                "effective_at": timezone.now().isoformat(),
            },
        )
        veh_root = f"/api/v1/tenants/{self.company.pk}/vehicle-management/"
        veh_res = self._post(
            f"{veh_root}vehicles/",
            {
                "branch_id": str(self.branch.pk),
                "registration": "KL07XY9999",
                "model": "Baleno",
                "notes": "",
            },
        )
        self.assertEqual(veh_res.status_code, 201, veh_res.content)
        vehicle_id = veh_res.data["id"]
        purchase_res = self._post(
            f"{veh_root}purchases/",
            {
                "vehicle_id": vehicle_id,
                "branch_id": str(self.branch.pk),
                "seller_name": "Seller One",
                "seller_phone": "9888888888",
                "purchase_cost": "1200.00",
                "investor_id": str(self.investor.pk),
                "investor_fund_amount": "1000.00",
                "running_capital_amount": "200.00",
                "initial_payment_amount": "0.00",
            },
        )
        self.assertEqual(purchase_res.status_code, 201, purchase_res.content)

        # Owner gets full per-investor breakdown
        self.client.force_authenticate(user=self.owner)
        breakdown_res = self.client.get(self._inv_path("investors/pool-breakdown/"))
        self.assertEqual(breakdown_res.status_code, 200, breakdown_res.content)
        by_id = {row["investor_id"]: row for row in breakdown_res.data["investors"]}
        self.assertIn(str(self.investor.pk), by_id)
        self.assertIn(str(second_investor.pk), by_id)
        alpha = by_id[str(self.investor.pk)]
        self.assertEqual(alpha["credit_total"], "3000.00")
        self.assertEqual(alpha["used_total"], "1000.00")
        self.assertEqual(alpha["available_amount"], "2000.00")
        self.assertEqual(alpha["vehicle_count"], 1)
        self.assertEqual(alpha["unsold_stock_count"], 1)
        self.assertEqual(alpha["company_running_capital_on_vehicles"], "200.00")

        # Owner can inspect an unbound investor's read-only portfolio view
        portal_res = self.client.get(self._inv_path(f"investors/{second_investor.pk}/portal-view/"))
        self.assertEqual(portal_res.status_code, 200, portal_res.content)
        self.assertIsNone(portal_res.data["binding_id"])
        self.assertEqual(portal_res.data["fund_position"]["credit_total"], "1500.00")

        alpha_portal = self.client.get(self._inv_path(f"investors/{self.investor.pk}/portal-view/"))
        self.assertEqual(alpha_portal.status_code, 200, alpha_portal.content)
        self.assertEqual(len(alpha_portal.data["vehicles"]), 1)
        self.assertEqual(alpha_portal.data["vehicles"][0]["investor_fund_used"], "1000.00")

        # Branch-only accountant and Investor user cannot access Company-wide breakdown or another investor portal view
        self.client.force_authenticate(user=self.branch_accountant)
        self.assertEqual(self.client.get(self._inv_path("investors/pool-breakdown/")).status_code, 403)
        self.assertEqual(
            self.client.get(self._inv_path(f"investors/{self.investor.pk}/portal-view/")).status_code,
            403,
        )

        self.client.force_authenticate(user=self.investor_user)
        self.assertEqual(self.client.get(self._inv_path("investors/pool-breakdown/")).status_code, 403)
        self.assertEqual(
            self.client.get(self._inv_path(f"investors/{second_investor.pk}/portal-view/")).status_code,
            403,
        )
