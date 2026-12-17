"""Regression tests for VIRMS Wave 2 Audit fixes (W2-F01 through W2-F11)."""

from datetime import datetime, timedelta, timezone as dt_timezone
from decimal import Decimal

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import CompanyRoleGrant
from apps.accounts.tests.test_users import make_user
from apps.investment.models import Investor, InvestorProfitShareAgreement
from apps.tenants.models import Branch, BranchAssignment
from apps.vehicles.models import Vehicle


class Wave2AuditFixesTests(TestCase):
    def setUp(self):
        from apps.vehicles.tests.test_sale_api import VehicleSaleApiTests as _SaleBase

        self._sale_base = _SaleBase
        _SaleBase.setUp(self)
        self.add_revision("investor_portal", 1)
        self.other_branch = Branch.objects.create(tenant=self.company, name="West")

        self.other_branch_accountant = make_user("w2-other-branch-acct", tenant=self.company)
        m_other = self.other_branch_accountant.tenant_memberships.get(tenant=self.company)
        CompanyRoleGrant.objects.create(
            membership=m_other,
            role="accountant",
            branch=self.other_branch,
            assigned_by=self.company_accountant,
        )
        BranchAssignment.objects.create(
            membership=m_other,
            branch=self.other_branch,
            assigned_by=self.company_accountant,
        )

    def add_revision(self, *args, **kwargs):
        return self._sale_base.add_revision(self, *args, **kwargs)

    def post(self, *args, **kwargs):
        return self._sale_base.post(self, *args, **kwargs)

    def create_vehicle(self, registration="KL 11 P 5050", branch=None):
        branch = branch or self.branch
        response = self.post(
            "vehicles/",
            {"registration": registration, "model": "Hatchback", "branch_id": str(branch.pk)},
            f"vehicle-{registration}",
        )
        self.assertEqual(response.status_code, 201, response.content)
        return Vehicle.objects.get(pk=response.data["id"])

    def create_investor(self, registration="one", credit_effective_at=None, credit_amount="10000.00"):
        res = self.inv_post("investors/", {"name": registration}, f"w2-inv-{registration}")
        self.assertEqual(res.status_code, 201, res.content)
        investor = Investor.objects.get(pk=res.data["id"])
        if credit_amount is not None and Decimal(credit_amount) > 0:
            cred = self.inv_post(
                "fund/credits/",
                {
                    "investor_id": str(investor.pk),
                    "branch_id": str(self.branch.pk),
                    "account_id": str(self.cash.pk),
                    "amount": credit_amount,
                    "reference": f"W2-CR-{registration}",
                    "effective_at": (credit_effective_at or timezone.now() - timedelta(minutes=2)).isoformat(),
                },
                f"w2-cred-{registration}",
            )
            self.assertEqual(cred.status_code, 201, cred.content)
        return investor

    def create_purchase(self, *args, **kwargs):
        return self._sale_base.create_purchase(self, *args, **kwargs)

    def create_sale(self, *args, **kwargs):
        return self._sale_base.create_sale(self, *args, **kwargs)

    def financial_position(self, *args, **kwargs):
        return self._sale_base.financial_position(self, *args, **kwargs)

    def inv_path(self, suffix):
        return f"/api/v1/tenants/{self.company.pk}/investment/{suffix}"

    def inv_post(self, suffix, body, key, user=None):
        self.client.force_authenticate(user=user or self.company_accountant)
        return self.client.post(
            self.inv_path(suffix),
            body,
            format="json",
            HTTP_IDEMPOTENCY_KEY=key,
        )

    def inv_get(self, suffix, user=None):
        self.client.force_authenticate(user=user or self.company_accountant)
        return self.client.get(self.inv_path(suffix))

    def _setup_investor(self, name, *, credit_amount="10000.00", share="50.0000", credit_at=None, key_tag="w2"):
        credit_at = credit_at or datetime(2026, 1, 1, 10, 0, tzinfo=dt_timezone.utc)
        investor = self.create_investor(name, credit_effective_at=credit_at, credit_amount=credit_amount)
        InvestorProfitShareAgreement.objects.create(
            tenant=self.company,
            investor=investor,
            share_percentage=Decimal(share),
            effective_at=credit_at - timedelta(hours=1),
            actor=self.company_accountant,
        )
        return investor

    def test_w2_f01_list_profit_positions_endpoint_and_overdraft_refill(self):
        credit_at = datetime(2026, 1, 1, 10, 0, tzinfo=dt_timezone.utc)
        investor = self._setup_investor("W2 F01 Investor", credit_amount="10000.00", credit_at=credit_at)

        v1 = self.create_vehicle("KL 11 W2 0101")
        p1 = self.post(
            "purchases/",
            {
                "vehicle_id": str(v1.pk),
                "branch_id": str(self.branch.pk),
                "purchase_cost": "10000.00",
                "seller_name": "Seller F01-1",
                "investor_id": str(investor.pk),
                "investor_fund_amount": "10000.00",
                "running_capital_amount": "0.00",
                "initial_payment_amount": "0.00",
                "purchased_at": datetime(2026, 1, 5, 10, 0, tzinfo=dt_timezone.utc).isoformat(),
            },
            "w2-f01-p1",
        )
        self.assertEqual(p1.status_code, 201, p1.content)
        s1 = self.post(
            "sales/",
            {
                "vehicle_id": str(v1.pk),
                "branch_id": str(self.branch.pk),
                "sale_price": "14000.00",
                "buyer_name": "Buyer F01",
                "buyer_phone": "9000000101",
                "sold_at": datetime(2026, 2, 1, 10, 0, tzinfo=dt_timezone.utc).isoformat(),
            },
            "w2-f01-s1",
        )
        self.assertEqual(s1.status_code, 201, s1.content)
        rcpt1 = self.post(
            f"sales/{s1.data['id']}/receipts/",
            {
                "account_id": str(self.bank.pk),
                "amount": "14000.00",
                "reference": "W2-F01-R1",
                "effective_at": datetime(2026, 2, 2, 10, 0, tzinfo=dt_timezone.utc).isoformat(),
            },
            "w2-f01-r1",
        )
        self.assertEqual(rcpt1.status_code, 201, rcpt1.content)

        pos1 = self.financial_position(v1).data
        rec1 = self.inv_post(
            f"sales/{s1.data['id']}/capital-recoveries/",
            {"expected_source_version": pos1["source_version"], "reason": "Recover v1"},
            "w2-f01-rec1",
        )
        self.assertEqual(rec1.status_code, 201, rec1.content)
        pos1 = self.financial_position(v1).data
        conf1 = self.post(
            f"vehicles/{v1.pk}/financial-position/confirm/",
            {"expected_source_version": pos1["source_version"], "reason": "Confirm 4000 profit"},
            "w2-f01-c1",
        )
        self.assertEqual(conf1.status_code, 201, conf1.content)

        # Create overdraft by funding V2 12,000 when available fund is 10,000 (-2,000 overdraft)
        v2 = self.create_vehicle("KL 11 W2 0102")
        p2 = self.post(
            "purchases/",
            {
                "vehicle_id": str(v2.pk),
                "branch_id": str(self.branch.pk),
                "purchase_cost": "12000.00",
                "seller_name": "Seller F01-2",
                "investor_id": str(investor.pk),
                "investor_fund_amount": "12000.00",
                "running_capital_amount": "0.00",
                "initial_payment_amount": "0.00",
                "purchased_at": datetime(2026, 2, 10, 10, 0, tzinfo=dt_timezone.utc).isoformat(),
            },
            "w2-f01-p2",
        )
        self.assertEqual(p2.status_code, 201, p2.content)

        refill = self.inv_post(
            f"vehicle-results/{conf1.data['id']}/overdraft-refills/",
            {
                "amount": "500.00",
                "effective_at": datetime(2026, 2, 12, 10, 0, tzinfo=dt_timezone.utc).isoformat(),
                "reason": "Apply 500 profit to overdraft",
            },
            "w2-f01-refill",
        )
        self.assertEqual(refill.status_code, 201, refill.content)

        p1_data = self.inv_get(f"investors/{investor.pk}/profit-periods/").data["periods"][0]
        snap = self.inv_post(
            f"investors/{investor.pk}/profit-period-reconciliations/",
            {
                "period_start": p1_data["period_start"],
                "expected_source_version": p1_data["source_version"],
                "reason": "Reconcile P1",
            },
            "w2-f01-snap",
        )
        self.assertEqual(snap.status_code, 201, snap.content)
        ppos = self.inv_post(
            f"investors/{investor.pk}/profit-positions/",
            {
                "reconciliation_id": snap.data["id"],
                "expected_source_version": p1_data["source_version"],
                "reason": "Confirm P1 position",
            },
            "w2-f01-ppos",
        )
        self.assertEqual(ppos.status_code, 201, ppos.content)

        listed = self.inv_get(f"investors/{investor.pk}/profit-positions/")
        self.assertEqual(listed.status_code, 200, listed.content)
        rows = listed.data["results"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["overdraft_refill_applied"], "500.00")
        self.assertEqual(rows[0]["amount"], "1500.00")

    def test_w2_f03_capital_recovery_after_expense_refund_multi_lot(self):
        credit_at = datetime(2026, 1, 1, 10, 0, tzinfo=dt_timezone.utc)
        investor = self._setup_investor("W2 F03 Investor", credit_amount="3000.00", credit_at=credit_at)
        lot2 = self.inv_post(
            "fund/credits/",
            {
                "investor_id": str(investor.pk),
                "branch_id": str(self.branch.pk),
                "account_id": str(self.cash.pk),
                "amount": "3000.00",
                "reference": "W2-F03-LOT2",
                "effective_at": (credit_at + timedelta(days=1)).isoformat(),
            },
            "w2-f03-lot2",
        )
        self.assertEqual(lot2.status_code, 201, lot2.content)

        veh = self.create_vehicle("KL 11 W2 0301")
        purch = self.post(
            "purchases/",
            {
                "vehicle_id": str(veh.pk),
                "branch_id": str(self.branch.pk),
                "purchase_cost": "2000.00",
                "seller_name": "Seller F03",
                "investor_id": str(investor.pk),
                "investor_fund_amount": "2000.00",
                "running_capital_amount": "0.00",
                "initial_payment_amount": "0.00",
                "purchased_at": (credit_at + timedelta(days=2)).isoformat(),
            },
            "w2-f03-p",
        )
        self.assertEqual(purch.status_code, 201, purch.content)
        from apps.inventory.models import InventoryProduct
        from apps.investment.models import InvestorFundUseAdjustment

        product = InventoryProduct.objects.create(
            company=self.company,
            branch=self.branch,
            name="W2 F03 Engine Kit",
            sku="W2-F03-KIT",
            purchase_price=Decimal("3000.00"),
            retail_price=Decimal("3500.00"),
            default_fitting_charge=Decimal("0.00"),
            stock_qty=Decimal("5.00"),
        )
        exp = self.post(
            f"vehicles/{veh.pk}/expenses/",
            {
                "description": "Multi-lot engine overhaul",
                "inventory_product_id": str(product.pk),
                "inventory_quantity": "1.00",
                "inventory_price_type": "PURCHASE",
                "fitting_charge": "0.00",
                "investor_id": str(investor.pk),
                "investor_fund_amount": "3000.00",
                "running_capital_amount": "0.00",
                "effective_at": (credit_at + timedelta(days=3)).isoformat(),
            },
            "w2-f03-exp",
        )
        self.assertEqual(exp.status_code, 201, exp.content)
        exp_pay = self.post(
            f"expenses/{exp.data['id']}/installments/",
            {
                "account_id": str(self.bank.pk),
                "amount": "3000.00",
                "reference": "W2-F03-EXP-PAY",
                "effective_at": (credit_at + timedelta(days=3, hours=1)).isoformat(),
            },
            "w2-f03-exp-pay",
        )
        self.assertEqual(exp_pay.status_code, 201, exp_pay.content)
        exp2 = self.post(
            f"vehicles/{veh.pk}/expenses/",
            {
                "amount": "1000.00",
                "description": "Lot 2 paint touchup",
                "investor_id": str(investor.pk),
                "investor_fund_amount": "1000.00",
                "running_capital_amount": "0.00",
                "effective_at": (credit_at + timedelta(days=3, hours=2)).isoformat(),
            },
            "w2-f03-exp2",
        )
        self.assertEqual(exp2.status_code, 201, exp2.content)
        exp_ref = self.post(
            f"expenses/{exp.data['id']}/refunds/",
            {
                "account_id": str(self.bank.pk),
                "amount": "3000.00",
                "effective_at": (credit_at + timedelta(days=4)).isoformat(),
            },
            "w2-f03-exp-ref",
        )
        self.assertEqual(exp_ref.status_code, 201, exp_ref.content)
        self.assertTrue(
            InvestorFundUseAdjustment.objects.filter(
                expense_refund__expense_id=exp.data["id"]
            ).exists()
        )

        sale = self.post(
            "sales/",
            {
                "vehicle_id": str(veh.pk),
                "branch_id": str(self.branch.pk),
                "sale_price": "6000.00",
                "buyer_name": "Buyer F03",
                "buyer_phone": "9000000301",
                "sold_at": (credit_at + timedelta(days=10)).isoformat(),
            },
            "w2-f03-sale",
        )
        self.assertEqual(sale.status_code, 201, sale.content)
        rcpt = self.post(
            f"sales/{sale.data['id']}/receipts/",
            {
                "account_id": str(self.bank.pk),
                "amount": "6000.00",
                "reference": "W2-F03-RCPT",
                "effective_at": (credit_at + timedelta(days=11)).isoformat(),
            },
            "w2-f03-rcpt",
        )
        self.assertEqual(rcpt.status_code, 201, rcpt.content)

        pos = self.financial_position(veh).data
        rec = self.inv_post(
            f"sales/{sale.data['id']}/capital-recoveries/",
            {"expected_source_version": pos["source_version"], "reason": "Recover after expense refund"},
            "w2-f03-rec",
        )
        self.assertEqual(rec.status_code, 201, rec.content)
        self.assertEqual(rec.data["investor_principal"], "3000.00")

    def test_w2_f04_exit_profit_payment_when_unrecovered_principal_absorbs_loss(self):
        credit_at = datetime(2026, 1, 1, 10, 0, tzinfo=dt_timezone.utc)
        investor = self._setup_investor("W2 F04 Investor", credit_amount="20000.00", credit_at=credit_at)
        inv_user = make_user("w2-f04-inv", role="investor", tenant=self.company)
        self.assertEqual(
            self.inv_post(f"investors/{investor.pk}/portal-binding/", {"account_id": str(inv_user.pk)}, "w2-f04-bind").status_code,
            201,
        )

        # Profit vehicle (+4000 profit -> +2000 investor share)
        v1 = self.create_vehicle("KL 11 W2 0401")
        self.post(
            "purchases/",
            {
                "vehicle_id": str(v1.pk), "branch_id": str(self.branch.pk),
                "purchase_cost": "5000.00", "seller_name": "S1",
                "investor_id": str(investor.pk), "investor_fund_amount": "5000.00",
                "running_capital_amount": "0.00", "initial_payment_amount": "0.00",
                "purchased_at": datetime(2026, 1, 10, 10, 0, tzinfo=dt_timezone.utc).isoformat(),
            },
            "w2-f04-p1",
        )
        s1 = self.post(
            "sales/",
            {
                "vehicle_id": str(v1.pk), "branch_id": str(self.branch.pk),
                "sale_price": "9000.00", "buyer_name": "B1", "buyer_phone": "9000000401",
                "sold_at": datetime(2026, 2, 1, 10, 0, tzinfo=dt_timezone.utc).isoformat(),
            },
            "w2-f04-s1",
        )
        self.post(
            f"sales/{s1.data['id']}/receipts/",
            {"account_id": str(self.bank.pk), "amount": "9000.00", "reference": "W2-F04-R1",
             "effective_at": datetime(2026, 2, 2, 10, 0, tzinfo=dt_timezone.utc).isoformat()},
            "w2-f04-r1",
        )
        pos1 = self.financial_position(v1).data
        rec1 = self.inv_post(
            f"sales/{s1.data['id']}/capital-recoveries/",
            {"expected_source_version": pos1["source_version"], "reason": "Recover v1"},
            "w2-f04-rec1",
        )
        self.assertEqual(rec1.status_code, 201, rec1.content)
        pos1 = self.financial_position(v1).data
        c1 = self.post(
            f"vehicles/{v1.pk}/financial-position/confirm/",
            {"expected_source_version": pos1["source_version"], "reason": "Confirm profit v1"},
            "w2-f04-c1",
        )
        self.assertEqual(c1.status_code, 201, c1.content)

        # Loss vehicle: cost 10000 Investor Fund, sold 6000 -> recovered 6000 (4000 unrecovered).
        # Loss 4000: investor_loss 2000, company_loss 2000 (restored into Fund).
        # _effective_offsetable_investor_loss = max(0, 2000 - (10000 - (6000 + 2000))) = 0.00.
        v2 = self.create_vehicle("KL 11 W2 0402")
        self.post(
            "purchases/",
            {
                "vehicle_id": str(v2.pk), "branch_id": str(self.branch.pk),
                "purchase_cost": "10000.00", "seller_name": "S2",
                "investor_id": str(investor.pk), "investor_fund_amount": "10000.00",
                "running_capital_amount": "0.00", "initial_payment_amount": "0.00",
                "purchased_at": datetime(2026, 2, 10, 10, 0, tzinfo=dt_timezone.utc).isoformat(),
            },
            "w2-f04-p2",
        )
        s2 = self.post(
            "sales/",
            {
                "vehicle_id": str(v2.pk), "branch_id": str(self.branch.pk),
                "sale_price": "6000.00", "buyer_name": "B2", "buyer_phone": "9000000402",
                "sold_at": datetime(2026, 2, 20, 10, 0, tzinfo=dt_timezone.utc).isoformat(),
            },
            "w2-f04-s2",
        )
        self.post(
            f"sales/{s2.data['id']}/receipts/",
            {"account_id": str(self.bank.pk), "amount": "6000.00", "reference": "W2-F04-R2",
             "effective_at": datetime(2026, 2, 21, 10, 0, tzinfo=dt_timezone.utc).isoformat()},
            "w2-f04-r2",
        )
        pos2 = self.financial_position(v2).data
        c2 = self.post(
            f"vehicles/{v2.pk}/financial-position/confirm/",
            {
                "expected_source_version": pos2["source_version"],
                "reason": "Confirm Loss 2000/2000",
                "investor_loss_amount": "2000.00",
                "company_loss_amount": "2000.00",
            },
            "w2-f04-c2",
        )
        self.assertEqual(c2.status_code, 201, c2.content)
        pos2 = self.financial_position(v2).data
        rec2 = self.inv_post(
            f"sales/{s2.data['id']}/capital-recoveries/",
            {"expected_source_version": pos2["source_version"], "reason": "Recover v2 partial"},
            "w2-f04-rec2",
        )
        self.assertEqual(rec2.status_code, 201, rec2.content)

        # Reconcile Period 1 profit position (+2000)
        p1 = self.inv_get(f"investors/{investor.pk}/profit-periods/").data["periods"][0]
        snap = self.inv_post(
            f"investors/{investor.pk}/profit-period-reconciliations/",
            {"period_start": p1["period_start"], "expected_source_version": p1["source_version"], "reason": "Rec P1"},
            "w2-f04-snap",
        )
        ppos = self.inv_post(
            f"investors/{investor.pk}/profit-positions/",
            {"reconciliation_id": snap.data["id"], "expected_source_version": p1["source_version"], "reason": "Pos P1"},
            "w2-f04-ppos",
        )
        self.assertEqual(ppos.status_code, 201, ppos.content)

        # Exit Request -> return principal -> Exit Profit Payment succeeds cleanly under SQL 0072
        exit_req = self.inv_post(
            "portal/self/exit-requests/", {"terms_accepted": True}, "w2-f04-exit", user=inv_user,
        )
        self.assertEqual(exit_req.status_code, 201, exit_req.content)
        settle = self.inv_get(f"investors/{investor.pk}/exit-requests/{exit_req.data['id']}/settlement/").data
        self.assertEqual(settle["residual_confirmed_loss"], "0.00")

        prin_pay = self.inv_post(
            f"investors/{investor.pk}/exit-requests/{exit_req.data['id']}/principal-payments/",
            {
                "branch_id": str(self.branch.pk),
                "account_id": str(self.cash.pk),
                "amount": settle["principal_available"],
                "reference": "W2-F04-PRIN",
                "effective_at": timezone.now().isoformat(),
                "expected_source_version": settle["source_version"],
                "reason": "Return remaining principal",
            },
            "w2-f04-prin",
        )
        self.assertEqual(prin_pay.status_code, 201, prin_pay.content)
        settle2 = self.inv_get(f"investors/{investor.pk}/exit-requests/{exit_req.data['id']}/settlement/").data
        prof_pay = self.inv_post(
            f"investors/{investor.pk}/exit-requests/{exit_req.data['id']}/profit-payments/",
            {
                "position_id": ppos.data["id"],
                "branch_id": str(self.branch.pk),
                "account_id": str(self.bank.pk),
                "amount": "2000.00",
                "effective_at": timezone.now().isoformat(),
                "expected_source_version": settle2["source_version"],
                "reason": "Exit Profit payout with unrecovered principal absorbing loss",
            },
            "w2-f04-prof",
        )
        self.assertEqual(prof_pay.status_code, 201, prof_pay.content)

    def _create_confirmed_deal(self, investor, *, reg, branch, sale_price, is_loss=False, tag=""):
        eff = datetime(2026, 2, 1, 10, 0, tzinfo=dt_timezone.utc)
        veh = self.create_vehicle(reg, branch=branch)
        self.post(
            "purchases/",
            {
                "vehicle_id": str(veh.pk), "branch_id": str(branch.pk),
                "purchase_cost": "4000.00", "seller_name": f"S-{tag}",
                "investor_id": str(investor.pk), "investor_fund_amount": "4000.00",
                "running_capital_amount": "0.00", "initial_payment_amount": "0.00",
                "purchased_at": (eff - timedelta(days=5)).isoformat(),
            },
            f"w2-p-{tag}",
        )
        sale = self.post(
            "sales/",
            {
                "vehicle_id": str(veh.pk), "branch_id": str(branch.pk),
                "sale_price": sale_price, "buyer_name": f"B-{tag}", "buyer_phone": "9000000501",
                "sold_at": eff.isoformat(),
            },
            f"w2-s-{tag}",
        )
        self.post(
            f"sales/{sale.data['id']}/receipts/",
            {"account_id": str(self.bank.pk), "amount": sale_price, "reference": f"REF-{tag}",
             "effective_at": (eff + timedelta(hours=1)).isoformat()},
            f"w2-r-{tag}",
        )
        pos = self.financial_position(veh).data
        self.inv_post(
            f"sales/{sale.data['id']}/capital-recoveries/",
            {"expected_source_version": pos["source_version"], "reason": f"Rec {tag}"},
            f"w2-rec-{tag}",
        )
        pos = self.financial_position(veh).data
        body = {"expected_source_version": pos["source_version"], "reason": f"Confirm {tag}"}
        if is_loss:
            body["investor_loss_amount"] = "500.00"
            body["company_loss_amount"] = "500.00"
        conf = self.post(f"vehicles/{veh.pk}/financial-position/confirm/", body, f"w2-c-{tag}")
        self.assertEqual(conf.status_code, 201, conf.content)
        return conf.data["id"]

    def test_w2_f06_branch_accountant_reverse_same_branch_vs_cross_branch_offset(self):
        credit_at = datetime(2026, 1, 1, 10, 0, tzinfo=dt_timezone.utc)
        investor = self._setup_investor("W2 F06 Investor", credit_amount="30000.00", credit_at=credit_at)

        loss_a = self._create_confirmed_deal(investor, reg="KL 11 W2 0601", branch=self.branch, sale_price="3000.00", is_loss=True, tag="la")
        profit_a = self._create_confirmed_deal(investor, reg="KL 11 W2 0602", branch=self.branch, sale_price="6000.00", is_loss=False, tag="pa")
        loss_b = self._create_confirmed_deal(investor, reg="KL 11 W2 0603", branch=self.other_branch, sale_price="3000.00", is_loss=True, tag="lb")

        same_off = self.inv_post(
            f"vehicle-results/{loss_a}/profit-loss-offsets/",
            {"profit_result_id": profit_a, "amount": "500.00", "reason": "Same branch offset"},
            "w2-f06-same-off",
            user=self.branch_accountant,
        )
        self.assertEqual(same_off.status_code, 201, same_off.content)

        # Foreign Branch Accountant is denied; owning Branch Accountant succeeds
        denied_other = self.inv_post(
            f"loss-offsets/{same_off.data['offset_id']}/reverse/",
            {"reason": "Wrong branch attempt"},
            "w2-f06-rev-denied",
            user=self.other_branch_accountant,
        )
        self.assertEqual(denied_other.status_code, 403, denied_other.content)

        ok_same = self.inv_post(
            f"loss-offsets/{same_off.data['offset_id']}/reverse/",
            {"reason": "Reverse own branch offset"},
            "w2-f06-rev-ok",
            user=self.branch_accountant,
        )
        self.assertEqual(ok_same.status_code, 201, ok_same.content)

        # Cross-branch offset: Branch Accountant cannot reverse, Company Accountant can
        cross_off = self.inv_post(
            f"vehicle-results/{loss_b}/profit-loss-offsets/",
            {"profit_result_id": profit_a, "amount": "500.00", "reason": "Cross branch offset"},
            "w2-f06-cross-off",
            user=self.company_accountant,
        )
        self.assertEqual(cross_off.status_code, 201, cross_off.content)

        denied_branch_cross = self.inv_post(
            f"loss-offsets/{cross_off.data['offset_id']}/reverse/",
            {"reason": "Branch accountant cannot reverse cross-branch"},
            "w2-f06-cross-denied",
            user=self.branch_accountant,
        )
        self.assertEqual(denied_branch_cross.status_code, 403, denied_branch_cross.content)

        ok_company_cross = self.inv_post(
            f"loss-offsets/{cross_off.data['offset_id']}/reverse/",
            {"reason": "Company accountant reverses cross-branch"},
            "w2-f06-cross-ok",
            user=self.company_accountant,
        )
        self.assertEqual(ok_company_cross.status_code, 201, ok_company_cross.content)

    def test_w2_f07_self_fund_history_preserves_pre_attribution_amendment(self):
        t0 = timezone.now() - timedelta(days=5)
        inv_a = self.create_investor("W2 F07 A", credit_amount="10000.00", credit_effective_at=t0)
        inv_b = self.create_investor("W2 F07 B", credit_amount="0.00")
        user_a = make_user("w2-f07-ua", role="investor", tenant=self.company)
        user_b = make_user("w2-f07-ub", role="investor", tenant=self.company)
        self.assertEqual(self.inv_post(f"investors/{inv_a.pk}/portal-binding/", {"account_id": str(user_a.pk)}, "f07-ba").status_code, 201)
        self.assertEqual(self.inv_post(f"investors/{inv_b.pk}/portal-binding/", {"account_id": str(user_b.pk)}, "f07-bb").status_code, 201)

        credit_id = inv_a.fund_credits.first().pk
        amend = self.inv_post(
            f"fund/credits/{credit_id}/edit/",
            {
                "mode": "REVERSE_AND_REPLACE",
                "amount": "15000.00",
                "account_id": str(self.cash.pk),
                "reference": "W2-F07-AMENDED",
                "effective_at": (t0 + timedelta(hours=1)).isoformat(),
                "reason": "Amend deposit to 15,000 before attribution",
            },
            "w2-f07-amend",
        )
        self.assertEqual(amend.status_code, 200, amend.content)

        corr = self.inv_post(
            f"fund/credits/{credit_id}/corrections/",
            {"to_investor_id": str(inv_b.pk), "reason": "Move amended credit to B"},
            "w2-f07-corr",
        )
        self.assertEqual(corr.status_code, 201, corr.content)

        hist_a = self.inv_get("portal/self/fund-history/", user=user_a)
        self.assertEqual(hist_a.status_code, 200, hist_a.content)
        rows_a = hist_a.data["results"]
        self.assertEqual(
            {r["activity_type"] for r in rows_a},
            {"FUND_CREDIT", "FUND_CREDIT_AMENDMENT", "CREDIT_ATTRIBUTION_OUT"},
        )
        self.assertEqual(sum(Decimal(r["amount"]) for r in rows_a), Decimal("0.00"))

        hist_b = self.inv_get("portal/self/fund-history/", user=user_b)
        self.assertEqual(hist_b.status_code, 200, hist_b.content)
        rows_b = hist_b.data["results"]
        self.assertEqual([r["activity_type"] for r in rows_b], ["CREDIT_ATTRIBUTION_IN"])
        self.assertEqual(sum(Decimal(r["amount"]) for r in rows_b), Decimal("15000.00"))

    @override_settings(DJANGO_ENV="production")
    def test_w2_f08_sync_mullas_sheets_refuses_reset_in_production(self):
        with self.assertRaises(CommandError) as exc:
            call_command("sync_mullas_sheets", "--reset-transactions")
        self.assertIn("production", str(exc.exception).lower())

    def test_w2_f11_exit_request_cancellation_reason_exposed(self):
        inv = self._setup_investor("W2 F11 Investor", credit_amount="5000.00")
        inv_user = make_user("w2-f11-inv", role="investor", tenant=self.company)
        self.assertEqual(
            self.inv_post(f"investors/{inv.pk}/portal-binding/", {"account_id": str(inv_user.pk)}, "f11-bind").status_code,
            201,
        )
        exit_req = self.inv_post(
            "portal/self/exit-requests/", {"terms_accepted": True}, "f11-exit", user=inv_user,
        )
        self.assertEqual(exit_req.status_code, 201, exit_req.content)
        cancel_req = self.inv_post(
            f"portal/self/exit-requests/{exit_req.data['id']}/cancellation/",
            {"reason": "Changed my plans"},
            "f11-cancel",
            user=inv_user,
        )
        self.assertEqual(cancel_req.status_code, 200, cancel_req.content)

        portal = self.inv_get("portal/self/", user=inv_user)
        self.assertEqual(portal.status_code, 200, portal.content)
        self.assertEqual(portal.data["exit_requests"][0]["status"], "CANCELLATION_PENDING")
        self.assertEqual(portal.data["exit_requests"][0]["cancellation_reason"], "Changed my plans")
