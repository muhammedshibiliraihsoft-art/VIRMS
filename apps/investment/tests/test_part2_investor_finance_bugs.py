from datetime import date, timedelta
from decimal import Decimal

from django.db import transaction
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import CompanyRoleGrant
from apps.accounts.tests.test_users import make_user
from apps.accounting.models import AccountingAccount
from apps.investment.exit_settlement import exit_settlement_position
from apps.investment.finance import summarize_investor_profit_periods
from apps.investment.fund_position import investor_fund_position
from apps.investment.models import (
    Investor,
    InvestorExitRequest,
    InvestorExitSettlementClosure,
    InvestorInterimConfiguration,
    InvestorProfitShareAgreement,
)
from apps.tenants.models import Branch, BranchAssignment, CompanyModuleState, Tenant
from apps.vehicles.models import Vehicle


class Part2InvestorFinanceRegressionTests(TestCase):
    def setUp(self):
        self.company = Tenant.objects.create(name="Part2 Motors", slug="part2-motors")
        self.branch_a = Branch.objects.create(tenant=self.company, name="Central")
        self.branch_b = Branch.objects.create(tenant=self.company, name="West")
        self.company_accountant = make_user(
            "p2-company-accountant", role="accountant", tenant=self.company
        )
        self.owner = make_user("p2-owner", role="owner", tenant=self.company)
        self.branch_accountant = make_user("p2-branch-accountant", tenant=self.company)
        membership = self.branch_accountant.tenant_memberships.get(tenant=self.company)
        CompanyRoleGrant.objects.create(
            membership=membership,
            role=CompanyRoleGrant.Role.ACCOUNTANT,
            branch=self.branch_a,
            assigned_by=self.company_accountant,
        )
        BranchAssignment.objects.create(
            membership=membership,
            branch=self.branch_a,
            assigned_by=self.company_accountant,
        )
        self.investor_user = make_user("p2-investor-user", role="investor", tenant=self.company)
        for code in ("vehicle_management", "accounting", "investment", "investor_portal"):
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

    def inv_post(self, suffix, body, key, user=None):
        self.client.force_authenticate(user=user or self.company_accountant)
        return self.client.post(
            f"/api/v1/tenants/{self.company.pk}/investment/{suffix}",
            body,
            format="json",
            HTTP_IDEMPOTENCY_KEY=key,
        )

    def inv_get(self, suffix, user=None):
        self.client.force_authenticate(user=user or self.company_accountant)
        return self.client.get(f"/api/v1/tenants/{self.company.pk}/investment/{suffix}")

    def veh_post(self, suffix, body, key, user=None):
        self.client.force_authenticate(user=user or self.company_accountant)
        return self.client.post(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/{suffix}",
            body,
            format="json",
            HTTP_IDEMPOTENCY_KEY=key,
        )

    def veh_pos(self, vehicle_id):
        self.client.force_authenticate(user=self.company_accountant)
        return self.client.get(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/vehicles/{vehicle_id}/financial-position/"
        )

    def create_funded_investor(
        self, name="Nila", amount="20000.00", branch=None, share="50.0000", bind_user=None, tag="1", eff=None
    ):
        branch = branch or self.branch_a
        inv_resp = self.inv_post("investors/", {"name": name}, f"inv-{tag}")
        self.assertEqual(inv_resp.status_code, 201, inv_resp.content)
        inv = Investor.objects.get(pk=inv_resp.data["id"])
        eff = eff or (timezone.now() - timedelta(days=5))
        credit_resp = self.inv_post(
            "fund/credits/",
            {
                "investor_id": str(inv.pk),
                "branch_id": str(branch.pk),
                "account_id": str(self.bank.pk),
                "amount": amount,
                "reference": f"CR-{tag}",
                "effective_at": eff.isoformat(),
            },
            f"cr-{tag}",
        )
        self.assertEqual(credit_resp.status_code, 201, credit_resp.content)
        agr_resp = self.inv_post(
            f"investors/{inv.pk}/profit-share-agreements/",
            {"share_percentage": share, "effective_at": (eff - timedelta(hours=1)).isoformat()},
            f"agr-{tag}",
        )
        self.assertEqual(agr_resp.status_code, 201, agr_resp.content)
        if bind_user:
            bind_resp = self.inv_post(
                f"investors/{inv.pk}/portal-binding/",
                {"account_id": str(bind_user.pk)},
                f"bind-{tag}",
            )
            self.assertEqual(bind_resp.status_code, 201, bind_resp.content)
        return inv, credit_resp.data["id"]

    def buy_and_sell_vehicle(
        self,
        reg="KL 11 P 5050",
        cost="10000.00",
        inv_fund="10000.00",
        investor=None,
        sale_price="12000.00",
        collect="12000.00",
        branch=None,
        tag="1",
    ):
        branch = branch or self.branch_a
        v_resp = self.veh_post(
            "vehicles/",
            {"registration": reg, "model": "Sedan", "branch_id": str(branch.pk)},
            f"veh-{tag}",
        )
        self.assertEqual(v_resp.status_code, 201, v_resp.content)
        vehicle = Vehicle.objects.get(pk=v_resp.data["id"])
        run_amt = Decimal(cost) - Decimal(inv_fund)
        p_resp = self.veh_post(
            "purchases/",
            {
                "vehicle_id": str(vehicle.pk),
                "branch_id": str(branch.pk),
                "purchase_cost": cost,
                "seller_name": "Seller",
                "investor_id": str(investor.pk) if investor and Decimal(inv_fund) > 0 else None,
                "investor_fund_amount": inv_fund,
                "running_capital_amount": format(run_amt, ".2f"),
                "initial_payment_amount": "0.00",
            },
            f"pur-{tag}",
        )
        self.assertEqual(p_resp.status_code, 201, p_resp.content)
        s_resp = self.veh_post(
            "sales/",
            {
                "vehicle_id": str(vehicle.pk),
                "branch_id": str(branch.pk),
                "sale_price": sale_price,
                "buyer_name": "Buyer",
                "buyer_phone": "9999999999",
            },
            f"sal-{tag}",
        )
        self.assertEqual(s_resp.status_code, 201, s_resp.content)
        if Decimal(collect) > 0:
            r_resp = self.veh_post(
                f"sales/{s_resp.data['id']}/receipts/",
                {"account_id": str(self.bank.pk), "amount": collect, "reference": f"RC-{tag}"},
                f"rc-{tag}",
            )
            self.assertEqual(r_resp.status_code, 201, r_resp.content)
        pos = self.veh_pos(vehicle.pk)
        self.assertEqual(pos.status_code, 200, pos.content)
        return vehicle, p_resp.data, s_resp.data, pos.data

    def test_bug5_intentional_owner_and_accountant_can_configure_share_agreement(self):
        inv, _ = self.create_funded_investor(tag="bug5")
        resp = self.inv_post(
            f"investors/{inv.pk}/profit-share-agreements/",
            {"share_percentage": "55.0000", "effective_at": timezone.now().isoformat()},
            "agr-owner-bug5",
            user=self.owner,
        )
        self.assertEqual(resp.status_code, 201, resp.content)
        self.assertTrue(
            InvestorProfitShareAgreement.objects.filter(
                investor=inv, share_percentage=Decimal("55.0000")
            ).exists()
        )

    def test_bug1_and_bug6_and_bug7_settled_exit_and_open_exit_blocks(self):
        inv, _ = self.create_funded_investor(bind_user=self.investor_user, tag="bug1")
        # Bug #1: settled Exit blocks interim configuration; open Exit blocks interim payment
        cur_month = timezone.localdate().replace(day=1)
        cfg_before = self.inv_post(
            f"investors/{inv.pk}/interim-configurations/",
            {"amount": "500.00", "effective_date": cur_month.isoformat()},
            "cfg-before-bug1",
        )
        self.assertEqual(cfg_before.status_code, 201, cfg_before.content)
        ex_resp = self.inv_post(
            "portal/self/exit-requests/",
            {"terms_accepted": True, "terms_version": "investor-exit-request-v1"},
            "ex-bug1",
            user=self.investor_user,
        )
        self.assertEqual(ex_resp.status_code, 201, ex_resp.content)
        exit_id = ex_resp.data["id"]
        pos = self.inv_get(f"investors/{inv.pk}/exit-requests/{exit_id}/settlement/").data

        # Bug #6: regular principal return blocked while Exit is open
        pr_open = self.inv_post(
            "fund/principal-returns/",
            {
                "investor_id": str(inv.pk),
                "branch_id": str(self.branch_a.pk),
                "account_id": str(self.bank.pk),
                "amount": "100.00",
                "reference": "PR-OPEN-1",
                "effective_at": timezone.now().isoformat(),
            },
            "pr-open-bug6",
        )
        self.assertEqual(pr_open.status_code, 409)

        # Bug #1: interim payment blocked while Exit is open
        pay_interim_open = self.inv_post(
            f"investors/{inv.pk}/interim-payments/",
            {
                "branch_id": str(self.branch_a.pk),
                "account_id": str(self.bank.pk),
                "period_month": cur_month.isoformat(),
                "amount": "500.00",
                "effective_at": timezone.now().isoformat(),
                "reference": "INT-OPEN-1",
            },
            "int-open-bug1",
        )
        self.assertEqual(pay_interim_open.status_code, 409)

        # Drain principal cleanly via Exit principal payment and close Exit
        pay_p = self.inv_post(
            f"investors/{inv.pk}/exit-requests/{exit_id}/principal-payments/",
            {
                "branch_id": str(self.branch_a.pk),
                "account_id": str(self.bank.pk),
                "amount": "20000.00",
                "reference": "EX-PR-BUG1",
                "effective_at": timezone.now().isoformat(),
                "expected_source_version": pos["source_version"],
                "reason": "Return all principal",
            },
            "ex-prin-bug1",
        )
        self.assertEqual(pay_p.status_code, 201, pay_p.content)

        # Phase C allows cancellation after partial/full principal settlement before final closure;
        # close the Exit first, then confirm closed settlement rejects cancellation with 409.
        pos = self.inv_get(f"investors/{inv.pk}/exit-requests/{exit_id}/settlement/").data
        close_resp = self.inv_post(
            f"investors/{inv.pk}/exit-requests/{exit_id}/settlement/close/",
            {"expected_source_version": pos["source_version"], "reason": "Close settled", "early_closure": True},
            "ex-close-bug1",
        )
        self.assertEqual(close_resp.status_code, 201, close_resp.content)
        self.assertEqual(InvestorExitRequest.objects.get(pk=exit_id).status, InvestorExitRequest.Status.SETTLED)
        self.assertTrue(InvestorExitSettlementClosure.objects.filter(exit_request_id=exit_id).exists())

        cancel_blocked = self.inv_post(
            f"portal/self/exit-requests/{exit_id}/cancellation/",
            {"reason": "Too late to cancel"},
            "ex-cancel-bug7",
            user=self.investor_user,
        )
        self.assertIn(cancel_blocked.status_code, (404, 409))

        # Settled Exit blocks new vehicle funding and new Exit requests
        v_resp = self.veh_post(
            "vehicles/",
            {"registration": "KL 11 Z 1", "model": "Hatchback", "branch_id": str(self.branch_a.pk)},
            "veh-bug1-settled",
        )
        pur_blocked = self.veh_post(
            "purchases/",
            {
                "vehicle_id": v_resp.data["id"],
                "branch_id": str(self.branch_a.pk),
                "purchase_cost": "1000.00",
                "seller_name": "S",
                "investor_id": str(inv.pk),
                "investor_fund_amount": "1000.00",
                "running_capital_amount": "0.00",
            },
            "pur-bug1-settled",
        )
        self.assertEqual(pur_blocked.status_code, 409)
        re_exit = self.inv_post(
            "portal/self/exit-requests/",
            {"terms_accepted": True, "terms_version": "investor-exit-request-v1"},
            "re-exit-bug1",
            user=self.investor_user,
        )
        self.assertEqual(re_exit.status_code, 409)
        cfg_settled = self.inv_post(
            f"investors/{inv.pk}/interim-configurations/",
            {"amount": "600.00", "effective_date": "2099-01-01"},
            "cfg-settled-bug1",
        )
        self.assertEqual(cfg_settled.status_code, 409)

    def test_bug2_bug3_bug11_bug15_and_bug16_exit_profit_loss_offset_and_restatement(self):
        eff = timezone.now() - timedelta(days=5)
        inv, _ = self.create_funded_investor(
            amount="40000.00", share="50.0000", bind_user=self.investor_user, tag="b23", eff=eff
        )
        # Vehicle 1: Profit (10k -> 14k => +4k profit, 50% = 2000.00 investor share)
        vp, _, sp, pos_p = self.buy_and_sell_vehicle(
            reg="KL 01 P 1", cost="10000.00", inv_fund="10000.00", investor=inv,
            sale_price="14000.00", collect="14000.00", tag="b23p",
        )
        rec_p = self.inv_post(
            f"sales/{sp['id']}/capital-recoveries/",
            {"expected_source_version": pos_p["source_version"], "reason": "Recover v1 capital"},
            "rec-b23p",
        )
        self.assertEqual(rec_p.status_code, 201, rec_p.content)
        pos_p = self.veh_pos(vp.pk).data
        res_p = self.veh_post(
            f"vehicles/{vp.pk}/financial-position/confirm/",
            {"expected_source_version": pos_p["source_version"], "reason": "Confirm v1 Profit"},
            "res-b23p",
        )
        self.assertEqual(res_p.status_code, 201, res_p.content)
        res_p_id = res_p.data["id"]

        # Vehicle 2: Loss (10k -> 8k => -2k loss, 50% = 1000.00 loss share)
        vl, _, sl, pos_l = self.buy_and_sell_vehicle(
            reg="KL 01 L 2", cost="10000.00", inv_fund="10000.00", investor=inv,
            sale_price="8000.00", collect="8000.00", tag="b23l",
        )
        res_l = self.veh_post(
            f"vehicles/{vl.pk}/financial-position/confirm/",
            {
                "expected_source_version": pos_l["source_version"],
                "reason": "Confirm v2 Loss",
                "investor_loss_amount": "1000.00",
                "company_loss_amount": "1000.00",
            },
            "res-b23l",
        )
        self.assertEqual(res_l.status_code, 201, res_l.content)

        # Bug #16: Vehicle 3 partial collection (10k cost -> 12k sale, only 6k collected, recovery incomplete)
        vi, _, _, pos_i = self.buy_and_sell_vehicle(
            reg="KL 01 I 3", cost="10000.00", inv_fund="10000.00", investor=inv,
            sale_price="12000.00", collect="6000.00", tag="b16i",
        )
        portal_incomplete = self.inv_get("portal/self/", user=self.investor_user).data
        self.assertFalse(portal_incomplete["fund_position"]["withdrawal_eligible"])

        # Bug #3: offset 600.00 against loss v1, restate loss to 2500.00 (1250.00 investor share) & confirm v2, cannot exceed residual loss
        off1 = self.inv_post(
            f"vehicle-results/{res_l.data['id']}/profit-loss-offsets/",
            {"profit_result_id": res_p_id, "amount": "600.00", "reason": "First offset"},
            "off1-b3",
        )
        self.assertEqual(off1.status_code, 201, off1.content)
        # Under W2-BDR-02, pre-settlement expense mutation is blocked once a Loss Offset exists
        blocked_exp_l = self.veh_post(
            f"vehicles/{vl.pk}/expenses/",
            {
                "amount": "500.00",
                "description": "Extra repair",
                "investor_id": str(inv.pk),
                "investor_fund_amount": "500.00",
                "running_capital_amount": "0.00",
            },
            "exp-l-b3",
        )
        self.assertEqual(blocked_exp_l.status_code, 409, blocked_exp_l.content)
        self.assertEqual(blocked_exp_l.json()["code"], "EXPENSE_MUTATION_BLOCKED_LOSS_OFFSET")

        with transaction.atomic():
            sl_corr = self.veh_post(
                f"sales/{sl['id']}/corrections/",
                {"sale_price": "8400.00", "reason": "Restate sale price"},
                "sal-corr-l-b3",
            )
            self.assertEqual(sl_corr.status_code, 201, sl_corr.content)
            sl_rcpt = self.veh_post(
                f"sales/{sl['id']}/receipts/",
                {"account_id": str(self.bank.pk), "amount": "400.00", "reference": "RC-CORR-L-B3"},
                "rc-corr-l-b3",
            )
            self.assertEqual(sl_rcpt.status_code, 201, sl_rcpt.content)
            pos_l2 = self.veh_pos(vl.pk).data
            res_l2 = self.veh_post(
                f"vehicles/{vl.pk}/financial-position/confirm/",
                {
                    "expected_source_version": pos_l2["source_version"],
                    "reason": "Confirm restated Loss v2",
                    "investor_loss_amount": "800.00",
                    "company_loss_amount": "800.00",
                },
                "res-b23l2",
            )
            self.assertEqual(res_l2.status_code, 201, res_l2.content)
            # Trying to offset 300.00 against v2 (total would be 600 + 300 = 900 > 800) MUST fail with 409!
            off_over = self.inv_post(
                f"vehicle-results/{res_l2.data['id']}/profit-loss-offsets/",
                {"profit_result_id": res_p_id, "amount": "300.00", "reason": "Should fail cross-version cap"},
                "off-over-b3",
            )
            self.assertEqual(off_over.status_code, 409, off_over.content)
            # Keep TestCase teardown clean on rollback
            transaction.set_rollback(True)

        # Complete Vehicle 3 recovery & confirm so all confirmed vehicles are settled for period reconciliation
        self.veh_post(
            f"sales/{pos_i['sale_id']}/receipts/",
            {"account_id": str(self.bank.pk), "amount": "6000.00", "reference": "RC-b16i2"},
            "rc-b16i2",
        )
        pos_i2 = self.veh_pos(vi.pk).data
        rec_i = self.inv_post(
            f"sales/{pos_i2['sale_id']}/capital-recoveries/",
            {"expected_source_version": pos_i2["source_version"], "reason": "Recover v3 capital"},
            "rec-b16i2",
        )
        self.assertEqual(rec_i.status_code, 201, rec_i.content)
        pos_i3 = self.veh_pos(vi.pk).data
        res_i = self.veh_post(
            f"vehicles/{vi.pk}/financial-position/confirm/",
            {"expected_source_version": pos_i3["source_version"], "reason": "Confirm v3 Profit"},
            "res-b16i",
        )
        self.assertEqual(res_i.status_code, 201, res_i.content)

        proj2 = self.inv_get(f"investors/{inv.pk}/profit-periods/").data
        rec_p2 = self.inv_post(
            f"investors/{inv.pk}/profit-period-reconciliations/",
            {
                "period_start": proj2["periods"][0]["period_start"],
                "expected_source_version": proj2["periods"][0]["source_version"],
                "reason": "Reconcile period",
            },
            "rec-per2-b2",
        )
        self.assertEqual(rec_p2.status_code, 201, rec_p2.content)
        pos_create = self.inv_post(
            f"investors/{inv.pk}/profit-positions/",
            {
                "reconciliation_id": rec_p2.data["id"],
                "expected_source_version": proj2["periods"][0]["source_version"],
                "reason": "Confirm position",
            },
            "pos-b15",
        )
        self.assertEqual(pos_create.status_code, 201, pos_create.content)
        pos_list_fresh = self.inv_get(f"investors/{inv.pk}/profit-positions/").data
        self.assertTrue(pos_list_fresh["results"][0]["is_current"])

        # Open Exit, drain principal, apply residual confirmed loss, then pay remaining profit via Exit profit payment
        ex_resp = self.inv_post(
            "portal/self/exit-requests/",
            {"terms_accepted": True, "terms_version": "investor-exit-request-v1"},
            "ex-b2",
            user=self.investor_user,
        )
        self.assertEqual(ex_resp.status_code, 201, ex_resp.content)
        exit_id = ex_resp.data["id"]
        pos_ex = self.inv_get(f"investors/{inv.pk}/exit-requests/{exit_id}/settlement/").data
        if Decimal(pos_ex["principal_available"]) > 0:
            ex_pr = self.inv_post(
                f"investors/{inv.pk}/exit-requests/{exit_id}/principal-payments/",
                {
                    "branch_id": str(self.branch_a.pk),
                    "account_id": str(self.bank.pk),
                    "amount": pos_ex["principal_available"],
                    "reference": "EX-PR-B2",
                    "effective_at": timezone.now().isoformat(),
                    "expected_source_version": pos_ex["source_version"],
                    "reason": "Return available principal before loss/profit",
                },
                "ex-pr-b2",
            )
            self.assertEqual(ex_pr.status_code, 201, ex_pr.content)
            pos_ex = self.inv_get(f"investors/{inv.pk}/exit-requests/{exit_id}/settlement/").data
        for idx, loss_row in enumerate(pos_ex["confirmed_losses"]):
            ex_loss = self.inv_post(
                f"investors/{inv.pk}/exit-requests/{exit_id}/loss-applications/",
                {
                    "loss_result_id": loss_row["loss_result_id"],
                    "branch_id": str(self.branch_a.pk),
                    "account_id": str(self.bank.pk),
                    "source": "DIRECT_RECEIPT",
                    "amount": loss_row["amount"],
                    "effective_at": timezone.now().isoformat(),
                    "expected_source_version": pos_ex["source_version"],
                    "reason": "Collect residual loss before profit payout",
                },
                f"ex-loss-b2-{idx}",
            )
            self.assertEqual(ex_loss.status_code, 201, ex_loss.content)
            pos_ex = self.inv_get(f"investors/{inv.pk}/exit-requests/{exit_id}/settlement/").data

        ex_profit = self.inv_post(
            f"investors/{inv.pk}/exit-requests/{exit_id}/profit-payments/",
            {
                "position_id": pos_create.data["id"],
                "branch_id": str(self.branch_a.pk),
                "account_id": str(self.bank.pk),
                "amount": pos_create.data["amount"],
                "effective_at": timezone.now().isoformat(),
                "expected_source_version": pos_ex["source_version"],
                "reason": "Exit profit pay",
            },
            "ex-prof-b2",
        )
        self.assertEqual(ex_profit.status_code, 201, ex_profit.content)
        # Bug #2: deal-level profit payment on res_p MUST be blocked once Exit profit payment is recorded
        deal_pay_blocked = self.inv_post(
            f"vehicle-results/{res_p_id}/profit-payments/",
            {"account_id": str(self.bank.pk), "amount": "10.00"},
            "deal-pay-b2",
        )
        self.assertEqual(deal_pay_blocked.status_code, 409, deal_pay_blocked.content)
        pos_vp_after = self.veh_pos(vp.pk).data
        self.assertEqual(pos_vp_after["confirmed_result"]["investor_profit_remaining"], "0.00")

        # Bug #11 & Bug #15: make Vehicle 3 result STALE_REVIEW_REQUIRED via sale correction ->
        # fund_summary excludes stale share & list_profit_positions marks position is_current=False
        sum_before = self.inv_get(f"fund/summary/?investor_id={inv.pk}").data
        corr_i = self.veh_post(
            f"sales/{pos_i['sale_id']}/corrections/",
            {"sale_price": "13000.00", "reason": "Restate v3 to make stale"},
            "corr-b11-stale",
        )
        self.assertEqual(corr_i.status_code, 201, corr_i.content)
        sum_after = self.inv_get(f"fund/summary/?investor_id={inv.pk}").data
        self.assertLess(Decimal(sum_after["investor_share_total"]), Decimal(sum_before["investor_share_total"]))
        pos_list_stale = self.inv_get(f"investors/{inv.pk}/profit-positions/").data
        self.assertFalse(pos_list_stale["results"][0]["is_current"])

    def test_bug4_purchase_investor_override_consistency(self):
        inv1, _ = self.create_funded_investor(name="Inv1", amount="20000.00", tag="b4a")
        inv2, _ = self.create_funded_investor(
            name="Inv2", amount="20000.00", bind_user=self.investor_user, tag="b4b"
        )
        v, pur, sal, _ = self.buy_and_sell_vehicle(
            reg="KL 01 C 4", cost="10000.00", inv_fund="10000.00", investor=inv1,
            sale_price="12000.00", collect="12000.00", tag="b4",
        )
        corr = self.veh_post(
            f"purchases/{pur['id']}/corrections/",
            {
                "purchase_cost": "10000.00",
                "investor_id": str(inv2.pk),
                "investor_fund_amount": "10000.00",
                "running_capital_amount": "0.00",
                "reason": "Actually Inv2 funded",
            },
            "corr-b4",
        )
        self.assertEqual(corr.status_code, 201, corr.content)

        # Portal for inv2 succeeds without 404 crash and lists KL 01 C 4
        portal = self.inv_get("portal/self/", user=self.investor_user)
        self.assertEqual(portal.status_code, 200, portal.content)
        self.assertEqual([row["registration"] for row in portal.data["vehicles"]], ["KL 01 C 4"])

        # Capital recovery & confirm result use inv2
        self.assertEqual(investor_fund_position(company=self.company, investor=inv2).gross_available, Decimal("10000.00"))
        pos = self.veh_pos(v.pk).data
        rec = self.inv_post(
            f"sales/{sal['id']}/capital-recoveries/",
            {"expected_source_version": pos["source_version"], "reason": "Recover capital"},
            "rec-b4",
        )
        self.assertEqual(rec.status_code, 201, rec.content)
        pos = self.veh_pos(v.pk).data
        res = self.veh_post(
            f"vehicles/{v.pk}/financial-position/confirm/",
            {"expected_source_version": pos["source_version"], "reason": "Confirm result"},
            "res-b4",
        )
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(res.data["investor_id"], str(inv2.pk))
        self.assertEqual(investor_fund_position(company=self.company, investor=inv2).gross_available, Decimal("20000.00"))
        ex2_resp = self.inv_post(
            "portal/self/exit-requests/",
            {"terms_accepted": True, "terms_version": "investor-exit-request-v1"},
            "ex2-b4",
            user=self.investor_user,
        )
        self.assertEqual(ex2_resp.status_code, 201, ex2_resp.content)
        ex2 = InvestorExitRequest.objects.get(pk=ex2_resp.data["id"])
        ex_pos = self.inv_get(f"investors/{inv2.pk}/exit-requests/{ex2.pk}/settlement/").data
        self.assertEqual(len(ex_pos["vehicles"]), 1)

    def test_bug6_attribution_target_exit_check_and_bug9_bug10_bug12_bug13_bug14_bug20(self):
        eff = timezone.now() - timedelta(days=5)
        inv, _ = self.create_funded_investor(
            amount="20000.00", branch=self.branch_a, share="50.0000", bind_user=self.investor_user, tag="b89", eff=eff
        )
        inv_b, _ = self.create_funded_investor(
            name="WestInv", amount="5000.00", branch=self.branch_b, tag="b12b", eff=eff
        )

        # Bug #13: mid-month rejected 400; 1st-of-month works; duplicate rejected 409
        self.assertEqual(
            self.inv_post(
                f"investors/{inv.pk}/interim-configurations/",
                {"amount": "500.00", "effective_date": "2099-05-15"},
                "cfg-mid-13",
            ).status_code,
            400,
        )
        cfg1 = self.inv_post(
            f"investors/{inv.pk}/interim-configurations/",
            {"amount": "500.00", "effective_date": "2099-06-01"},
            "cfg-ok-13",
        )
        self.assertEqual(cfg1.status_code, 201, cfg1.content)
        # Phase C allows same-month versioned revision before payment (v2), while backdating before saved cycle still blocks (409).
        dup = self.inv_post(
            f"investors/{inv.pk}/interim-configurations/",
            {"amount": "600.00", "effective_date": "2099-06-01"},
            "cfg-dup-13",
        )
        self.assertEqual(dup.status_code, 201, dup.content)
        self.assertEqual(InvestorInterimConfiguration.objects.filter(investor=inv).count(), 2)
        backdated = self.inv_post(
            f"investors/{inv.pk}/interim-configurations/",
            {"amount": "700.00", "effective_date": "2099-05-01"},
            "cfg-back-13",
        )
        self.assertEqual(backdated.status_code, 409, backdated.content)

        # Bug #12: interim overview scoped to branch_a excludes inv_b
        overview_a = self.inv_get("interim/overview/", user=self.branch_accountant)
        self.assertEqual(overview_a.status_code, 200)
        cfg_ids = {row["investor_id"] for row in overview_a.data["configurations"]}
        self.assertIn(str(inv.pk), cfg_ids)
        self.assertNotIn(str(inv_b.pk), cfg_ids)

        # Bug #14: loss_offset_applied counts toward settled amount vs gross_investor_profit
        results = [
            {"id": "loss-1", "effective_sale_date": "2026-03-01", "status": "CURRENT", "result_kind": "LOSS", "investor_share_amount": "-200.00"},
            {"id": "profit-1", "effective_sale_date": "2026-05-01", "status": "CURRENT", "result_kind": "PROFIT", "investor_share_amount": "1000.00"},
        ]
        calendar = [{"effective_start": "2026-01-15", "duration_months": 6}]
        summarized, _ = summarize_investor_profit_periods(
            results,
            calendar,
            deal_profit_payments=[{"id": "pay-1", "vehicle_result_id": "profit-1", "amount": "700.00"}],
            loss_offsets=[{"id": "off-1", "loss_result_id": "loss-1", "profit_result_id": "profit-1", "amount": "300.00"}],
        )
        self.assertEqual(summarized[0]["calculated_unpaid_profit"], "0.00")

        # Bug #9: negative principal return sign & credit attribution does not double-count
        pr_ok = self.inv_post(
            "fund/principal-returns/",
            {
                "investor_id": str(inv.pk),
                "branch_id": str(self.branch_a.pk),
                "account_id": str(self.bank.pk),
                "amount": "1000.00",
                "reference": "PR-B9",
                "effective_at": timezone.now().isoformat(),
            },
            "pr-b9",
        )
        self.assertEqual(pr_ok.status_code, 201, pr_ok.content)
        hist = self.inv_get("portal/self/fund-history/", user=self.investor_user).data
        pr_rows = [r for r in hist["results"] if r["activity_type"] == "PRINCIPAL_RETURN"]
        self.assertEqual(len(pr_rows), 1)
        self.assertEqual(pr_rows[0]["amount"], "-1000.00")

        # Bug #10 & #20: Portal self returns clean totals
        portal = self.inv_get("portal/self/", user=self.investor_user).data
        fp = portal["fund_position"]
        self.assertEqual(
            Decimal(fp["credit_total"]) - Decimal(fp["principal_return_total"]) - Decimal(fp["committed_vehicle_total"]),
            Decimal(fp["ledger_available_amount"]),
        )

        # Bug #6: attribution correction onto an investor currently in Exit is blocked
        ex_b = self.inv_post(
            "portal/self/exit-requests/",
            {"terms_accepted": True, "terms_version": "investor-exit-request-v1"},
            "ex-b12",
            user=self.investor_user,
        )
        self.assertEqual(ex_b.status_code, 201, ex_b.content)
        _, cr_b_id = self.create_funded_investor(name="SourceInv", amount="1000.00", branch=self.branch_a, tag="src6")
        attr_blocked = self.inv_post(
            f"fund/credits/{cr_b_id}/corrections/",
            {"to_investor_id": str(inv.pk), "reason": "Move to exiting investor"},
            "attr-blk-6",
        )
        self.assertEqual(attr_blocked.status_code, 409, attr_blocked.content)
