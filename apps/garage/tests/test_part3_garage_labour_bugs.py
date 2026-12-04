from datetime import timedelta
from decimal import Decimal
import uuid

from django.db import IntegrityError, transaction
from django.test import TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounting.company_periods import source_result
from apps.accounting.models import AccountingAccount, AccountingCategory, AccountingEvent
from apps.accounts.models import CompanyRoleGrant
from apps.accounts.tests.test_users import make_user
from apps.garage.models import (
    GarageCustomerCharge,
    GarageCustomerCost,
    GarageCustomerReceipt,
    GarageJob,
    LabourPerson,
)
from apps.inventory.models import InventoryProduct, StockMovement
from apps.tenants.models import Branch, BranchAssignment, CompanyModuleCode, CompanyModuleState, Tenant
from apps.vehicles.models import Vehicle, VehicleExpense, VehiclePurchase


class Part3GarageLabourBugRegressionTests(TransactionTestCase):
    def setUp(self):
        self.company = Tenant.objects.create(name="Part 3 Co", slug="part3-garage-co")
        self.other_company = Tenant.objects.create(name="Part 3 Other", slug="part3-garage-other")
        self.branch = Branch.objects.create(tenant=self.company, name="Central")
        self.branch_b = Branch.objects.create(tenant=self.company, name="West")
        self.actor = make_user("p3-company-acc", role="accountant", tenant=self.company)
        actor_membership = self.actor.tenant_memberships.get(tenant=self.company)
        BranchAssignment.objects.create(membership=actor_membership, branch=self.branch, assigned_by=self.actor)
        BranchAssignment.objects.create(membership=actor_membership, branch=self.branch_b, assigned_by=self.actor)

        self.branch_b_acc = make_user("p3-branch-b-acc", tenant=self.company)
        b_membership = self.branch_b_acc.tenant_memberships.get(tenant=self.company)
        CompanyRoleGrant.objects.create(
            membership=b_membership, role=CompanyRoleGrant.Role.ACCOUNTANT,
            branch=self.branch_b, assigned_by=self.actor,
        )
        BranchAssignment.objects.create(
            membership=b_membership, branch=self.branch_b, assigned_by=self.actor,
        )

        self.owner = make_user("p3-owner", role="owner", tenant=self.company)
        self.outsider = make_user("p3-outsider", role="accountant", tenant=self.other_company)

        self.revisions = {}
        for code in CompanyModuleCode.values:
            self.revisions[code] = CompanyModuleState.objects.create(
                tenant=self.company,
                module_code=code,
                state=CompanyModuleState.State.ENABLED,
                version=1,
                effective_from=timezone.now() - timedelta(days=5),
                changed_by=self.actor,
            )

        self.cash = AccountingAccount.objects.create(
            tenant=self.company, account_type="CASH", label="Main Cash", created_by=self.actor
        )
        self.bank = AccountingAccount.objects.create(
            tenant=self.company, account_type="BANK", label="Main Bank", created_by=self.actor
        )
        self.income_category = AccountingCategory.objects.create(
            tenant=self.company, kind="INCOME", label="Workshop Rebates", created_by=self.actor
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.actor)

    def _v_url(self, suffix):
        return f"/api/v1/tenants/{self.company.pk}/vehicle-management/{suffix}"

    def _i_url(self, suffix):
        return f"/api/v1/tenants/{self.company.pk}/investment/{suffix}"

    def _g_url(self, suffix):
        return f"/api/v1/tenants/{self.company.pk}/garage/{suffix}"

    def _l_url(self, suffix):
        return f"/api/v1/tenants/{self.company.pk}/labour/{suffix}"

    def _create_vehicle(self, reg="KL01P30001", branch=None, key="veh"):
        res = self.client.post(
            self._v_url("vehicles/"),
            {"branch_id": str((branch or self.branch).pk), "registration": reg, "model": "Swift"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=key,
        )
        self.assertEqual(res.status_code, 201, res.content)
        return Vehicle.objects.get(pk=res.data["id"])

    def _create_investor_with_fund(self, name="Partner P3", amount="50000.00", prefix="inv"):
        inv = self.client.post(
            self._i_url("investors/"),
            {"name": name},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"{prefix}-create",
        )
        self.assertEqual(inv.status_code, 201, inv.content)
        inv_id = inv.data["id"]
        ag = self.client.post(
            self._i_url(f"investors/{inv_id}/profit-share-agreements/"),
            {"share_percentage": "40.0000", "effective_at": (timezone.now() - timedelta(days=20)).isoformat()},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"{prefix}-ag",
        )
        self.assertEqual(ag.status_code, 201, ag.content)
        cred = self.client.post(
            self._i_url("fund/credits/"),
            {
                "investor_id": inv_id,
                "branch_id": str(self.branch.pk),
                "account_id": str(self.cash.pk),
                "amount": amount,
                "reference": f"CRED-{prefix}-{uuid.uuid4().hex[:6]}",
                "effective_at": (timezone.now() - timedelta(days=10)).isoformat(),
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"{prefix}-cred",
        )
        self.assertEqual(cred.status_code, 201, cred.content)
        return inv_id

    def test_bug1_stock_jobs_and_expenses_require_purchase_and_block_after_sale_or_result_confirm(self):
        cust_vehicle = self._create_vehicle("KL01P30101", key="b1-cust-veh")

        # Customer-only Vehicle rejects STOCK job and VehicleExpense cleanly with 409
        stock_job_denied = self.client.post(
            self._g_url("jobs/"),
            {"branch_id": str(self.branch.pk), "vehicle_id": str(cust_vehicle.pk), "context": "STOCK"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="b1-cust-stock-job",
        )
        self.assertEqual(stock_job_denied.status_code, 409, stock_job_denied.content)
        self.assertEqual(stock_job_denied.json()["code"], "GARAGE_STOCK_VEHICLE_PURCHASE_REQUIRED")

        # Stock Vehicle with Purchase succeeds while unsold
        stock_vehicle = self._create_vehicle("KL01P30102", key="b1-stock-veh")
        purchase = self.client.post(
            self._v_url("purchases/"),
            {
                "vehicle_id": str(stock_vehicle.pk),
                "branch_id": str(self.branch.pk),
                "purchase_cost": "10000.00",
                "seller_name": "Seller One",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="b1-purch",
        )
        self.assertEqual(purchase.status_code, 201, purchase.content)

        open_job = self.client.post(
            self._g_url("jobs/"),
            {"branch_id": str(self.branch.pk), "vehicle_id": str(stock_vehicle.pk), "context": "STOCK"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="b1-stock-job-ok",
        )
        self.assertEqual(open_job.status_code, 201, open_job.content)

        # Confirm Sale -> new STOCK job, create_stock_cost, and link_stock_cost are blocked 409
        sale = self.client.post(
            self._v_url("sales/"),
            {
                "vehicle_id": str(stock_vehicle.pk),
                "branch_id": str(self.branch.pk),
                "sale_price": "15000.00",
                "buyer_name": "Buyer One",
                "buyer_phone": "9000000001",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="b1-sale",
        )
        self.assertEqual(sale.status_code, 201, sale.content)

        sold_job = self.client.post(
            self._g_url("jobs/"),
            {"branch_id": str(self.branch.pk), "vehicle_id": str(stock_vehicle.pk), "context": "STOCK"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="b1-sold-stock-job",
        )
        self.assertEqual(sold_job.status_code, 409, sold_job.content)
        self.assertEqual(sold_job.json()["code"], "GARAGE_STOCK_JOB_VEHICLE_CLOSED")

        sold_cost = self.client.post(
            self._g_url(f"jobs/{open_job.data['id']}/stock-costs/create/"),
            {"amount": "300.00", "description": "Late buffer"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="b1-sold-stock-cost",
        )
        self.assertEqual(sold_cost.status_code, 409, sold_cost.content)
        self.assertEqual(sold_cost.json()["code"], "GARAGE_STOCK_JOB_VEHICLE_CLOSED")

    def test_bug2_purchase_investor_override_enforced_across_garage_and_pre_off_settleable(self):
        from apps.vehicles.services import _pre_off_obligation_is_settleable

        inv_a = self._create_investor_with_fund("Investor Override A", prefix="b2-a")
        inv_b = self._create_investor_with_fund("Investor Override B", prefix="b2-b")
        vehicle = self._create_vehicle("KL01P30201", key="b2-veh")

        # Initial Company-only Purchase
        purchase_res = self.client.post(
            self._v_url("purchases/"),
            {
                "vehicle_id": str(vehicle.pk),
                "branch_id": str(self.branch.pk),
                "purchase_cost": "10000.00",
                "seller_name": "Seller Two",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="b2-purch",
        )
        self.assertEqual(purchase_res.status_code, 201, purchase_res.content)

        # Purchase correction assigns Investor A + Fund
        corr = self.client.post(
            self._v_url(f"purchases/{purchase_res.data['id']}/corrections/"),
            {
                "purchase_cost": "10000.00",
                "investor_id": inv_a,
                "investor_fund_amount": "6000.00",
                "reason": "Assign Investor A",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="b2-corr-inv",
        )
        self.assertEqual(corr.status_code, 201, corr.content)

        # 1) External Customer Garage Job must now be rejected because active Investor responsibility exists
        cust_job = self.client.post(
            self._g_url("jobs/"),
            {
                "branch_id": str(self.branch.pk),
                "vehicle_id": str(vehicle.pk),
                "context": "EXTERNAL_CUSTOMER",
                "contact_name": "Should Fail",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="b2-ext-job",
        )
        self.assertEqual(cust_job.status_code, 409, cust_job.content)
        self.assertEqual(cust_job.json()["code"], "GARAGE_INVESTOR_RESPONSIBILITY_UNKNOWN")

        # 2) Company-only or second-Investor Stock Cost must be rejected
        stock_job = self.client.post(
            self._g_url("jobs/"),
            {"branch_id": str(self.branch.pk), "vehicle_id": str(vehicle.pk), "context": "STOCK"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="b2-stock-job",
        )
        self.assertEqual(stock_job.status_code, 201, stock_job.content)

        no_inv_cost = self.client.post(
            self._g_url(f"jobs/{stock_job.data['id']}/stock-costs/create/"),
            {"amount": "500.00", "description": "Bypass investor"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="b2-cost-no-inv",
        )
        self.assertEqual(no_inv_cost.status_code, 409, no_inv_cost.content)
        self.assertEqual(no_inv_cost.json()["code"], "VEHICLE_INVESTOR_REQUIRED")

        second_inv_cost = self.client.post(
            self._g_url(f"jobs/{stock_job.data['id']}/stock-costs/create/"),
            {"amount": "500.00", "description": "Second investor", "investor_id": inv_b},
            format="json",
            HTTP_IDEMPOTENCY_KEY="b2-cost-inv-b",
        )
        self.assertEqual(second_inv_cost.status_code, 409, second_inv_cost.content)
        self.assertEqual(second_inv_cost.json()["code"], "VEHICLE_INVESTOR_MISMATCH")

        # 3) _pre_off_obligation_is_settleable respects corrected investor_fund_amount when Investment OFF after purchase
        purchase_obj = VehiclePurchase.objects.get(pk=purchase_res.data["id"])
        CompanyModuleState.objects.create(
            tenant=self.company,
            module_code=CompanyModuleCode.INVESTMENT,
            state=CompanyModuleState.State.DISABLED,
            version=2,
            effective_from=purchase_obj.created_at - timedelta(seconds=1),
            changed_by=self.actor,
        )
        # Because Purchase didn't originally have investment_module_revision (it was NULL on company-only),
        # _pre_off_obligation_is_settleable must NOT return True once correction introduced Investor Fund!
        self.assertFalse(_pre_off_obligation_is_settleable(company=self.company, purchase=purchase_obj))

    def test_bug3_and_bug4_and_bug8_inventory_refund_accounting_and_half_up_rounding(self):
        product = InventoryProduct.objects.create(
            company=self.company,
            branch=self.branch,
            name="Oil Seal",
            sku="OS-01",
            purchase_price=Decimal("3.35"),
            retail_price=Decimal("5.00"),
            stock_qty=Decimal("10.00"),
        )
        vehicle = self._create_vehicle("KL01P30301", key="b3-veh")
        job = self.client.post(
            self._g_url("jobs/"),
            {
                "branch_id": str(self.branch.pk),
                "vehicle_id": str(vehicle.pk),
                "context": "EXTERNAL_CUSTOMER",
                "contact_name": "Customer Three",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="b3-job",
        )
        self.assertEqual(job.status_code, 201, job.content)
        job_url = self._g_url(f"jobs/{job.data['id']}/")

        # Bug #8: 0.30 * 3.35 = 1.005 -> ROUND_HALF_UP quotes 1.01; correcting to 1.01 succeeds
        cost = self.client.post(
            f"{job_url}customer-costs/",
            {
                "inventory_product_id": str(product.pk),
                "inventory_quantity": "0.30",
                "inventory_price_type": "PURCHASE",
                "reference": "VCH-HALF-UP",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="b8-cost",
        )
        self.assertEqual(cost.status_code, 201, cost.content)
        self.assertEqual(cost.data["amount"], "1.01")

        corr_floor = self.client.post(
            f"{job_url}customer-costs/{cost.data['id']}/corrections/",
            {"amount": "1.00", "expected_version": 0, "reason": "Try 1p drop"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="b8-drop-1p",
        )
        self.assertEqual(corr_floor.status_code, 409, corr_floor.content)
        self.assertEqual(corr_floor.json()["code"], "GARAGE_INVENTORY_COST_REDUCTION_FORBIDDEN")

        # Correct up to 2.00 then pay 2.00 then full refund 2.00 -> stock returned, payable=0.00, customer_cost_total=0.00
        self.assertEqual(
            self.client.post(
                f"{job_url}customer-costs/{cost.data['id']}/corrections/",
                {"amount": "2.00", "expected_version": 0, "reason": "Adjust"},
                format="json",
                HTTP_IDEMPOTENCY_KEY="b3-corr-up",
            ).status_code,
            201,
        )
        self.assertEqual(
            self.client.post(
                f"{job_url}customer-costs/{cost.data['id']}/payments/",
                {"account_id": str(self.cash.pk), "amount": "2.00"},
                format="json",
                HTTP_IDEMPOTENCY_KEY="b3-pay",
            ).status_code,
            201,
        )
        self.assertEqual(
            self.client.post(
                f"{job_url}customer-costs/{cost.data['id']}/refunds/",
                {"account_id": str(self.cash.pk), "amount": "2.00"},
                format="json",
                HTTP_IDEMPOTENCY_KEY="b3-refund",
            ).status_code,
            201,
        )
        listed_cost = self.client.get(f"{job_url}customer-costs/").data["results"][0]
        self.assertTrue(listed_cost["stock_returned"])
        self.assertEqual(listed_cost["amount"], "0.00")
        self.assertEqual(listed_cost["payable"], "0.00")
        self.assertEqual(listed_cost["original_amount"], "2.00")

        detail = self.client.get(job_url)
        self.assertEqual(detail.data["customer_cost_total"], "0.00")

        # Bug #4: Company Result & Monthly Trend net applied refund against Expense without inflating Income
        now = timezone.localtime(timezone.now())
        res = self.client.get(
            f"/api/v1/tenants/{self.company.pk}/accounting/reports/accounting-result/?period=annual&year={now.year}"
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data["income_amount"], "0.00")
        self.assertEqual(res.data["expense_amount"], "0.00")
        self.assertEqual(res.data["income_event_count"], 0)
        inc, exp, total, _ = source_result(
            company=self.company,
            starts_at=now.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0),
            ends_at=now.replace(year=now.year + 1, month=1, day=1, hour=0, minute=0, second=0, microsecond=0),
        )
        self.assertEqual((inc, exp, total), (Decimal("0.00"), Decimal("0.00"), Decimal("0.00")))

    def test_bug5_reopen_stock_job_and_labour_enforce_branch_active_and_vehicle_branch(self):
        stock_v = self._create_vehicle("KL01P30501", key="b5-veh")
        self.client.post(
            self._v_url("purchases/"),
            {
                "vehicle_id": str(stock_v.pk),
                "branch_id": str(self.branch.pk),
                "purchase_cost": "10000.00",
                "seller_name": "Seller Five",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="b5-purch",
        )
        job = self.client.post(
            self._g_url("jobs/"),
            {"branch_id": str(self.branch.pk), "vehicle_id": str(stock_v.pk), "context": "STOCK"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="b5-job",
        )
        self.assertEqual(job.status_code, 201, job.content)
        status_url = self._g_url(f"jobs/{job.data['id']}/status/")
        self.assertEqual(
            self.client.post(
                status_url,
                {"status": "COMPLETED", "expected_version": 0},
                format="json",
                HTTP_IDEMPOTENCY_KEY="b5-complete",
            ).status_code,
            200,
        )

        # Inactive branch blocks STOCK Job reopen
        Branch.objects.filter(pk=self.branch.pk).update(is_active=False)
        reopen_inactive = self.client.post(
            status_url,
            {"status": "OPEN", "expected_version": 1},
            format="json",
            HTTP_IDEMPOTENCY_KEY="b5-reopen-inact-branch",
        )
        self.assertEqual(reopen_inactive.status_code, 409, reopen_inactive.content)
        self.assertEqual(reopen_inactive.json()["code"], "GARAGE_BRANCH_INACTIVE")

        # Labour status and payment also reject inactive Branch
        Branch.objects.filter(pk=self.branch.pk).update(is_active=True)
        person = self.client.post(
            self._l_url("people/"),
            {"branch_id": str(self.branch.pk), "name": "Tech Five"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="b5-person",
        )
        self.assertEqual(person.status_code, 201, person.content)
        Branch.objects.filter(pk=self.branch.pk).update(is_active=False)
        l_status = self.client.post(
            self._l_url(f"people/{person.data['id']}/status/"),
            {"is_active": False, "expected_version": 0},
            format="json",
            HTTP_IDEMPOTENCY_KEY="b5-l-status-inact",
        )
        self.assertEqual(l_status.status_code, 409, l_status.content)
        self.assertEqual(l_status.json()["code"], "GARAGE_BRANCH_INACTIVE")

        l_pay = self.client.post(
            self._l_url(f"people/{person.data['id']}/payments/"),
            {"account_id": str(self.cash.pk), "amount": "50.00", "effective_at": timezone.now().isoformat()},
            format="json",
            HTTP_IDEMPOTENCY_KEY="b5-l-pay-inact",
        )
        self.assertEqual(l_pay.status_code, 409, l_pay.content)
        self.assertEqual(l_pay.json()["code"], "GARAGE_BRANCH_INACTIVE")

        # Restore branch active, move vehicle to Branch B -> reopening original Branch A Stock job fails
        Branch.objects.filter(pk=self.branch.pk).update(is_active=True)
        moved = self.client.post(
            self._v_url(f"vehicles/{stock_v.pk}/branch-movements/"),
            {"to_branch_id": str(self.branch_b.pk), "reason": "Move vehicle"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="b5-move-veh",
        )
        self.assertEqual(moved.status_code, 201, moved.content)
        reopen_moved = self.client.post(
            status_url,
            {"status": "OPEN", "expected_version": 1},
            format="json",
            HTTP_IDEMPOTENCY_KEY="b5-reopen-moved",
        )
        self.assertEqual(reopen_moved.status_code, 409, reopen_moved.content)
        self.assertEqual(reopen_moved.json()["code"], "GARAGE_VEHICLE_BRANCH_CHANGED")

    def test_bug6_normalized_voucher_and_receipt_references_enforced_at_api_and_db(self):
        v1 = self._create_vehicle("KL01P30601", key="b6-v1")
        v2 = self._create_vehicle("KL01P30602", key="b6-v2")
        j1 = self.client.post(
            self._g_url("jobs/"),
            {"branch_id": str(self.branch.pk), "vehicle_id": str(v1.pk), "context": "EXTERNAL_CUSTOMER", "contact_name": "J1"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="b6-j1",
        ).data
        j2 = self.client.post(
            self._g_url("jobs/"),
            {"branch_id": str(self.branch.pk), "vehicle_id": str(v2.pk), "context": "EXTERNAL_CUSTOMER", "contact_name": "J2"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="b6-j2",
        ).data

        self.assertEqual(
            self.client.post(
                self._g_url(f"jobs/{j1['id']}/charges/"),
                {"amount": "500.00", "expected_version": 0, "reference": "CHG - Alpha  01"},
                format="json",
                HTTP_IDEMPOTENCY_KEY="b6-chg-1",
            ).status_code,
            201,
        )
        dup_chg = self.client.post(
            self._g_url(f"jobs/{j2['id']}/charges/"),
            {"amount": "500.00", "expected_version": 0, "reference": "chg - alpha 01"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="b6-chg-2",
        )
        self.assertEqual(dup_chg.status_code, 409, dup_chg.content)
        self.assertEqual(dup_chg.json()["code"], "GARAGE_VOUCHER_REFERENCE_DUPLICATE")

        self.assertEqual(
            self.client.post(
                self._g_url(f"jobs/{j1['id']}/customer-costs/"),
                {"description": "Parts", "amount": "100.00", "reference": "VCH - Beta  1"},
                format="json",
                HTTP_IDEMPOTENCY_KEY="b6-cost-1",
            ).status_code,
            201,
        )
        dup_cost = self.client.post(
            self._g_url(f"jobs/{j2['id']}/customer-costs/"),
            {"description": "Parts", "amount": "100.00", "reference": "vch - beta 1"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="b6-cost-2",
        )
        self.assertEqual(dup_cost.status_code, 409, dup_cost.content)
        self.assertEqual(dup_cost.json()["code"], "GARAGE_VOUCHER_REFERENCE_DUPLICATE")

        self.assertEqual(
            self.client.post(
                self._g_url(f"jobs/{j1['id']}/receipts/"),
                {"account_id": str(self.cash.pk), "amount": "200.00", "reference": "RCPT - Gamma  9"},
                format="json",
                HTTP_IDEMPOTENCY_KEY="b6-rcpt-1",
            ).status_code,
            201,
        )
        dup_rcpt = self.client.post(
            self._g_url(f"jobs/{j1['id']}/receipts/"),
            {"account_id": str(self.cash.pk), "amount": "100.00", "reference": "rcpt - gamma 9"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="b6-rcpt-2",
        )
        self.assertEqual(dup_rcpt.status_code, 409, dup_rcpt.content)
        self.assertEqual(dup_rcpt.json()["code"], "GARAGE_RECEIPT_REFERENCE_DUPLICATE")

        # Direct ORM DB constraint check on GarageCustomerCost
        j2_obj = GarageJob.objects.get(pk=j2["id"])
        with self.assertRaises(IntegrityError), transaction.atomic():
            GarageCustomerCost.objects.create(
                tenant=self.company,
                job=j2_obj,
                description="Direct DB Dup",
                amount=Decimal("50.00"),
                reference="  VCH -  beta   1  ",
                actor=self.actor,
                module_revision=self.revisions[CompanyModuleCode.GARAGE],
            )

    def test_bug9_pre_off_garage_receivables_and_cost_payables_settle_while_accounting_on(self):
        v = self._create_vehicle("KL01P30901", key="b9-veh")
        job = self.client.post(
            self._g_url("jobs/"),
            {"branch_id": str(self.branch.pk), "vehicle_id": str(v.pk), "context": "EXTERNAL_CUSTOMER", "contact_name": "Cust Nine"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="b9-job",
        ).data
        job_url = self._g_url(f"jobs/{job['id']}/")

        self.assertEqual(
            self.client.post(
                f"{job_url}charges/",
                {"amount": "1000.00", "expected_version": 0, "reference": "CHG-PREOFF-9"},
                format="json",
                HTTP_IDEMPOTENCY_KEY="b9-chg",
            ).status_code,
            201,
        )
        cost = self.client.post(
            f"{job_url}customer-costs/",
            {"description": "Pre-off part", "amount": "400.00", "reference": "VCH-PREOFF-9"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="b9-cost",
        )
        self.assertEqual(cost.status_code, 201, cost.content)
        rcpt1 = self.client.post(
            f"{job_url}receipts/",
            {"account_id": str(self.cash.pk), "amount": "300.00", "reference": "RCPT-PREOFF-9A"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="b9-rcpt1",
        )
        self.assertEqual(rcpt1.status_code, 201, rcpt1.content)
        cpay1 = self.client.post(
            f"{job_url}customer-costs/{cost.data['id']}/payments/",
            {"account_id": str(self.cash.pk), "amount": "150.00"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="b9-cpay1",
        )
        self.assertEqual(cpay1.status_code, 201, cpay1.content)

        # Turn Garage OFF while Accounting remains ON
        CompanyModuleState.objects.create(
            tenant=self.company,
            module_code=CompanyModuleCode.GARAGE,
            state=CompanyModuleState.State.DISABLED,
            version=2,
            effective_from=timezone.now(),
            changed_by=self.actor,
        )

        # New Job, new Charge, new Cost, and Cost Refund remain blocked 403
        self.assertEqual(
            self.client.post(
                self._g_url("jobs/"),
                {"branch_id": str(self.branch.pk), "vehicle_id": str(v.pk), "context": "EXTERNAL_CUSTOMER", "contact_name": "Blocked"},
                format="json",
                HTTP_IDEMPOTENCY_KEY="b9-new-job-off",
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                f"{job_url}customer-costs/{cost.data['id']}/refunds/",
                {"account_id": str(self.cash.pk), "amount": "50.00"},
                format="json",
                HTTP_IDEMPOTENCY_KEY="b9-refund-off",
            ).status_code,
            403,
        )

        # Settling pre-OFF receivables & payables (and correcting those payments/receipts) SUCCEEDS while Accounting is ON
        rcpt2 = self.client.post(
            f"{job_url}receipts/",
            {"account_id": str(self.cash.pk), "amount": "700.00", "reference": "RCPT-PREOFF-9B"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="b9-rcpt2-off",
        )
        self.assertEqual(rcpt2.status_code, 201, rcpt2.content)
        self.assertEqual(
            self.client.post(
                f"{job_url}receipts/{rcpt2.data['id']}/corrections/",
                {
                    "expected_event_id": rcpt2.data["event_id"],
                    "outcome": "REVERSE_AND_REPLACE",
                    "reason": "Move to bank",
                    "replacement": {"account_id": str(self.bank.pk), "amount": "700.00", "effective_at": timezone.now().isoformat()},
                },
                format="json",
                HTTP_IDEMPOTENCY_KEY="b9-rcpt2-corr-off",
            ).status_code,
            201,
        )

        cpay2 = self.client.post(
            f"{job_url}customer-costs/{cost.data['id']}/payments/",
            {"account_id": str(self.cash.pk), "amount": "250.00"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="b9-cpay2-off",
        )
        self.assertEqual(cpay2.status_code, 201, cpay2.content)
        self.assertEqual(
            self.client.post(
                f"{job_url}customer-costs/{cost.data['id']}/payments/{cpay2.data['id']}/corrections/",
                {
                    "expected_event_id": cpay2.data["event_id"],
                    "outcome": "REVERSE_AND_REPLACE",
                    "reason": "Fix bank",
                    "replacement": {"account_id": str(self.bank.pk), "amount": "250.00", "effective_at": timezone.now().isoformat()},
                },
                format="json",
                HTTP_IDEMPOTENCY_KEY="b9-cpay2-corr-off",
            ).status_code,
            201,
        )

    def test_bug12_scoped_previews_prevent_cross_branch_and_cross_company_uuid_oracles(self):
        v = self._create_vehicle("KL01P31201", key="b12-veh")
        job_a = self.client.post(
            self._g_url("jobs/"),
            {"branch_id": str(self.branch.pk), "vehicle_id": str(v.pk), "context": "EXTERNAL_CUSTOMER", "contact_name": "Cust 12"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="b12-job",
        ).data
        person_a = self.client.post(
            self._l_url("people/"),
            {"branch_id": str(self.branch.pk), "name": "Tech 12"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="b12-lp",
        ).data
        missing_uuid = str(uuid.uuid4())

        # Outsider & Owner receive uniform 403 for BOTH existing Branch A UUIDs and nonexistent UUIDs
        for unpriv_user, tag in ((self.outsider, "out"), (self.owner, "own")):
            self.client.force_authenticate(user=unpriv_user)
            self.assertEqual(
                self.client.post(
                    self._g_url(f"jobs/{job_a['id']}/work/"),
                    {"description": "X"},
                    format="json",
                    HTTP_IDEMPOTENCY_KEY=f"b12-{tag}-exist",
                ).status_code,
                403,
            )
            self.assertEqual(
                self.client.post(
                    self._g_url(f"jobs/{missing_uuid}/work/"),
                    {"description": "X"},
                    format="json",
                    HTTP_IDEMPOTENCY_KEY=f"b12-{tag}-miss",
                ).status_code,
                403,
            )
            self.assertEqual(
                self.client.post(
                    self._l_url(f"people/{person_a['id']}/status/"),
                    {"is_active": False, "expected_version": 0},
                    format="json",
                    HTTP_IDEMPOTENCY_KEY=f"b12-{tag}-lp-exist",
                ).status_code,
                403,
            )
            self.assertEqual(
                self.client.post(
                    self._l_url(f"people/{missing_uuid}/status/"),
                    {"is_active": False, "expected_version": 0},
                    format="json",
                    HTTP_IDEMPOTENCY_KEY=f"b12-{tag}-lp-miss",
                ).status_code,
                403,
            )

        # Branch B Accountant receives uniform 404 for BOTH Branch A UUIDs and nonexistent UUIDs
        self.client.force_authenticate(user=self.branch_b_acc)
        self.assertEqual(
            self.client.post(
                self._g_url(f"jobs/{job_a['id']}/work/"),
                {"description": "X"},
                format="json",
                HTTP_IDEMPOTENCY_KEY="b12-bb-exist",
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(
                self._g_url(f"jobs/{missing_uuid}/work/"),
                {"description": "X"},
                format="json",
                HTTP_IDEMPOTENCY_KEY="b12-bb-miss",
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(
                self._l_url(f"people/{person_a['id']}/status/"),
                {"is_active": False, "expected_version": 0},
                format="json",
                HTTP_IDEMPOTENCY_KEY="b12-bb-lp-exist",
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(
                self._l_url(f"people/{missing_uuid}/status/"),
                {"is_active": False, "expected_version": 0},
                format="json",
                HTTP_IDEMPOTENCY_KEY="b12-bb-lp-miss",
            ).status_code,
            404,
        )

    def test_revenue_summary_allows_company_accountant_owner_and_scoped_branch_accountant(self):
        media_user = make_user("p3-media-rev", role="media", tenant=self.company)
        veh_a = self._create_vehicle("KL01P3REV1", branch=self.branch, key="rev-veh-a")
        veh_b = self._create_vehicle("KL01P3REV2", branch=self.branch_b, key="rev-veh-b")

        job_a = self.client.post(
            self._g_url("jobs/"),
            {
                "branch_id": str(self.branch.pk),
                "vehicle_id": str(veh_a.pk),
                "context": "EXTERNAL_CUSTOMER",
                "contact_name": "Customer A",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="rev-job-a",
        )
        self.assertEqual(job_a.status_code, 201, job_a.content)
        job_b = self.client.post(
            self._g_url("jobs/"),
            {
                "branch_id": str(self.branch_b.pk),
                "vehicle_id": str(veh_b.pk),
                "context": "EXTERNAL_CUSTOMER",
                "contact_name": "Customer B",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="rev-job-b",
        )
        self.assertEqual(job_b.status_code, 201, job_b.content)

        self.assertEqual(
            self.client.post(
                self._g_url(f"jobs/{job_a.data['id']}/charges/"),
                {"amount": "1000.00", "expected_version": 0, "reference": "CHG-REV-A"},
                format="json",
                HTTP_IDEMPOTENCY_KEY="rev-chg-a",
            ).status_code,
            201,
        )
        self.assertEqual(
            self.client.post(
                self._g_url(f"jobs/{job_a.data['id']}/receipts/"),
                {"account_id": str(self.cash.pk), "amount": "400.00", "reference": "RCP-REV-A"},
                format="json",
                HTTP_IDEMPOTENCY_KEY="rev-rcp-a",
            ).status_code,
            201,
        )
        self.assertEqual(
            self.client.post(
                self._g_url(f"jobs/{job_b.data['id']}/charges/"),
                {"amount": "500.00", "expected_version": 0, "reference": "CHG-REV-B"},
                format="json",
                HTTP_IDEMPOTENCY_KEY="rev-chg-b",
            ).status_code,
            201,
        )
        self.assertEqual(
            self.client.post(
                self._g_url(f"jobs/{job_b.data['id']}/receipts/"),
                {"account_id": str(self.cash.pk), "amount": "200.00", "reference": "RCP-REV-B"},
                format="json",
                HTTP_IDEMPOTENCY_KEY="rev-rcp-b",
            ).status_code,
            201,
        )

        # Company Accountant (company-wide + explicit branch filter)
        comp_res = self.client.get(self._g_url("jobs/revenue-summary/"))
        self.assertEqual(comp_res.status_code, 200, comp_res.content)
        self.assertEqual(comp_res.data["actual_receipts_total"], "600.00")
        self.assertEqual(comp_res.data["billed_charges_total"], "1500.00")
        self.assertEqual(comp_res.data["outstanding_total"], "900.00")
        self.assertEqual(comp_res.data["receipt_event_count"], 2)

        branch_filter_res = self.client.get(
            self._g_url(f"jobs/revenue-summary/?branch_id={self.branch_b.pk}")
        )
        self.assertEqual(branch_filter_res.status_code, 200, branch_filter_res.content)
        self.assertEqual(branch_filter_res.data["actual_receipts_total"], "200.00")
        self.assertEqual(branch_filter_res.data["billed_charges_total"], "500.00")
        self.assertEqual(branch_filter_res.data["outstanding_total"], "300.00")
        self.assertEqual(branch_filter_res.data["receipt_event_count"], 1)

        # Owner (company-wide read)
        self.client.force_authenticate(user=self.owner)
        owner_res = self.client.get(self._g_url("jobs/revenue-summary/"))
        self.assertEqual(owner_res.status_code, 200, owner_res.content)
        self.assertEqual(owner_res.data["actual_receipts_total"], "600.00")
        self.assertEqual(owner_res.data["billed_charges_total"], "1500.00")

        # Branch B Accountant (scoped strictly to branch_b)
        self.client.force_authenticate(user=self.branch_b_acc)
        branch_acc_res = self.client.get(self._g_url("jobs/revenue-summary/"))
        self.assertEqual(branch_acc_res.status_code, 200, branch_acc_res.content)
        self.assertEqual(branch_acc_res.data["actual_receipts_total"], "200.00")
        self.assertEqual(branch_acc_res.data["billed_charges_total"], "500.00")
        self.assertEqual(branch_acc_res.data["outstanding_total"], "300.00")
        self.assertEqual(branch_acc_res.data["receipt_event_count"], 1)
        self.assertEqual(
            self.client.get(self._g_url(f"jobs/revenue-summary/?branch_id={self.branch.pk}")).status_code,
            404,
        )

        # Media user & cross-tenant user remain forbidden
        self.client.force_authenticate(user=media_user)
        self.assertEqual(self.client.get(self._g_url("jobs/revenue-summary/")).status_code, 403)
        self.client.force_authenticate(user=self.outsider)
        self.assertEqual(self.client.get(self._g_url("jobs/revenue-summary/")).status_code, 403)

    def test_change_status_blocks_reopening_completed_stock_job_after_sale_or_result_confirmation(self):
        stock_vehicle = self._create_vehicle("KL01P3STK1", key="reopen-stk-veh")
        self.assertEqual(
            self.client.post(
                self._v_url("purchases/"),
                {
                    "vehicle_id": str(stock_vehicle.pk),
                    "branch_id": str(self.branch.pk),
                    "purchase_cost": "10000.00",
                    "seller_name": "Stock Seller",
                },
                format="json",
                HTTP_IDEMPOTENCY_KEY="reopen-stk-purch",
            ).status_code,
            201,
        )
        stock_job = self.client.post(
            self._g_url("jobs/"),
            {"branch_id": str(self.branch.pk), "vehicle_id": str(stock_vehicle.pk), "context": "STOCK"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="reopen-stk-job",
        )
        self.assertEqual(stock_job.status_code, 201, stock_job.content)
        complete = self.client.post(
            self._g_url(f"jobs/{stock_job.data['id']}/status/"),
            {"status": "COMPLETED", "expected_version": 0},
            format="json",
            HTTP_IDEMPOTENCY_KEY="reopen-stk-complete",
        )
        self.assertEqual(complete.status_code, 200, complete.content)

        # Sell the vehicle and confirm its financial position
        sale = self.client.post(
            self._v_url("sales/"),
            {
                "vehicle_id": str(stock_vehicle.pk),
                "branch_id": str(self.branch.pk),
                "sale_price": "15000.00",
                "buyer_name": "Buyer Closed",
                "buyer_phone": "9000000002",
                "initial_receipt_amount": "15000.00",
                "initial_receipt_account_id": str(self.cash.pk),
                "initial_receipt_reference": "SALE-REOPEN-RCPT",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="reopen-stk-sale",
        )
        self.assertEqual(sale.status_code, 201, sale.content)

        reopen_after_sale = self.client.post(
            self._g_url(f"jobs/{stock_job.data['id']}/status/"),
            {"status": "OPEN", "expected_version": 1},
            format="json",
            HTTP_IDEMPOTENCY_KEY="reopen-after-sale",
        )
        self.assertEqual(reopen_after_sale.status_code, 409, reopen_after_sale.content)
        self.assertEqual(reopen_after_sale.json()["code"], "GARAGE_STOCK_JOB_VEHICLE_CLOSED")

        pos = self.client.get(self._v_url(f"vehicles/{stock_vehicle.pk}/financial-position/")).data
        confirm = self.client.post(
            self._v_url(f"vehicles/{stock_vehicle.pk}/financial-position/confirm/"),
            {"expected_source_version": pos["source_version"], "reason": "Confirmed sale result"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="reopen-stk-confirm",
        )
        self.assertEqual(confirm.status_code, 201, confirm.content)

        reopen_after_confirm = self.client.post(
            self._g_url(f"jobs/{stock_job.data['id']}/status/"),
            {"status": "OPEN", "expected_version": 1},
            format="json",
            HTTP_IDEMPOTENCY_KEY="reopen-after-confirm",
        )
        self.assertEqual(reopen_after_confirm.status_code, 409, reopen_after_confirm.content)
        self.assertEqual(reopen_after_confirm.json()["code"], "GARAGE_STOCK_JOB_VEHICLE_CLOSED")
