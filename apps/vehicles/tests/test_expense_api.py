from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from rest_framework.test import APIClient
from django.test import TransactionTestCase

from apps.accounts.audit import record_event
from apps.accounts.models import AccountSecurityEvent, CompanyRoleGrant
from apps.accounts.tests.test_users import make_user
from apps.accounting.models import (
    AccountMovement,
    AccountingAccount,
    AccountingApplication,
    AccountingCategory,
    AccountingEvent,
    AccountingSourceLink,
)
from apps.investment.models import InvestorFundUse, InvestorFundUseAllocation
from apps.tenants.models import Branch, BranchAssignment, CompanyModuleState, Tenant
from apps.vehicles.models import (
    Vehicle,
    VehicleExpense,
    VehicleExpenseCorrection,
    VehicleExpensePayment,
    VehicleExpenseRefund,
    VehiclePurchase,
)


class VehicleExpenseApiTests(TransactionTestCase):
    def setUp(self):
        self.company = Tenant.objects.create(name="Expense Co", slug="p5-expense-co")
        self.other_company = Tenant.objects.create(name="Other Expense Co", slug="p5-expense-other")
        self.branch = Branch.objects.create(tenant=self.company, name="Central")
        self.other_branch = Branch.objects.create(tenant=self.company, name="West")
        self.foreign_branch = Branch.objects.create(tenant=self.other_company, name="Foreign")
        self.company_accountant = make_user(
            "p5-expense-company-accountant", role="accountant", tenant=self.company
        )
        self.branch_accountant = make_user("p5-expense-branch-accountant", tenant=self.company)
        membership = self.branch_accountant.tenant_memberships.get(tenant=self.company)
        CompanyRoleGrant.objects.create(
            membership=membership,
            role=CompanyRoleGrant.Role.ACCOUNTANT,
            branch=self.branch,
            assigned_by=self.branch_accountant,
        )
        BranchAssignment.objects.create(
            membership=membership,
            branch=self.branch,
            assigned_by=self.branch_accountant,
        )
        self.add_revision("vehicle_management", 1)
        self.add_revision("accounting", 1)
        self.add_revision("investment", 1)
        self.vm_revision = CompanyModuleState.objects.get(tenant=self.company, module_code="vehicle_management")
        self.cash = AccountingAccount.objects.create(
            tenant=self.company,
            account_type=AccountingAccount.AccountType.CASH,
            label="Till",
            created_by=self.company_accountant,
        )
        self.bank = AccountingAccount.objects.create(
            tenant=self.company,
            account_type=AccountingAccount.AccountType.BANK,
            label="Bank",
            created_by=self.company_accountant,
        )
        self.client = APIClient()
        self.vehicle = self.create_vehicle(self.branch, "KL 11 P 5050", "expense-test-vehicle")
        with transaction.atomic():
            purchase = VehiclePurchase.objects.create(
                tenant=self.company,
                vehicle=self.vehicle,
                branch=self.branch,
                purchase_cost=Decimal("50000.00"),
                seller_name="Test Seller",
                seller_phone="9000000000",
                purchased_at=timezone.now(),
                investor_fund_amount=Decimal("0.00"),
                running_capital_amount=Decimal("50000.00"),
                actor=self.company_accountant,
                vehicle_module_revision=self.vm_revision,
            )
            record_event(
                action="vehicle.purchase.create",
                actor=self.company_accountant,
                subject=self.company_accountant,
                company=self.company,
                branch=self.branch,
                resource=purchase,
                metadata={
                    "purchase_id": str(purchase.pk),
                    "vehicle_id": str(self.vehicle.pk),
                    "purchase_cost": str(purchase.purchase_cost),
                    "investor_fund_amount": str(purchase.investor_fund_amount),
                    "running_capital_amount": str(purchase.running_capital_amount),
                },
            )

    def add_revision(self, code, version, state=CompanyModuleState.State.ENABLED):
        return CompanyModuleState.objects.create(
            tenant=self.company,
            module_code=code,
            state=state,
            version=version,
            effective_from=timezone.now(),
            changed_by=self.company_accountant,
        )

    def path(self, suffix):
        return f"/api/v1/tenants/{self.company.pk}/vehicle-management/{suffix}"

    def post(self, suffix, body, key, user=None):
        self.client.force_authenticate(user=user or self.company_accountant)
        return self.client.post(
            self.path(suffix), body, format="json", HTTP_IDEMPOTENCY_KEY=key
        )

    def create_vehicle(self, branch, registration, key):
        response = self.post(
            "vehicles/",
            {"registration": registration, "model": "Hatchback", "branch_id": str(branch.pk)},
            key,
        )
        self.assertEqual(response.status_code, 201, response.content)
        return Vehicle.objects.get(pk=response.data["id"])

    def expense_body(self, **overrides):
        body = {
            "amount": "5000.00",
            "description": "Brake repair",
            "investor_id": None,
            "investor_fund_amount": "0.00",
            "running_capital_amount": "5000.00",
        }
        body.update(overrides)
        return body

    def create_expense(self, *, user=None, vehicle=None, **overrides):
        vehicle = vehicle or self.vehicle
        return self.post(
            f"vehicles/{vehicle.pk}/expenses/",
            self.expense_body(**overrides),
            f"expense-create-{VehicleExpense.objects.count()}-{vehicle.pk}",
            user,
        )

    def create_investor_with_credit(self, amount="10000.00"):
        self.client.force_authenticate(user=self.company_accountant)
        investor_response = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/investment/investors/",
            {"name": "Ayaan"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="expense-investor-create",
        )
        self.assertEqual(investor_response.status_code, 201, investor_response.content)
        credit_response = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/investment/fund/credits/",
            {
                "investor_id": investor_response.data["id"],
                "branch_id": str(self.branch.pk),
                "account_id": str(self.cash.pk),
                "amount": amount,
                "reference": "EXPENSE-FUND-001",
                "effective_at": (timezone.now() - timedelta(minutes=2)).isoformat(),
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="expense-investor-credit",
        )
        self.assertEqual(credit_response.status_code, 201, credit_response.content)
        return investor_response.data["id"]

    def test_running_capital_total_covers_all_pages_and_latest_correction(self):
        ids = []
        for index in range(21):
            result = self.create_expense(amount="100.00", running_capital_amount="100.00", description=f"Expense {index}", effective_at=(timezone.now() - timedelta(minutes=1)).isoformat())
            self.assertEqual(result.status_code, 201, result.content)
            ids.append(result.data["id"])
        correction = self.post(
            f"expenses/{ids[-1]}/corrections/",
            {"amount": "150.00", "reason": "Corrected bill"}, "expense-total-correction",
        )
        self.assertEqual(correction.status_code, 201, correction.content)
        self.client.force_authenticate(user=self.company_accountant)
        first = self.client.get(self.path(f"vehicles/{self.vehicle.pk}/expenses/?page=1"))
        second = self.client.get(self.path(f"vehicles/{self.vehicle.pk}/expenses/?page=2"))
        self.assertEqual(first.status_code, 200, first.content)
        self.assertEqual(second.status_code, 200, second.content)
        self.assertEqual(len(first.data["results"]), 20)
        self.assertEqual(len(second.data["results"]), 1)
        self.assertEqual(first.data["running_capital_total"], "2150.00")
        self.assertEqual(second.data["running_capital_total"], "2150.00")

    def test_branch_accountant_can_add_company_only_vehicle_cost_without_accounting_movement(self):
        result = self.create_expense(user=self.branch_accountant)
        self.assertEqual(result.status_code, 201, result.content)
        self.assertEqual(result.data["amount"], "5000.00")
        self.assertEqual(result.data["payable"], "5000.00")
        self.assertEqual(result.data["running_capital_amount"], "5000.00")
        self.assertFalse(AccountingEvent.objects.exists())

    def test_investor_linked_expense_uses_fifo_and_only_company_accountant_can_create(self):
        investor_id = self.create_investor_with_credit("3000.00")
        payload = {
            "amount": "5000.00",
            "description": "Brake repair",
            "investor_id": investor_id,
        }
        denied = self.post(
            f"vehicles/{self.vehicle.pk}/expenses/",
            payload,
            "expense-fund-denied",
            self.branch_accountant,
        )
        self.assertEqual(denied.status_code, 403, denied.content)
        self.assertFalse(VehicleExpense.objects.exists())

        created = self.post(
            f"vehicles/{self.vehicle.pk}/expenses/",
            payload,
            "expense-fund-first",
        )
        self.assertEqual(created.status_code, 201, created.content)
        # Under 0067 (negative Investor Fund overdraft allowed for Vehicles), all 5000.00 uses Investor Fund.
        self.assertEqual(created.data["investor_fund_amount"], "5000.00")
        self.assertEqual(created.data["running_capital_amount"], "0.00")
        bypass = self.post(
            f"vehicles/{self.vehicle.pk}/expenses/",
            {"amount": "100.00", "description": "Must retain Investor"},
            "expense-fund-bypass", self.branch_accountant,
        )
        self.assertEqual(bypass.status_code, 409, bypass.content)
        use = InvestorFundUse.objects.get(expense_id=created.data["id"])
        self.assertEqual(use.amount, Decimal("5000.00"))
        self.assertEqual(
            InvestorFundUseAllocation.objects.filter(fund_use=use).aggregate(total=Sum("amount"))["total"],
            Decimal("5000.00"),
        )

        no_fund_left = self.post(
            f"vehicles/{self.vehicle.pk}/expenses/",
            {**payload, "amount": "1000.00", "description": "Further repair"},
            "expense-fund-exhausted",
        )
        self.assertEqual(no_fund_left.status_code, 201, no_fund_left.content)
        self.assertEqual(no_fund_left.data["investor_fund_amount"], "1000.00")
        self.assertEqual(no_fund_left.data["running_capital_amount"], "0.00")
        self.assertEqual(no_fund_left.data["investor_id"], investor_id)
        self.assertFalse(AccountingEvent.objects.filter(event_type__in=("INCOME", "EXPENSE")).exists())

    def test_branch_expense_correction_cannot_increase_pooled_fund_allocation(self):
        investor_id = self.create_investor_with_credit("5000.00")
        expense = self.post(
            f"vehicles/{self.vehicle.pk}/expenses/",
            {"amount": "1000.00", "description": "Investor repair", "investor_id": investor_id},
            "branch-expense-correction-source",
        )
        self.assertEqual(expense.status_code, 201, expense.content)
        reduced = self.post(
            f"expenses/{expense.data['id']}/corrections/",
            {"amount": "500.00", "reason": "Corrected bill"},
            "branch-expense-correction-reduce-fund",
            self.branch_accountant,
        )
        self.assertEqual(reduced.status_code, 201, reduced.content)
        self.assertEqual(reduced.data["investor_fund_amount"], "500.00")
        correction_count = VehicleExpenseCorrection.objects.filter(expense_id=expense.data["id"]).count()

        denied = self.post(
            f"expenses/{expense.data['id']}/corrections/",
            {"amount": "750.00", "reason": "Additional work"},
            "branch-expense-correction-add-fund",
            self.branch_accountant,
        )
        self.assertEqual(denied.status_code, 403, denied.content)
        self.assertEqual(VehicleExpenseCorrection.objects.filter(expense_id=expense.data["id"]).count(), correction_count)
        allowed = self.post(
            f"expenses/{expense.data['id']}/corrections/",
            {"amount": "750.00", "reason": "Additional work"},
            "company-expense-correction-add-fund",
            self.company_accountant,
        )
        self.assertEqual(allowed.status_code, 201, allowed.content)
        self.assertEqual(allowed.data["investor_fund_amount"], "750.00")

    def test_expense_rejects_stale_client_funding_split(self):
        investor_id = self.create_investor_with_credit("3000.00")
        result = self.post(
            f"vehicles/{self.vehicle.pk}/expenses/",
            {
                "amount": "5000.00",
                "description": "Brake repair",
                "investor_id": investor_id,
                "investor_fund_amount": "2000.00",
                "running_capital_amount": "3000.00",
            },
            "expense-fund-stale-split",
        )
        self.assertEqual(result.status_code, 409, result.content)
        self.assertFalse(VehicleExpense.objects.exists())

    def test_company_only_expense_can_be_saved_when_investment_module_is_not_configured(self):
        self.add_revision("investment", 2, CompanyModuleState.State.DISABLED)
        result = self.create_expense(user=self.branch_accountant)
        self.assertEqual(result.status_code, 201, result.content)

    def test_payment_is_typed_once_reference_unique_and_amount_is_capped(self):
        expense = self.create_expense()
        self.assertEqual(expense.status_code, 201, expense.content)
        suffix = f"expenses/{expense.data['id']}/installments/"
        body = {
            "account_id": str(self.cash.pk),
            "amount": "2000.00",
            "reference": "  VOUCHER-001  ",
        }
        first = self.post(suffix, body, "expense-payment-one", self.branch_accountant)
        self.assertEqual(first.status_code, 201, first.content)
        self.assertEqual(first.data["payable"], "3000.00")
        payment = VehicleExpensePayment.objects.get(pk=first.data["payment_id"])
        self.assertEqual(payment.reference, "VOUCHER-001")
        event = AccountingEvent.objects.get(pk=first.data["accounting_event_id"])
        self.assertEqual(event.event_type, "VEHICLE_PAYMENT")
        self.assertEqual(AccountMovement.objects.filter(event=event).count(), 1)
        self.assertEqual(AccountMovement.objects.get(event=event).delta, Decimal("-2000.00"))
        self.assertEqual(AccountingSourceLink.objects.get(event=event).vehicle_expense_payment_id, payment.pk)

        duplicate = self.post(
            suffix,
            {**body, "amount": "100.00", "reference": "voucher-001"},
            "expense-payment-duplicate",
            self.branch_accountant,
        )
        self.assertEqual(duplicate.status_code, 409, duplicate.content)
        too_much = self.post(
            suffix,
            {**body, "amount": "3000.01", "reference": "VOUCHER-002"},
            "expense-payment-overpay",
            self.branch_accountant,
        )
        self.assertEqual(too_much.status_code, 409, too_much.content)
        self.assertEqual(VehicleExpensePayment.objects.count(), 1)
        self.assertEqual(AccountingEvent.objects.count(), 1)

    def test_refund_excess_creates_separate_income_and_one_actual_cash_receipt(self):
        expense = self.create_expense()
        payment = self.post(
            f"expenses/{expense.data['id']}/installments/",
            {"account_id": str(self.cash.pk), "amount": "2000.00", "reference": "PAY-EXP-1"},
            "expense-refund-setup-payment",
            self.branch_accountant,
        )
        self.assertEqual(payment.status_code, 201, payment.content)
        category = AccountingCategory.objects.create(
            tenant=self.company,
            kind=AccountingCategory.Kind.INCOME,
            label="Workshop refund income",
            created_by=self.company_accountant,
        )

        body = {
            "account_id": str(self.bank.pk),
            "amount": "2500.00",
            "excess_income_category_id": str(category.pk),
            "excess_income_description": "Accountant classified workshop excess",
        }
        receipt = self.post(
            f"expenses/{expense.data['id']}/refunds/",
            body,
            "expense-refund-one",
            self.company_accountant,
        )
        self.assertEqual(receipt.status_code, 201, receipt.content)
        self.assertEqual(receipt.data["applied_amount"], "2000.00")
        self.assertEqual(receipt.data["excess_income_amount"], "500.00")

        refund = VehicleExpenseRefund.objects.get(pk=receipt.data["refund_id"])
        cash_event = AccountingEvent.objects.get(pk=receipt.data["accounting_event_id"])
        income = AccountingEvent.objects.get(pk=receipt.data["excess_income_event_id"])
        self.assertEqual(cash_event.event_type, "VEHICLE_REFUND_IN")
        self.assertEqual(AccountMovement.objects.filter(event=cash_event).count(), 1)
        self.assertEqual(AccountMovement.objects.get(event=cash_event).delta, Decimal("2500.00"))
        self.assertEqual(income.event_type, AccountingEvent.EventType.INCOME)
        self.assertEqual(income.amount, Decimal("500.00"))
        self.assertEqual(income.category_id, category.pk)
        self.assertEqual(income.description, "Accountant classified workshop excess")
        self.assertEqual(AccountingEvent.objects.filter(event_type="INCOME").count(), 1)
        self.assertFalse(AccountMovement.objects.filter(event=income).exists())
        audit = AccountSecurityEvent.objects.get(action="vehicle.expense.refund")
        self.assertEqual(audit.metadata["excess_income_event_id"], str(income.pk))
        self.assertEqual(
            AccountingSourceLink.objects.get(event=cash_event).vehicle_expense_refund_id,
            refund.pk,
        )
        application = AccountingApplication.objects.get(source_event=cash_event, target_event=income)
        self.assertEqual(application.amount, Decimal("500.00"))
        self.assertEqual(application.effect_sign, 1)

        replay = self.post(
            f"expenses/{expense.data['id']}/refunds/",
            body,
            "expense-refund-one",
            self.company_accountant,
        )
        self.assertEqual(replay.status_code, 201, replay.content)
        self.assertEqual(replay.data["refund_id"], receipt.data["refund_id"])
        self.assertEqual(VehicleExpenseRefund.objects.count(), 1)
        self.assertEqual(AccountingEvent.objects.filter(event_type="INCOME").count(), 1)
        self.assertEqual(AccountMovement.objects.filter(event=cash_event).count(), 1)

    def test_excess_refund_requires_explicit_income_classification_and_rolls_back(self):
        expense = self.create_expense()
        pay = self.post(
            f"expenses/{expense.data['id']}/installments/",
            {"account_id": str(self.cash.pk), "amount": "50.00", "reference": "PAY-EXP-EXCESS-ROLLBACK"},
            "expense-refund-needs-class-pay",
            self.branch_accountant,
        )
        self.assertEqual(pay.status_code, 201, pay.content)
        result = self.post(
            f"expenses/{expense.data['id']}/refunds/",
            {"account_id": str(self.bank.pk), "amount": "100.00"},
            "expense-refund-needs-classification",
            self.branch_accountant,
        )
        self.assertEqual(result.status_code, 400, result.content)
        self.assertFalse(VehicleExpenseRefund.objects.exists())
        self.assertEqual(AccountingEvent.objects.count(), 1)
        self.assertEqual(AccountMovement.objects.count(), 1)

    def test_refund_requires_investment_only_when_investor_involved(self):
        # 1) 100% Company-funded paid expense refund succeeds when Investment is OFF
        company_expense = self.create_expense()
        pay_co = self.post(
            f"expenses/{company_expense.data['id']}/installments/",
            {"account_id": str(self.cash.pk), "amount": "100.00", "reference": "PAY-CO-REF"},
            "expense-refund-co-pay",
        )
        self.assertEqual(pay_co.status_code, 201, pay_co.content)

        # 2) Inventory-linked Investor-funded full expense refund (which releases Fund) is blocked when Investment is OFF
        from apps.inventory.models import InventoryProduct

        product = InventoryProduct.objects.create(
            company=self.company,
            branch=self.branch,
            name="Clutch Plate",
            sku="CP-REF-1",
            purchase_price=Decimal("1000.00"),
            retail_price=Decimal("1400.00"),
            default_fitting_charge=Decimal("0.00"),
            stock_qty=Decimal("5.00"),
        )
        investor_id = self.create_investor_with_credit("5000.00")
        inv_expense = self.post(
            f"vehicles/{self.vehicle.pk}/expenses/",
            {
                "description": "Investor inventory expense",
                "inventory_product_id": str(product.pk),
                "inventory_quantity": "1.00",
                "inventory_price_type": "PURCHASE",
                "fitting_charge": "0.00",
                "investor_id": investor_id,
            },
            "expense-refund-inv-create",
        )
        self.assertEqual(inv_expense.status_code, 201, inv_expense.content)
        pay_inv = self.post(
            f"expenses/{inv_expense.data['id']}/installments/",
            {"account_id": str(self.cash.pk), "amount": "1000.00", "reference": "PAY-INV-REF"},
            "expense-refund-inv-pay",
        )
        self.assertEqual(pay_inv.status_code, 201, pay_inv.content)

        self.add_revision("investment", 2, CompanyModuleState.State.DISABLED)
        inv_refund = self.post(
            f"expenses/{inv_expense.data['id']}/refunds/",
            {"account_id": str(self.bank.pk), "amount": "1000.00"},
            "expense-refund-investment-off",
        )
        self.assertEqual(inv_refund.status_code, 403, inv_refund.content)

        co_refund = self.post(
            f"expenses/{company_expense.data['id']}/refunds/",
            {"account_id": str(self.bank.pk), "amount": "100.00"},
            "expense-refund-company-only-investment-off",
        )
        self.assertEqual(co_refund.status_code, 201, co_refund.content)
        self.assertEqual(VehicleExpenseRefund.objects.count(), 1)

    def test_inventory_purchase_and_retail_auto_price_and_refund_restoration(self):
        from apps.inventory.models import InventoryProduct, StockMovement

        product = InventoryProduct.objects.create(
            company=self.company,
            branch=self.branch,
            name="Power Steering Rack",
            sku="PSR-1",
            purchase_price=Decimal("1000.00"),
            retail_price=Decimal("1500.00"),
            default_fitting_charge=Decimal("250.00"),
            stock_qty=Decimal("5.00"),
        )
        # 1) PURCHASE price with fitting_charge=0
        r1 = self.post(
            f"vehicles/{self.vehicle.pk}/expenses/",
            {
                "description": "Steering rack purchase",
                "inventory_product_id": str(product.pk),
                "inventory_quantity": "2.00",
                "inventory_price_type": "PURCHASE",
                "fitting_charge": "0.00",
            },
            "inv-exp-purchase",
        )
        self.assertEqual(r1.status_code, 201, r1.content)
        self.assertEqual(r1.data["amount"], "2000.00")
        self.assertEqual(r1.data["inventory_product_id"], str(product.pk))
        self.assertEqual(r1.data["inventory_unit_price"], "1000.00")
        self.assertEqual(r1.data["fitting_charge"], "0.00")
        product.refresh_from_db()
        self.assertEqual(product.stock_qty, Decimal("3.00"))
        self.assertTrue(
            StockMovement.objects.filter(
                vehicle_expense_id=r1.data["id"],
                movement_type=StockMovement.MovementType.VEHICLE_OUT,
            ).exists()
        )

        # 2) RETAIL price + fitting_charge > 0 + tampered client amount ignored
        r2 = self.post(
            f"vehicles/{self.vehicle.pk}/expenses/",
            {
                "description": "Steering rack retail + fitting",
                "amount": "1.00",
                "inventory_product_id": str(product.pk),
                "inventory_quantity": "1.00",
                "inventory_price_type": "RETAIL",
                "fitting_charge": "250.00",
            },
            "inv-exp-retail",
        )
        self.assertEqual(r2.status_code, 201, r2.content)
        self.assertEqual(r2.data["amount"], "1750.00")
        self.assertEqual(r2.data["inventory_unit_price"], "1500.00")
        self.assertEqual(r2.data["fitting_charge"], "250.00")
        product.refresh_from_db()
        self.assertEqual(product.stock_qty, Decimal("2.00"))

        # 3) Reject insufficient stock, inactive product, negative fitting_charge, cross-branch
        bad_qty = self.post(
            f"vehicles/{self.vehicle.pk}/expenses/",
            {
                "description": "Too many",
                "inventory_product_id": str(product.pk),
                "inventory_quantity": "10.00",
            },
            "inv-exp-too-many",
        )
        self.assertEqual(bad_qty.status_code, 400)

        bad_fit = self.post(
            f"vehicles/{self.vehicle.pk}/expenses/",
            {
                "description": "Neg fit",
                "inventory_product_id": str(product.pk),
                "inventory_quantity": "1.00",
                "fitting_charge": "-5.00",
            },
            "inv-exp-neg-fit",
        )
        self.assertEqual(bad_fit.status_code, 400)

        west_prod = InventoryProduct.objects.create(
            company=self.company,
            branch=self.other_branch,
            name="West Only",
            purchase_price=Decimal("100.00"),
            retail_price=Decimal("200.00"),
            stock_qty=Decimal("5.00"),
        )
        bad_branch = self.post(
            f"vehicles/{self.vehicle.pk}/expenses/",
            {
                "description": "Cross branch",
                "inventory_product_id": str(west_prod.pk),
                "inventory_quantity": "1.00",
            },
            "inv-exp-cross-branch",
        )
        self.assertEqual(bad_branch.status_code, 400)

        # 4) Full payment + full refund restores stock once (idempotent against double-restore)
        pay = self.post(
            f"expenses/{r1.data['id']}/installments/",
            {
                "account_id": str(self.cash.pk),
                "amount": "2000.00",
                "reference": "VEXP-PAY-INV-1",
            },
            "inv-exp-pay-1",
        )
        self.assertEqual(pay.status_code, 201, pay.content)
        ref = self.post(
            f"expenses/{r1.data['id']}/refunds/",
            {"account_id": str(self.cash.pk), "amount": "2000.00"},
            "inv-exp-ref-1",
        )
        self.assertEqual(ref.status_code, 201, ref.content)
        product.refresh_from_db()
        self.assertEqual(product.stock_qty, Decimal("4.00"))
        self.assertEqual(
            StockMovement.objects.filter(
                vehicle_expense_id=r1.data["id"],
                movement_type=StockMovement.MovementType.RETURN_IN,
            ).count(),
            1,
        )
        # Calling restore_stock_for_reversal again is a no-op
        from apps.inventory.services import restore_stock_for_reversal
        from apps.vehicles.models import VehicleExpense

        exp_obj = VehicleExpense.objects.get(pk=r1.data["id"])
        self.assertIsNone(
            restore_stock_for_reversal(
                self.company_accountant,
                product_id=product.pk,
                quantity=exp_obj.inventory_quantity,
                vehicle_expense=exp_obj,
            )
        )
        product.refresh_from_db()
        self.assertEqual(product.stock_qty, Decimal("4.00"))

        # 5) After stock is restored (RETURN_IN), paying or correcting this expense is blocked (409)
        pay_after_return = self.post(
            f"expenses/{r1.data['id']}/installments/",
            {
                "account_id": str(self.cash.pk),
                "amount": "100.00",
                "reference": "VEXP-PAY-AFTER-RETURN",
            },
            "inv-exp-pay-after-return",
        )
        self.assertEqual(pay_after_return.status_code, 409, pay_after_return.content)
        corr_after_return = self.post(
            f"expenses/{r1.data['id']}/corrections/",
            {"amount": "2200.00", "reason": "Attempt correction after return"},
            "inv-exp-corr-after-return",
        )
        self.assertEqual(corr_after_return.status_code, 409, corr_after_return.content)

    def test_vehicle_expense_uses_unified_accounting_category(self):
        self.client.force_authenticate(user=self.company_accountant)
        cat_url = f"/api/v1/tenants/{self.company.pk}/accounting/categories/"
        created = self.client.post(
            cat_url,
            {"kind": AccountingCategory.Kind.VEHICLE_EXPENSE, "label": "Wheel Alignment"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="veh-exp-cat-create-1",
        )
        self.assertEqual(created.status_code, 201, created.content)
        self.assertEqual(created.data["label"], "Wheel Alignment")
        self.assertEqual(created.data["kind"], AccountingCategory.Kind.VEHICLE_EXPENSE)

        listed = self.client.get(cat_url)
        self.assertEqual(listed.status_code, 200, listed.content)
        rows = [(row["kind"], row["label"]) for row in listed.data["results"]]
        self.assertIn((AccountingCategory.Kind.VEHICLE_EXPENSE, "Wheel Alignment"), rows)

        expense = self.post(
            f"vehicles/{self.vehicle.pk}/expenses/",
            {
                "amount": "1250.00",
                "description": "Wheel Alignment",
                "category_id": created.data["id"],
            },
            "exp-with-cat-1",
            user=self.company_accountant,
        )
        self.assertEqual(expense.status_code, 201, expense.content)
        self.assertEqual(expense.data["category_id"], created.data["id"])
        self.assertEqual(expense.data["category_name"], "Wheel Alignment")
        self.assertEqual(expense.data["description"], "Wheel Alignment")

    def test_company_accountant_can_record_explicit_company_only_expense_on_investor_vehicle(self):
        investor_id = self.create_investor_with_credit("5000.00")
        first = self.post(
            f"vehicles/{self.vehicle.pk}/expenses/",
            {"amount": "1000.00", "description": "Investor expense", "investor_id": investor_id},
            "exp-co-override-init",
        )
        self.assertEqual(first.status_code, 201, first.content)

        # Branch Accountant cannot use company_only override on an Investor-backed vehicle.
        branch_denied = self.post(
            f"vehicles/{self.vehicle.pk}/expenses/",
            {"amount": "1500.00", "description": "Lights", "company_only": True},
            "exp-co-override-branch",
            user=self.branch_accountant,
        )
        self.assertEqual(branch_denied.status_code, 403, branch_denied.content)

        # Conflicting investor_id + company_only=True is rejected.
        conflict = self.post(
            f"vehicles/{self.vehicle.pk}/expenses/",
            {"amount": "1500.00", "description": "Lights", "investor_id": investor_id, "company_only": True},
            "exp-co-override-conflict",
        )
        self.assertEqual(conflict.status_code, 400, conflict.content)

        # Company Accountant can explicitly record Company-only Running Capital expense without touching Investor Fund.
        override = self.post(
            f"vehicles/{self.vehicle.pk}/expenses/",
            {"amount": "1500.00", "description": "Lights", "company_only": True},
            "exp-co-override-ok",
        )
        self.assertEqual(override.status_code, 201, override.content)
        self.assertIsNone(override.data["investor_id"])
        self.assertEqual(override.data["investor_fund_amount"], "0.00")
        self.assertEqual(override.data["running_capital_amount"], "1500.00")
        self.assertEqual(InvestorFundUse.objects.filter(expense__vehicle=self.vehicle).count(), 1)

