from decimal import Decimal

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.tests.test_users import make_user
from apps.accounting.models import AccountingAccount, AccountingCategory
from apps.inventory.models import InventoryProduct, StockMovement
from apps.tenants.models import Branch, BranchAssignment, CompanyModuleCode, CompanyModuleState, Tenant
from apps.vehicles.models import Vehicle


class Part3AGarageLabourCoreGuardsTests(TestCase):
    def setUp(self):
        self.company = Tenant.objects.create(name="Part3A Co", slug="part3a-co")
        self.other_company = Tenant.objects.create(name="Other Co", slug="other-co")
        self.branch = Branch.objects.create(tenant=self.company, name="Main")
        self.other_branch = Branch.objects.create(tenant=self.company, name="South")
        self.other_company_branch = Branch.objects.create(tenant=self.other_company, name="North")

        self.actor = make_user("p3a-acc", role="accountant", tenant=self.company)
        membership = self.actor.tenant_memberships.get(tenant=self.company)
        BranchAssignment.objects.create(membership=membership, branch=self.branch, assigned_by=self.actor)
        BranchAssignment.objects.create(membership=membership, branch=self.other_branch, assigned_by=self.actor)

        self.other_actor = make_user("p3a-other-acc", role="accountant", tenant=self.other_company)
        other_membership = self.other_actor.tenant_memberships.get(tenant=self.other_company)
        BranchAssignment.objects.create(membership=other_membership, branch=self.other_company_branch, assigned_by=self.other_actor)

        for comp, act in ((self.company, self.actor), (self.other_company, self.other_actor)):
            for code in CompanyModuleCode.values:
                CompanyModuleState.objects.create(
                    tenant=comp,
                    module_code=code,
                    state="enabled",
                    version=1,
                    effective_from=timezone.now(),
                    changed_by=act,
                )

        self.cash = AccountingAccount.objects.create(
            tenant=self.company, account_type="CASH", label="Cash", created_by=self.actor
        )
        self.income_cat = AccountingCategory.objects.create(
            tenant=self.company, kind="INCOME", label="Workshop Rebates", created_by=self.actor
        )
        self.other_cash = AccountingAccount.objects.create(
            tenant=self.other_company, account_type="CASH", label="Other Cash", created_by=self.other_actor
        )

        self.client = APIClient()
        self.client.force_authenticate(user=self.actor)

    def _create_vehicle(self, registration, branch=None):
        res = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/vehicles/",
            {"branch_id": str((branch or self.branch).pk), "registration": registration, "model": "Swift"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"v-{registration}-{timezone.now().timestamp()}",
        )
        self.assertEqual(res.status_code, 201, res.content)
        return Vehicle.objects.get(pk=res.data["id"])

    def _create_purchase(self, vehicle, cost="100000.00"):
        res = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/purchases/",
            {
                "vehicle_id": str(vehicle.pk),
                "branch_id": str(vehicle.current_branch_id),
                "purchase_cost": cost,
                "seller_name": "Seller One",
                "seller_phone": "9999999999",
                "running_capital_amount": cost,
                "investor_fund_amount": "0.00",
                "purchased_at": timezone.now().isoformat(),
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"pur-{vehicle.pk}",
        )
        self.assertEqual(res.status_code, 201, res.content)
        return res.data

    def test_part3_01_blocks_stock_jobs_and_expenses_on_customer_and_sold_vehicles(self):
        customer_vehicle = self._create_vehicle("KL07CUST1")
        # Customer-only vehicle rejects STOCK job & create_vehicle_expense
        res_stock = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/garage/jobs/",
            {"branch_id": str(self.branch.pk), "vehicle_id": str(customer_vehicle.pk), "context": "STOCK"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="p301-cust-stock",
        )
        self.assertEqual(res_stock.status_code, 409, res_stock.content)
        self.assertEqual(res_stock.json()["code"], "GARAGE_STOCK_VEHICLE_PURCHASE_REQUIRED")

        # Purchased vehicle gets an open STOCK job + unlinked expense, then is sold
        stock_vehicle = self._create_vehicle("KL07STK1")
        self._create_purchase(stock_vehicle)
        job = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/garage/jobs/",
            {"branch_id": str(self.branch.pk), "vehicle_id": str(stock_vehicle.pk), "context": "STOCK"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="p301-stk-job",
        )
        self.assertEqual(job.status_code, 201, job.content)
        exp = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/vehicles/{stock_vehicle.pk}/expenses/",
            {"amount": "400.00", "description": "Pre-sale expense", "running_capital_amount": "400.00"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="p301-pre-exp",
        )
        self.assertEqual(exp.status_code, 201, exp.content)

        sale = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/sales/",
            {
                "vehicle_id": str(stock_vehicle.pk),
                "branch_id": str(stock_vehicle.current_branch_id),
                "sale_price": "120000.00",
                "buyer_name": "Buyer One",
                "buyer_phone": "8888888888",
                "sold_at": timezone.now().isoformat(),
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="p301-sale",
        )
        self.assertEqual(sale.status_code, 201, sale.content)

        # Sold stock vehicle rejects new STOCK job, link_stock_cost, and create_stock_cost
        res_sold_job = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/garage/jobs/",
            {"branch_id": str(self.branch.pk), "vehicle_id": str(stock_vehicle.pk), "context": "STOCK"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="p301-sold-job",
        )
        self.assertEqual(res_sold_job.status_code, 409)
        self.assertEqual(res_sold_job.json()["code"], "GARAGE_STOCK_JOB_VEHICLE_CLOSED")

        res_link = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/garage/jobs/{job.data['id']}/stock-costs/",
            {"expense_id": exp.data["id"]},
            format="json",
            HTTP_IDEMPOTENCY_KEY="p301-link-sold",
        )
        self.assertEqual(res_link.status_code, 409)
        self.assertEqual(res_link.json()["code"], "GARAGE_STOCK_JOB_VEHICLE_CLOSED")

        res_scost = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/garage/jobs/{job.data['id']}/stock-costs/create/",
            {"amount": "300.00", "description": "Post sale cost", "running_capital_amount": "300.00"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="p301-create-scost-sold",
        )
        self.assertEqual(res_scost.status_code, 409)
        self.assertEqual(res_scost.json()["code"], "GARAGE_STOCK_JOB_VEHICLE_CLOSED")

    def test_part3_02_purchase_correction_investor_override_blocks_customer_job_and_other_expenses(self):
        inv_a = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/investment/investors/",
            {"name": "Investor A"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="p302-inva",
        ).data
        inv_b = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/investment/investors/",
            {"name": "Investor B"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="p302-invb",
        ).data
        self.assertEqual(
            self.client.post(
                f"/api/v1/tenants/{self.company.pk}/investment/fund/credits/",
                {
                    "investor_id": inv_a["id"],
                    "branch_id": str(self.branch.pk),
                    "account_id": str(self.cash.pk),
                    "amount": "200000.00",
                    "reference": "CR-P302-A",
                    "effective_at": timezone.now().isoformat(),
                },
                format="json",
                HTTP_IDEMPOTENCY_KEY="p302-credit-a",
            ).status_code,
            201,
        )
        self.assertEqual(
            self.client.post(
                f"/api/v1/tenants/{self.company.pk}/investment/fund/credits/",
                {
                    "investor_id": inv_b["id"],
                    "branch_id": str(self.branch.pk),
                    "account_id": str(self.cash.pk),
                    "amount": "200000.00",
                    "reference": "CR-P302-B",
                    "effective_at": timezone.now().isoformat(),
                },
                format="json",
                HTTP_IDEMPOTENCY_KEY="p302-credit-b",
            ).status_code,
            201,
        )

        v = self._create_vehicle("KL07INV1")
        pur = self._create_purchase(v, cost="100000.00")

        corr = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/purchases/{pur['id']}/corrections/",
            {
                "purchase_cost": "100000.00",
                "investor_id": inv_a["id"],
                "investor_fund_amount": "60000.00",
                "reason": "Assign Investor A",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="p302-corr",
        )
        self.assertEqual(corr.status_code, 201, corr.content)

        blocked_ext = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/garage/jobs/",
            {
                "branch_id": str(self.branch.pk),
                "vehicle_id": str(v.pk),
                "context": "EXTERNAL_CUSTOMER",
                "contact_name": "Walk-in",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="p302-ext-blocked",
        )
        self.assertEqual(blocked_ext.status_code, 409)
        self.assertEqual(blocked_ext.json()["code"], "GARAGE_INVESTOR_RESPONSIBILITY_UNKNOWN")

        blocked_comp_exp = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/vehicles/{v.pk}/expenses/",
            {"amount": "500.00", "description": "Company exp", "running_capital_amount": "500.00"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="p302-comp-exp",
        )
        self.assertEqual(blocked_comp_exp.status_code, 409)

        blocked_b_exp = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/vehicles/{v.pk}/expenses/",
            {
                "amount": "500.00",
                "description": "Inv B exp",
                "investor_id": inv_b["id"],
                "investor_fund_amount": "500.00",
                "running_capital_amount": "0.00",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="p302-b-exp",
        )
        self.assertEqual(blocked_b_exp.status_code, 409)

    def test_part3_03_and_04_refund_stock_return_and_expense_offset(self):
        product = InventoryProduct.objects.create(
            company=self.company,
            branch=self.branch,
            name="Oil Filter",
            sku="OF-P3",
            purchase_price=Decimal("500.00"),
            retail_price=Decimal("700.00"),
            stock_qty=Decimal("5.00"),
        )
        v = self._create_vehicle("KL07CUST2")
        job = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/garage/jobs/",
            {
                "branch_id": str(self.branch.pk),
                "vehicle_id": str(v.pk),
                "context": "EXTERNAL_CUSTOMER",
                "contact_name": "Cust 2",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="p303-job",
        ).data
        job_url = f"/api/v1/tenants/{self.company.pk}/garage/jobs/{job['id']}/"

        cost = self.client.post(
            f"{job_url}customer-costs/",
            {
                "inventory_product_id": str(product.pk),
                "inventory_quantity": "2.00",
                "inventory_price_type": "PURCHASE",
                "reference": "VCH-P303-1",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="p303-cost",
        ).data
        self.assertEqual(
            self.client.post(
                f"{job_url}customer-costs/{cost['id']}/payments/",
                {"account_id": str(self.cash.pk), "amount": "1000.00"},
                format="json",
                HTTP_IDEMPOTENCY_KEY="p303-pay",
            ).status_code,
            201,
        )
        # Full refund of 1000.00 -> RETURN_IN triggered once, cost zeroed
        self.assertEqual(
            self.client.post(
                f"{job_url}customer-costs/{cost['id']}/refunds/",
                {"account_id": str(self.cash.pk), "amount": "1000.00"},
                format="json",
                HTTP_IDEMPOTENCY_KEY="p303-ref1",
            ).status_code,
            201,
        )
        # Subsequent excess refund on the same cost must NOT trigger duplicate RETURN_IN
        self.assertEqual(
            self.client.post(
                f"{job_url}customer-costs/{cost['id']}/refunds/",
                {
                    "account_id": str(self.cash.pk),
                    "amount": "100.00",
                    "excess_income_category_id": str(self.income_cat.pk),
                    "excess_income_description": "Extra supplier rebate",
                },
                format="json",
                HTTP_IDEMPOTENCY_KEY="p303-ref2",
            ).status_code,
            201,
        )
        product.refresh_from_db()
        self.assertEqual(product.stock_qty, Decimal("5.00"))
        self.assertEqual(
            StockMovement.objects.filter(
                garage_cost_id=cost["id"], movement_type=StockMovement.MovementType.RETURN_IN
            ).count(),
            1,
        )

        detail = self.client.get(job_url).data
        self.assertEqual(detail["customer_cost_total"], "0.00")

        # PART3-04: Verify GARAGE_COST_REFUND offsets expense without counting as GARAGE_COST_REFUND income
        # Pay 5000.00 on manual cost & refund 5000.00 -> income=0, expense=0 for that pair
        cost2 = self.client.post(
            f"{job_url}customer-costs/",
            {"description": "Sublet work", "amount": "5000.00", "reference": "VCH-P304"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="p304-cost2",
        ).data
        self.client.post(
            f"{job_url}customer-costs/{cost2['id']}/payments/",
            {"account_id": str(self.cash.pk), "amount": "5000.00"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="p304-pay2",
        )
        self.client.post(
            f"{job_url}customer-costs/{cost2['id']}/refunds/",
            {"account_id": str(self.cash.pk), "amount": "5000.00"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="p304-ref3",
        )
        now = timezone.localtime(timezone.now())
        acc_res = self.client.get(
            f"/api/v1/tenants/{self.company.pk}/accounting/reports/accounting-result/?period=annual&year={now.year}"
        ).data
        # Only excess 100.00 INCOME from earlier cost exists -> income_amount=100.00, income_event_count=1, expense_amount=0.00
        self.assertEqual(acc_res["income_amount"], "100.00")
        self.assertEqual(acc_res["income_event_count"], 1)
        self.assertEqual(acc_res["expense_amount"], "0.00")

    def test_part3_05_and_06_reopen_labour_branch_and_normalized_references(self):
        v_stk = self._create_vehicle("KL07REOP1")
        self._create_purchase(v_stk)
        job_stk = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/garage/jobs/",
            {"branch_id": str(self.branch.pk), "vehicle_id": str(v_stk.pk), "context": "STOCK"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="p305-jstk",
        ).data
        self.client.post(
            f"/api/v1/tenants/{self.company.pk}/garage/jobs/{job_stk['id']}/status/",
            {"status": "COMPLETED", "expected_version": 0},
            format="json",
            HTTP_IDEMPOTENCY_KEY="p305-comp",
        )
        # Move vehicle to other branch -> reopen STOCK fails GARAGE_VEHICLE_BRANCH_CHANGED
        self.client.post(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/vehicles/{v_stk.pk}/branch-movements/",
            {"to_branch_id": str(self.other_branch.pk), "reason": "Transfer"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="p305-move",
        )
        reopen = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/garage/jobs/{job_stk['id']}/status/",
            {"status": "OPEN", "expected_version": 1},
            format="json",
            HTTP_IDEMPOTENCY_KEY="p305-reopen-moved",
        )
        self.assertEqual(reopen.status_code, 409)
        self.assertEqual(reopen.json()["code"], "GARAGE_VEHICLE_BRANCH_CHANGED")

        # Labour status & payment blocked when branch inactive
        person = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/labour/people/",
            {"branch_id": str(self.branch.pk), "name": "Tech InactiveTest"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="p305-lp",
        ).data
        Branch.objects.filter(pk=self.branch.pk).update(is_active=False)
        st = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/labour/people/{person['id']}/status/",
            {"is_active": False, "expected_version": 0},
            format="json",
            HTTP_IDEMPOTENCY_KEY="p305-lp-st",
        )
        self.assertEqual(st.status_code, 409)
        self.assertEqual(st.json()["code"], "GARAGE_BRANCH_INACTIVE")
        lpay = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/labour/people/{person['id']}/payments/",
            {"account_id": str(self.cash.pk), "amount": "100.00", "effective_at": timezone.now().isoformat()},
            format="json",
            HTTP_IDEMPOTENCY_KEY="p305-lp-pay",
        )
        self.assertEqual(lpay.status_code, 409)
        self.assertEqual(lpay.json()["code"], "GARAGE_BRANCH_INACTIVE")
        Branch.objects.filter(pk=self.branch.pk).update(is_active=True)

        # PART3-06: Normalized reference case/whitespace uniqueness within company, allowed across companies
        v_ext = self._create_vehicle("KL07REF1")
        job_ext = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/garage/jobs/",
            {"branch_id": str(self.branch.pk), "vehicle_id": str(v_ext.pk), "context": "EXTERNAL_CUSTOMER", "contact_name": "Cust Ref"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="p306-jext",
        ).data
        self.assertEqual(
            self.client.post(
                f"/api/v1/tenants/{self.company.pk}/garage/jobs/{job_ext['id']}/charges/",
                {"amount": "500.00", "expected_version": 0, "reference": "CHG 101"},
                format="json",
                HTTP_IDEMPOTENCY_KEY="p306-chg1",
            ).status_code,
            201,
        )
        self.assertEqual(
            self.client.post(
                f"/api/v1/tenants/{self.company.pk}/garage/jobs/{job_ext['id']}/receipts/",
                {"account_id": str(self.cash.pk), "amount": "100.00", "reference": "REC 101"},
                format="json",
                HTTP_IDEMPOTENCY_KEY="p306-rec1",
            ).status_code,
            201,
        )
        for idx, ref in enumerate(("rec-101", "REC-101")):
            # Confirm distinct hyphenated form creates first, then case variant collides
            res_rec = self.client.post(
                f"/api/v1/tenants/{self.company.pk}/garage/jobs/{job_ext['id']}/receipts/",
                {"account_id": str(self.cash.pk), "amount": "50.00", "reference": ref},
                format="json",
                HTTP_IDEMPOTENCY_KEY=f"p306-rech-{idx}",
            )
            if idx == 0:
                self.assertEqual(res_rec.status_code, 201)
            else:
                self.assertEqual(res_rec.status_code, 409)
                self.assertEqual(res_rec.json()["code"], "GARAGE_RECEIPT_REFERENCE_DUPLICATE")

        dup_space_rec = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/garage/jobs/{job_ext['id']}/receipts/",
            {"account_id": str(self.cash.pk), "amount": "50.00", "reference": "rec  101"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="p306-rec-ws",
        )
        self.assertEqual(dup_space_rec.status_code, 409)
        self.assertEqual(dup_space_rec.json()["code"], "GARAGE_RECEIPT_REFERENCE_DUPLICATE")

        # Cross-company same reference succeeds
        self.client.force_authenticate(user=self.other_actor)
        v_other = self.client.post(
            f"/api/v1/tenants/{self.other_company.pk}/vehicle-management/vehicles/",
            {"branch_id": str(self.other_company_branch.pk), "registration": "KL07OTH1", "model": "Alto"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="p306-voth",
        ).data
        j_other = self.client.post(
            f"/api/v1/tenants/{self.other_company.pk}/garage/jobs/",
            {"branch_id": str(self.other_company_branch.pk), "vehicle_id": v_other["id"], "context": "EXTERNAL_CUSTOMER", "contact_name": "Other Cust"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="p306-joth",
        ).data
        self.assertEqual(
            self.client.post(
                f"/api/v1/tenants/{self.other_company.pk}/garage/jobs/{j_other['id']}/charges/",
                {"amount": "500.00", "expected_version": 0, "reference": "chg  101"},
                format="json",
                HTTP_IDEMPOTENCY_KEY="p306-chg-oth",
            ).status_code,
            201,
        )
        self.assertEqual(
            self.client.post(
                f"/api/v1/tenants/{self.other_company.pk}/garage/jobs/{j_other['id']}/receipts/",
                {"account_id": str(self.other_cash.pk), "amount": "100.00", "reference": "REC 101"},
                format="json",
                HTTP_IDEMPOTENCY_KEY="p306-rec-oth",
            ).status_code,
            201,
        )
