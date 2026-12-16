from decimal import Decimal
from uuid import uuid4

from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import CompanyRoleGrant
from apps.accounts.tests.test_users import make_user
from apps.accounting.models import AccountMovement, AccountingAccount, AccountingCategory, AccountingEvent
from apps.garage.models import GarageJob
from apps.garage.tests.test_integrity import GarageIntegrityTests
from apps.inventory.models import InventoryProduct, StockBatch
from apps.tenants.models import BranchAssignment, CompanyModuleState


class CompanyGaragePoolSummaryTests(GarageIntegrityTests):
    def setUp(self):
        super().setUp()
        membership = self.actor.tenant_memberships.get(tenant=self.company)
        BranchAssignment.objects.create(membership=membership, branch=self.branch, assigned_by=self.actor)
        for code in ("accounting", "vehicle_management"):
            if not CompanyModuleState.objects.filter(tenant=self.company, module_code=code).exists():
                CompanyModuleState.objects.create(
                    tenant=self.company, module_code=code, state="enabled", version=1,
                    effective_from=timezone.now(), changed_by=self.actor,
                )
        self.client = APIClient()
        self.client.force_authenticate(user=self.actor)
        self.summary_url = f"/api/v1/tenants/{self.company.pk}/garage/company-pool-summary/"
        self.jobs_url = f"/api/v1/tenants/{self.company.pk}/garage/jobs/"

    def test_company_pool_summary_returns_company_and_garage_metrics_without_investor_pool(self):
        account = AccountingAccount.objects.create(
            tenant=self.company, account_type="BANK", label="Main Bank", created_by=self.actor,
        )
        acct_rev = CompanyModuleState.objects.filter(tenant=self.company, module_code="accounting").latest("version")
        opening = AccountingEvent.objects.create(
            tenant=self.company, branch=None, event_type=AccountingEvent.EventType.OPENING_BALANCE,
            amount=Decimal("1000.00"), actor=self.actor, module_revision=acct_rev,
            description="Opening", source_reference="OPEN-1", effective_at=timezone.now(),
        )
        AccountMovement.objects.create(
            tenant=self.company, account=account, event=opening, delta=Decimal("1000.00"),
        )
        exp_cat = AccountingCategory.objects.create(
            tenant=self.company, kind=AccountingCategory.Kind.EXPENSE, label="Rent", created_by=self.actor,
        )
        AccountingEvent.objects.create(
            tenant=self.company, branch=self.branch, event_type=AccountingEvent.EventType.EXPENSE,
            category=exp_cat, amount=Decimal("150.00"), actor=self.actor, module_revision=acct_rev,
            description="Shop rent", source_reference="EXP-1", effective_at=timezone.now(),
        )

        # Inventory FIFO stock
        product = InventoryProduct.objects.create(
            company=self.company, branch=self.branch, name="Oil Filter", unit="pcs",
            purchase_price=Decimal("40.00"), retail_price=Decimal("80.00"),
            stock_qty=Decimal("5.00"),
        )
        StockBatch.objects.create(
            company=self.company, branch=self.branch, product=product,
            unit_purchase_price=Decimal("40.00"), unit_retail_price=Decimal("80.00"),
            initial_qty=Decimal("5.00"), remaining_qty=Decimal("5.00"),
        )

        # Customer job with charge, receipt, and direct cost
        job = self.job()
        charge_res = self.client.post(
            f"{self.jobs_url}{job.pk}/charges/",
            {"amount": "500.00", "expected_version": 0, "reason": "Service", "reference": "CHG-1"},
            format="json", HTTP_IDEMPOTENCY_KEY=str(uuid4()),
        )
        self.assertEqual(charge_res.status_code, 201, charge_res.content)
        receipt_res = self.client.post(
            f"{self.jobs_url}{job.pk}/receipts/",
            {"account_id": str(account.pk), "amount": "300.00", "reference": "RCP-1"},
            format="json", HTTP_IDEMPOTENCY_KEY=str(uuid4()),
        )
        self.assertEqual(receipt_res.status_code, 201, receipt_res.content)
        cost_res = self.client.post(
            f"{self.jobs_url}{job.pk}/customer-costs/",
            {"description": "Parts", "amount": "120.00", "reference": "COST-1"},
            format="json", HTTP_IDEMPOTENCY_KEY=str(uuid4()),
        )
        self.assertEqual(cost_res.status_code, 201, cost_res.content)

        res = self.client.get(self.summary_url)
        self.assertEqual(res.status_code, 200, res.content)
        expected_keys = {
            "company_id",
            "branch_id",
            "running_capital_contributed",
            "running_capital_recovered",
            "running_capital_outstanding",
            "total_company_capital_deployed",
            "investor_overdraft_outstanding",
            "customer_vehicle_count",
            "open_customer_jobs",
            "completed_customer_jobs",
            "garage_billed_total",
            "garage_received_total",
            "garage_outstanding_total",
            "garage_direct_costs_total",
            "labour_paid_total",
            "company_expenses_total",
            "recognized_income",
            "recognized_expense",
            "net_accounting_result",
            "inventory_fifo_value",
            "cash_bank_balance",
        }
        self.assertEqual(set(res.data.keys()), expected_keys)
        self.assertEqual(res.data["customer_vehicle_count"], 1)
        self.assertEqual(res.data["open_customer_jobs"], 1)
        self.assertEqual(res.data["completed_customer_jobs"], 0)
        self.assertEqual(res.data["garage_billed_total"], "500.00")
        self.assertEqual(res.data["garage_received_total"], "300.00")
        self.assertEqual(res.data["garage_outstanding_total"], "200.00")
        self.assertEqual(res.data["garage_direct_costs_total"], "120.00")
        self.assertEqual(res.data["company_expenses_total"], "150.00")
        self.assertEqual(res.data["recognized_income"], "300.00")
        self.assertEqual(res.data["recognized_expense"], "150.00")
        self.assertEqual(res.data["net_accounting_result"], "150.00")
        self.assertEqual(res.data["inventory_fifo_value"], "200.00")
        self.assertEqual(res.data["cash_bank_balance"], "1300.00")
        for forbidden in ("credit_total", "investor_share_total", "investor_profit_payable", "interim_due_total"):
            self.assertNotIn(forbidden, res.data)

        # Branch filter sets cash_bank_balance to None (company-wide accounts are not branch-scoped)
        branch_res = self.client.get(f"{self.summary_url}?branch_id={self.branch.pk}")
        self.assertEqual(branch_res.status_code, 200, branch_res.content)
        self.assertIsNone(branch_res.data["cash_bank_balance"])
        self.assertEqual(branch_res.data["garage_billed_total"], "500.00")

        # Cross-company branch returns 404
        foreign = self.client.get(f"{self.summary_url}?branch_id={self.other_branch.pk}")
        self.assertEqual(foreign.status_code, 404)

        # Investor user is denied
        inv_user = make_user("garage-pool-inv", role="investor", tenant=self.company)
        self.client.force_authenticate(user=inv_user)
        denied = self.client.get(self.summary_url)
        self.assertEqual(denied.status_code, 403)
