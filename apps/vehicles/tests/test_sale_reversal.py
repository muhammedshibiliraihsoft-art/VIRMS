from datetime import timedelta
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Q, Sum
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounting.models import AccountMovement, AccountingAccount, AccountingEvent
from apps.accounts.tests.test_users import make_user
from apps.investment.models import (
    Investor,
    InvestorProfitShareAgreement,
    VehicleCapitalRecoveryReversal,
)
from apps.tenants.models import Branch, CompanyModuleState, Tenant
from apps.vehicles.models import (
    Vehicle,
    VehicleSale,
    VehicleSaleHandover,
    VehicleSaleRefund,
    VehicleSaleReversal,
)


class VehicleSaleReversalApiTests(TestCase):
    def setUp(self):
        self.company = Tenant.objects.create(name="Sale Reversal Co", slug="sale-rev-co")
        self.branch = Branch.objects.create(tenant=self.company, name="Main Branch")
        self.accountant = make_user("sale-rev-accountant", role="accountant", tenant=self.company)
        for code in ("vehicle_management", "accounting", "investment"):
            CompanyModuleState.objects.create(
                tenant=self.company,
                module_code=code,
                state=CompanyModuleState.State.ENABLED,
                version=1,
                effective_from=timezone.now() - timedelta(days=10),
                changed_by=self.accountant,
            )
        self.cash = AccountingAccount.objects.create(
            tenant=self.company,
            account_type=AccountingAccount.AccountType.CASH,
            label="Main Cash",
            created_by=self.accountant,
        )
        self.bank = AccountingAccount.objects.create(
            tenant=self.company,
            account_type=AccountingAccount.AccountType.BANK,
            label="Main Bank",
            created_by=self.accountant,
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.accountant)

    def _v_post(self, suffix, body, key):
        return self.client.post(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/{suffix}",
            body,
            format="json",
            HTTP_IDEMPOTENCY_KEY=key,
        )

    def _v_get(self, suffix):
        return self.client.get(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/{suffix}",
        )

    def _i_post(self, suffix, body, key):
        return self.client.post(
            f"/api/v1/tenants/{self.company.pk}/investment/{suffix}",
            body,
            format="json",
            HTTP_IDEMPOTENCY_KEY=key,
        )

    def _i_get(self, suffix):
        return self.client.get(
            f"/api/v1/tenants/{self.company.pk}/investment/{suffix}",
        )

    def _create_vehicle_and_purchase(
        self,
        reg,
        cost="10000.00",
        investor_id=None,
        investor_fund="0.00",
        running_capital=None,
    ):
        if running_capital is None:
            running_capital = format(Decimal(cost) - Decimal(investor_fund), ".2f")
        from apps.vehicles import services as vehicle_services

        result = vehicle_services.create_stock_vehicle_with_purchase(
            actor=self.accountant,
            company_id=self.company.pk,
            key=f"stock-veh-{reg}",
            path=f"/api/v1/tenants/{self.company.pk}/vehicle-management/stock-vehicles/",
            registration=reg,
            model="Sedan",
            branch_id=self.branch.pk,
            purchase_cost=Decimal(cost),
            seller_name="Seller One",
            investor_id=investor_id,
            investor_fund_amount=Decimal(investor_fund),
            running_capital_amount=Decimal(running_capital),
            initial_payment_amount=Decimal("0.00"),
            purchased_at=timezone.now() - timedelta(days=3),
        )
        self.assertEqual(result.status, 201, result.body)
        return Vehicle.objects.get(pk=result.body["vehicle"]["id"])

    def _create_investor_with_fund(self, name, amount="20000.00", suffix="1"):
        inv_resp = self._i_post("investors/", {"name": name}, f"inv-{suffix}")
        self.assertEqual(inv_resp.status_code, 201, inv_resp.content)
        investor_id = inv_resp.data["id"]
        credit_resp = self._i_post(
            "fund/credits/",
            {
                "investor_id": investor_id,
                "branch_id": str(self.branch.pk),
                "account_id": str(self.cash.pk),
                "amount": amount,
                "reference": f"CR-{suffix}",
                "effective_at": (timezone.now() - timedelta(days=5)).isoformat(),
            },
            f"cr-{suffix}",
        )
        self.assertEqual(credit_resp.status_code, 201, credit_resp.content)
        investor = Investor.objects.get(pk=investor_id)
        InvestorProfitShareAgreement.objects.create(
            tenant=self.company,
            investor=investor,
            share_percentage=Decimal("35.0000"),
            effective_at=timezone.now() - timedelta(days=5),
            actor=self.accountant,
        )
        return investor

    def _cash_balance(self, account):
        return (
            AccountMovement.objects.filter(tenant=self.company, account=account)
            .aggregate(total=Sum("delta"))["total"]
            or Decimal("0.00")
        )

    def test_reverse_unpaid_sale_returns_to_unsold_and_allows_resale(self):
        vehicle = self._create_vehicle_and_purchase("KL01REV001")
        sale_resp = self._v_post(
            "sales/",
            {
                "vehicle_id": str(vehicle.pk),
                "branch_id": str(self.branch.pk),
                "sale_price": "15000.00",
                "buyer_name": "First Buyer",
                "buyer_phone": "9999999991",
                "sold_at": (timezone.now() - timedelta(days=1)).isoformat(),
                "is_handed_over": False,
            },
            "sale-unpaid-1",
        )
        self.assertEqual(sale_resp.status_code, 201, sale_resp.content)
        sale_id = sale_resp.data["id"]

        rev_resp = self._v_post(
            f"sales/{sale_id}/reverse/",
            {"reason": "Buyer cancelled booking before payment"},
            "rev-unpaid-1",
        )
        self.assertEqual(rev_resp.status_code, 201, rev_resp.content)
        self.assertFalse(rev_resp.data["is_sold"])
        self.assertIsNone(rev_resp.data["sale_id"])
        self.assertEqual(rev_resp.data["reversed_sale_id"], sale_id)
        self.assertEqual(rev_resp.data["reversed_sale_price"], "15000.00")
        self.assertEqual(rev_resp.data["reversed_received_amount"], "0.00")
        self.assertIsNone(rev_resp.data["refund_id"])
        self.assertIsNone(rev_resp.data["accounting_event_id"])

        vehicle.refresh_from_db()
        self.assertIsNone(vehicle.confirmed_sale)
        self.assertEqual(VehicleSaleReversal.objects.filter(sale_id=sale_id).count(), 1)
        self.assertEqual(VehicleSaleRefund.objects.filter(sale_id=sale_id).count(), 0)

        # Idempotent replay returns same result cleanly.
        replay = self._v_post(
            f"sales/{sale_id}/reverse/",
            {"reason": "Buyer cancelled booking before payment"},
            "rev-unpaid-1",
        )
        self.assertEqual(replay.status_code, 201, replay.content)
        self.assertEqual(replay.data["sale_reversal_id"], rev_resp.data["sale_reversal_id"])

        # Reversed sale rejects all subsequent mutations (API + DB trigger parity).
        for suffix, body, key in (
            (f"sales/{sale_id}/reverse/", {"reason": "Double reverse"}, "rev-dup"),
            (f"sales/{sale_id}/receipts/", {"account_id": str(self.cash.pk), "amount": "100.00", "reference": "R"}, "rcpt-blk"),
            (f"sales/{sale_id}/corrections/", {"sale_price": "14000.00", "reason": "Edit"}, "corr-blk"),
            (f"sales/{sale_id}/handover/", {"note": "Late handover"}, "ho-blk"),
        ):
            blocked = self._v_post(suffix, body, key)
            self.assertEqual(blocked.status_code, 409, f"{suffix}: {blocked.content}")
            self.assertEqual(blocked.json()["code"], "SALE_ALREADY_REVERSED")

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                VehicleSaleHandover.objects.create(
                    tenant=self.company,
                    sale_id=sale_id,
                    branch=self.branch,
                    handover_at=timezone.now() - timedelta(minutes=5),
                    note="Direct DB bypass attempt",
                    actor=self.accountant,
                    vehicle_module_revision=CompanyModuleState.objects.get(
                        tenant=self.company, module_code="vehicle_management"
                    ),
                )

        # Active sales list no longer shows reversed sale.
        sales_list = self._v_get("sales/")
        self.assertEqual(sales_list.status_code, 200)
        self.assertFalse(any(row["id"] == sale_id for row in sales_list.data["results"]))

        # Vehicle can be resold cleanly to a second buyer!
        resale = self._v_post(
            "sales/",
            {
                "vehicle_id": str(vehicle.pk),
                "branch_id": str(self.branch.pk),
                "sale_price": "16000.00",
                "buyer_name": "Second Buyer",
                "buyer_phone": "9999999992",
                "sold_at": (timezone.now() - timedelta(hours=1)).isoformat(),
                "is_handed_over": True,
            },
            "sale-resale-1",
        )
        self.assertEqual(resale.status_code, 201, resale.content)
        vehicle.refresh_from_db()
        self.assertEqual(str(vehicle.confirmed_sale_id), resale.data["id"])
        self.assertEqual(VehicleSale.objects.filter(vehicle=vehicle).count(), 2)

    def test_reverse_paid_sale_creates_refund_and_restores_cash_and_capital_recovery(self):
        investor = self._create_investor_with_fund("Inv Rev", amount="20000.00", suffix="paid")
        vehicle = self._create_vehicle_and_purchase(
            "KL01REV002",
            cost="10000.00",
            investor_id=investor.pk,
            investor_fund="6000.00",
            running_capital="4000.00",
        )

        # Fund check after purchase allocation: 20,000 - 6,000 = 14,000 available
        summary_before_sale = self._i_get("fund/summary/").data
        self.assertEqual(summary_before_sale["available_amount"], "14000.00")

        sale_resp = self._v_post(
            "sales/",
            {
                "vehicle_id": str(vehicle.pk),
                "branch_id": str(self.branch.pk),
                "sale_price": "15000.00",
                "buyer_name": "Paid Buyer",
                "buyer_phone": "9999999993",
                "sold_at": (timezone.now() - timedelta(days=1)).isoformat(),
                "initial_receipt_amount": "15000.00",
                "initial_receipt_account_id": str(self.cash.pk),
                "initial_receipt_reference": "ADV-15K",
                "is_handed_over": True,
            },
            "sale-paid-1",
        )
        self.assertEqual(sale_resp.status_code, 201, sale_resp.content)
        sale_id = sale_resp.data["id"]

        # Recover capital (returns 6,000 to investor fund -> 20,000 available).
        pos = self._v_get(f"vehicles/{vehicle.pk}/financial-position/").data
        rec = self._i_post(
            f"sales/{sale_id}/capital-recoveries/",
            {"expected_source_version": pos["source_version"], "reason": "Recover 6k"},
            "rec-paid-1",
        )
        self.assertEqual(rec.status_code, 201, rec.content)
        self.assertEqual(self._i_get("fund/summary/").data["available_amount"], "20000.00")

        # Missing account_id when net_received > 0 is rejected cleanly.
        no_acc = self._v_post(
            f"sales/{sale_id}/reverse/",
            {"reason": "Need refund"},
            "rev-no-acc",
        )
        self.assertEqual(no_acc.status_code, 400, no_acc.content)

        cash_before = self._cash_balance(self.cash)
        bank_before = self._cash_balance(self.bank)

        # Reverse sale refunding via Bank!
        rev = self._v_post(
            f"sales/{sale_id}/reverse/",
            {"reason": "Customer returned car within 24h", "account_id": str(self.bank.pk)},
            "rev-paid-1",
        )
        self.assertEqual(rev.status_code, 201, rev.content)
        self.assertFalse(rev.data["is_sold"])
        self.assertEqual(rev.data["reversed_sale_price"], "15000.00")
        self.assertEqual(rev.data["reversed_received_amount"], "15000.00")
        self.assertIsNotNone(rev.data["refund_id"])
        self.assertIsNotNone(rev.data["accounting_event_id"])
        self.assertEqual(len(rev.data["reversed_recovery_ids"]), 1)

        # Bank debited by -15,000.00 cleanly; Cash unchanged!
        self.assertEqual(self._cash_balance(self.cash), cash_before)
        self.assertEqual(self._cash_balance(self.bank) - bank_before, Decimal("-15000.00"))
        event = AccountingEvent.objects.get(pk=rev.data["accounting_event_id"])
        self.assertEqual(event.event_type, AccountingEvent.EventType.VEHICLE_SALE_REFUND)
        refund_row = VehicleSaleRefund.objects.get(pk=rev.data["refund_id"])
        self.assertEqual(str(refund_row.sale_reversal_id), rev.data["sale_reversal_id"])

        # Capital recovery reversed -> investor again has 6,000 deployed in this Unsold vehicle, 14,000 available!
        self.assertEqual(VehicleCapitalRecoveryReversal.objects.filter(recovery_id=rec.data["id"]).count(), 1)
        self.assertEqual(self._i_get("fund/summary/").data["available_amount"], "14000.00")

        # Financial position is now NOT_SOLD again!
        pos_after = self._v_get(f"vehicles/{vehicle.pk}/financial-position/").data
        self.assertEqual(pos_after["status"], "NOT_SOLD")
        self.assertIsNone(pos_after["sale_id"])

    def test_reverses_sale_after_result_confirmed_and_blocks_after_profit_paid(self):
        vehicle = self._create_vehicle_and_purchase("KL01REV003", cost="10000.00")
        sale = self._v_post(
            "sales/",
            {
                "vehicle_id": str(vehicle.pk),
                "branch_id": str(self.branch.pk),
                "sale_price": "12000.00",
                "buyer_name": "Buyer Confirmed",
                "buyer_phone": "9999999994",
                "initial_receipt_amount": "12000.00",
                "initial_receipt_account_id": str(self.cash.pk),
                "initial_receipt_reference": "CONF-12K",
            },
            "sale-conf-1",
        )
        self.assertEqual(sale.status_code, 201, sale.content)
        sale_id = sale.data["id"]

        pos = self._v_get(f"vehicles/{vehicle.pk}/financial-position/").data
        conf = self._v_post(
            f"vehicles/{vehicle.pk}/financial-position/confirm/",
            {"expected_source_version": pos["source_version"], "reason": "Confirmed profit"},
            "conf-res-1",
        )
        self.assertEqual(conf.status_code, 201, conf.content)

        # Phase C allows post-confirmation Sale reversal (before Profit payout/offset),
        # automatically reversing the open VEHICLE_COMPANY_SHARE recognition event.
        reversed_resp = self._v_post(
            f"sales/{sale_id}/reverse/",
            {"reason": "Reverse confirmed company sale", "account_id": str(self.cash.pk)},
            "rev-conf-ok",
        )
        self.assertEqual(reversed_resp.status_code, 201, reversed_resp.content)
        pos_after = self._v_get(f"vehicles/{vehicle.pk}/financial-position/").data
        self.assertIsNone(pos_after["sale_id"])
        share_net = (
            AccountingEvent.objects.filter(
                tenant=self.company,
            )
            .filter(
                Q(source_link__vehicle_result_confirmation_id=conf.data["id"])
                | Q(reversal_of__source_link__vehicle_result_confirmation_id=conf.data["id"])
            )
            .aggregate(
                net=Sum("effect_sign")
            )["net"]
        )
        self.assertEqual(share_net, 0)

        # Investor-funded sale with Profit Paid MUST still block reversal.
        investor = self._create_investor_with_fund("Inv Profit Paid", amount="10000.00", suffix="ppaid")
        inv_veh = self._create_vehicle_and_purchase(
            "KL01REV003P",
            cost="10000.00",
            investor_id=investor.pk,
            investor_fund="10000.00",
            running_capital="0.00",
        )
        sale2 = self._v_post(
            "sales/",
            {
                "vehicle_id": str(inv_veh.pk),
                "branch_id": str(self.branch.pk),
                "sale_price": "12000.00",
                "buyer_name": "Buyer Paid",
                "buyer_phone": "9999999990",
                "initial_receipt_amount": "12000.00",
                "initial_receipt_account_id": str(self.cash.pk),
                "initial_receipt_reference": "PAID-12K",
            },
            "sale-conf-2",
        )
        self.assertEqual(sale2.status_code, 201, sale2.content)
        sale2_id = sale2.data["id"]
        pos2 = self._v_get(f"vehicles/{inv_veh.pk}/financial-position/").data
        rec2 = self._i_post(
            f"sales/{sale2_id}/capital-recoveries/",
            {"expected_source_version": pos2["source_version"], "reason": "Recover 10k"},
            "rec-ppaid-1",
        )
        self.assertEqual(rec2.status_code, 201, rec2.content)
        pos2 = self._v_get(f"vehicles/{inv_veh.pk}/financial-position/").data
        conf2 = self._v_post(
            f"vehicles/{inv_veh.pk}/financial-position/confirm/",
            {"expected_source_version": pos2["source_version"], "reason": "Confirm 2k profit"},
            "conf-res-2",
        )
        self.assertEqual(conf2.status_code, 201, conf2.content)
        pay2 = self._i_post(
            f"vehicle-results/{conf2.data['id']}/profit-payments/",
            {
                "branch_id": str(self.branch.pk),
                "account_id": str(self.cash.pk),
                "amount": "100.00",
                "effective_at": timezone.now().isoformat(),
                "reason": "Partial profit payout",
            },
            "ppay-blk-1",
        )
        self.assertEqual(pay2.status_code, 201, pay2.content)
        blocked = self._v_post(
            f"sales/{sale2_id}/reverse/",
            {"reason": "Should block after profit paid", "account_id": str(self.cash.pk)},
            "rev-blk-ppaid",
        )
        self.assertEqual(blocked.status_code, 409, blocked.content)
        self.assertEqual(blocked.json()["code"], "SALE_REVERSAL_BLOCKED_PROFIT_PAID")

    def test_reverses_sale_into_investor_overdraft_when_recovered_funds_redeployed(self):
        # Credit 10,000 exact, spend 10,000 on Veh 1, sell Veh 1 & recover 10,000,
        # then redeploy 10,000 on Veh 2 -> Phase C reverses Veh 1's sale into Investor overdraft!
        investor = self._create_investor_with_fund("Inv Redep", amount="10000.00", suffix="redep")
        v1 = self._create_vehicle_and_purchase(
            "KL01REV004",
            cost="10000.00",
            investor_id=investor.pk,
            investor_fund="10000.00",
            running_capital="0.00",
        )
        sale1 = self._v_post(
            "sales/",
            {
                "vehicle_id": str(v1.pk),
                "branch_id": str(self.branch.pk),
                "sale_price": "12000.00",
                "buyer_name": "Buyer 1",
                "buyer_phone": "9999999995",
                "initial_receipt_amount": "12000.00",
                "initial_receipt_account_id": str(self.cash.pk),
                "initial_receipt_reference": "REDEP-12K",
            },
            "sale-redep-1",
        )
        self.assertEqual(sale1.status_code, 201, sale1.content)
        sale1_id = sale1.data["id"]

        pos1 = self._v_get(f"vehicles/{v1.pk}/financial-position/").data
        rec1 = self._i_post(
            f"sales/{sale1_id}/capital-recoveries/",
            {"expected_source_version": pos1["source_version"], "reason": "Recover 10k"},
            "rec-redep-1",
        )
        self.assertEqual(rec1.status_code, 201, rec1.content)

        # Redeploy recovered 10,000 onto second vehicle.
        self._create_vehicle_and_purchase(
            "KL01REV005",
            cost="10000.00",
            investor_id=investor.pk,
            investor_fund="10000.00",
            running_capital="0.00",
        )

        reversed_resp = self._v_post(
            f"sales/{sale1_id}/reverse/",
            {"reason": "Unwind into overdraft", "account_id": str(self.cash.pk)},
            "rev-ok-redep",
        )
        self.assertEqual(reversed_resp.status_code, 201, reversed_resp.content)
        pos1_after = self._v_get(f"vehicles/{v1.pk}/financial-position/").data
        self.assertIsNone(pos1_after["sale_id"])
        summary = self._i_get(f"fund/summary/?investor_id={investor.pk}").data
        self.assertEqual(summary["available_amount"], "-10000.00")

    def test_blocks_reversal_when_investor_exit_active(self):
        investor = self._create_investor_with_fund("Inv Exit", amount="10000.00", suffix="exit")
        v1 = self._create_vehicle_and_purchase(
            "KL01REV006",
            cost="10000.00",
            investor_id=investor.pk,
            investor_fund="10000.00",
            running_capital="0.00",
        )
        sale = self._v_post(
            "sales/",
            {
                "vehicle_id": str(v1.pk),
                "branch_id": str(self.branch.pk),
                "sale_price": "11000.00",
                "buyer_name": "Buyer Exit",
                "buyer_phone": "9999999996",
            },
            "sale-exit-1",
        )
        self.assertEqual(sale.status_code, 201, sale.content)

        CompanyModuleState.objects.create(
            tenant=self.company,
            module_code="investor_portal",
            state=CompanyModuleState.State.ENABLED,
            version=1,
            effective_from=timezone.now() - timedelta(days=10),
            changed_by=self.accountant,
        )
        investor_user = make_user("sale-rev-exit-investor", role="investor", tenant=self.company)
        binding = self._i_post(
            f"investors/{investor.pk}/portal-binding/",
            {"account_id": str(investor_user.pk)},
            "bind-exit-1",
        )
        self.assertEqual(binding.status_code, 201, binding.content)
        self.client.force_authenticate(user=investor_user)
        exit_req = self._i_post(
            "portal/self/exit-requests/",
            {"terms_accepted": True},
            "exit-req-1",
        )
        self.assertEqual(exit_req.status_code, 201, exit_req.content)
        self.client.force_authenticate(user=self.accountant)

        blocked = self._v_post(
            f"sales/{sale.data['id']}/reverse/",
            {"reason": "Blocked by investor exit"},
            "rev-blk-exit",
        )
        self.assertEqual(blocked.status_code, 409, blocked.content)
        self.assertEqual(blocked.json()["code"], "INVESTOR_EXIT_ACTIVE_OR_SETTLED")
