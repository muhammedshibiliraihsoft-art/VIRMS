from datetime import timedelta
from decimal import Decimal
import uuid

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import CompanyRoleGrant, User
from apps.accounting.models import AccountingAccount, AccountingCategory
from apps.inventory.services import consume_stock_for_expense, create_product, record_stock_in
from apps.inventory.models import StockMovement
from apps.investment.fund_position import investor_fund_position
from apps.investment.models import Investor
from apps.tenants.models import (
    Branch,
    BranchAssignment,
    CompanyModuleCode,
    CompanyModuleState,
    Tenant,
    TenantMembership,
)
from apps.tenants.reports import cap_export_sections


class TenantReportsAndPart4Tests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.company = Tenant.objects.create(name="Mullas Cars", slug="mullas-cars")
        self.branch_a = Branch.objects.create(tenant=self.company, name="Kochi")
        self.branch_b = Branch.objects.create(tenant=self.company, name="Calicut")

        self.owner = User.objects.create_user(login_id="owner1", email="owner1@test.local", password="Password123!", must_change_password=False)
        self.company_acc = User.objects.create_user(login_id="cacc1", email="cacc1@test.local", password="Password123!", must_change_password=False)
        self.branch_acc = User.objects.create_user(login_id="bacc1", email="bacc1@test.local", password="Password123!", must_change_password=False)
        self.investor_user = User.objects.create_user(
            login_id="inv1", email="inv1@test.local", password="Password123!", must_change_password=False
        )

        now = timezone.now()
        m_owner = TenantMembership.objects.create(tenant=self.company, user=self.owner, effective_from=now, assigned_by=self.owner)
        CompanyRoleGrant.objects.create(membership=m_owner, role=CompanyRoleGrant.Role.OWNER, effective_from=now, assigned_by=self.owner)

        m_cacc = TenantMembership.objects.create(tenant=self.company, user=self.company_acc, effective_from=now, assigned_by=self.owner)
        CompanyRoleGrant.objects.create(membership=m_cacc, role=CompanyRoleGrant.Role.ACCOUNTANT, effective_from=now, assigned_by=self.owner)

        m_bacc = TenantMembership.objects.create(tenant=self.company, user=self.branch_acc, effective_from=now, assigned_by=self.owner)
        BranchAssignment.objects.create(membership=m_bacc, branch=self.branch_a, effective_from=now, assigned_by=self.owner)
        CompanyRoleGrant.objects.create(
            membership=m_bacc, role=CompanyRoleGrant.Role.ACCOUNTANT, branch=self.branch_a, effective_from=now, assigned_by=self.owner
        )

        TenantMembership.objects.create(tenant=self.company, user=self.investor_user, effective_from=now, assigned_by=self.owner)

    def test_all_16_reports_return_200_for_company_owner_and_accountant(self):
        report_keys = [
            "company-consolidated",
            "company-result",
            "running-capital",
            "owner-distribution",
            "company-expenses",
            "vehicle-cost",
            "sales",
            "buyer-receivables",
            "investor-fund-report",
            "garage-wise",
            "garage-jobs",
            "customer-garage-receivables",
            "inventory-current-stock",
            "inventory-purchases",
            "inventory-issues",
            "product-margin",
        ]
        for user in (self.owner, self.company_acc):
            self.client.force_authenticate(user=user)
            for key in report_keys:
                res = self.client.get(f"/api/v1/tenants/{self.company.pk}/reports/{key}/")
                self.assertEqual(res.status_code, 200, f"{user.login_id} failed on {key}: {res.content}")
                self.assertIn("columns", res.data)
                self.assertIn("summary", res.data)
                self.assertIn("rows", res.data)
                self.assertIn("pagination", res.data)

    def test_branch_accountant_and_investor_rbac_on_reports(self):
        self.client.force_authenticate(user=self.branch_acc)
        ok_res = self.client.get(
            f"/api/v1/tenants/{self.company.pk}/reports/company-expenses/?branch_id={self.branch_a.pk}"
        )
        self.assertEqual(ok_res.status_code, 200)

        denied_branch = self.client.get(
            f"/api/v1/tenants/{self.company.pk}/reports/company-expenses/?branch_id={self.branch_b.pk}"
        )
        self.assertIn(denied_branch.status_code, (403, 404))

        denied_owner_dist = self.client.get(
            f"/api/v1/tenants/{self.company.pk}/reports/owner-distribution/"
        )
        self.assertEqual(denied_owner_dist.status_code, 403)

        self.client.force_authenticate(user=self.investor_user)
        denied_inv = self.client.get(
            f"/api/v1/tenants/{self.company.pk}/reports/company-consolidated/"
        )
        self.assertEqual(denied_inv.status_code, 403)

    def test_fifo_stock_batch_costing(self):
        product = create_product(
            self.company_acc,
            self.company,
            self.branch_a,
            name="Brake Pad",
            sku="BP-001",
            unit="set",
            purchase_price=Decimal("100.00"),
            retail_price=Decimal("200.00"),
            opening_stock=Decimal("2.00"),
        )
        record_stock_in(
            self.company_acc,
            product.pk,
            self.company,
            self.branch_a,
            quantity=Decimal("3.00"),
            purchase_price=Decimal("150.00"),
            reference="PO-2",
        )
        product.refresh_from_db()
        # Next FIFO batch cost remains 100.00, not overwritten by 150.00
        self.assertEqual(product.purchase_price, Decimal("100.00"))

        res = consume_stock_for_expense(
            self.company_acc,
            product.pk,
            self.company,
            self.branch_a,
            quantity=Decimal("3.00"),
            price_type="PURCHASE",
            movement_type=StockMovement.MovementType.GARAGE_OUT,
            reference="JOB-1",
        )
        # 2 * 100.00 + 1 * 150.00 = 350.00
        self.assertEqual(res.total_amount, Decimal("350.00"))
        product.refresh_from_db()
        self.assertEqual(product.stock_qty, Decimal("2.00"))
        # Remaining batch is at 150.00
        self.assertEqual(product.purchase_price, Decimal("150.00"))


class PopulatedReportsReconciliationTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.company = Tenant.objects.create(name="Reconcile Motors", slug="reconcile-motors")
        self.branch_a = Branch.objects.create(tenant=self.company, name="Kochi")
        self.branch_b = Branch.objects.create(tenant=self.company, name="Calicut")

        self.owner = User.objects.create_user(
            login_id="rep-owner", email="rep-owner@test.local", password="Password123!", must_change_password=False
        )
        self.company_acc = User.objects.create_user(
            login_id="rep-cacc", email="rep-cacc@test.local", password="Password123!", must_change_password=False
        )
        now = timezone.now()
        m_owner = TenantMembership.objects.create(
            tenant=self.company, user=self.owner, effective_from=now, assigned_by=self.owner
        )
        CompanyRoleGrant.objects.create(
            membership=m_owner, role=CompanyRoleGrant.Role.OWNER, effective_from=now, assigned_by=self.owner
        )
        m_cacc = TenantMembership.objects.create(
            tenant=self.company, user=self.company_acc, effective_from=now, assigned_by=self.owner
        )
        CompanyRoleGrant.objects.create(
            membership=m_cacc, role=CompanyRoleGrant.Role.ACCOUNTANT, effective_from=now, assigned_by=self.owner
        )
        BranchAssignment.objects.create(membership=m_cacc, branch=self.branch_a, effective_from=now, assigned_by=self.owner)
        BranchAssignment.objects.create(membership=m_cacc, branch=self.branch_b, effective_from=now, assigned_by=self.owner)

        for code in CompanyModuleCode.values:
            CompanyModuleState.objects.create(
                tenant=self.company,
                module_code=code,
                state=CompanyModuleState.State.ENABLED,
                version=1,
                effective_from=now - timedelta(days=30),
                changed_by=self.company_acc,
            )

        self.cash = AccountingAccount.objects.create(
            tenant=self.company, account_type=AccountingAccount.AccountType.CASH, label="Cash Till", created_by=self.company_acc
        )
        self.income_cat = AccountingCategory.objects.create(
            tenant=self.company, kind=AccountingCategory.Kind.INCOME, label="Consultancy Income", created_by=self.company_acc
        )
        self.expense_cat = AccountingCategory.objects.create(
            tenant=self.company, kind=AccountingCategory.Kind.EXPENSE, label="Workshop Supplies", created_by=self.company_acc
        )
        self.client.force_authenticate(user=self.company_acc)

    def _r_url(self, key, query=""):
        suffix = f"?{query}" if query else ""
        return f"/api/v1/tenants/{self.company.pk}/reports/{key}/{suffix}"

    def _a_url(self, suffix):
        return f"/api/v1/tenants/{self.company.pk}/accounting/{suffix}"

    def _v_url(self, suffix):
        return f"/api/v1/tenants/{self.company.pk}/vehicle-management/{suffix}"

    def _g_url(self, suffix):
        return f"/api/v1/tenants/{self.company.pk}/garage/{suffix}"

    def _l_url(self, suffix):
        return f"/api/v1/tenants/{self.company.pk}/labour/{suffix}"

    def _i_url(self, suffix):
        return f"/api/v1/tenants/{self.company.pk}/investment/{suffix}"

    def _post(self, url, payload, key_prefix):
        return self.client.post(url, payload, format="json", HTTP_IDEMPOTENCY_KEY=f"{key_prefix}-{uuid.uuid4().hex[:8]}")

    def test_company_expenses_and_consolidated_reconcile_with_company_result(self):
        # 1) Categorized branch expense + company-wide income (branch_id=None)
        exp_res = self._post(
            self._a_url("expenses/"),
            {
                "amount": "500.00",
                "branch_id": str(self.branch_a.pk),
                "category_id": str(self.expense_cat.pk),
                "description": "Shop tools",
                "source_reference": "EXP-SUP-1",
                "effective_at": timezone.now().isoformat(),
            },
            "exp-cat",
        )
        self.assertEqual(exp_res.status_code, 201, exp_res.content)

        inc_cw = self._post(
            self._a_url("incomes/"),
            {
                "amount": "1200.00",
                "branch_id": None,
                "category_id": str(self.income_cat.pk),
                "description": "Head office rebate",
                "source_reference": "INC-CW-1",
                "effective_at": timezone.now().isoformat(),
            },
            "inc-cw",
        )
        self.assertEqual(inc_cw.status_code, 201, inc_cw.content)

        # 2) GarageCustomerCost payment (300.00) + applied refund (100.00) -> net 200.00
        veh = self._post(
            self._v_url("vehicles/"),
            {"branch_id": str(self.branch_a.pk), "registration": "KL07REP001", "model": "City"},
            "veh-ce",
        ).data
        job = self._post(
            self._g_url("jobs/"),
            {"branch_id": str(self.branch_a.pk), "vehicle_id": veh["id"], "context": "EXTERNAL_CUSTOMER", "contact_name": "Cust 1"},
            "job-ce",
        ).data
        cost = self._post(
            self._g_url(f"jobs/{job['id']}/customer-costs/"),
            {"description": "Subcontract paint", "amount": "300.00", "reference": "COST-CE-1"},
            "cost-ce",
        ).data
        self.assertEqual(
            self._post(
                self._g_url(f"jobs/{job['id']}/customer-costs/{cost['id']}/payments/"),
                {"account_id": str(self.cash.pk), "amount": "300.00"},
                "cpay-ce",
            ).status_code,
            201,
        )
        self.assertEqual(
            self._post(
                self._g_url(f"jobs/{job['id']}/customer-costs/{cost['id']}/refunds/"),
                {"account_id": str(self.cash.pk), "amount": "100.00"},
                "cref-ce",
            ).status_code,
            201,
        )

        # Verify company-expenses doesn't crash on category.label and reconciles with company-result
        expenses_rep = self.client.get(self._r_url("company-expenses"))
        self.assertEqual(expenses_rep.status_code, 200, expenses_rep.content)
        result_rep = self.client.get(self._r_url("company-result"))
        self.assertEqual(result_rep.status_code, 200, result_rep.content)
        consolidated_rep = self.client.get(self._r_url("company-consolidated"))
        self.assertEqual(consolidated_rep.status_code, 200, consolidated_rep.content)

        year = timezone.localtime(timezone.now()).year
        acct_res = self.client.get(self._a_url(f"reports/accounting-result/?period=annual&year={year}"))
        self.assertEqual(acct_res.status_code, 200, acct_res.content)

        # 500.00 + 300.00 - 100.00 = 700.00
        self.assertEqual(acct_res.data["expense_amount"], "700.00")
        self.assertEqual(expenses_rep.data["totals"]["amount"], "700.00")
        cat_labels = {row["category"] for row in expenses_rep.data["rows"]}
        self.assertIn("Workshop Supplies", cat_labels)

        # Consolidated must include Company-wide (1200.00 income) and match AccountingResultView
        self.assertEqual(consolidated_rep.data["totals"]["income"], acct_res.data["income_amount"])
        self.assertEqual(consolidated_rep.data["totals"]["expense"], acct_res.data["expense_amount"])
        self.assertEqual(consolidated_rep.data["totals"]["net_result"], acct_res.data["accounting_result_amount"])
        branch_names = [row["branch_name"] for row in consolidated_rep.data["rows"]]
        self.assertIn("Company-wide / Unassigned", branch_names)

    def test_garage_wise_and_garage_jobs_reconcile_corrections_cancellations_and_returns(self):
        veh = self._post(
            self._v_url("vehicles/"),
            {"branch_id": str(self.branch_a.pk), "registration": "KL07REP002", "model": "Swift"},
            "veh-gar",
        ).data
        job = self._post(
            self._g_url("jobs/"),
            {"branch_id": str(self.branch_a.pk), "vehicle_id": veh["id"], "context": "EXTERNAL_CUSTOMER", "contact_name": "Cust 2"},
            "job-gar",
        ).data
        self.assertEqual(
            self._post(
                self._g_url(f"jobs/{job['id']}/charges/"),
                {"amount": "1000.00", "expected_version": 0, "reference": "CHG-REP-2"},
                "chg-gar",
            ).status_code,
            201,
        )
        rcp = self._post(
            self._g_url(f"jobs/{job['id']}/receipts/"),
            {"account_id": str(self.cash.pk), "amount": "600.00", "reference": "RCP-REP-2"},
            "rcp-gar",
        )
        self.assertEqual(rcp.status_code, 201, rcp.content)
        self.assertEqual(
            self._post(
                self._g_url(f"jobs/{job['id']}/receipts/{rcp.data['id']}/corrections/"),
                {
                    "expected_event_id": rcp.data["event_id"],
                    "outcome": "REVERSE_AND_REPLACE",
                    "reason": "Wrong receipt amount",
                    "replacement": {"account_id": str(self.cash.pk), "amount": "450.00", "effective_at": timezone.now().isoformat()},
                },
                "rcp-corr-gar",
            ).status_code,
            201,
        )

        # Kept cost corrected 200 -> 250
        c1 = self._post(
            self._g_url(f"jobs/{job['id']}/customer-costs/"),
            {"description": "Wiring", "amount": "200.00", "reference": "C1-REP"},
            "c1-gar",
        ).data
        self.assertEqual(
            self._post(
                self._g_url(f"jobs/{job['id']}/customer-costs/{c1['id']}/corrections/"),
                {"amount": "250.00", "expected_version": 0, "reason": "Extra wires"},
                "c1-corr",
            ).status_code,
            201,
        )
        # Cancelled manual cost 100
        c2 = self._post(
            self._g_url(f"jobs/{job['id']}/customer-costs/"),
            {"description": "Cancelled line", "amount": "100.00", "reference": "C2-REP"},
            "c2-gar",
        ).data
        self.assertEqual(
            self._post(
                self._g_url(f"jobs/{job['id']}/customer-costs/{c2['id']}/cancel/"),
                {"expected_version": 0, "reason": "Not needed"},
                "c2-cancel",
            ).status_code,
            200,
        )
        # Returned inventory cost 150 (3 * 50)
        prod = create_product(
            self.company_acc, self.company, self.branch_a,
            name="Coolant", sku="CL-1", purchase_price=Decimal("50.00"), retail_price=Decimal("80.00"), opening_stock=Decimal("5.00"),
        )
        c3 = self._post(
            self._g_url(f"jobs/{job['id']}/customer-costs/"),
            {
                "inventory_product_id": str(prod.pk),
                "inventory_quantity": "3.00",
                "inventory_price_type": "PURCHASE",
                "reference": "C3-INV",
            },
            "c3-gar",
        ).data
        self.assertEqual(
            self._post(
                self._g_url(f"jobs/{job['id']}/customer-costs/{c3['id']}/payments/"),
                {"account_id": str(self.cash.pk), "amount": "150.00"},
                "c3-pay",
            ).status_code,
            201,
        )
        self.assertEqual(
            self._post(
                self._g_url(f"jobs/{job['id']}/customer-costs/{c3['id']}/refunds/"),
                {"account_id": str(self.cash.pk), "amount": "150.00"},
                "c3-ref",
            ).status_code,
            201,
        )

        # Labour payment 300 -> corrected to 220
        person = self._post(
            self._l_url("people/"),
            {"branch_id": str(self.branch_a.pk), "name": "Tech One", "phone": "9000011111"},
            "lp-gar",
        ).data
        lpay = self._post(
            self._l_url(f"people/{person['id']}/payments/"),
            {"account_id": str(self.cash.pk), "amount": "300.00", "note": "Wage", "effective_at": timezone.now().isoformat()},
            "lpay-gar",
        )
        self.assertEqual(lpay.status_code, 201, lpay.content)
        self.assertEqual(
            self._post(
                self._l_url(f"people/{person['id']}/payments/{lpay.data['id']}/corrections/"),
                {
                    "expected_event_id": lpay.data["event_id"],
                    "outcome": "REVERSE_AND_REPLACE",
                    "reason": "Correct wage",
                    "replacement": {"account_id": str(self.cash.pk), "amount": "220.00", "effective_at": timezone.now().isoformat()},
                },
                "lpay-corr-gar",
            ).status_code,
            201,
        )

        detail = self.client.get(self._g_url(f"jobs/{job['id']}/")).data
        gwise = self.client.get(self._r_url("garage-wise", f"branch_id={self.branch_a.pk}")).data
        gjobs = self.client.get(self._r_url("garage-jobs", f"branch_id={self.branch_a.pk}")).data
        grec = self.client.get(self._r_url("customer-garage-receivables", f"branch_id={self.branch_a.pk}")).data

        self.assertEqual(gwise["rows"][0]["receipts"], "450.00")
        self.assertEqual(gwise["rows"][0]["customer_costs"], detail["customer_cost_total"])
        self.assertEqual(gwise["rows"][0]["customer_costs"], "250.00")
        self.assertEqual(gwise["rows"][0]["labour_paid"], "220.00")
        self.assertEqual(gwise["rows"][0]["net_margin"], "-20.00")

        self.assertEqual(gjobs["rows"][0]["billed"], "1000.00")
        self.assertEqual(gjobs["rows"][0]["received"], "450.00")
        self.assertEqual(gjobs["rows"][0]["balance_due"], "550.00")
        self.assertEqual(grec["rows"][0]["received"], "450.00")
        self.assertEqual(grec["rows"][0]["balance_due"], "550.00")

    def test_vehicle_running_capital_cost_and_sales_use_latest_corrections_and_exclude_return_in(self):
        veh = self._post(
            self._v_url("vehicles/"),
            {"branch_id": str(self.branch_a.pk), "registration": "KL07REP003", "model": "Baleno"},
            "veh-vc",
        ).data
        purch = self._post(
            self._v_url("purchases/"),
            {"vehicle_id": veh["id"], "branch_id": str(self.branch_a.pk), "purchase_cost": "10000.00", "seller_name": "Seller A"},
            "purch-vc",
        ).data
        self.assertEqual(
            self._post(
                self._v_url(f"purchases/{purch['id']}/corrections/"),
                {"purchase_cost": "12000.00", "reason": "Extra purchase charge"},
                "purch-corr-vc",
            ).status_code,
            201,
        )

        # Expense 1: 1000 -> corrected to 1500, paid 1500, cash refund 200 (net cost = 1300, RC = 1500)
        e1 = self._post(
            self._v_url(f"vehicles/{veh['id']}/expenses/"),
            {"amount": "1000.00", "description": "Bodywork"},
            "e1-vc",
        ).data
        self.assertEqual(
            self._post(
                self._v_url(f"expenses/{e1['id']}/corrections/"),
                {"amount": "1500.00", "reason": "Full metalwork"},
                "e1-corr-vc",
            ).status_code,
            201,
        )
        self.assertEqual(
            self._post(
                self._v_url(f"expenses/{e1['id']}/installments/"),
                {"account_id": str(self.cash.pk), "amount": "1500.00", "reference": "PAY-E1"},
                "e1-pay-vc",
            ).status_code,
            201,
        )
        self.assertEqual(
            self._post(
                self._v_url(f"expenses/{e1['id']}/refunds/"),
                {"account_id": str(self.cash.pk), "amount": "200.00"},
                "e1-ref-vc",
            ).status_code,
            201,
        )

        # Expense 2: inventory 200 -> paid 200 -> refunded 200 -> RETURN_IN (must contribute 0.00)
        prod = create_product(
            self.company_acc, self.company, self.branch_a,
            name="Wheel Bearing", sku="WB-1", purchase_price=Decimal("200.00"), retail_price=Decimal("300.00"), opening_stock=Decimal("3.00"),
        )
        e2 = self._post(
            self._v_url(f"vehicles/{veh['id']}/expenses/"),
            {"inventory_product_id": str(prod.pk), "inventory_quantity": "1.00", "inventory_price_type": "PURCHASE"},
            "e2-vc",
        ).data
        self.assertEqual(
            self._post(
                self._v_url(f"expenses/{e2['id']}/installments/"),
                {"account_id": str(self.cash.pk), "amount": "200.00", "reference": "PAY-E2"},
                "e2-pay-vc",
            ).status_code,
            201,
        )
        self.assertEqual(
            self._post(
                self._v_url(f"expenses/{e2['id']}/refunds/"),
                {"account_id": str(self.cash.pk), "amount": "200.00"},
                "e2-ref-vc",
            ).status_code,
            201,
        )

        # Sale 18000 (initial receipt 10000) -> corrected to 19000
        sale = self._post(
            self._v_url("sales/"),
            {
                "vehicle_id": veh["id"],
                "branch_id": str(self.branch_a.pk),
                "sale_price": "18000.00",
                "buyer_name": "Buyer VC",
                "buyer_phone": "9000022222",
                "initial_receipt_amount": "10000.00",
                "initial_receipt_account_id": str(self.cash.pk),
                "initial_receipt_reference": "RCP-VC-1",
            },
            "sale-vc",
        ).data
        self.assertEqual(
            self._post(
                self._v_url(f"sales/{sale['id']}/corrections/"),
                {"sale_price": "19000.00", "reason": "Final negotiated price"},
                "sale-corr-vc",
            ).status_code,
            201,
        )

        rc_rep = self.client.get(self._r_url("running-capital")).data
        vc_rep = self.client.get(self._r_url("vehicle-cost")).data
        sal_rep = self.client.get(self._r_url("sales")).data
        brec_rep = self.client.get(self._r_url("buyer-receivables")).data

        self.assertEqual(rc_rep["rows"][0]["deployed"], "13500.00")
        self.assertEqual(vc_rep["rows"][0]["purchase_cost"], "12000.00")
        self.assertEqual(vc_rep["rows"][0]["net_expenses"], "1500.00")
        self.assertEqual(vc_rep["rows"][0]["total_cost"], "13500.00")
        # Funding split must always reconcile to the vehicle total cost.
        vc_row = vc_rep["rows"][0]
        self.assertEqual(
            Decimal(vc_row["from_investor"]) + Decimal(vc_row["from_running"]),
            Decimal(vc_row["total_cost"]),
        )
        self.assertEqual(
            Decimal(vc_rep["totals"]["from_investor"]) + Decimal(vc_rep["totals"]["from_running"]),
            Decimal(vc_rep["totals"]["total_cost"]),
        )
        self.assertEqual(vc_rep["rows"][0]["sale_price"], "19000.00")
        self.assertEqual(sal_rep["rows"][0]["sale_price"], "19000.00")
        self.assertEqual(sal_rep["rows"][0]["balance_due"], "9000.00")
        self.assertEqual(brec_rep["rows"][0]["sale_price"], "19000.00")
        self.assertEqual(brec_rep["rows"][0]["balance_due"], "9000.00")

    def test_investor_fund_report_respects_attribution_correction_adjustments_and_date_filter(self):
        inv_a = self._post(self._i_url("investors/"), {"name": "Alpha Investor"}, "inv-a").data
        inv_b = self._post(self._i_url("investors/"), {"name": "Beta Investor"}, "inv-b").data

        now = timezone.now()
        yesterday = now - timedelta(days=2)

        cred1 = self._post(
            self._i_url("fund/credits/"),
            {
                "investor_id": inv_a["id"],
                "branch_id": str(self.branch_a.pk),
                "account_id": str(self.cash.pk),
                "amount": "10000.00",
                "reference": "CRED-MOVE",
                "effective_at": yesterday.isoformat(),
            },
            "cred-move",
        ).data
        # Reassign cred1 from Alpha -> Beta
        self.assertEqual(
            self._post(
                self._i_url(f"fund/credits/{cred1['id']}/corrections/"),
                {"to_investor_id": inv_b["id"], "reason": "Recorded under wrong investor"},
                "cred-corr",
            ).status_code,
            201,
        )

        # Second credit to Alpha today: 5000.00
        self._post(
            self._i_url("fund/credits/"),
            {
                "investor_id": inv_a["id"],
                "branch_id": str(self.branch_a.pk),
                "account_id": str(self.cash.pk),
                "amount": "5000.00",
                "reference": "CRED-ALPHA",
                "effective_at": now.isoformat(),
            },
            "cred-alpha",
        )
        self.assertEqual(
            self._post(
                self._i_url(f"investors/{inv_a['id']}/profit-share-agreements/"),
                {"share_percentage": "50.0000", "effective_at": yesterday.isoformat()},
                "ag-alpha",
            ).status_code,
            201,
        )

        # Deploy 3000.00 from Alpha then purchase-correct up to 4000.00 (creates InvestorFundUseAdjustment +1000)
        veh = self._post(
            self._v_url("vehicles/"),
            {"branch_id": str(self.branch_a.pk), "registration": "KL07REP004", "model": "Innova"},
            "veh-inv",
        ).data
        purch = self._post(
            self._v_url("purchases/"),
            {
                "vehicle_id": veh["id"],
                "branch_id": str(self.branch_a.pk),
                "purchase_cost": "3000.00",
                "seller_name": "Seller Inv",
                "investor_id": inv_a["id"],
                "investor_fund_amount": "3000.00",
            },
            "purch-inv",
        ).data
        self.assertEqual(
            self._post(
                self._v_url(f"purchases/{purch['id']}/corrections/"),
                {
                    "purchase_cost": "4000.00",
                    "investor_id": inv_a["id"],
                    "investor_fund_amount": "4000.00",
                    "reason": "Additional investor principal",
                },
                "purch-inv-corr",
            ).status_code,
            201,
        )

        rep = self.client.get(self._r_url("investor-fund-report"))
        self.assertEqual(rep.status_code, 200, rep.content)
        by_name = {row["investor"]: row for row in rep.data["rows"]}
        pos_a = investor_fund_position(company=self.company, investor=Investor.objects.get(pk=inv_a["id"]))
        pos_b = investor_fund_position(company=self.company, investor=Investor.objects.get(pk=inv_b["id"]))

        self.assertEqual(by_name["Alpha Investor"]["credited"], "5000.00")
        self.assertEqual(by_name["Alpha Investor"]["deployed"], "4000.00")
        self.assertEqual(by_name["Alpha Investor"]["available"], format(pos_a.gross_available, ".2f"))
        self.assertEqual(by_name["Beta Investor"]["credited"], "10000.00")
        self.assertEqual(by_name["Beta Investor"]["deployed"], "0.00")
        self.assertEqual(by_name["Beta Investor"]["available"], format(pos_b.gross_available, ".2f"))

        today_str = timezone.localtime(now).strftime("%Y-%m-%d")
        filtered = self.client.get(self._r_url("investor-fund-report", f"from_date={today_str}&to_date={today_str}"))
        self.assertEqual(filtered.status_code, 200, filtered.content)
        filtered_by_name = {row["investor"]: row for row in filtered.data["rows"]}
        self.assertEqual(filtered_by_name["Alpha Investor"]["credited"], "5000.00")
        self.assertEqual(filtered_by_name["Alpha Investor"]["deployed"], "4000.00")
        self.assertEqual(filtered_by_name["Alpha Investor"]["available"], "1000.00")

    def test_inventory_issues_and_product_margin_exclude_return_in_movements(self):
        prod = create_product(
            self.company_acc, self.company, self.branch_a,
            name="Headlight Bulb", sku="HB-1", purchase_price=Decimal("100.00"), retail_price=Decimal("200.00"), opening_stock=Decimal("10.00"),
        )
        veh = self._post(
            self._v_url("vehicles/"),
            {"branch_id": str(self.branch_a.pk), "registration": "KL07REP005", "model": "Polo"},
            "veh-ret",
        ).data
        job = self._post(
            self._g_url("jobs/"),
            {"branch_id": str(self.branch_a.pk), "vehicle_id": veh["id"], "context": "EXTERNAL_CUSTOMER", "contact_name": "Cust Ret"},
            "job-ret",
        ).data
        kept_cost = self._post(
            self._g_url(f"jobs/{job['id']}/customer-costs/"),
            {
                "inventory_product_id": str(prod.pk),
                "inventory_quantity": "2.00",
                "inventory_price_type": "PURCHASE",
                "reference": "ISS-KEPT",
            },
            "cost-kept",
        )
        self.assertEqual(kept_cost.status_code, 201, kept_cost.content)

        ret_cost = self._post(
            self._g_url(f"jobs/{job['id']}/customer-costs/"),
            {
                "inventory_product_id": str(prod.pk),
                "inventory_quantity": "3.00",
                "inventory_price_type": "PURCHASE",
                "reference": "ISS-RET",
            },
            "cost-ret",
        ).data
        self.assertEqual(
            self._post(
                self._g_url(f"jobs/{job['id']}/customer-costs/{ret_cost['id']}/payments/"),
                {"account_id": str(self.cash.pk), "amount": "300.00"},
                "pay-ret",
            ).status_code,
            201,
        )
        self.assertEqual(
            self._post(
                self._g_url(f"jobs/{job['id']}/customer-costs/{ret_cost['id']}/refunds/"),
                {"account_id": str(self.cash.pk), "amount": "300.00"},
                "ref-ret",
            ).status_code,
            201,
        )

        issues_rep = self.client.get(self._r_url("inventory-issues", f"branch_id={self.branch_a.pk}")).data
        margin_rep = self.client.get(self._r_url("product-margin", f"branch_id={self.branch_a.pk}")).data

        self.assertEqual(len(issues_rep["rows"]), 1)
        self.assertEqual(issues_rep["totals"]["quantity"], "2.00")
        self.assertEqual(issues_rep["totals"]["total_cost"], "200.00")
        self.assertEqual(margin_rep["rows"][0]["issued_qty"], "2.00")
        self.assertEqual(margin_rep["rows"][0]["fifo_cost"], "200.00")
        self.assertEqual(margin_rep["rows"][0]["retail_value"], "400.00")
        self.assertEqual(margin_rep["rows"][0]["margin"], "200.00")

    def test_investor_income_expense_report_filters_and_preserves_added_order(self):
        self.client.force_authenticate(self.company_acc)
        inv = self._post(
            self._i_url("investors/"),
            {"name": "Alpha Investor"},
            "inv-alpha",
        ).data
        credit = self._post(
            self._i_url("fund/credits/"),
            {
                "investor_id": inv["id"],
                "branch_id": str(self.branch_a.pk),
                "account_id": str(self.cash.pk),
                "amount": "5000.00",
                "reference": "CR-ALPHA",
                "effective_at": "2026-05-01T09:00:00Z",
            },
            "cr-alpha",
        )
        self.assertEqual(credit.status_code, 201, credit.content)

        # 1. Company Expense
        exp_res = self._post(
            self._a_url("expenses/"),
            {
                "branch_id": str(self.branch_a.pk),
                "category_id": str(self.expense_cat.pk),
                "amount": "150.00",
                "effective_at": "2026-05-02T10:00:00Z",
                "description": "Office rent",
                "source_reference": "EXP-1",
            },
            "exp-1",
        )
        self.assertEqual(exp_res.status_code, 201, exp_res.content)

        # 2. Investor-funded Vehicle Purchase (immediate payment)
        veh_res = self._post(
            self._v_url("stock-vehicles/"),
            {
                "branch_id": str(self.branch_a.pk),
                "registration": "KL07AA1001",
                "model": "Swift",
                "purchase_cost": "1000.00",
                "seller_name": "Seller X",
                "investor_id": inv["id"],
                "investor_fund_amount": "1000.00",
                "running_capital_amount": "0.00",
                "initial_payment_amount": "1000.00",
                "initial_payment_account_id": str(self.cash.pk),
                "initial_payment_reference": "VP-1",
                "purchased_at": "2026-05-03T10:00:00Z",
            },
            "veh-alpha",
        )
        self.assertEqual(veh_res.status_code, 201, veh_res.content)

        # 3. Company Income
        inc_res = self._post(
            self._a_url("incomes/"),
            {
                "branch_id": str(self.branch_a.pk),
                "category_id": str(self.income_cat.pk),
                "amount": "400.00",
                "effective_at": "2026-05-04T10:00:00Z",
                "description": "Service income",
                "source_reference": "INC-1",
            },
            "inc-1",
        )
        self.assertEqual(inc_res.status_code, 201, inc_res.content)

        # All entries in exact added order (Office rent -> Vehicle purchase payment -> Service income)
        all_rep = self.client.get(self._r_url("investor-income-expense"))
        self.assertEqual(all_rep.status_code, 200, all_rep.content)
        descriptions = [r["description"] for r in all_rep.data["rows"]]
        self.assertEqual(
            descriptions,
            ["Office rent", "Vehicle purchase payment: Seller X", "Service income"],
        )

        # Filter by Income
        inc_only = self.client.get(self._r_url("investor-income-expense", "entry_type=income")).data
        self.assertEqual([r["description"] for r in inc_only["rows"]], ["Service income"])

        # Filter by Expense
        exp_only = self.client.get(self._r_url("investor-income-expense", "entry_type=expense")).data
        self.assertEqual(
            [r["description"] for r in exp_only["rows"]],
            ["Office rent", "Vehicle purchase payment: Seller X"],
        )

        # Filter by Investor
        inv_only = self.client.get(
            self._r_url("investor-income-expense", f"investor_id={inv['id']}")
        ).data
        self.assertEqual(
            [r["description"] for r in inv_only["rows"]],
            ["Vehicle purchase payment: Seller X"],
        )
        self.assertEqual(inv_only["rows"][0]["investor_name"], "Alpha Investor")

        # Invalid entry_type -> 400
        bad_type = self.client.get(self._r_url("investor-income-expense", "entry_type=other"))
        self.assertEqual(bad_type.status_code, 400)

    def test_investor_fund_utilization_and_vehicle_cost_detail_modes(self):
        self.client.force_authenticate(user=self.company_acc)

        inv_res = self._post(
            self._i_url("investors/"),
            {"name": "Fund Tracker Investor"},
            "util-inv",
        )
        self.assertEqual(inv_res.status_code, 201, inv_res.content)
        inv = inv_res.data

        credit_res = self._post(
            self._i_url("fund/credits/"),
            {
                "investor_id": inv["id"],
                "branch_id": str(self.branch_a.pk),
                "amount": "200000.00",
                "account_id": str(self.cash.pk),
                "reference": "CAP-TRACK-1",
                "effective_at": "2026-04-01T10:00:00Z",
            },
            "util-cr",
        )
        self.assertEqual(credit_res.status_code, 201, credit_res.content)

        veh_res = self._post(
            self._v_url("stock-vehicles/"),
            {
                "branch_id": str(self.branch_a.pk),
                "registration": "KL07TR9900",
                "model": "Swift VXI",
                "investor_id": inv["id"],
                "investor_fund_amount": "100000.00",
                "seller_name": "Seller Track",
                "purchase_cost": "100000.00",
                "purchased_at": "2026-04-02T10:00:00Z",
            },
            "util-veh",
        )
        self.assertEqual(veh_res.status_code, 201, veh_res.content)
        vehicle_id = veh_res.data["vehicle"]["id"]

        exp_res = self._post(
            self._v_url(f"vehicles/{vehicle_id}/expenses/"),
            {
                "investor_id": inv["id"],
                "amount": "5000.00",
                "description": "Tyre replacement",
                "effective_at": "2026-04-03T10:00:00Z",
            },
            "util-exp",
        )
        self.assertEqual(exp_res.status_code, 201, exp_res.content)

        # 1. Investor Fund Utilization report (Detailed default + Undetailed summary)
        util_res = self.client.get(
            self._r_url("investor-fund-utilization", f"investor_id={inv['id']}")
        )
        self.assertEqual(util_res.status_code, 200, util_res.content)
        activities = [r["entry_type"] for r in util_res.data["rows"]]
        self.assertIn("Fund Invested", activities)
        self.assertIn("Vehicle Purchase", activities)
        self.assertIn("Vehicle Expense", activities)

        util_sum = self.client.get(
            self._r_url("investor-fund-utilization", f"detail_mode=summary&investor_id={inv['id']}")
        )
        self.assertEqual(util_sum.status_code, 200, util_sum.content)
        self.assertEqual(len(util_sum.data["rows"]), 1)
        self.assertEqual(util_sum.data["rows"][0]["purchase_cost"], "100000.00")
        self.assertEqual(util_sum.data["rows"][0]["expense_cost"], "5000.00")
        self.assertEqual(util_sum.data["rows"][0]["sale_price"], "Unsold")

        # 2. Vehicle Cost Summary (Undetailed) vs Detailed
        sum_res = self.client.get(
            self._r_url("vehicle-cost", f"detail_mode=summary&investor_id={inv['id']}")
        )
        self.assertEqual(sum_res.status_code, 200, sum_res.content)
        self.assertEqual(len(sum_res.data["rows"]), 1)
        self.assertEqual(sum_res.data["rows"][0]["net_expenses"], "5000.00")
        self.assertNotIn("sections", sum_res.data)

        det_res = self.client.get(
            self._r_url("vehicle-cost", f"detail_mode=detailed&investor_id={inv['id']}")
        )
        self.assertEqual(det_res.status_code, 200, det_res.content)
        self.assertGreaterEqual(len(det_res.data["rows"]), 2)
        self.assertEqual(len(det_res.data["sections"]), 1)
        self.assertTrue(
            any("Tyre replacement" in r["description"] for r in det_res.data["sections"][0]["rows"])
        )

        # Invalid detail_mode -> 400
        bad_mode = self.client.get(self._r_url("vehicle-cost", "detail_mode=invalid"))
        self.assertEqual(bad_mode.status_code, 400)

        # Standard Excel export (.xlsx)
        xlsx_res = self.client.get(self._r_url("company-consolidated", "export_format=xlsx"))
        self.assertEqual(xlsx_res.status_code, 200)
        self.assertIn("spreadsheetml.sheet", xlsx_res["Content-Type"])
        self.assertTrue(xlsx_res.content.startswith(b"PK"))

    def test_w6_investor_fund_report_date_bounds_branch_label_and_purchase_reversal(self):
        self.client.force_authenticate(user=self.company_acc)
        inv_a = self._post(self._i_url("investors/"), {"name": "Pool Alpha"}, "w6-inv-a").data
        inv_b = self._post(self._i_url("investors/"), {"name": "Pool Beta"}, "w6-inv-b").data
        yesterday = timezone.now() - timedelta(days=2)
        today = timezone.now()

        self._post(
            self._i_url("fund/credits/"),
            {
                "investor_id": inv_a["id"],
                "branch_id": str(self.branch_a.pk),
                "account_id": str(self.cash.pk),
                "amount": "10000.00",
                "reference": "CR-YEST",
                "effective_at": yesterday.isoformat(),
            },
            "w6-cr-a",
        )
        self._post(
            self._i_url("fund/credits/"),
            {
                "investor_id": inv_b["id"],
                "branch_id": str(self.branch_b.pk),
                "account_id": str(self.cash.pk),
                "amount": "20000.00",
                "reference": "CR-TODAY",
                "effective_at": today.isoformat(),
            },
            "w6-cr-b",
        )

        veh = self._post(
            self._v_url("vehicles/"),
            {"branch_id": str(self.branch_a.pk), "registration": "KL07W6001", "model": "Swift"},
            "w6-veh-rev",
        ).data
        purch = self._post(
            self._v_url("purchases/"),
            {
                "vehicle_id": veh["id"],
                "branch_id": str(self.branch_a.pk),
                "purchase_cost": "4000.00",
                "seller_name": "Seller Rev",
                "investor_id": inv_a["id"],
                "investor_fund_amount": "4000.00",
            },
            "w6-pur-rev",
        ).data
        rev_res = self._post(
            self._v_url(f"purchases/{purch['id']}/reverse/"),
            {"reason": "Cancelled acquisition"},
            "w6-pur-reverse-action",
        )
        self.assertIn(rev_res.status_code, (200, 201), rev_res.content)

        # W6-DEC-03: today-only filter leaves Pool Alpha credited=0.00 (period) but cumulative available=10000.00
        today_str = timezone.localtime(today).strftime("%Y-%m-%d")
        rep = self.client.get(
            self._r_url("investor-fund-report", f"from_date={today_str}&to_date={today_str}&branch_id={self.branch_a.pk}")
        )
        self.assertEqual(rep.status_code, 200, rep.content)
        rows = {r["investor"]: r for r in rep.data["rows"]}
        self.assertEqual(rows["Pool Alpha"]["credited"], "0.00")
        self.assertEqual(rows["Pool Alpha"]["available"], "10000.00")
        self.assertEqual(rep.data["summary"][3]["label"], "Available Fund (Company-wide)")

        # W6-FIX-01: purchase_reversal fund adjustment keeps vehicle/branch metadata & description
        util = self.client.get(
            self._r_url("investor-fund-utilization", f"investor_id={inv_a['id']}&branch_id={self.branch_a.pk}")
        )
        self.assertEqual(util.status_code, 200, util.content)
        rev_rows = [r for r in util.data["rows"] if r["description"] == "Purchase reversal fund release"]
        self.assertEqual(len(rev_rows), 1)
        self.assertIn("KL07W6001", rev_rows[0]["vehicle"])
        self.assertEqual(rev_rows[0]["branch_name"], self.branch_a.name)

    def test_w6_company_expenses_running_capital_loss_and_sold_at_override(self):
        self.client.force_authenticate(user=self.company_acc)
        t0 = timezone.now() - timedelta(days=5)
        t_sale_orig = timezone.now() - timedelta(days=3)
        t_sale_corr = timezone.now() - timedelta(days=1)

        veh = self._post(
            self._v_url("vehicles/"),
            {"branch_id": str(self.branch_a.pk), "registration": "KL07W6LOSS", "model": "Baleno"},
            "w6-veh-loss",
        ).data
        self.assertEqual(
            self._post(
                self._v_url("purchases/"),
                {
                    "vehicle_id": veh["id"],
                    "branch_id": str(self.branch_a.pk),
                    "purchase_cost": "10000.00",
                    "seller_name": "Seller RC",
                    "running_capital_amount": "10000.00",
                    "initial_payment_amount": "10000.00",
                    "initial_payment_account_id": str(self.cash.pk),
                    "purchased_at": t0.isoformat(),
                },
                "w6-pur-loss",
            ).status_code,
            201,
        )
        loss_exp = self._post(
            self._v_url(f"vehicles/{veh['id']}/expenses/"),
            {
                "amount": "2000.00",
                "description": "Dent repair",
                "effective_at": t0.isoformat(),
            },
            "w6-exp-loss",
        )
        self.assertEqual(loss_exp.status_code, 201, loss_exp.content)
        self.assertEqual(
            self._post(
                self._v_url(f"expenses/{loss_exp.data['id']}/installments/"),
                {"account_id": str(self.cash.pk), "amount": "2000.00", "reference": "LOSS-EXP-PAY", "effective_at": t0.isoformat()},
                "w6-exp-loss-pay",
            ).status_code,
            201,
        )
        sale = self._post(
            self._v_url("sales/"),
            {
                "vehicle_id": veh["id"],
                "branch_id": str(self.branch_a.pk),
                "sale_price": "9000.00",
                "buyer_name": "Loss Buyer",
                "buyer_phone": "9000033333",
                "sold_at": t_sale_orig.isoformat(),
                "initial_receipt_amount": "9000.00",
                "initial_receipt_account_id": str(self.cash.pk),
                "initial_receipt_reference": "RCP-LOSS-1",
            },
            "w6-sale-loss",
        ).data
        # Correct sold_at to t_sale_corr (W6-FIX-04)
        self.assertEqual(
            self._post(
                self._v_url(f"sales/{sale['id']}/corrections/"),
                {
                    "sale_price": "9000.00",
                    "sold_at": t_sale_corr.isoformat(),
                    "reason": "Corrected delivery/sale date",
                },
                "w6-sale-corr-date",
            ).status_code,
            201,
        )
        # Confirm vehicle result as Loss (3000.00 Company Loss), then record Capital Recovery (9000.00 Running Capital)
        pos_data = self.client.get(self._v_url(f"vehicles/{veh['id']}/financial-position/")).data
        conf_res = self._post(
            self._v_url(f"vehicles/{veh['id']}/financial-position/confirm/"),
            {
                "expected_source_version": pos_data["source_version"],
                "investor_loss_amount": "0.00",
                "company_loss_amount": "3000.00",
                "reason": "Verified market drop loss",
            },
            "w6-confirm-loss",
        )
        self.assertEqual(conf_res.status_code, 201, conf_res.content)
        pos_after_conf = self.client.get(self._v_url(f"vehicles/{veh['id']}/financial-position/")).data
        cap_rec = self._post(
            self._i_url(f"sales/{sale['id']}/capital-recoveries/"),
            {"expected_source_version": pos_after_conf["source_version"], "reason": "Recover 9000 Running Capital"},
            "w6-cap-rec",
        )
        self.assertEqual(cap_rec.status_code, 201, cap_rec.content)

        # Post-settlement expense paid + partial refund
        post_exp = self._post(
            self._v_url(f"vehicles/{veh['id']}/expenses/"),
            {
                "amount": "500.00",
                "description": "Post-sale detail",
                "post_settlement": True,
            },
            "w6-post-exp",
        )
        self.assertEqual(post_exp.status_code, 201, post_exp.content)
        post_pay = self._post(
            self._v_url(f"expenses/{post_exp.data['id']}/installments/"),
            {"account_id": str(self.cash.pk), "amount": "500.00", "reference": "POST-PAY-1"},
            "w6-post-exp-pay",
        )
        self.assertEqual(post_pay.status_code, 201, post_pay.content)
        post_ref = self._post(
            self._v_url(f"expenses/{post_exp.data['id']}/refunds/"),
            {"account_id": str(self.cash.pk), "amount": "100.00"},
            "w6-post-exp-ref",
        )
        self.assertEqual(post_ref.status_code, 201, post_ref.content)

        # W6-FIX-02 / W6-DEC-04: company-expenses equals company-result expense total (3000 + 500 - 100 = 3400)
        comp_exp = self.client.get(self._r_url("company-expenses")).data
        comp_res = self.client.get(self._r_url("company-result")).data
        self.assertEqual(comp_exp["totals"]["amount"], "3400.00")
        self.assertEqual(comp_exp["summary"][0]["value"], comp_res["summary"][1]["value"])

        # W6-FIX-03 / W6-DEC-01: running-capital marks confirmed loss and clears Active Outstanding
        rc = self.client.get(self._r_url("running-capital")).data
        self.assertEqual(rc["rows"][0]["status"], "Confirmed Loss")
        self.assertEqual(rc["rows"][0]["confirmed_loss"], "3000.00")
        self.assertEqual(rc["rows"][0]["outstanding"], "0.00")
        self.assertEqual(rc["summary"][2]["value"], "₹0.00")
        self.assertEqual(rc["summary"][3]["value"], "₹3,000.00")

        # W6-FIX-04: sales report respects corrected sold_at date in both filtering and output
        orig_str = timezone.localtime(t_sale_orig).strftime("%Y-%m-%d")
        corr_str = timezone.localtime(t_sale_corr).strftime("%Y-%m-%d")
        sales_orig = self.client.get(self._r_url("sales", f"from_date={orig_str}&to_date={orig_str}")).data
        sales_corr = self.client.get(self._r_url("sales", f"from_date={corr_str}&to_date={corr_str}")).data
        self.assertEqual(len(sales_orig["rows"]), 0)
        self.assertEqual(len(sales_corr["rows"]), 1)
        self.assertEqual(sales_corr["rows"][0]["sold_at"], corr_str)

    def test_w6_multi_batch_fifo_and_search_summary_and_export_cap(self):
        self.client.force_authenticate(user=self.company_acc)
        # W6-FIX-05: 1 @ 10.00 + 2 @ 10.01 = 30.02 exact FIFO total (naive avg 10.01 * 3 would drift to 30.03)
        prod = create_product(
            self.company_acc,
            self.company,
            self.branch_a,
            name="Filter Gasket",
            sku="FG-W6",
            purchase_price=Decimal("10.00"),
            retail_price=Decimal("20.00"),
            opening_stock=Decimal("1.00"),
        )
        record_stock_in(
            self.company_acc,
            prod.pk,
            self.company,
            self.branch_a,
            quantity=Decimal("2.00"),
            purchase_price=Decimal("10.01"),
            retail_price=Decimal("20.00"),
            reference="BATCH-2",
        )
        veh = self._post(
            self._v_url("vehicles/"),
            {"branch_id": str(self.branch_a.pk), "registration": "KL07W6FIFO", "model": "i20"},
            "w6-veh-fifo",
        ).data
        self._post(
            self._v_url("purchases/"),
            {
                "vehicle_id": veh["id"],
                "branch_id": str(self.branch_a.pk),
                "purchase_cost": "5000.00",
                "seller_name": "Seller FIFO",
            },
            "w6-pur-fifo",
        )
        self.assertEqual(
            self._post(
                self._v_url(f"vehicles/{veh['id']}/expenses/"),
                {
                    "inventory_product_id": str(prod.pk),
                    "inventory_quantity": "3.00",
                    "inventory_price_type": "PURCHASE",
                },
                "w6-exp-fifo",
            ).status_code,
            201,
        )
        issues = self.client.get(self._r_url("inventory-issues", f"branch_id={self.branch_a.pk}")).data
        margin = self.client.get(self._r_url("product-margin", f"branch_id={self.branch_a.pk}")).data
        self.assertEqual(issues["totals"]["total_cost"], "30.02")
        self.assertEqual(margin["rows"][0]["fifo_cost"], "30.02")

        # W6-FIX-06: search recomputes currency KPIs without corrupting 'Vehicles (Stock / Sold)'
        inv_1 = self._post(self._i_url("investors/"), {"name": "Zed Searchable"}, "w6-s1").data
        inv_2 = self._post(self._i_url("investors/"), {"name": "Other Donor"}, "w6-s2").data
        cr1 = self._post(
            self._i_url("fund/credits/"),
            {
                "investor_id": inv_1["id"],
                "branch_id": str(self.branch_a.pk),
                "account_id": str(self.cash.pk),
                "amount": "7000.00",
                "reference": "CR-S1",
                "effective_at": timezone.now().isoformat(),
            },
            "w6-cr-s1",
        )
        self.assertEqual(cr1.status_code, 201, cr1.content)
        cr2 = self._post(
            self._i_url("fund/credits/"),
            {
                "investor_id": inv_2["id"],
                "branch_id": str(self.branch_a.pk),
                "account_id": str(self.cash.pk),
                "amount": "9000.00",
                "reference": "CR-S2",
                "effective_at": timezone.now().isoformat(),
            },
            "w6-cr-s2",
        )
        self.assertEqual(cr2.status_code, 201, cr2.content)
        fund_search = self.client.get(self._r_url("investor-fund-report", "search=Zed")).data
        kpis = {c["label"]: c["value"] for c in fund_search["summary"]}
        self.assertEqual(kpis["Total Fund Invested"], "₹7,000.00")
        self.assertEqual(kpis["Available Fund"], "₹7,000.00")
        self.assertIn("/", kpis["Vehicles (Stock / Sold)"])

        # W6-FIX-07: bounded multi-section export cap (<= 2000 rows across sections)
        big_sections = [
            {"title": f"Sec {i}", "columns": [], "rows": [{"v": r} for r in range(800)]}
            for i in range(4)
        ]
        capped = cap_export_sections(big_sections)
        self.assertEqual(sum(len(s["rows"]) for s in capped), 2000)

        # W6-FIX-07: query count remains constant (O(1)) as purchases/expenses/reversals grow
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        def _create_paid_and_reversed_vehicle(tag: str):
            v_d = self._post(
                self._v_url("vehicles/"),
                {"branch_id": str(self.branch_a.pk), "registration": f"KL07W6Q{tag}", "model": "Alto"},
                f"w6-veh-{tag}",
            ).data
            self.assertEqual(
                self._post(
                    self._v_url("purchases/"),
                    {
                        "vehicle_id": v_d["id"],
                        "branch_id": str(self.branch_a.pk),
                        "purchase_cost": "1000.00",
                        "seller_name": "Seller Q",
                        "running_capital_amount": "1000.00",
                        "initial_payment_amount": "1000.00",
                        "initial_payment_account_id": str(self.cash.pk),
                    },
                    f"w6-pur-{tag}",
                ).status_code,
                201,
            )
            e_res = self._post(
                self._v_url(f"vehicles/{v_d['id']}/expenses/"),
                {"amount": "300.00", "description": f"Check {tag}"},
                f"w6-exp-{tag}",
            )
            self.assertEqual(e_res.status_code, 201, e_res.content)
            self.assertEqual(
                self._post(
                    self._v_url(f"expenses/{e_res.data['id']}/installments/"),
                    {"account_id": str(self.cash.pk), "amount": "300.00", "reference": f"PAY-{tag}"},
                    f"w6-exp-pay-{tag}",
                ).status_code,
                201,
            )
            self._post(
                self._v_url(f"expenses/{e_res.data['id']}/reverse/"),
                {"reason": f"Reversal N+1 check {tag}"},
                f"w6-exp-rev-{tag}",
            )

        _create_paid_and_reversed_vehicle("1")
        with CaptureQueriesContext(connection) as q_one:
            res1 = self.client.get(self._r_url("investor-income-expense"))
            self.assertEqual(res1.status_code, 200)

        _create_paid_and_reversed_vehicle("2")
        _create_paid_and_reversed_vehicle("3")
        with CaptureQueriesContext(connection) as q_two:
            res2 = self.client.get(self._r_url("investor-income-expense"))
            self.assertEqual(res2.status_code, 200)
        self.assertEqual(len(q_two), len(q_one))

