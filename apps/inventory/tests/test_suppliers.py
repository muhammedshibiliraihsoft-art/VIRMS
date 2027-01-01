from decimal import Decimal

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.tests.test_users import make_user
from apps.inventory.models import Supplier, SupplierLedgerEntry, SupplierLedgerReversal
from apps.tenants.models import Branch, CompanyModuleState, Tenant


class SupplierCreditLedgerTests(TestCase):
    def setUp(self):
        self.company = Tenant.objects.create(name="Supplier Test Co", slug="supplier-test-co")
        self.branch = Branch.objects.create(tenant=self.company, name="Pandikkad")
        self.accountant = make_user("sup-accountant", role="accountant", tenant=self.company)
        CompanyModuleState.objects.create(
            tenant=self.company,
            module_code="inventory",
            state=CompanyModuleState.State.ENABLED,
            version=1,
            effective_from=timezone.now(),
            changed_by=self.accountant,
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.accountant)

    def _create_supplier(self, name="Excellent Auto Parts", key="sup-1"):
        resp = self.client.post(
            "/api/v1/inventory/suppliers/",
            {"company_id": str(self.company.pk), "name": name, "phone": "9876543210"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=key,
        )
        self.assertEqual(resp.status_code, 201, resp.content)
        return resp.data

    def test_create_supplier_and_reject_duplicate_active_name(self):
        sup = self._create_supplier("Excellent Auto Parts", "dup-1")
        self.assertEqual(sup["balance_due"], "0.00")
        dup = self.client.post(
            "/api/v1/inventory/suppliers/",
            {"company_id": str(self.company.pk), "name": "  excellent   auto parts "},
            format="json",
            HTTP_IDEMPOTENCY_KEY="dup-2",
        )
        self.assertEqual(dup.status_code, 409, dup.content)
        self.assertEqual(dup.data["code"], "SUPPLIER_DUPLICATE_NAME")

    def test_credit_purchase_with_partial_payment_and_balance_tracking(self):
        sup = self._create_supplier("Favourite Spares", "fav-1")
        purchase = self.client.post(
            f"/api/v1/inventory/suppliers/{sup['id']}/entries/",
            {
                "company_id": str(self.company.pk),
                "entry_type": "PURCHASE",
                "amount": "5000.00",
                "paid_now_amount": "1000.00",
                "payment_mode": "CASH",
                "reference": "BILL-101",
                "description": "Brake pads & filter",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="fav-bill-1",
        )
        self.assertEqual(purchase.status_code, 201, purchase.content)
        self.assertEqual(purchase.data["supplier"]["total_purchased"], "5000.00")
        self.assertEqual(purchase.data["supplier"]["total_paid"], "1000.00")
        self.assertEqual(purchase.data["supplier"]["balance_due"], "4000.00")
        self.assertIsNotNone(purchase.data["paired_payment"])

        # Replay with same idempotency key does not duplicate
        replay = self.client.post(
            f"/api/v1/inventory/suppliers/{sup['id']}/entries/",
            {
                "company_id": str(self.company.pk),
                "entry_type": "PURCHASE",
                "amount": "5000.00",
                "paid_now_amount": "1000.00",
                "payment_mode": "CASH",
                "reference": "BILL-101",
                "description": "Brake pads & filter",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="fav-bill-1",
        )
        self.assertEqual(replay.status_code, 201, replay.content)
        self.assertEqual(
            SupplierLedgerEntry.objects.filter(supplier_id=sup["id"]).count(), 2
        )

        # Overpayment rejected
        overpay = self.client.post(
            f"/api/v1/inventory/suppliers/{sup['id']}/entries/",
            {
                "company_id": str(self.company.pk),
                "entry_type": "PAYMENT",
                "amount": "4500.00",
                "payment_mode": "UPI",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="fav-overpay",
        )
        self.assertEqual(overpay.status_code, 409, overpay.content)
        self.assertEqual(overpay.data["code"], "SUPPLIER_BALANCE_EXCEEDED")

        # Return reduces balance
        ret = self.client.post(
            f"/api/v1/inventory/suppliers/{sup['id']}/entries/",
            {
                "company_id": str(self.company.pk),
                "entry_type": "RETURN",
                "amount": "500.00",
                "description": "Damaged oil filter",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="fav-return-1",
        )
        self.assertEqual(ret.status_code, 201, ret.content)
        self.assertEqual(ret.data["supplier"]["balance_due"], "3500.00")

        # Full remaining payment settles shop to 0.00
        pay = self.client.post(
            f"/api/v1/inventory/suppliers/{sup['id']}/entries/",
            {
                "company_id": str(self.company.pk),
                "entry_type": "PAYMENT",
                "amount": "3500.00",
                "payment_mode": "BANK",
                "reference": "UTR-991",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="fav-pay-full",
        )
        self.assertEqual(pay.status_code, 201, pay.content)
        self.assertEqual(pay.data["supplier"]["balance_due"], "0.00")

    def test_purchase_reversal_blocked_when_payments_exceed_remaining_balance(self):
        sup = self._create_supplier("Star Motors", "star-1")
        bill = self.client.post(
            f"/api/v1/inventory/suppliers/{sup['id']}/entries/",
            {
                "company_id": str(self.company.pk),
                "entry_type": "PURCHASE",
                "amount": "2000.00",
                "paid_now_amount": "500.00",
                "payment_mode": "CASH",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="star-bill",
        )
        self.assertEqual(bill.status_code, 201, bill.content)
        entry_id = bill.data["entry"]["id"]
        pay_id = bill.data["paired_payment"]["id"]

        blocked = self.client.post(
            f"/api/v1/inventory/suppliers/{sup['id']}/entries/{entry_id}/reverse/",
            {"company_id": str(self.company.pk), "reason": "Wrong bill"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="star-rev-block",
        )
        self.assertEqual(blocked.status_code, 409, blocked.content)
        self.assertEqual(blocked.data["code"], "SUPPLIER_REVERSAL_EXCEEDS_BALANCE")

        rev_pay = self.client.post(
            f"/api/v1/inventory/suppliers/{sup['id']}/entries/{pay_id}/reverse/",
            {"company_id": str(self.company.pk), "reason": "Reverse paired cash"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="star-rev-pay",
        )
        self.assertEqual(rev_pay.status_code, 200, rev_pay.content)
        self.assertEqual(rev_pay.data["supplier"]["balance_due"], "2000.00")

        rev_bill = self.client.post(
            f"/api/v1/inventory/suppliers/{sup['id']}/entries/{entry_id}/reverse/",
            {"company_id": str(self.company.pk), "reason": "Reverse mistaken bill"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="star-rev-bill",
        )
        self.assertEqual(rev_bill.status_code, 200, rev_bill.content)
        self.assertEqual(rev_bill.data["supplier"]["balance_due"], "0.00")
        self.assertEqual(SupplierLedgerReversal.objects.filter(company=self.company).count(), 2)

    def test_stock_in_with_supplier_creates_linked_credit_purchase(self):
        sup = self._create_supplier("Classic Spares", "cls-1")
        prod = self.client.post(
            "/api/v1/inventory/products/",
            {
                "company_id": str(self.company.pk),
                "branch_id": str(self.branch.pk),
                "name": "Oil Filter",
                "purchase_price": "250.00",
                "retail_price": "400.00",
                "opening_stock": "0.00",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="cls-prod",
        )
        self.assertEqual(prod.status_code, 201, prod.content)

        stock_in = self.client.post(
            f"/api/v1/inventory/products/{prod.data['id']}/stock-in/",
            {
                "company_id": str(self.company.pk),
                "quantity": "4.00",
                "purchase_price": "250.00",
                "reference": "PO-77",
                "supplier_id": sup["id"],
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="cls-stock-in",
        )
        self.assertEqual(stock_in.status_code, 201, stock_in.content)
        entries = self.client.get(
            f"/api/v1/inventory/suppliers/{sup['id']}/entries/?company_id={self.company.pk}"
        )
        self.assertEqual(entries.status_code, 200, entries.content)
        self.assertEqual(entries.data["supplier"]["balance_due"], "1000.00")
        self.assertEqual(entries.data["results"][0]["stock_movement_id"], stock_in.data["movement"]["id"])
        self.assertEqual(Decimal(entries.data["results"][0]["amount"]), Decimal("1000.00"))

    def test_product_default_supplier_create_and_update(self):
        sup_a = self._create_supplier("Alpha Auto", "def-sup-a")
        sup_b = self._create_supplier("Beta Spares", "def-sup-b")

        prod = self.client.post(
            "/api/v1/inventory/products/",
            {
                "company_id": str(self.company.pk),
                "branch_id": str(self.branch.pk),
                "name": "Air Filter",
                "purchase_price": "300.00",
                "retail_price": "500.00",
                "opening_stock": "0.00",
                "default_supplier_id": sup_a["id"],
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="def-sup-prod-create",
        )
        self.assertEqual(prod.status_code, 201, prod.content)
        self.assertEqual(prod.data["default_supplier_id"], sup_a["id"])
        self.assertEqual(prod.data["default_supplier_name"], "Alpha Auto")

        prod_id = prod.data["id"]
        updated = self.client.patch(
            f"/api/v1/inventory/products/{prod_id}/",
            {
                "company_id": str(self.company.pk),
                "default_supplier_id": sup_b["id"],
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="def-sup-prod-patch-b",
        )
        self.assertEqual(updated.status_code, 200, updated.content)
        self.assertEqual(updated.data["default_supplier_id"], sup_b["id"])
        self.assertEqual(updated.data["default_supplier_name"], "Beta Spares")

        cleared = self.client.patch(
            f"/api/v1/inventory/products/{prod_id}/",
            {
                "company_id": str(self.company.pk),
                "default_supplier_id": None,
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="def-sup-prod-clear",
        )
        self.assertEqual(cleared.status_code, 200, cleared.content)
        self.assertIsNone(cleared.data["default_supplier_id"])
        self.assertIsNone(cleared.data["default_supplier_name"])

    def test_delete_supplier_unreferenced_vs_referenced(self):
        unused = self._create_supplier("Temp Shop", "del-sup-unused")
        res = self.client.delete(
            f"/api/v1/inventory/suppliers/{unused['id']}/?company_id={self.company.pk}",
            HTTP_IDEMPOTENCY_KEY="del-sup-unused-key",
        )
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data["mode"], "deleted")
        self.assertFalse(Supplier.objects.filter(pk=unused["id"]).exists())

        used = self._create_supplier("Linked Shop", "del-sup-used")
        bill = self.client.post(
            f"/api/v1/inventory/suppliers/{used['id']}/entries/",
            {
                "company_id": str(self.company.pk),
                "entry_type": "PURCHASE",
                "amount": "500.00",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="del-sup-used-bill",
        )
        self.assertEqual(bill.status_code, 201, bill.content)
        res2 = self.client.delete(
            f"/api/v1/inventory/suppliers/{used['id']}/?company_id={self.company.pk}",
            HTTP_IDEMPOTENCY_KEY="del-sup-used-key",
        )
        self.assertEqual(res2.status_code, 200, res2.content)
        self.assertEqual(res2.data["mode"], "deactivated")
        self.assertTrue(Supplier.objects.filter(pk=used["id"], is_active=False).exists())

    def test_delete_product_unreferenced_vs_referenced(self):
        unused = self.client.post(
            "/api/v1/inventory/products/",
            {
                "company_id": str(self.company.pk),
                "branch_id": str(self.branch.pk),
                "name": "Temp Part",
                "purchase_price": "100.00",
                "retail_price": "150.00",
                "opening_stock": "0.00",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="del-prod-unused-create",
        )
        self.assertEqual(unused.status_code, 201, unused.content)
        del_res = self.client.delete(
            f"/api/v1/inventory/products/{unused.data['id']}/?company_id={self.company.pk}",
            HTTP_IDEMPOTENCY_KEY="del-prod-unused-key",
        )
        self.assertEqual(del_res.status_code, 200, del_res.content)
        self.assertEqual(del_res.data["mode"], "deleted")

        with_stock = self.client.post(
            "/api/v1/inventory/products/",
            {
                "company_id": str(self.company.pk),
                "branch_id": str(self.branch.pk),
                "name": "Stocked Part",
                "purchase_price": "200.00",
                "retail_price": "300.00",
                "opening_stock": "2.00",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="del-prod-used-create",
        )
        self.assertEqual(with_stock.status_code, 201, with_stock.content)
        deact_res = self.client.delete(
            f"/api/v1/inventory/products/{with_stock.data['id']}/?company_id={self.company.pk}",
            HTTP_IDEMPOTENCY_KEY="del-prod-used-key",
        )
        self.assertEqual(deact_res.status_code, 200, deact_res.content)
        self.assertEqual(deact_res.data["mode"], "deactivated")
        self.assertFalse(deact_res.data["product"]["is_active"])

    def test_add_opening_to_supplier_credit_and_reverse_stock_movement(self):
        sup = self._create_supplier("Opening Credit Shop", "open-cred-sup")
        prod = self.client.post(
            "/api/v1/inventory/products/",
            {
                "company_id": str(self.company.pk),
                "branch_id": str(self.branch.pk),
                "name": "Spark Plug",
                "purchase_price": "150.00",
                "retail_price": "250.00",
                "opening_stock": "4.00",
                "default_supplier_id": sup["id"],
                "add_opening_to_supplier_credit": True,
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="open-cred-prod",
        )
        self.assertEqual(prod.status_code, 201, prod.content)
        entries = self.client.get(
            f"/api/v1/inventory/suppliers/{sup['id']}/entries/?company_id={self.company.pk}"
        )
        self.assertEqual(entries.status_code, 200, entries.content)
        self.assertEqual(entries.data["supplier"]["balance_due"], "600.00")

        movements = self.client.get(
            f"/api/v1/inventory/movements/?company_id={self.company.pk}&product_id={prod.data['id']}"
        )
        self.assertEqual(movements.status_code, 200, movements.content)
        opening_mov = movements.data["results"][0]
        self.assertTrue(opening_mov["can_reverse"])

        rev = self.client.post(
            f"/api/v1/inventory/movements/{opening_mov['id']}/reverse/",
            {
                "company_id": str(self.company.pk),
                "reason": "Entered wrong purchase price",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="open-cred-rev",
        )
        self.assertEqual(rev.status_code, 200, rev.content)
        self.assertTrue(rev.data["linked_supplier_entry_reversed"])
        self.assertEqual(rev.data["product"]["stock_qty"], "0.00")

        entries_after = self.client.get(
            f"/api/v1/inventory/suppliers/{sup['id']}/entries/?company_id={self.company.pk}"
        )
        self.assertEqual(entries_after.data["supplier"]["balance_due"], "0.00")

        again = self.client.post(
            f"/api/v1/inventory/movements/{opening_mov['id']}/reverse/",
            {
                "company_id": str(self.company.pk),
                "reason": "Retry reverse",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="open-cred-rev-2",
        )
        self.assertEqual(again.status_code, 409, again.content)
        self.assertEqual(again.data["code"], "STOCK_BATCH_ALREADY_USED")

class SupplierOpeningBalanceTests(TestCase):
    def setUp(self):
        self.company = Tenant.objects.create(name="Supplier OB Test Co", slug="supplier-ob-test-co")
        self.branch = Branch.objects.create(tenant=self.company, name="Pandikkad")
        self.accountant = make_user("sup-ob-accountant", role="accountant", tenant=self.company)
        self.client = APIClient()
        self.client.force_authenticate(user=self.accountant)

    def _create_supplier(self, name="Excellent Auto Parts", key="sup-ob-1"):
        resp = self.client.post(
            "/api/v1/inventory/suppliers/",
            {"company_id": str(self.company.pk), "name": name, "phone": "9876543210"},
            format="json",
            HTTP_IDEMPOTENCY_KEY=key,
        )
        self.assertEqual(resp.status_code, 201, resp.content)
        return resp.data

    def test_supplier_opening_balance_payable_receivable_and_safe_delete(self):
        from apps.accounting.models import AccountingEvent

        events_before = AccountingEvent.objects.filter(tenant=self.company).count()

        # 1) Default (omitted) opening balance is 0.00
        plain = self._create_supplier("No Opening Shop", "sup-ob-plain")
        self.assertEqual(plain["opening_balance"], "0.00")
        self.assertEqual(plain["balance_due"], "0.00")
        self.assertEqual(plain["receivable_balance"], "0.00")

        # 2) Positive opening balance (Payable / to give)
        pay_res = self.client.post(
            "/api/v1/inventory/suppliers/",
            {
                "company_id": str(self.company.pk),
                "branch_id": str(self.branch.pk),
                "name": "Payable Opening Shop",
                "opening_balance": "5000.00",
                "opening_balance_note": "Old pending bill",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="sup-ob-payable",
        )
        self.assertEqual(pay_res.status_code, 201, pay_res.content)
        self.assertEqual(pay_res.data["opening_balance"], "5000.00")
        self.assertEqual(pay_res.data["opening_balance_note"], "Old pending bill")
        self.assertEqual(pay_res.data["balance_due"], "5000.00")
        self.assertEqual(pay_res.data["receivable_balance"], "0.00")
        self.assertEqual(pay_res.data["net_balance"], "5000.00")

        # Purchase adds onto opening balance and ledger running_balance starts from opening_balance
        buy = self.client.post(
            f"/api/v1/inventory/suppliers/{pay_res.data['id']}/entries/",
            {
                "company_id": str(self.company.pk),
                "branch_id": str(self.branch.pk),
                "entry_type": "PURCHASE",
                "amount": "1500.00",
                "reference": "OB-BILL-1",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="sup-ob-buy",
        )
        self.assertEqual(buy.status_code, 201, buy.content)
        entries = self.client.get(
            f"/api/v1/inventory/suppliers/{pay_res.data['id']}/entries/?company_id={self.company.pk}"
        )
        self.assertEqual(entries.status_code, 200, entries.content)
        self.assertEqual(entries.data["supplier"]["balance_due"], "6500.00")
        self.assertEqual(entries.data["results"][0]["running_balance"], "6500.00")

        # 3) Negative opening balance (Receivable / to receive)
        recv_res = self.client.post(
            "/api/v1/inventory/suppliers/",
            {
                "company_id": str(self.company.pk),
                "branch_id": str(self.branch.pk),
                "name": "Receivable Opening Shop",
                "opening_balance": "-3000.00",
                "opening_balance_note": "Old advance paid",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="sup-ob-recv",
        )
        self.assertEqual(recv_res.status_code, 201, recv_res.content)
        self.assertEqual(recv_res.data["opening_balance"], "-3000.00")
        self.assertEqual(recv_res.data["balance_due"], "0.00")
        self.assertEqual(recv_res.data["receivable_balance"], "3000.00")
        self.assertEqual(recv_res.data["net_balance"], "-3000.00")

        # Summary aggregates both payable and receivable
        listed = self.client.get(f"/api/v1/inventory/suppliers/?company_id={self.company.pk}")
        self.assertEqual(listed.status_code, 200, listed.content)
        self.assertEqual(listed.data["summary"]["total_balance_due"], "6500.00")
        self.assertEqual(listed.data["summary"]["total_receivable_balance"], "3000.00")

        # Update opening balance via PATCH
        upd = self.client.patch(
            f"/api/v1/inventory/suppliers/{recv_res.data['id']}/",
            {
                "company_id": str(self.company.pk),
                "opening_balance": "-2000.00",
                "opening_balance_note": "Corrected advance",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="sup-ob-patch",
        )
        self.assertEqual(upd.status_code, 200, upd.content)
        self.assertEqual(upd.data["opening_balance"], "-2000.00")
        self.assertEqual(upd.data["receivable_balance"], "2000.00")

        # Non-zero opening balance triggers safe deactivate instead of hard delete
        del_recv = self.client.delete(
            f"/api/v1/inventory/suppliers/{recv_res.data['id']}/?company_id={self.company.pk}",
            HTTP_IDEMPOTENCY_KEY="sup-ob-del-recv",
        )
        self.assertEqual(del_recv.status_code, 200, del_recv.content)
        self.assertEqual(del_recv.data["mode"], "deactivated")
        self.assertIn("receivable balance", del_recv.data["message"].lower())

        # Zero Cash/Bank / AccountingEvent side effects
        self.assertEqual(AccountingEvent.objects.filter(tenant=self.company).count(), events_before)

    def test_fin001_supplier_purchase_reversal_uses_opening_balance_and_fin003_precision(self):
        from apps.inventory.services import _q2

        # FIN-003: 27-digit integer + 2 decimals quantizes cleanly without InvalidOperation
        big = _q2(Decimal("100000000000000000000000000.00"))
        self.assertEqual(format(big, ".2f"), "100000000000000000000000000.00")

        # FIN-001 (Payable opening balance): 100 opening + 80 purchase - 20 payment -> reverse 80 succeeds (80 remains)
        sup_pos = self.client.post(
            "/api/v1/inventory/suppliers/",
            {
                "company_id": str(self.company.pk),
                "branch_id": str(self.branch.pk),
                "name": "FIN001 Payable Shop",
                "opening_balance": "100.00",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="fin001-pos-sup",
        )
        self.assertEqual(sup_pos.status_code, 201, sup_pos.content)
        buy_pos = self.client.post(
            f"/api/v1/inventory/suppliers/{sup_pos.data['id']}/entries/",
            {
                "company_id": str(self.company.pk),
                "branch_id": str(self.branch.pk),
                "entry_type": "PURCHASE",
                "amount": "80.00",
                "reference": "FIN001-B1",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="fin001-pos-buy",
        )
        self.assertEqual(buy_pos.status_code, 201, buy_pos.content)
        pay_pos = self.client.post(
            f"/api/v1/inventory/suppliers/{sup_pos.data['id']}/entries/",
            {
                "company_id": str(self.company.pk),
                "branch_id": str(self.branch.pk),
                "entry_type": "PAYMENT",
                "amount": "20.00",
                "payment_mode": "CASH",
                "reference": "FIN001-P1",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="fin001-pos-pay",
        )
        self.assertEqual(pay_pos.status_code, 201, pay_pos.content)
        rev_pos = self.client.post(
            f"/api/v1/inventory/suppliers/{sup_pos.data['id']}/entries/{buy_pos.data['entry']['id']}/reverse/",
            {"company_id": str(self.company.pk), "reason": "Entered duplicate bill"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="fin001-pos-rev",
        )
        self.assertEqual(rev_pos.status_code, 200, rev_pos.content)
        self.assertEqual(rev_pos.data["supplier"]["balance_due"], "80.00")

        # FIN-001 (Receivable / negative opening balance): -50 opening + 80 purchase - 20 payment -> reverse 80 blocked
        sup_neg = self.client.post(
            "/api/v1/inventory/suppliers/",
            {
                "company_id": str(self.company.pk),
                "branch_id": str(self.branch.pk),
                "name": "FIN001 Receivable Shop",
                "opening_balance": "-50.00",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="fin001-neg-sup",
        )
        self.assertEqual(sup_neg.status_code, 201, sup_neg.content)
        buy_neg = self.client.post(
            f"/api/v1/inventory/suppliers/{sup_neg.data['id']}/entries/",
            {
                "company_id": str(self.company.pk),
                "branch_id": str(self.branch.pk),
                "entry_type": "PURCHASE",
                "amount": "80.00",
                "reference": "FIN001-B2",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="fin001-neg-buy",
        )
        self.assertEqual(buy_neg.status_code, 201, buy_neg.content)
        pay_neg = self.client.post(
            f"/api/v1/inventory/suppliers/{sup_neg.data['id']}/entries/",
            {
                "company_id": str(self.company.pk),
                "branch_id": str(self.branch.pk),
                "entry_type": "PAYMENT",
                "amount": "20.00",
                "payment_mode": "CASH",
                "reference": "FIN001-P2",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="fin001-neg-pay",
        )
        self.assertEqual(pay_neg.status_code, 201, pay_neg.content)
        rev_neg_blocked = self.client.post(
            f"/api/v1/inventory/suppliers/{sup_neg.data['id']}/entries/{buy_neg.data['entry']['id']}/reverse/",
            {"company_id": str(self.company.pk), "reason": "Try reversing with payment"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="fin001-neg-rev-block",
        )
        self.assertEqual(rev_neg_blocked.status_code, 409, rev_neg_blocked.content)
        self.assertEqual(rev_neg_blocked.json()["code"], "SUPPLIER_REVERSAL_EXCEEDS_BALANCE")

        # After reversing the payment, reversing the purchase returns net balance to -50.00 (50.00 receivable)
        self.client.post(
            f"/api/v1/inventory/suppliers/{sup_neg.data['id']}/entries/{pay_neg.data['entry']['id']}/reverse/",
            {"company_id": str(self.company.pk), "reason": "Reverse payment first"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="fin001-neg-rev-pay",
        )
        rev_neg_ok = self.client.post(
            f"/api/v1/inventory/suppliers/{sup_neg.data['id']}/entries/{buy_neg.data['entry']['id']}/reverse/",
            {"company_id": str(self.company.pk), "reason": "Now reverse purchase"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="fin001-neg-rev-ok",
        )
        self.assertEqual(rev_neg_ok.status_code, 200, rev_neg_ok.content)
        self.assertEqual(rev_neg_ok.data["supplier"]["receivable_balance"], "50.00")

        # FIN-003 cancellation: ₹0.01 opening + huge purchase - identical huge payment must retain ₹0.01
        huge = "100000000000000000000000000.00"
        sup_cancel = self.client.post(
            "/api/v1/inventory/suppliers/",
            {
                "company_id": str(self.company.pk),
                "branch_id": str(self.branch.pk),
                "name": "FIN003 Cancellation Shop",
                "opening_balance": "0.01",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="fin003-cancel-sup",
        )
        self.assertEqual(sup_cancel.status_code, 201, sup_cancel.content)
        buy_huge = self.client.post(
            f"/api/v1/inventory/suppliers/{sup_cancel.data['id']}/entries/",
            {
                "company_id": str(self.company.pk),
                "branch_id": str(self.branch.pk),
                "entry_type": "PURCHASE",
                "amount": huge,
                "reference": "FIN003-B1",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="fin003-cancel-buy",
        )
        self.assertEqual(buy_huge.status_code, 201, buy_huge.content)
        pay_huge = self.client.post(
            f"/api/v1/inventory/suppliers/{sup_cancel.data['id']}/entries/",
            {
                "company_id": str(self.company.pk),
                "branch_id": str(self.branch.pk),
                "entry_type": "PAYMENT",
                "amount": huge,
                "payment_mode": "BANK",
                "reference": "FIN003-P1",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="fin003-cancel-pay",
        )
        self.assertEqual(pay_huge.status_code, 201, pay_huge.content)

        # Single detail
        detail = self.client.get(
            f"/api/v1/inventory/suppliers/{sup_cancel.data['id']}/?company_id={self.company.pk}"
        )
        self.assertEqual(detail.status_code, 200, detail.content)
        self.assertEqual(detail.data["balance_due"], "0.01")
        self.assertEqual(detail.data["net_balance"], "0.01")

        # Bulk list
        listed = self.client.get(f"/api/v1/inventory/suppliers/?company_id={self.company.pk}")
        self.assertEqual(listed.status_code, 200, listed.content)
        row = next(r for r in listed.data["results"] if r["id"] == sup_cancel.data["id"])
        self.assertEqual(row["balance_due"], "0.01")

        # Ledger running balance
        ledger = self.client.get(
            f"/api/v1/inventory/suppliers/{sup_cancel.data['id']}/entries/?company_id={self.company.pk}"
        )
        self.assertEqual(ledger.status_code, 200, ledger.content)
        self.assertEqual(ledger.data["results"][0]["running_balance"], "0.01")
