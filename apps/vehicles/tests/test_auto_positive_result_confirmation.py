from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import CompanyRoleGrant
from apps.accounts.tests.test_users import make_user
from apps.accounting.models import AccountingAccount, AccountingEvent
from apps.investment.models import (
    Investor,
    InvestorProfitShareAgreement,
    InvestorVehicleProfitPayment,
    VehicleCapitalRecovery,
    VehicleResultConfirmation,
)
from apps.tenants.models import Branch, BranchAssignment, CompanyModuleState, Tenant
from apps.vehicles.models import Vehicle


class AutoPositiveResultConfirmationTests(TestCase):
    def setUp(self):
        self.company = Tenant.objects.create(name="Auto Result Co", slug="auto-result-co")
        self.branch = Branch.objects.create(tenant=self.company, name="Pandikkad")
        self.company_accountant = make_user(
            "auto-res-company-accountant", role="accountant", tenant=self.company
        )
        self.branch_accountant = make_user("auto-res-branch-accountant", tenant=self.company)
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
        for code in ("vehicle_management", "accounting", "investment"):
            CompanyModuleState.objects.create(
                tenant=self.company,
                module_code=code,
                state=CompanyModuleState.State.ENABLED,
                version=1,
                effective_from=timezone.now(),
                changed_by=self.company_accountant,
            )
        self.cash = AccountingAccount.objects.create(
            tenant=self.company,
            account_type=AccountingAccount.AccountType.CASH,
            label="Cash Till",
            created_by=self.company_accountant,
        )
        self.bank = AccountingAccount.objects.create(
            tenant=self.company,
            account_type=AccountingAccount.AccountType.BANK,
            label="Bank",
            created_by=self.company_accountant,
        )
        self.client = APIClient()

    def _post(self, suffix, body, key, user=None):
        self.client.force_authenticate(user=user or self.company_accountant)
        return self.client.post(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/{suffix}",
            body,
            format="json",
            HTTP_IDEMPOTENCY_KEY=key,
        )

    def _inv_post(self, suffix, body, key, user=None):
        self.client.force_authenticate(user=user or self.company_accountant)
        return self.client.post(
            f"/api/v1/tenants/{self.company.pk}/investment/{suffix}",
            body,
            format="json",
            HTTP_IDEMPOTENCY_KEY=key,
        )

    def _financial_position(self, vehicle):
        self.client.force_authenticate(user=self.company_accountant)
        resp = self.client.get(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/vehicles/{vehicle.pk}/financial-position/"
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        return resp.data

    def _create_investor(self, name="MANSOORKA", credit_amount="500000.00", share_pct="50.0000"):
        inv_resp = self._inv_post("investors/", {"name": name}, f"inv-{name}")
        self.assertEqual(inv_resp.status_code, 201, inv_resp.content)
        credit_resp = self._inv_post(
            "fund/credits/",
            {
                "investor_id": inv_resp.data["id"],
                "branch_id": str(self.branch.pk),
                "account_id": str(self.cash.pk),
                "amount": credit_amount,
                "reference": f"CREDIT-{name}",
                "effective_at": (timezone.now() - timedelta(minutes=20)).isoformat(),
            },
            f"credit-{name}",
        )
        self.assertEqual(credit_resp.status_code, 201, credit_resp.content)
        investor = Investor.objects.get(pk=inv_resp.data["id"])
        InvestorProfitShareAgreement.objects.create(
            tenant=self.company,
            investor=investor,
            share_percentage=Decimal(share_pct),
            effective_at=timezone.now() - timedelta(minutes=15),
            actor=self.company_accountant,
        )
        return investor

    def _create_vehicle_and_purchase(
        self,
        registration,
        *,
        investor=None,
        purchase_cost="200000.00",
        investor_fund_amount="200000.00",
        running_capital_amount="0.00",
    ):
        v_resp = self._post(
            "vehicles/",
            {"registration": registration, "model": "SUV", "branch_id": str(self.branch.pk)},
            f"veh-{registration}",
        )
        self.assertEqual(v_resp.status_code, 201, v_resp.content)
        vehicle = Vehicle.objects.get(pk=v_resp.data["id"])
        payload = {
            "vehicle_id": str(vehicle.pk),
            "branch_id": str(self.branch.pk),
            "purchase_cost": purchase_cost,
            "seller_name": "Seller",
            "purchased_at": (timezone.now() - timedelta(minutes=10)).isoformat(),
            "running_capital_amount": running_capital_amount,
            "initial_payment_amount": "0.00",
        }
        if investor is not None:
            payload["investor_id"] = str(investor.pk)
            payload["investor_fund_amount"] = investor_fund_amount
        p_resp = self._post("purchases/", payload, f"purch-{registration}")
        self.assertEqual(p_resp.status_code, 201, p_resp.content)
        return vehicle

    def _create_sale(self, vehicle, sale_price, key_suffix="1", initial_receipt_amount=None, sold_at=None):
        payload = {
            "vehicle_id": str(vehicle.pk),
            "branch_id": str(self.branch.pk),
            "sale_price": sale_price,
            "buyer_name": "Buyer",
            "buyer_phone": "9876543210",
            "sold_at": (sold_at or (timezone.now() - timedelta(minutes=5))).isoformat(),
        }
        if initial_receipt_amount is not None:
            payload["initial_receipt_amount"] = initial_receipt_amount
            payload["initial_receipt_account_id"] = str(self.bank.pk)
            payload["initial_receipt_reference"] = f"INIT-RCPT-{key_suffix}"
        resp = self._post("sales/", payload, f"sale-{vehicle.pk}-{key_suffix}")
        self.assertEqual(resp.status_code, 201, resp.content)
        return resp

    def test_partial_receipt_does_not_confirm_and_final_receipt_auto_confirms_positive_profit(self):
        investor = self._create_investor("AUTO-PROFIT-1")
        vehicle = self._create_vehicle_and_purchase(
            "KL10A1001", investor=investor, purchase_cost="200000.00", investor_fund_amount="200000.00"
        )
        sale = self._create_sale(vehicle, "230000.00")

        r1 = self._post(
            f"sales/{sale.data['id']}/receipts/",
            {"account_id": str(self.bank.pk), "amount": "50000.00", "reference": "PART-1"},
            "auto-res-part-1",
            user=self.branch_accountant,
        )
        self.assertEqual(r1.status_code, 201, r1.content)
        self.assertIsNotNone(r1.data["auto_capital_recovery"])
        self.assertIsNone(r1.data["auto_result_confirmation"])
        self.assertEqual(VehicleResultConfirmation.objects.filter(tenant=self.company, vehicle=vehicle).count(), 0)

        r2 = self._post(
            f"sales/{sale.data['id']}/receipts/",
            {"account_id": str(self.bank.pk), "amount": "180000.00", "reference": "FINAL-2"},
            "auto-res-final-2",
            user=self.branch_accountant,
        )
        self.assertEqual(r2.status_code, 201, r2.content)
        self.assertEqual(r2.data["auto_capital_recovery"]["investor_principal"], "150000.00")
        auto_res = r2.data["auto_result_confirmation"]
        self.assertIsNotNone(auto_res)
        self.assertEqual(auto_res["version"], 1)
        self.assertEqual(auto_res["result_kind"], "PROFIT")
        self.assertEqual(auto_res["result_amount"], "30000.00")
        self.assertEqual(auto_res["investor_share_amount"], "15000.00")
        self.assertEqual(auto_res["company_share_amount"], "15000.00")

        # Zero profit paid out automatically; company share recognized once.
        self.assertEqual(InvestorVehicleProfitPayment.objects.filter(tenant=self.company).count(), 0)
        self.assertEqual(
            AccountingEvent.objects.filter(
                tenant=self.company, event_type=AccountingEvent.EventType.VEHICLE_COMPANY_SHARE
            ).count(),
            1,
        )
        pos = self._financial_position(vehicle)
        self.assertTrue(pos["confirmed_result"]["is_current"])
        self.assertEqual(pos["confirmed_result"]["investor_share_amount"], "15000.00")

    def test_create_sale_with_full_initial_receipt_auto_confirms_profit_and_is_idempotent(self):
        investor = self._create_investor("AUTO-PROFIT-2")
        vehicle = self._create_vehicle_and_purchase(
            "KL10A1002",
            investor=investor,
            purchase_cost="100000.00",
            investor_fund_amount="60000.00",
            running_capital_amount="40000.00",
        )
        payload = {
            "vehicle_id": str(vehicle.pk),
            "branch_id": str(self.branch.pk),
            "sale_price": "120000.00",
            "buyer_name": "Full Buyer",
            "buyer_phone": "9876543210",
            "sold_at": (timezone.now() - timedelta(minutes=5)).isoformat(),
            "initial_receipt_amount": "120000.00",
            "initial_receipt_account_id": str(self.bank.pk),
            "initial_receipt_reference": "FULL-INIT-1",
        }
        first = self._post("sales/", payload, "full-init-sale-key")
        replay = self._post("sales/", payload, "full-init-sale-key")
        self.assertEqual(first.status_code, 201, first.content)
        self.assertEqual(replay.status_code, 201, replay.content)
        self.assertEqual(first.data["auto_capital_recovery"]["investor_principal"], "60000.00")
        self.assertEqual(first.data["auto_capital_recovery"]["running_capital"], "40000.00")
        self.assertEqual(first.data["auto_result_confirmation"]["result_amount"], "20000.00")
        self.assertEqual(first.data["auto_result_confirmation"]["investor_share_amount"], "10000.00")
        self.assertEqual(first.data["auto_result_confirmation"]["company_share_amount"], "10000.00")
        self.assertEqual(first.data["auto_result_confirmation"]["id"], replay.data["auto_result_confirmation"]["id"])
        self.assertEqual(VehicleResultConfirmation.objects.filter(tenant=self.company, vehicle=vehicle).count(), 1)

    def test_company_only_vehicle_full_receipt_auto_confirms_positive_profit(self):
        vehicle = self._create_vehicle_and_purchase(
            "KL10A1003", investor=None, purchase_cost="100000.00", investor_fund_amount="0.00", running_capital_amount="100000.00"
        )
        sale = self._create_sale(vehicle, "115000.00", key_suffix="co", initial_receipt_amount="115000.00")
        auto_res = sale.data["auto_result_confirmation"]
        self.assertIsNotNone(auto_res)
        self.assertEqual(auto_res["result_kind"], "PROFIT")
        self.assertEqual(auto_res["result_amount"], "15000.00")
        self.assertEqual(auto_res["investor_share_amount"], "0.00")
        self.assertEqual(auto_res["company_share_amount"], "15000.00")

    def test_loss_vehicle_full_receipt_never_auto_confirms(self):
        investor = self._create_investor("AUTO-LOSS-1")
        vehicle = self._create_vehicle_and_purchase(
            "KL10A1004", investor=investor, purchase_cost="200000.00", investor_fund_amount="200000.00"
        )
        sale = self._create_sale(vehicle, "180000.00", key_suffix="loss", initial_receipt_amount="180000.00")
        self.assertNotIn("auto_result_confirmation", sale.data)
        self.assertEqual(VehicleCapitalRecovery.objects.filter(tenant=self.company, sale_id=sale.data["id"]).count(), 0)
        self.assertEqual(VehicleResultConfirmation.objects.filter(tenant=self.company, vehicle=vehicle).count(), 0)
        pos = self._financial_position(vehicle)
        self.assertEqual(pos["status"], "LOSS_REVIEW_REQUIRED")

    def test_unfunded_seller_payable_blocks_auto_result_confirmation(self):
        investor = self._create_investor("AUTO-UNFUNDED-1")
        vehicle = self._create_vehicle_and_purchase(
            "KL10A1005",
            investor=investor,
            purchase_cost="200000.00",
            investor_fund_amount="150000.00",
            running_capital_amount="0.00",
        )
        sale = self._create_sale(vehicle, "230000.00", key_suffix="unfunded", initial_receipt_amount="230000.00")
        self.assertNotIn("auto_result_confirmation", sale.data)
        self.assertEqual(VehicleResultConfirmation.objects.filter(tenant=self.company, vehicle=vehicle).count(), 0)

    def test_correct_sale_auto_reconfirms_unpaid_positive_result_when_clean(self):
        investor = self._create_investor("AUTO-CORR-1")
        vehicle = self._create_vehicle_and_purchase(
            "KL10A1006", investor=investor, purchase_cost="200000.00", investor_fund_amount="200000.00"
        )
        sale = self._create_sale(vehicle, "230000.00", key_suffix="corr", initial_receipt_amount="230000.00")
        self.assertEqual(sale.data["auto_result_confirmation"]["version"], 1)

        # Correcting buyer_name while keeping receivable == 0 and refund_payable == 0 auto-reconfirms as version 2.
        corr = self._post(
            f"sales/{sale.data['id']}/corrections/",
            {"buyer_name": "Updated Buyer Name", "reason": "Fix buyer spelling"},
            "corr-sale-clean-1",
        )
        self.assertEqual(corr.status_code, 201, corr.content)
        self.assertIsNotNone(corr.data.get("auto_result_confirmation"))
        self.assertEqual(corr.data["auto_result_confirmation"]["version"], 2)
        self.assertEqual(corr.data["auto_result_confirmation"]["investor_share_amount"], "15000.00")
        pos = self._financial_position(vehicle)
        self.assertTrue(pos["confirmed_result"]["is_current"])
        self.assertTrue(pos["capital_recovery"]["is_current"])
        self.assertTrue(pos["capital_recovery"]["is_complete"])

        # Increasing price creates open receivable -> must NOT auto-reconfirm (stays stale until collected).
        corr_open = self._post(
            f"sales/{sale.data['id']}/corrections/",
            {"sale_price": "240000.00", "reason": "Buyer agreed extra 10k"},
            "corr-sale-open-2",
        )
        self.assertEqual(corr_open.status_code, 201, corr_open.content)
        self.assertNotIn("auto_result_confirmation", corr_open.data)
        pos_open = self._financial_position(vehicle)
        self.assertFalse(pos_open["confirmed_result"]["is_current"])

        # Collecting the extra 10k auto-confirms version 3 with updated 40k profit (20k / 20k).
        extra = self._post(
            f"sales/{sale.data['id']}/receipts/",
            {"account_id": str(self.bank.pk), "amount": "10000.00", "reference": "EXTRA-10K"},
            "corr-sale-extra-3",
        )
        self.assertEqual(extra.status_code, 201, extra.content)
        self.assertEqual(extra.data["auto_result_confirmation"]["version"], 3)
        self.assertEqual(extra.data["auto_result_confirmation"]["result_amount"], "40000.00")
        self.assertEqual(extra.data["auto_result_confirmation"]["investor_share_amount"], "20000.00")

    def test_correct_sale_does_not_auto_reconfirm_after_profit_payment(self):
        investor = self._create_investor("AUTO-PAID-1")
        vehicle = self._create_vehicle_and_purchase(
            "KL10A1007", investor=investor, purchase_cost="200000.00", investor_fund_amount="200000.00"
        )
        sale = self._create_sale(vehicle, "230000.00", key_suffix="paid", initial_receipt_amount="230000.00")
        res_id = sale.data["auto_result_confirmation"]["id"]

        pay = self._inv_post(
            f"vehicle-results/{res_id}/profit-payments/",
            {"account_id": str(self.cash.pk), "amount": "1000.00", "effective_at": timezone.now().isoformat()},
            "pay-profit-1",
        )
        self.assertEqual(pay.status_code, 201, pay.content)

        corr = self._post(
            f"sales/{sale.data['id']}/corrections/",
            {"buyer_name": "Buyer After Payout", "reason": "Name update after payout"},
            "corr-after-paid-1",
        )
        self.assertEqual(corr.status_code, 201, corr.content)
        self.assertNotIn("auto_result_confirmation", corr.data)
        self.assertEqual(VehicleResultConfirmation.objects.filter(tenant=self.company, vehicle=vehicle).count(), 1)
