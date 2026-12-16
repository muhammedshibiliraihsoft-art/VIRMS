"""Regression tests for VIRMS Wave 4 Audit fixes (W4-F01 through W4-F04)."""

from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounting.models import AccountingAccount, AccountingCategory, AccountingEvent
from apps.garage.models import (
    GarageCustomerCost,
    GarageCustomerCostCorrection,
    GarageCustomerCostPayment,
    GarageCustomerCostPaymentCorrection,
    GarageJob,
)
from apps.garage.tests.test_integrity import GarageIntegrityTests
from apps.inventory.models import InventoryProduct, StockBatch, StockMovement, StockMovementBatchAllocation
from apps.tenants.models import BranchAssignment, CompanyModuleState
from apps.vehicles.models import Vehicle


class Wave4AuditFixesTests(GarageIntegrityTests):
    def setUp(self):
        super().setUp()
        membership = self.actor.tenant_memberships.get(tenant=self.company)
        BranchAssignment.objects.create(membership=membership, branch=self.branch, assigned_by=self.actor)
        for code in ("accounting", "vehicle_management", "investment"):
            if not CompanyModuleState.objects.filter(tenant=self.company, module_code=code).exists():
                CompanyModuleState.objects.create(
                    tenant=self.company,
                    module_code=code,
                    state="enabled",
                    version=1,
                    effective_from=timezone.now(),
                    changed_by=self.actor,
                )
        self.acct_rev = CompanyModuleState.objects.filter(
            tenant=self.company, module_code="accounting"
        ).latest("version")
        self.cash = AccountingAccount.objects.create(
            tenant=self.company, account_type="CASH", label="Wave 4 Till", created_by=self.actor
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.actor)
        self.jobs_url = f"/api/v1/tenants/{self.company.pk}/garage/jobs/"
        self.vm_url = f"/api/v1/tenants/{self.company.pk}/vehicle-management/"

    def _create_multi_batch_product(self, name="Multi-Batch Part"):
        t0 = timezone.now() - timedelta(days=5)
        product = InventoryProduct.objects.create(
            company=self.company,
            branch=self.branch,
            name=name,
            unit="pcs",
            purchase_price=Decimal("100.00"),
            retail_price=Decimal("150.00"),
            stock_qty=Decimal("8.00"),
        )
        b1 = StockBatch.objects.create(
            company=self.company,
            branch=self.branch,
            product=product,
            initial_qty=Decimal("1.00"),
            remaining_qty=Decimal("1.00"),
            unit_purchase_price=Decimal("100.00"),
            unit_retail_price=Decimal("150.00"),
            received_at=t0,
        )
        b2 = StockBatch.objects.create(
            company=self.company,
            branch=self.branch,
            product=product,
            initial_qty=Decimal("2.00"),
            remaining_qty=Decimal("2.00"),
            unit_purchase_price=Decimal("101.00"),
            unit_retail_price=Decimal("150.00"),
            received_at=t0 + timedelta(hours=1),
        )
        b3 = StockBatch.objects.create(
            company=self.company,
            branch=self.branch,
            product=product,
            initial_qty=Decimal("5.00"),
            remaining_qty=Decimal("5.00"),
            unit_purchase_price=Decimal("110.00"),
            unit_retail_price=Decimal("150.00"),
            received_at=t0 + timedelta(hours=2),
        )
        return product, (b1, b2, b3)

    def test_w4_f01_multi_batch_fifo_rounding_allows_metadata_edits_and_blocks_underflow_in_garage_and_vehicles(self):
        # 1*100.00 + 2*101.00 = 302.00 -> weighted avg 100.67 -> 3*100.67 = 302.01 (must not deadlock edits!)
        product, _ = self._create_multi_batch_product("F01 Multi-Batch")
        cat_g = AccountingCategory.objects.create(
            tenant=self.company,
            kind=AccountingCategory.Kind.GARAGE_COST,
            label="F01 Garage Cat",
            created_by=self.actor,
        )
        job = self.job()
        cost = self.client.post(
            f"{self.jobs_url}{job.pk}/customer-costs/",
            {
                "description": "Original desc",
                "reference": "F01-G-1",
                "inventory_product_id": str(product.pk),
                "inventory_quantity": "3.00",
                "inventory_price_type": "PURCHASE",
                "fitting_charge": "0.00",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="w4f01-g-create",
        )
        self.assertEqual(cost.status_code, 201, cost.content)
        self.assertEqual(cost.data["amount"], "302.00")
        self.assertEqual(cost.data["inventory_unit_price"], "100.67")
        self.assertEqual(cost.data["inventory_purchase_total"], "302.00")

        # Description & category-only edit on GarageCustomerCost must succeed (was deadlocked on 302.00 < 302.01)
        edit_meta = self.client.post(
            f"{self.jobs_url}{job.pk}/customer-costs/{cost.data['id']}/corrections/",
            {
                "expected_version": 0,
                "description": "Updated garage desc",
                "category_id": str(cat_g.pk),
                "reason": "Metadata correction",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="w4f01-g-meta",
        )
        self.assertEqual(edit_meta.status_code, 201, edit_meta.content)
        self.assertEqual(edit_meta.data["description"], "Updated garage desc")
        self.assertEqual(edit_meta.data["amount"], "302.00")

        # Genuine downward reduction below 302.00 still rejected
        down_g = self.client.post(
            f"{self.jobs_url}{job.pk}/customer-costs/{cost.data['id']}/corrections/",
            {"expected_version": 1, "amount": "301.99", "reason": "Underflow attempt"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="w4f01-g-down",
        )
        self.assertEqual(down_g.status_code, 409, down_g.content)
        self.assertEqual(down_g.json()["code"], "GARAGE_INVENTORY_COST_REDUCTION_FORBIDDEN")

        # Now test VehicleExpense on multi-batch 3*100.67 vs 302.00
        product2, _ = self._create_multi_batch_product("F01 Multi-Batch Veh")
        purch = self.client.post(
            f"{self.vm_url}purchases/",
            {
                "vehicle_id": str(self.vehicle.pk),
                "branch_id": str(self.branch.pk),
                "purchase_cost": "50000.00",
                "seller_name": "Seller F01",
                "running_capital_amount": "50000.00",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="w4f01-v-purch",
        )
        self.assertEqual(purch.status_code, 201, purch.content)
        cat_v = AccountingCategory.objects.create(
            tenant=self.company,
            kind=AccountingCategory.Kind.VEHICLE_EXPENSE,
            label="F01 Veh Cat",
            created_by=self.actor,
        )
        vexp = self.client.post(
            f"{self.vm_url}vehicles/{self.vehicle.pk}/expenses/",
            {
                "description": "Veh multi-batch part",
                "inventory_product_id": str(product2.pk),
                "inventory_quantity": "3.00",
                "inventory_price_type": "PURCHASE",
                "fitting_charge": "0.00",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="w4f01-v-create",
        )
        self.assertEqual(vexp.status_code, 201, vexp.content)
        self.assertEqual(vexp.data["amount"], "302.00")
        self.assertEqual(vexp.data["inventory_purchase_total"], "302.00")

        v_meta = self.client.post(
            f"{self.vm_url}expenses/{vexp.data['id']}/corrections/",
            {
                "description": "Updated veh desc",
                "category_id": str(cat_v.pk),
                "reason": "Fix label",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="w4f01-v-meta",
        )
        self.assertEqual(v_meta.status_code, 201, v_meta.content)
        self.assertEqual(v_meta.data["description"], "Updated veh desc")

        v_down = self.client.post(
            f"{self.vm_url}expenses/{vexp.data['id']}/corrections/",
            {"amount": "301.99", "reason": "Underflow attempt"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="w4f01-v-down",
        )
        self.assertEqual(v_down.status_code, 409, v_down.content)
        self.assertEqual(v_down.json()["code"], "VEHICLE_INVENTORY_EXPENSE_REDUCTION_FORBIDDEN")

    def test_w4_f02_restore_stock_preserves_original_fifo_batches_and_exact_valuation(self):
        product, (b1, b2, b3) = self._create_multi_batch_product("F02 Restore Multi")
        # Initial FIFO value = 1*100 + 2*101 + 5*110 = 852.00; purchase_price = 100.00
        job = self.job()
        cost = self.client.post(
            f"{self.jobs_url}{job.pk}/customer-costs/",
            {
                "description": "FIFO multi consume",
                "reference": "F02-1",
                "inventory_product_id": str(product.pk),
                "inventory_quantity": "3.00",
                "inventory_price_type": "PURCHASE",
                "fitting_charge": "0.00",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="w4f02-create",
        )
        self.assertEqual(cost.status_code, 201, cost.content)
        out_mov = StockMovement.objects.get(
            garage_cost_id=cost.data["id"], movement_type=StockMovement.MovementType.GARAGE_OUT
        )
        self.assertEqual(
            StockMovementBatchAllocation.objects.filter(movement=out_mov).count(),
            2,
        )
        b1.refresh_from_db()
        b2.refresh_from_db()
        b3.refresh_from_db()
        product.refresh_from_db()
        self.assertEqual(b1.remaining_qty, Decimal("0.00"))
        self.assertEqual(b2.remaining_qty, Decimal("0.00"))
        self.assertEqual(b3.remaining_qty, Decimal("5.00"))
        self.assertEqual(product.purchase_price, Decimal("110.00"))

        # Cancel unpaid cost -> must restore B1 (1 @ 100) and B2 (2 @ 101) directly, ahead of B3 (5 @ 110)
        cancel = self.client.post(
            f"{self.jobs_url}{job.pk}/customer-costs/{cost.data['id']}/cancel/",
            {"reason": "Wrong part fitted"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="w4f02-cancel",
        )
        self.assertEqual(cancel.status_code, 200, cancel.content)
        b1.refresh_from_db()
        b2.refresh_from_db()
        b3.refresh_from_db()
        product.refresh_from_db()
        self.assertEqual(b1.remaining_qty, Decimal("1.00"))
        self.assertEqual(b2.remaining_qty, Decimal("2.00"))
        self.assertEqual(b3.remaining_qty, Decimal("5.00"))
        self.assertEqual(StockBatch.objects.filter(product=product).count(), 3)
        self.assertEqual(product.stock_qty, Decimal("8.00"))
        self.assertEqual(product.purchase_price, Decimal("100.00"))

        # Total FIFO value across batches equals exact pre-consumption valuation (852.00, no +-0.01 drift)
        fifo_val = sum(
            batch.remaining_qty * batch.unit_purchase_price
            for batch in StockBatch.objects.filter(product=product, remaining_qty__gt=0)
        )
        self.assertEqual(fifo_val, Decimal("852.00"))

    def test_w4_f03_postgres_triggers_block_cost_mutations_after_return_in(self):
        product, _ = self._create_multi_batch_product("F03 SQL Guard")
        job = self.job()
        cost_res = self.client.post(
            f"{self.jobs_url}{job.pk}/customer-costs/",
            {
                "description": "Paid part to refund",
                "reference": "F03-COST-1",
                "inventory_product_id": str(product.pk),
                "inventory_quantity": "1.00",
                "inventory_price_type": "PURCHASE",
                "fitting_charge": "0.00",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="w4f03-cost",
        )
        self.assertEqual(cost_res.status_code, 201, cost_res.content)
        cost = GarageCustomerCost.objects.get(pk=cost_res.data["id"])

        pay_res = self.client.post(
            f"{self.jobs_url}{job.pk}/customer-costs/{cost.pk}/payments/",
            {"account_id": str(self.cash.pk), "amount": "100.00", "effective_at": timezone.now().isoformat()},
            format="json",
            HTTP_IDEMPOTENCY_KEY="w4f03-pay",
        )
        self.assertEqual(pay_res.status_code, 201, pay_res.content)
        payment = GarageCustomerCostPayment.objects.get(pk=pay_res.data["id"])

        # Full refund triggers RETURN_IN StockMovement without GarageCustomerCostCancellation
        ref_res = self.client.post(
            f"{self.jobs_url}{job.pk}/customer-costs/{cost.pk}/refunds/",
            {"account_id": str(self.cash.pk), "amount": "100.00", "effective_at": timezone.now().isoformat()},
            format="json",
            HTTP_IDEMPOTENCY_KEY="w4f03-ref",
        )
        self.assertEqual(ref_res.status_code, 201, ref_res.content)
        self.assertTrue(
            StockMovement.objects.filter(garage_cost=cost, movement_type=StockMovement.MovementType.RETURN_IN).exists()
        )

        # Direct SQL / ORM inserts bypassing Python services must fail at PostgreSQL trigger level!
        with self.assertRaises(IntegrityError) as cost_corr_ctx, transaction.atomic():
            GarageCustomerCostCorrection.objects.create(
                cost=cost,
                version=1,
                amount=Decimal("120.00"),
                reason="SQL bypass cost correction",
                actor=self.actor,
                module_revision=self.revision,
            )
        self.assertIn("Stock-returned garage customer cost cannot be corrected", str(cost_corr_ctx.exception))

        with self.assertRaises(IntegrityError) as pay_ctx, transaction.atomic():
            ev = AccountingEvent.objects.create(
                tenant=self.company,
                branch=self.branch,
                event_type=AccountingEvent.EventType.GARAGE_COST_PAYMENT,
                amount=Decimal("10.00"),
                actor=self.actor,
                module_revision=self.acct_rev,
                description="SQL bypass payment",
                source_reference=f"BYPASS-{uuid4().hex[:6]}",
                effective_at=timezone.now(),
            )
            GarageCustomerCostPayment.objects.create(
                cost=cost,
                event=ev,
                actor=self.actor,
                module_revision=self.revision,
            )
        self.assertIn("Garage cost payment scope is invalid", str(pay_ctx.exception))

        with self.assertRaises(IntegrityError) as pay_corr_ctx, transaction.atomic():
            rev_ev = AccountingEvent.objects.create(
                tenant=self.company,
                branch=self.branch,
                event_type=AccountingEvent.EventType.GARAGE_COST_PAYMENT,
                amount=payment.event.amount,
                actor=self.actor,
                module_revision=self.acct_rev,
                description=payment.event.description,
                source_reference=payment.event.source_reference,
                effective_at=payment.event.effective_at,
                effect_sign=-1,
                reversal_of=payment.event,
                correction_reason="SQL bypass payment correction",
            )
            GarageCustomerCostPaymentCorrection.objects.create(
                payment=payment,
                version=1,
                previous_event=payment.event,
                reversal_event=rev_ev,
                reason="SQL bypass payment correction",
                actor=self.actor,
                module_revision=self.revision,
            )
        self.assertIn("Stock-returned garage customer cost cannot have payment corrections", str(pay_corr_ctx.exception))

    def test_w4_f04_unsold_company_funded_stock_vehicle_blocks_external_customer_job_until_sold_and_handed_over(self):
        veh_res = self.client.post(
            f"{self.vm_url}vehicles/",
            {
                "registration": "KL11W4F04",
                "model": "Polo",
                "branch_id": str(self.branch.pk),
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="w4f04-veh",
        )
        self.assertEqual(veh_res.status_code, 201, veh_res.content)
        company_veh = Vehicle.objects.get(pk=veh_res.data["id"])
        purch = self.client.post(
            f"{self.vm_url}purchases/",
            {
                "vehicle_id": str(company_veh.pk),
                "branch_id": str(self.branch.pk),
                "purchase_cost": "25000.00",
                "seller_name": "Company Stock Seller",
                "running_capital_amount": "25000.00",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="w4f04-purch",
        )
        self.assertEqual(purch.status_code, 201, purch.content)

        # Unsold 100%-Company-funded Stock Vehicle must reject EXTERNAL_CUSTOMER job
        blocked_ext = self.client.post(
            self.jobs_url,
            {
                "branch_id": str(self.branch.pk),
                "vehicle_id": str(company_veh.pk),
                "context": GarageJob.Context.EXTERNAL_CUSTOMER,
                "contact_name": "Should Be Blocked",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="w4f04-ext-unsold",
        )
        self.assertEqual(blocked_ext.status_code, 409, blocked_ext.content)
        self.assertEqual(blocked_ext.json()["code"], "GARAGE_UNSOLD_STOCK_VEHICLE_REQUIRES_STOCK_JOB")

        # STOCK job succeeds cleanly
        stock_job = self.client.post(
            self.jobs_url,
            {
                "branch_id": str(self.branch.pk),
                "vehicle_id": str(company_veh.pk),
                "context": GarageJob.Context.STOCK,
                "contact_name": "Workshop Tech",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="w4f04-stock-ok",
        )
        self.assertEqual(stock_job.status_code, 201, stock_job.content)
        close_stock = self.client.post(
            f"{self.jobs_url}{stock_job.data['id']}/status/",
            {"status": "COMPLETED", "expected_version": 0},
            format="json",
            HTTP_IDEMPOTENCY_KEY="w4f04-stock-close",
        )
        self.assertEqual(close_stock.status_code, 200, close_stock.content)

        # Sale without handover (is_handed_over=False) must still reject EXTERNAL_CUSTOMER
        sale = self.client.post(
            f"{self.vm_url}sales/",
            {
                "vehicle_id": str(company_veh.pk),
                "branch_id": str(self.branch.pk),
                "sale_price": "30000.00",
                "buyer_name": "Buyer F04",
                "buyer_phone": "+919876543210",
                "is_handed_over": False,
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="w4f04-sale",
        )
        self.assertEqual(sale.status_code, 201, sale.content)

        blocked_pre_handover = self.client.post(
            self.jobs_url,
            {
                "branch_id": str(self.branch.pk),
                "vehicle_id": str(company_veh.pk),
                "context": GarageJob.Context.EXTERNAL_CUSTOMER,
                "contact_name": "Pre-handover Customer",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="w4f04-ext-pre-hv",
        )
        self.assertEqual(blocked_pre_handover.status_code, 409, blocked_pre_handover.content)
        self.assertEqual(blocked_pre_handover.json()["code"], "GARAGE_UNSOLD_STOCK_VEHICLE_REQUIRES_STOCK_JOB")

        # Handover vehicle -> now sold & handed over returning customer service EXTERNAL_CUSTOMER succeeds
        hv = self.client.post(
            f"{self.vm_url}sales/{sale.data['id']}/handover/",
            {"handover_at": timezone.now().isoformat(), "note": "Delivered"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="w4f04-hv",
        )
        self.assertEqual(hv.status_code, 201, hv.content)

        allowed_ext = self.client.post(
            self.jobs_url,
            {
                "branch_id": str(self.branch.pk),
                "vehicle_id": str(company_veh.pk),
                "context": GarageJob.Context.EXTERNAL_CUSTOMER,
                "contact_name": "Returning Owner",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="w4f04-ext-ok",
        )
        self.assertEqual(allowed_ext.status_code, 201, allowed_ext.content)
