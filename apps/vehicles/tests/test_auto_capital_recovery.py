from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import CompanyRoleGrant
from apps.accounts.tests.test_users import make_user
from apps.accounting.models import AccountMovement, AccountingAccount
from apps.common.domain_mutations import DomainConflict
from apps.investment.fund_position import investor_fund_position
from apps.investment.models import (
    Investor,
    InvestorProfitShareAgreement,
    InvestorVehicleProfitPayment,
    VehicleCapitalRecovery,
    VehicleCapitalRecoveryReversal,
    VehicleResultConfirmation,
)
from apps.investment.services import create_vehicle_capital_recovery
from apps.tenants.models import Branch, BranchAssignment, CompanyModuleState, Tenant
from apps.vehicles.models import Vehicle


class AutoCapitalRecoveryTests(TestCase):
    def setUp(self):
        self.company = Tenant.objects.create(name="Auto Recovery Co", slug="auto-recovery-co")
        self.branch = Branch.objects.create(tenant=self.company, name="Pandikkad")
        self.company_accountant = make_user(
            "auto-rec-company-accountant", role="accountant", tenant=self.company
        )
        self.branch_accountant = make_user("auto-rec-branch-accountant", tenant=self.company)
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

    def _create_investor(self, name="MANSOORKA", credit_amount="492000.00"):
        self.client.force_authenticate(user=self.company_accountant)
        inv_resp = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/investment/investors/",
            {"name": name},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"inv-{name}",
        )
        self.assertEqual(inv_resp.status_code, 201, inv_resp.content)
        credit_resp = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/investment/fund/credits/",
            {
                "investor_id": inv_resp.data["id"],
                "branch_id": str(self.branch.pk),
                "account_id": str(self.cash.pk),
                "amount": credit_amount,
                "reference": f"CREDIT-{name}",
                "effective_at": (timezone.now() - timedelta(minutes=10)).isoformat(),
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"credit-{name}",
        )
        self.assertEqual(credit_resp.status_code, 201, credit_resp.content)
        investor = Investor.objects.get(pk=inv_resp.data["id"])
        InvestorProfitShareAgreement.objects.create(
            tenant=self.company,
            investor=investor,
            share_percentage=Decimal("50.0000"),
            effective_at=timezone.now() - timedelta(minutes=5),
            actor=self.company_accountant,
        )
        return investor

    def _create_vehicle_and_purchase(
        self, registration, *, investor, purchase_cost, investor_fund_amount, running_capital_amount="0.00"
    ):
        v_resp = self._post(
            "vehicles/",
            {"registration": registration, "model": "SUV", "branch_id": str(self.branch.pk)},
            f"veh-{registration}",
        )
        self.assertEqual(v_resp.status_code, 201, v_resp.content)
        vehicle = Vehicle.objects.get(pk=v_resp.data["id"])
        p_resp = self._post(
            "purchases/",
            {
                "vehicle_id": str(vehicle.pk),
                "branch_id": str(self.branch.pk),
                "purchase_cost": purchase_cost,
                "seller_name": "Seller",
                "investor_id": str(investor.pk),
                "investor_fund_amount": investor_fund_amount,
                "running_capital_amount": running_capital_amount,
                "initial_payment_amount": "0.00",
            },
            f"purch-{registration}",
        )
        self.assertEqual(p_resp.status_code, 201, p_resp.content)
        return vehicle

    def _create_sale(self, vehicle, sale_price, key_suffix="1", initial_receipt_amount=None):
        payload = {
            "vehicle_id": str(vehicle.pk),
            "branch_id": str(self.branch.pk),
            "sale_price": sale_price,
            "buyer_name": "Buyer",
            "buyer_phone": "9876543210",
        }
        if initial_receipt_amount is not None:
            payload["initial_receipt_amount"] = initial_receipt_amount
            payload["initial_receipt_account_id"] = str(self.bank.pk)
            payload["initial_receipt_reference"] = f"INIT-RCPT-{key_suffix}"
        resp = self._post("sales/", payload, f"sale-{vehicle.pk}-{key_suffix}")
        self.assertEqual(resp.status_code, 201, resp.content)
        return resp

    def test_partial_advance_receipt_auto_recovers_investor_principal_without_confirming_profit(self):
        # Mirrors production case KL02B9318 (investor MANSOORKA):
        # 200,000 principal funded from 492,000 credit -> 292,000 available before receipt.
        investor = self._create_investor(credit_amount="492000.00")
        vehicle = self._create_vehicle_and_purchase(
            "KL02B9318", investor=investor, purchase_cost="200000.00", investor_fund_amount="200000.00"
        )
        before = investor_fund_position(company=self.company, investor=investor)
        self.assertEqual(before.available, Decimal("292000.00"))

        sale = self._create_sale(vehicle, "225000.00")
        receipt = self._post(
            f"sales/{sale.data['id']}/receipts/",
            {"account_id": str(self.bank.pk), "amount": "5000.00", "reference": "fe"},
            "kl02b9318-rcpt-1",
            user=self.branch_accountant,
        )
        self.assertEqual(receipt.status_code, 201, receipt.content)
        self.assertEqual(receipt.data["auto_capital_recovery"]["investor_principal"], "5000.00")
        self.assertEqual(receipt.data["auto_capital_recovery"]["running_capital"], "0.00")

        after = investor_fund_position(company=self.company, investor=investor)
        self.assertEqual(after.available, Decimal("297000.00"))
        self.assertEqual(VehicleCapitalRecovery.objects.filter(tenant=self.company, sale_id=sale.data["id"]).count(), 1)
        self.assertEqual(VehicleResultConfirmation.objects.filter(tenant=self.company, sale_id=sale.data["id"]).count(), 0)
        self.assertEqual(InvestorVehicleProfitPayment.objects.filter(tenant=self.company, result_confirmation__sale_id=sale.data["id"]).count(), 0)

    def test_full_receipt_caps_at_principal_and_profit_excess_skips_extra_recovery(self):
        investor = self._create_investor(credit_amount="492000.00")
        vehicle = self._create_vehicle_and_purchase(
            "KL02B9319", investor=investor, purchase_cost="200000.00", investor_fund_amount="200000.00"
        )
        sale = self._create_sale(vehicle, "225000.00")
        r1 = self._post(
            f"sales/{sale.data['id']}/receipts/",
            {"account_id": str(self.bank.pk), "amount": "200000.00", "reference": "FULL-PRIN"},
            "full-prin-1",
            user=self.branch_accountant,
        )
        self.assertEqual(r1.status_code, 201, r1.content)
        self.assertEqual(r1.data["auto_capital_recovery"]["investor_principal"], "200000.00")
        self.assertEqual(r1.data["auto_capital_recovery"]["running_capital"], "0.00")

        r2 = self._post(
            f"sales/{sale.data['id']}/receipts/",
            {"account_id": str(self.bank.pk), "amount": "25000.00", "reference": "PROFIT-EXCESS"},
            "profit-excess-2",
            user=self.branch_accountant,
        )
        self.assertEqual(r2.status_code, 201, r2.content)
        self.assertIsNone(r2.data["auto_capital_recovery"])
        self.assertEqual(VehicleCapitalRecovery.objects.filter(tenant=self.company, sale_id=sale.data["id"]).count(), 1)
        self.assertEqual(investor_fund_position(company=self.company, investor=investor).available, Decimal("492000.00"))

    def test_initial_receipt_in_create_sale_auto_posts_recovery(self):
        investor = self._create_investor(credit_amount="492000.00")
        vehicle = self._create_vehicle_and_purchase(
            "KL02B9320", investor=investor, purchase_cost="200000.00", investor_fund_amount="200000.00"
        )
        sale = self._create_sale(vehicle, "225000.00", key_suffix="init", initial_receipt_amount="5000.00")
        self.assertEqual(sale.data["auto_capital_recovery"]["investor_principal"], "5000.00")
        self.assertEqual(sale.data["auto_capital_recovery"]["running_capital"], "0.00")
        self.assertEqual(investor_fund_position(company=self.company, investor=investor).available, Decimal("297000.00"))

    def test_mixed_investor_and_running_capital_recovers_investor_principal_first(self):
        investor = self._create_investor(credit_amount="10000.00")
        vehicle = self._create_vehicle_and_purchase(
            "KL02B9321",
            investor=investor,
            purchase_cost="10000.00",
            investor_fund_amount="6000.00",
            running_capital_amount="4000.00",
        )
        sale = self._create_sale(vehicle, "12000.00")

        r1 = self._post(
            f"sales/{sale.data['id']}/receipts/",
            {"account_id": str(self.bank.pk), "amount": "4000.00", "reference": "MIX-1"},
            "mix-1",
            user=self.branch_accountant,
        )
        self.assertEqual(r1.status_code, 201, r1.content)
        self.assertEqual(r1.data["auto_capital_recovery"]["investor_principal"], "4000.00")
        self.assertEqual(r1.data["auto_capital_recovery"]["running_capital"], "0.00")

        r2 = self._post(
            f"sales/{sale.data['id']}/receipts/",
            {"account_id": str(self.bank.pk), "amount": "4000.00", "reference": "MIX-2"},
            "mix-2",
            user=self.branch_accountant,
        )
        self.assertEqual(r2.status_code, 201, r2.content)
        self.assertEqual(r2.data["auto_capital_recovery"]["investor_principal"], "2000.00")
        self.assertEqual(r2.data["auto_capital_recovery"]["running_capital"], "2000.00")

        r3 = self._post(
            f"sales/{sale.data['id']}/receipts/",
            {"account_id": str(self.bank.pk), "amount": "4000.00", "reference": "MIX-3"},
            "mix-3",
            user=self.branch_accountant,
        )
        self.assertEqual(r3.status_code, 201, r3.content)
        self.assertEqual(r3.data["auto_capital_recovery"]["investor_principal"], "0.00")
        self.assertEqual(r3.data["auto_capital_recovery"]["running_capital"], "2000.00")

        self.assertEqual(investor_fund_position(company=self.company, investor=investor).available, Decimal("10000.00"))

    def test_duplicate_idempotent_receipt_and_manual_recovery_do_not_double_recover(self):
        investor = self._create_investor(credit_amount="492000.00")
        vehicle = self._create_vehicle_and_purchase(
            "KL02B9322", investor=investor, purchase_cost="200000.00", investor_fund_amount="200000.00"
        )
        sale = self._create_sale(vehicle, "225000.00")
        body = {"account_id": str(self.bank.pk), "amount": "5000.00", "reference": "DUP-RCPT"}
        first = self._post(f"sales/{sale.data['id']}/receipts/", body, "dup-key", user=self.branch_accountant)
        replay = self._post(f"sales/{sale.data['id']}/receipts/", body, "dup-key", user=self.branch_accountant)
        self.assertEqual(first.status_code, 201, first.content)
        self.assertEqual(replay.status_code, 201, replay.content)
        self.assertEqual(first.data["auto_capital_recovery"]["id"], replay.data["auto_capital_recovery"]["id"])
        self.assertEqual(VehicleCapitalRecovery.objects.filter(tenant=self.company, sale_id=sale.data["id"]).count(), 1)

        self.client.force_authenticate(user=self.company_accountant)
        pos = self.client.get(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/vehicles/{vehicle.pk}/financial-position/"
        )
        with self.assertRaises(DomainConflict) as ctx:
            create_vehicle_capital_recovery(
                actor=self.company_accountant,
                company_id=self.company.pk,
                sale_id=sale.data["id"],
                expected_source_version=pos.data["source_version"],
                reason="Attempt manual duplicate recovery",
                key="manual-dup-rec",
                path="/internal-test/capital-recovery/",
            )
        self.assertEqual(ctx.exception.detail["code"], "RECOVERY_NOT_AVAILABLE")

    def test_sale_reversal_after_auto_recovery_reverses_recovery_and_restores_fund(self):
        investor = self._create_investor(credit_amount="492000.00")
        vehicle = self._create_vehicle_and_purchase(
            "KL02B9323", investor=investor, purchase_cost="200000.00", investor_fund_amount="200000.00"
        )
        sale = self._create_sale(vehicle, "225000.00")
        receipt = self._post(
            f"sales/{sale.data['id']}/receipts/",
            {"account_id": str(self.bank.pk), "amount": "5000.00", "reference": "REV-RCPT"},
            "rev-rcpt",
            user=self.branch_accountant,
        )
        self.assertEqual(receipt.status_code, 201, receipt.content)
        self.assertEqual(investor_fund_position(company=self.company, investor=investor).available, Decimal("297000.00"))

        rev = self._post(
            f"sales/{sale.data['id']}/reverse/",
            {"reason": "Buyer cancelled deal", "account_id": str(self.bank.pk)},
            "rev-sale",
            user=self.company_accountant,
        )
        self.assertEqual(rev.status_code, 201, rev.content)
        self.assertEqual(VehicleCapitalRecoveryReversal.objects.filter(tenant=self.company, sale_id=sale.data["id"]).count(), 1)
        self.assertEqual(investor_fund_position(company=self.company, investor=investor).available, Decimal("292000.00"))

    def test_loss_vehicle_receipt_skips_auto_recovery_for_manual_review(self):
        investor = self._create_investor(credit_amount="492000.00")
        vehicle = self._create_vehicle_and_purchase(
            "KL02B9324", investor=investor, purchase_cost="200000.00", investor_fund_amount="200000.00"
        )
        sale = self._create_sale(vehicle, "180000.00")
        movements_before = AccountMovement.objects.count()
        receipt = self._post(
            f"sales/{sale.data['id']}/receipts/",
            {"account_id": str(self.bank.pk), "amount": "5000.00", "reference": "LOSS-RCPT"},
            "loss-rcpt",
            user=self.branch_accountant,
        )
        self.assertEqual(receipt.status_code, 201, receipt.content)
        self.assertIsNone(receipt.data["auto_capital_recovery"])
        self.assertEqual(VehicleCapitalRecovery.objects.filter(tenant=self.company, sale_id=sale.data["id"]).count(), 0)
        self.assertEqual(AccountMovement.objects.count(), movements_before + 1)
