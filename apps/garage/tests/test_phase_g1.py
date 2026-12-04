from decimal import Decimal

from django.test import TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import AccountSecurityEvent, CompanyRoleGrant
from apps.accounts.tests.test_users import make_user
from apps.accounting.company_periods import source_result
from apps.accounting.models import AccountingAccount, AccountingApplication, AccountingCategory, AccountingEvent
from apps.garage.models import GarageCustomerCost, GarageCustomerCostPayment, GarageCustomerCostRefund, GarageJob
from apps.inventory.models import InventoryProduct, StockMovement
from apps.investment.models import Investor
from apps.tenants.models import Branch, BranchAssignment, CompanyModuleCode, CompanyModuleState, Tenant
from apps.vehicles.models import Vehicle, VehicleInvestorResponsibility


class PhaseG1ClosureTests(TransactionTestCase):
    def setUp(self):
        self.company = Tenant.objects.create(name="G1 Co", slug="g1-co")
        self.branch = Branch.objects.create(tenant=self.company, name="Main")
        self.other_branch = Branch.objects.create(tenant=self.company, name="East")
        self.actor = make_user("g1-accountant", role="accountant", tenant=self.company)
        actor_membership = self.actor.tenant_memberships.get(tenant=self.company)
        BranchAssignment.objects.create(membership=actor_membership, branch=self.branch, assigned_by=self.actor)
        BranchAssignment.objects.create(membership=actor_membership, branch=self.other_branch, assigned_by=self.actor)
        self.owner = make_user("g1-owner", role="owner", tenant=self.company)
        self.branch_owner = make_user("g1-branch-owner", tenant=self.company)
        membership = self.branch_owner.tenant_memberships.get(tenant=self.company)
        CompanyRoleGrant.objects.create(
            membership=membership,
            role=CompanyRoleGrant.Role.OWNER,
            branch=self.branch,
            assigned_by=self.branch_owner,
        )
        BranchAssignment.objects.create(
            membership=membership,
            branch=self.branch,
            assigned_by=self.branch_owner,
        )

        self.branch_acc = make_user("g1-branch-acc", tenant=self.company)
        acc_membership = self.branch_acc.tenant_memberships.get(tenant=self.company)
        CompanyRoleGrant.objects.create(
            membership=acc_membership,
            role=CompanyRoleGrant.Role.ACCOUNTANT,
            branch=self.branch,
            assigned_by=self.branch_acc,
        )
        BranchAssignment.objects.create(
            membership=acc_membership,
            branch=self.branch,
            assigned_by=self.branch_acc,
        )

        for code in CompanyModuleCode.values:
            CompanyModuleState.objects.create(
                tenant=self.company,
                module_code=code,
                state="enabled",
                version=1,
                effective_from=timezone.now(),
                changed_by=self.actor,
            )

        self.cash = AccountingAccount.objects.create(
            tenant=self.company, account_type="CASH", label="Main Cash", created_by=self.actor
        )
        self.bank = AccountingAccount.objects.create(
            tenant=self.company, account_type="BANK", label="Main Bank", created_by=self.actor
        )
        self.income_category = AccountingCategory.objects.create(
            tenant=self.company, kind="INCOME", label="Workshop Misc", created_by=self.actor
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.actor)
        self.vehicle = self._create_vehicle("KL07G1001", "Swift")

    def _create_vehicle(self, registration, model, branch=None):
        res = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/vehicles/",
            {
                "branch_id": str((branch or self.branch).pk),
                "registration": registration,
                "model": model,
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"veh-{registration}-{timezone.now().timestamp()}",
        )
        self.assertEqual(res.status_code, 201, res.content)
        return Vehicle.objects.get(pk=res.data["id"])

    def _create_customer_job(self, vehicle=None, branch=None, contact_name="Customer G1"):
        res = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/garage/jobs/",
            {
                "branch_id": str((branch or self.branch).pk),
                "vehicle_id": str((vehicle or self.vehicle).pk),
                "context": "EXTERNAL_CUSTOMER",
                "contact_name": contact_name,
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"job-{timezone.now().timestamp()}",
        )
        self.assertEqual(res.status_code, 201, res.content)
        return res.data

    def test_g1_01_post_refund_payment_correction_and_excess_income_guards(self):
        job = self._create_customer_job()
        costs_url = f"/api/v1/tenants/{self.company.pk}/garage/jobs/{job['id']}/customer-costs/"
        cost = self.client.post(
            costs_url,
            {"description": "Parts", "amount": "1000.00", "reference": "VCH-G101"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="g101-cost",
        )
        self.assertEqual(cost.status_code, 201, cost.content)
        cost_id = cost.data["id"]

        p1 = self.client.post(
            f"{costs_url}{cost_id}/payments/",
            {"account_id": str(self.cash.pk), "amount": "600.00"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="g101-p1",
        )
        p2 = self.client.post(
            f"{costs_url}{cost_id}/payments/",
            {"account_id": str(self.cash.pk), "amount": "400.00"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="g101-p2",
        )
        self.assertEqual((p1.status_code, p2.status_code), (201, 201))

        # Refund 400.00 -> net_paid = 600.00
        refund = self.client.post(
            f"{costs_url}{cost_id}/refunds/",
            {"account_id": str(self.cash.pk), "amount": "400.00"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="g101-ref-1",
        )
        self.assertEqual(refund.status_code, 201, refund.content)

        # Replace p1 (600 -> 700): net_paid becomes 1100 - 400 = 700 <= 1000 (previously failed 500 in trigger!)
        p1_corr_url = f"{costs_url}{cost_id}/payments/{p1.data['id']}/corrections/"
        corr_ok = self.client.post(
            p1_corr_url,
            {
                "expected_event_id": p1.data["event_id"],
                "outcome": "REVERSE_AND_REPLACE",
                "reason": "Corrected vendor bill split",
                "replacement": {
                    "account_id": str(self.cash.pk),
                    "amount": "700.00",
                    "effective_at": timezone.now().isoformat(),
                },
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="g101-corr-ok",
        )
        self.assertEqual(corr_ok.status_code, 201, corr_ok.content)

        # Reversing p1 (700) leaves p2 (400) covering refund (400): net_paid = 0.00 -> valid 201
        corr_zero = self.client.post(
            p1_corr_url,
            {
                "expected_event_id": corr_ok.data["replacement_event_id"],
                "outcome": "REVERSE_ONLY",
                "reason": "Reversal leaving net_paid=0",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="g101-corr-zero",
        )
        self.assertEqual(corr_zero.status_code, 201, corr_zero.content)

        # Now reversing p2 (400) while refund=400 would make net_paid=-400 < 0 -> clean 409
        p2_corr_url = f"{costs_url}{cost_id}/payments/{p2.data['id']}/corrections/"
        corr_neg = self.client.post(
            p2_corr_url,
            {
                "expected_event_id": p2.data["event_id"],
                "outcome": "REVERSE_ONLY",
                "reason": "Should fail",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="g101-corr-neg",
        )
        self.assertEqual(corr_neg.status_code, 409, corr_neg.content)
        self.assertEqual(corr_neg.json()["code"], "GARAGE_COST_PAYMENT_BELOW_REFUNDS")

        # Excess refund on a second cost -> creates INCOME event + AccountingApplication
        cost2 = self.client.post(
            costs_url,
            {"description": "Second Part", "amount": "100.00", "reference": "VCH-G101-2"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="g101-cost2",
        )
        self.assertEqual(cost2.status_code, 201)
        self.assertEqual(
            self.client.post(
                f"{costs_url}{cost2.data['id']}/payments/",
                {"account_id": str(self.cash.pk), "amount": "100.00"},
                format="json",
                HTTP_IDEMPOTENCY_KEY="g101-cost2-pay",
            ).status_code,
            201,
        )
        excess_ref = self.client.post(
            f"{costs_url}{cost2.data['id']}/refunds/",
            {
                "account_id": str(self.cash.pk),
                "amount": "150.00",
                "excess_income_category_id": str(self.income_category.pk),
                "excess_income_description": "Vendor bonus rebate",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="g101-ref-excess",
        )
        self.assertEqual(excess_ref.status_code, 201, excess_ref.content)
        income_event_id = excess_ref.data["income_event_id"]
        app = AccountingApplication.objects.get(
            source_event_id=excess_ref.data["event_id"], target_event_id=income_event_id
        )

        # Correcting excess INCOME event with REVERSE_AND_REPLACE returns 409 (not 500)
        corr_income = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/accounting/events/{income_event_id}/corrections/",
            {
                "outcome": "REVERSE_AND_REPLACE",
                "event_occurred": True,
                "reason": "Try edit",
                "replacement": {
                    "amount": "100.00",
                    "category_id": str(self.income_category.pk),
                    "description": "Updated",
                    "source_reference": "REF-X",
                    "branch_id": str(self.branch.pk),
                },
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="g101-corr-excess-income",
        )
        self.assertEqual(corr_income.status_code, 409, corr_income.content)
        self.assertEqual(corr_income.json()["code"], "ACCOUNTING_GARAGE_REFUND_EXCESS_LOCKED")

        # Reallocating excess application returns 409 (not 500)
        other_income = AccountingEvent.objects.create(
            tenant=self.company,
            branch=self.branch,
            event_type=AccountingEvent.EventType.INCOME,
            amount=Decimal("200.00"),
            actor=self.actor,
            module_revision=CompanyModuleState.objects.get(
                tenant=self.company, module_code="accounting"
            ),
            category=self.income_category,
            description="Other income",
            source_reference="INC-OTHER",
            effective_at=timezone.now(),
        )
        realloc = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/accounting/applications/{app.pk}/reallocations/",
            {"target_event_id": str(other_income.pk), "reason": "Move excess"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="g101-realloc-excess",
        )
        self.assertEqual(realloc.status_code, 409, realloc.content)
        self.assertEqual(realloc.json()["code"], "ACCOUNTING_GARAGE_REFUND_APPLICATION_LOCKED")

    def test_g1_02_inventory_owner_readonly_inactive_branch_idempotency_and_audit(self):
        products_url = "/api/v1/inventory/products/"
        create_payload = {
            "company_id": str(self.company.pk),
            "branch_id": str(self.branch.pk),
            "name": "Brake Disc",
            "sku": "BD-01",
            "purchase_price": "400.00",
            "retail_price": "600.00",
            "opening_stock": "3.00",
        }

        # Accountant creates product with Idempotency-Key
        r1 = self.client.post(
            products_url,
            create_payload,
            format="json",
            HTTP_IDEMPOTENCY_KEY="inv-create-1",
        )
        self.assertEqual(r1.status_code, 201, r1.content)
        r1_replay = self.client.post(
            products_url,
            create_payload,
            format="json",
            HTTP_IDEMPOTENCY_KEY="inv-create-1",
        )
        self.assertEqual(r1_replay.status_code, 201)
        self.assertEqual(r1_replay.data["id"], r1.data["id"])
        self.assertEqual(InventoryProduct.objects.filter(company=self.company, sku="BD-01").count(), 1)

        r1_conflict = self.client.post(
            products_url,
            {**create_payload, "name": "Different Part", "sku": "BD-02"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="inv-create-1",
        )
        self.assertEqual(r1_conflict.status_code, 409, r1_conflict.content)

        pid = r1.data["id"]
        # Stock-in idempotency
        si1 = self.client.post(
            f"{products_url}{pid}/stock-in/",
            {"company_id": str(self.company.pk), "quantity": "2.00", "reference": "PO-1"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="inv-si-1",
        )
        si_replay = self.client.post(
            f"{products_url}{pid}/stock-in/",
            {"company_id": str(self.company.pk), "quantity": "2.00", "reference": "PO-1"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="inv-si-1",
        )
        self.assertEqual(si1.status_code, 201, si1.content)
        self.assertEqual(si_replay.status_code, 201)
        self.assertEqual(si_replay.data["movement"]["id"], si1.data["movement"]["id"])
        self.assertEqual(InventoryProduct.objects.get(pk=pid).stock_qty, Decimal("5.00"))

        # Update audit
        patch_ok = self.client.patch(
            f"{products_url}{pid}/?company_id={self.company.pk}",
            {"retail_price": "650.00"},
            format="json",
        )
        self.assertEqual(patch_ok.status_code, 200, patch_ok.content)
        self.assertTrue(AccountSecurityEvent.objects.filter(action="inventory.product.create", resource_id=pid).exists())
        self.assertTrue(AccountSecurityEvent.objects.filter(action="inventory.product.update", resource_id=pid).exists())
        self.assertTrue(AccountSecurityEvent.objects.filter(action="inventory.stock.in", resource_id=pid).exists())

        # Company Owner & Branch Owner: GET allowed, writes 403
        for user in (self.owner, self.branch_owner):
            self.client.force_authenticate(user=user)
            self.assertEqual(self.client.get(f"{products_url}?company_id={self.company.pk}").status_code, 200)
            self.assertEqual(
                self.client.post(products_url, {**create_payload, "sku": "BD-OWN"}, format="json").status_code,
                403,
            )
            self.assertEqual(
                self.client.patch(
                    f"{products_url}{pid}/?company_id={self.company.pk}",
                    {"retail_price": "700.00"},
                    format="json",
                ).status_code,
                403,
            )
            self.assertEqual(
                self.client.post(
                    f"{products_url}{pid}/stock-in/",
                    {"company_id": str(self.company.pk), "quantity": "1.00"},
                    format="json",
                ).status_code,
                403,
            )

        # Inactive branch blocks PATCH
        self.client.force_authenticate(user=self.actor)
        Branch.objects.filter(pk=self.branch.pk).update(is_active=False)
        patch_inactive = self.client.patch(
            f"{products_url}{pid}/?company_id={self.company.pk}",
            {"retail_price": "700.00"},
            format="json",
        )
        self.assertEqual(patch_inactive.status_code, 404, patch_inactive.content)

    def test_g1_03_inventory_cost_restoration_reduction_guard_and_unpaid_cancel(self):
        product = InventoryProduct.objects.create(
            company=self.company,
            branch=self.branch,
            name="Clutch Plate",
            sku="CP-01",
            purchase_price=Decimal("500.00"),
            retail_price=Decimal("700.00"),
            stock_qty=Decimal("5.00"),
        )
        job = self._create_customer_job()
        costs_url = f"/api/v1/tenants/{self.company.pk}/garage/jobs/{job['id']}/customer-costs/"

        # Cost #1: qty=2 -> amount=1000, stock=3.00
        c1 = self.client.post(
            costs_url,
            {
                "inventory_product_id": str(product.pk),
                "inventory_quantity": "2.00",
                "inventory_price_type": "PURCHASE",
                "reference": "VCH-G103-1",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="g103-c1",
        )
        self.assertEqual(c1.status_code, 201, c1.content)
        product.refresh_from_db()
        self.assertEqual(product.stock_qty, Decimal("3.00"))

        # Arbitrary downward correction below quoted 1000.00 is blocked
        down_corr = self.client.post(
            f"{costs_url}{c1.data['id']}/corrections/",
            {"amount": "600.00", "expected_version": 0, "reason": "Arbitrary discount"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="g103-down",
        )
        self.assertEqual(down_corr.status_code, 409, down_corr.content)
        self.assertEqual(down_corr.json()["code"], "GARAGE_INVENTORY_COST_REDUCTION_FORBIDDEN")

        # Pay 1000 -> Refund 500 -> Pay 500 -> Refund 500 (total_refunded=1000, net_paid=500 > 0)
        self.assertEqual(
            self.client.post(
                f"{costs_url}{c1.data['id']}/payments/",
                {"account_id": str(self.cash.pk), "amount": "1000.00"},
                format="json",
                HTTP_IDEMPOTENCY_KEY="g103-pay1",
            ).status_code,
            201,
        )
        self.assertEqual(
            self.client.post(
                f"{costs_url}{c1.data['id']}/refunds/",
                {"account_id": str(self.cash.pk), "amount": "500.00"},
                format="json",
                HTTP_IDEMPOTENCY_KEY="g103-ref1",
            ).status_code,
            201,
        )
        self.assertEqual(
            self.client.post(
                f"{costs_url}{c1.data['id']}/payments/",
                {"account_id": str(self.cash.pk), "amount": "500.00"},
                format="json",
                HTTP_IDEMPOTENCY_KEY="g103-pay2",
            ).status_code,
            201,
        )
        self.assertEqual(
            self.client.post(
                f"{costs_url}{c1.data['id']}/refunds/",
                {"account_id": str(self.cash.pk), "amount": "500.00"},
                format="json",
                HTTP_IDEMPOTENCY_KEY="g103-ref2",
            ).status_code,
            201,
        )
        product.refresh_from_db()
        self.assertEqual(product.stock_qty, Decimal("3.00"))  # NOT restored while net_paid=500!

        # Cannot cancel paid cost
        cancel_paid = self.client.post(
            f"{costs_url}{c1.data['id']}/cancel/",
            {"reason": "Cancel paid"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="g103-cancel-paid",
        )
        self.assertEqual(cancel_paid.status_code, 409, cancel_paid.content)

        # Refund remaining 500 -> net_paid drops to 0.00 & total_refunded >= 1000 -> stock restored to 5.00
        self.assertEqual(
            self.client.post(
                f"{costs_url}{c1.data['id']}/refunds/",
                {"account_id": str(self.cash.pk), "amount": "500.00"},
                format="json",
                HTTP_IDEMPOTENCY_KEY="g103-ref3",
            ).status_code,
            201,
        )
        product.refresh_from_db()
        self.assertEqual(product.stock_qty, Decimal("5.00"))

        # Re-paying a stock-restored cost is blocked 409
        repay = self.client.post(
            f"{costs_url}{c1.data['id']}/payments/",
            {"account_id": str(self.cash.pk), "amount": "100.00"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="g103-repay",
        )
        self.assertEqual(repay.status_code, 409, repay.content)
        self.assertEqual(repay.json()["code"], "GARAGE_COST_STOCK_RETURNED")

        # Cost #2: accidental unpaid inventory cost -> cancel restores stock cleanly
        c2 = self.client.post(
            costs_url,
            {
                "inventory_product_id": str(product.pk),
                "inventory_quantity": "1.00",
                "inventory_price_type": "PURCHASE",
                "reference": "VCH-G103-2",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="g103-c2",
        )
        self.assertEqual(c2.status_code, 201, c2.content)
        product.refresh_from_db()
        self.assertEqual(product.stock_qty, Decimal("4.00"))

        cancelled = self.client.post(
            f"{costs_url}{c2.data['id']}/cancel/",
            {"reason": "Wrong spare part selected"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="g103-cancel-c2",
        )
        self.assertEqual(cancelled.status_code, 200, cancelled.content)
        self.assertTrue(cancelled.data["is_cancelled"])
        self.assertEqual(cancelled.data["amount"], "0.00")
        product.refresh_from_db()
        self.assertEqual(product.stock_qty, Decimal("5.00"))
        self.assertEqual(
            StockMovement.objects.filter(
                garage_cost_id=c2.data["id"], movement_type=StockMovement.MovementType.RETURN_IN
            ).count(),
            1,
        )
        # Job detail excludes cancelled AND full-refund stock-returned costs from total
        detail = self.client.get(f"/api/v1/tenants/{self.company.pk}/garage/jobs/{job['id']}/")
        self.assertEqual(detail.data["customer_cost_total"], "0.00")

    def test_g1_04_garage_and_labour_flows_included_without_double_counting(self):
        job = self._create_customer_job()
        job_url = f"/api/v1/tenants/{self.company.pk}/garage/jobs/{job['id']}/"
        self.assertEqual(
            self.client.post(
                f"{job_url}charges/",
                {"amount": "600.00", "expected_version": 0, "reference": "CHG-G104"},
                format="json",
                HTTP_IDEMPOTENCY_KEY="g104-chg",
            ).status_code,
            201,
        )
        self.assertEqual(
            self.client.post(
                f"{job_url}receipts/",
                {"account_id": str(self.cash.pk), "amount": "500.00", "reference": "RCPT-G104"},
                format="json",
                HTTP_IDEMPOTENCY_KEY="g104-rcpt",
            ).status_code,
            201,
        )
        cost = self.client.post(
            f"{job_url}customer-costs/",
            {"description": "Parts", "amount": "100.00", "reference": "VCH-G104"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="g104-cost",
        )
        self.assertEqual(
            self.client.post(
                f"{job_url}customer-costs/{cost.data['id']}/payments/",
                {"account_id": str(self.cash.pk), "amount": "100.00"},
                format="json",
                HTTP_IDEMPOTENCY_KEY="g104-cpay",
            ).status_code,
            201,
        )
        # Refund 120.00: applied=100.00 (offsets expense), excess INCOME=20.00 -> income = 500 + 20 = 520.00, expense = 100 - 100 + 50 = 50.00
        self.assertEqual(
            self.client.post(
                f"{job_url}customer-costs/{cost.data['id']}/refunds/",
                {
                    "account_id": str(self.cash.pk),
                    "amount": "120.00",
                    "excess_income_category_id": str(self.income_category.pk),
                    "excess_income_description": "Excess rebate",
                },
                format="json",
                HTTP_IDEMPOTENCY_KEY="g104-cref",
            ).status_code,
            201,
        )
        person = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/labour/people/",
            {"branch_id": str(self.branch.pk), "name": "Mechanic A"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="g104-lperson",
        )
        self.assertEqual(
            self.client.post(
                f"/api/v1/tenants/{self.company.pk}/labour/people/{person.data['id']}/payments/",
                {"account_id": str(self.cash.pk), "amount": "50.00", "effective_at": timezone.now().isoformat()},
                format="json",
                HTTP_IDEMPOTENCY_KEY="g104-lpay",
            ).status_code,
            201,
        )

        now = timezone.localtime(timezone.now())
        res = self.client.get(
            f"/api/v1/tenants/{self.company.pk}/accounting/reports/accounting-result/?period=annual&year={now.year}"
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data["income_amount"], "520.00")
        self.assertEqual(res.data["expense_amount"], "50.00")
        self.assertEqual(res.data["accounting_result_amount"], "470.00")
        self.assertEqual(res.data["net_movement_amount"], "470.00")

        trend = self.client.get(
            f"/api/v1/tenants/{self.company.pk}/accounting/reports/accounting-monthly-trend/"
        )
        self.assertEqual(trend.status_code, 200, trend.content)
        cur_pt = next(p for p in trend.data["monthly_trend"] if p["period"] == f"{now.year:04d}-{now.month:02d}")
        self.assertEqual((cur_pt["income_amount"], cur_pt["expense_amount"]), ("520.00", "50.00"))

        inc, exp, cp_res, _ = source_result(
            company=self.company,
            starts_at=now.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0),
            ends_at=now.replace(year=now.year + 1, month=1, day=1, hour=0, minute=0, second=0, microsecond=0),
        )
        self.assertEqual((inc, exp, cp_res), (Decimal("520.00"), Decimal("50.00"), Decimal("470.00")))

    def test_g1_05_crashes_enrichment_print_vouchers_guards_and_labour_endpoints(self):
        # 1) Empty ?branch_id= on dashboard-summary returns 200
        dash = self.client.get(
            f"/api/v1/tenants/{self.company.pk}/garage/jobs/dashboard-summary/?branch_id="
        )
        self.assertEqual(dash.status_code, 200, dash.content)

        # 2) Long 200-char ref on inventory cost & 500-char description refund do not crash 500
        product = InventoryProduct.objects.create(
            company=self.company, branch=self.branch, name="Filter", sku="FL-200",
            purchase_price=Decimal("100.00"), retail_price=Decimal("150.00"), stock_qty=Decimal("5.00"),
        )
        job = self._create_customer_job()
        job_url = f"/api/v1/tenants/{self.company.pk}/garage/jobs/{job['id']}/"
        long_ref = "R" * 200
        long_desc = "D" * 500
        c_long = self.client.post(
            f"{job_url}customer-costs/",
            {
                "inventory_product_id": str(product.pk),
                "inventory_quantity": "1.00",
                "inventory_price_type": "PURCHASE",
                "reference": long_ref,
                "description": long_desc,
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="g105-long",
        )
        self.assertEqual(c_long.status_code, 201, c_long.content)
        self.assertEqual(
            self.client.post(
                f"{job_url}customer-costs/{c_long.data['id']}/payments/",
                {"account_id": str(self.cash.pk), "amount": "100.00", "effective_at": None},
                format="json",
                HTTP_IDEMPOTENCY_KEY="g105-long-pay",
            ).status_code,
            201,
        )
        self.assertEqual(
            self.client.post(
                f"{job_url}customer-costs/{c_long.data['id']}/refunds/",
                {"account_id": str(self.cash.pk), "amount": "50.00", "effective_at": None},
                format="json",
                HTTP_IDEMPOTENCY_KEY="g105-long-ref",
            ).status_code,
            201,
        )

        # 3) Whitespace-only work description rejected 400; valid work entry appears in print
        self.assertEqual(
            self.client.post(
                f"{job_url}work/", {"description": "   "}, format="json", HTTP_IDEMPOTENCY_KEY="g105-blank-work"
            ).status_code,
            400,
        )
        self.assertEqual(
            self.client.post(
                f"{job_url}work/", {"description": "Engine tune"}, format="json", HTTP_IDEMPOTENCY_KEY="g105-ok-work"
            ).status_code,
            201,
        )

        # 4) Charge voucher uniqueness on v2+ corrections & job list enrichment
        v2_vehicle = self._create_vehicle("KL07G1002", "Alto")
        job2 = self._create_customer_job(vehicle=v2_vehicle, contact_name="Customer 2")
        self.assertEqual(
            self.client.post(
                f"/api/v1/tenants/{self.company.pk}/garage/jobs/{job2['id']}/charges/",
                {"amount": "300.00", "expected_version": 0, "reference": "BILL-OTHER"},
                format="json",
                HTTP_IDEMPOTENCY_KEY="g105-j2-chg",
            ).status_code,
            201,
        )
        self.assertEqual(
            self.client.post(
                f"{job_url}charges/",
                {"amount": "500.00", "expected_version": 0, "reference": "BILL-MAIN"},
                format="json",
                HTTP_IDEMPOTENCY_KEY="g105-j1-chg1",
            ).status_code,
            201,
        )
        dup_corr = self.client.post(
            f"{job_url}charges/",
            {"amount": "550.00", "expected_version": 1, "reason": "Try hijack ref", "reference": "BILL-OTHER"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="g105-j1-chg2-dup",
        )
        self.assertEqual(dup_corr.status_code, 409, dup_corr.content)
        self.assertEqual(dup_corr.json()["code"], "GARAGE_VOUCHER_REFERENCE_DUPLICATE")

        # Receipt with effective_at=None -> then REVERSE_AND_REPLACE to Main Bank -> check print & list
        rcpt = self.client.post(
            f"{job_url}receipts/",
            {"account_id": str(self.cash.pk), "amount": "200.00", "reference": "RCPT-G105", "effective_at": None},
            format="json",
            HTTP_IDEMPOTENCY_KEY="g105-rcpt",
        )
        self.assertEqual(rcpt.status_code, 201, rcpt.content)
        self.assertEqual(rcpt.data["account_id"], str(self.cash.pk))
        self.assertEqual(rcpt.data["account_label"], "Main Cash")

        rcpt_corr = self.client.post(
            f"{job_url}receipts/{rcpt.data['id']}/corrections/",
            {
                "expected_event_id": rcpt.data["event_id"],
                "outcome": "REVERSE_AND_REPLACE",
                "reason": "Bank transfer instead of cash",
                "replacement": {
                    "account_id": str(self.bank.pk),
                    "amount": "250.00",
                    "effective_at": timezone.now().isoformat(),
                },
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="g105-rcpt-corr",
        )
        self.assertEqual(rcpt_corr.status_code, 201, rcpt_corr.content)

        # Print uses replacement account ("Main Bank") & includes work_entries
        printed = self.client.get(f"{job_url}print/")
        self.assertEqual(printed.status_code, 200, printed.content)
        self.assertEqual(printed.data["receipts"][0]["account_label"], "Main Bank")
        self.assertEqual(printed.data["receipts"][0]["account_type"], "BANK")
        self.assertEqual([w["description"] for w in printed.data["work_entries"]], ["Engine tune"])

        # Receipt list includes account_id / account_label of replacement
        rcpt_list = self.client.get(f"{job_url}receipts/")
        self.assertEqual(rcpt_list.data["results"][0]["account_id"], str(self.bank.pk))
        self.assertEqual(rcpt_list.data["results"][0]["account_label"], "Main Bank")

        # Cost payment list includes account_id / account_label
        cpay_list = self.client.get(f"{job_url}customer-costs/{c_long.data['id']}/payments/")
        self.assertEqual(cpay_list.data["results"][0]["account_id"], str(self.cash.pk))
        self.assertEqual(cpay_list.data["results"][0]["account_label"], "Main Cash")

        # Job list enriched with financial totals
        jobs_list = self.client.get(f"/api/v1/tenants/{self.company.pk}/garage/jobs/")
        j1_row = next(r for r in jobs_list.data["results"] if r["id"] == job["id"])
        self.assertEqual(j1_row["customer_charge"], "500.00")
        self.assertEqual(j1_row["charge_version"], 1)
        self.assertEqual(j1_row["received"], "250.00")
        self.assertEqual(j1_row["outstanding"], "250.00")

        # 5) Reopen COMPLETED external job blocked by active VehicleInvestorResponsibility
        self.assertEqual(
            self.client.post(
                f"{job_url}status/", {"status": "COMPLETED", "expected_version": 0},
                format="json", HTTP_IDEMPOTENCY_KEY="g105-complete",
            ).status_code,
            200,
        )
        inv_res = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/investment/investors/",
            {"name": "Inv G1"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="g105-inv",
        )
        self.assertEqual(inv_res.status_code, 201, inv_res.content)
        inv = Investor.objects.get(pk=inv_res.data["id"])
        VehicleInvestorResponsibility.objects.create(
            tenant=self.company,
            vehicle=self.vehicle,
            investor=inv,
            status=VehicleInvestorResponsibility.Status.ACTIVE,
            started_at=timezone.now(),
            started_by=self.actor,
            vehicle_module_revision=CompanyModuleState.objects.get(
                tenant=self.company, module_code="vehicle_management"
            ),
        )
        reopen = self.client.post(
            f"{job_url}status/", {"status": "OPEN", "expected_version": 1},
            format="json", HTTP_IDEMPOTENCY_KEY="g105-reopen-blocked",
        )
        self.assertEqual(reopen.status_code, 409, reopen.content)
        self.assertEqual(reopen.json()["code"], "GARAGE_INVESTOR_RESPONSIBILITY_UNKNOWN")

        # 6) Register summary branch_id filters customer_jobs & checks GarageJob in inaccessible_cost_vehicles
        v_other = self._create_vehicle("KL07G1003", "City", branch=self.other_branch)
        other_job = self._create_customer_job(vehicle=v_other, branch=self.other_branch, contact_name="East Cust")
        reg_branch = self.client.get(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/register-summary/?branch_id={self.branch.pk}"
        )
        self.assertEqual(reg_branch.status_code, 200, reg_branch.content)
        self.assertEqual(reg_branch.data["summary"]["customer_jobs"], 2)  # Only self.branch jobs!

        # Complete the open job on other_branch before moving v_other to self.branch
        done_other = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/garage/jobs/{other_job['id']}/status/",
            {"status": "COMPLETED", "expected_version": other_job["status_version"]},
            format="json",
            HTTP_IDEMPOTENCY_KEY="g105-complete-other-job",
        )
        self.assertEqual(done_other.status_code, 200, done_other.content)

        # Move v_other to self.branch so branch_acc sees v_other, while its GarageJob stays on other_branch
        moved = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/vehicles/{v_other.pk}/branch-movements/",
            {"to_branch_id": str(self.branch.pk), "reason": "Move branch"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="g105-move-branch",
        )
        self.assertEqual(moved.status_code, 201, moved.content)
        self.client.force_authenticate(user=self.branch_acc)
        reg_scoped = self.client.get(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/register-summary/?branch_id={self.branch.pk}"
        )
        v_other_row = next(r for r in reg_scoped.data["results"] if r["id"] == str(v_other.pk))
        self.assertFalse(v_other_row["financial_available"])

        # 7) Labour GET detail, optional phone on PATCH, account_id/account_label in payments, inactive branch rejected
        self.client.force_authenticate(user=self.actor)
        people_url = f"/api/v1/tenants/{self.company.pk}/labour/people/"
        person = self.client.post(
            people_url, {"branch_id": str(self.branch.pk), "name": "Tech A", "phone": "99999"},
            format="json", HTTP_IDEMPOTENCY_KEY="g105-lp",
        )
        self.assertEqual(person.status_code, 201, person.content)
        pid = person.data["id"]

        got = self.client.get(f"{people_url}{pid}/")
        self.assertEqual(got.status_code, 200, got.content)
        self.assertEqual(got.data["phone"], "99999")

        patched = self.client.patch(
            f"{people_url}{pid}/",
            {"name": "Tech A2", "expected_updated_at": person.data["updated_at"]},
            format="json",
            HTTP_IDEMPOTENCY_KEY="g105-lp-patch",
        )
        self.assertEqual(patched.status_code, 200, patched.content)
        self.assertEqual(patched.data["name"], "Tech A2")
        self.assertEqual(patched.data["phone"], "99999")

        lpay = self.client.post(
            f"{people_url}{pid}/payments/",
            {"account_id": str(self.bank.pk), "amount": "120.00", "effective_at": timezone.now().isoformat()},
            format="json",
            HTTP_IDEMPOTENCY_KEY="g105-lpay",
        )
        self.assertEqual(lpay.status_code, 201, lpay.content)
        self.assertEqual(lpay.data["account_id"], str(self.bank.pk))
        self.assertEqual(lpay.data["account_label"], "Main Bank")
        lpay_list = self.client.get(f"{people_url}{pid}/payments/")
        self.assertEqual(lpay_list.data["results"][0]["account_label"], "Main Bank")

        # Inactive branch blocks job & labour creation
        v_inact = self._create_vehicle("KL07G1004", "i20")
        Branch.objects.filter(pk=self.branch.pk).update(is_active=False)
        self.assertEqual(
            self.client.post(
                f"/api/v1/tenants/{self.company.pk}/garage/jobs/",
                {"branch_id": str(self.branch.pk), "vehicle_id": str(v_inact.pk), "context": "STOCK"},
                format="json",
                HTTP_IDEMPOTENCY_KEY="g105-inact-job",
            ).status_code,
            409,
        )
        self.assertEqual(
            self.client.post(
                people_url, {"branch_id": str(self.branch.pk), "name": "Tech B"},
                format="json", HTTP_IDEMPOTENCY_KEY="g105-inact-lp",
            ).status_code,
            409,
        )
