from datetime import date, timedelta
from decimal import Decimal
import uuid

from django.db import connection
from django.test import TestCase
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.accounts.models import CompanyRoleGrant
from apps.accounts.tests.test_users import make_user
from apps.common.domain_mutations import DomainConflict
from apps.investment.exit_settlement import (
    buyout_exit_vehicle_to_company,
    close_exit_settlement,
    exit_settlement_position,
    record_exit_overdraft_repayment,
    record_exit_overpayment_disposition,
    record_exit_principal_payment,
)
from apps.investment.fund_position import FundPositionReviewRequired, investor_fund_position
from apps.investment.models import (
    Investor,
    InvestorAccountBinding,
    InvestorExitOverpaymentDisposition,
    InvestorExitRequest,
    InvestorFundCreditCorrection,
    InvestorFundCreditCorrectionReconciliation,
    InvestorProfitLossOffset,
    InvestorProfitLossOffsetReversal,
    InvestorProfitPeriodReconciliation,
    InvestorProfitShareAgreement,
)
from apps.investment.period_positions import confirm_period_position
from apps.investment.portal import (
    bind_account,
    replace_binding,
    request_exit_cancellation,
    review_exit_cancellation,
    submit_exit_request,
)
from apps.investment.services import (
    configure_profit_calendar,
    confirm_vehicle_result,
    correct_fund_credit_investor,
    create_fund_credit,
    create_interim_configuration,
    create_interim_payment,
    create_principal_return,
    create_profit_loss_offset,
    create_vehicle_capital_recovery,
    edit_fund_credit,
    list_investor_profit_period_projection,
    reconcile_credit_attribution_correction,
    reconcile_investor_profit_period,
    reverse_profit_loss_offset,
    start_investor_new_cycle,
)
from apps.tenants.models import CompanyModuleCode, CompanyModuleState, TenantMembership
from apps.vehicles.models import VehicleInvestorResponsibility
from apps.vehicles.services import get_vehicle_financial_position
from apps.vehicles.tests.test_phase_a_parity import _PhaseAMixin


class PhaseCInvestorFlexibilityTests(_PhaseAMixin, TestCase):
    def setUp(self):
        self._setup_tenant()
        self.owner = make_user("phasec-owner", tenant=self.company)
        owner_mem = TenantMembership.objects.get(user=self.owner, tenant=self.company)
        CompanyRoleGrant.objects.create(
            membership=owner_mem,
            role=CompanyRoleGrant.Role.OWNER,
            branch=None,
            assigned_by=self.owner,
        )
        CompanyModuleState.objects.get_or_create(
            tenant=self.company,
            module_code=CompanyModuleCode.INVESTOR_PORTAL,
            defaults={
                "state": CompanyModuleState.State.ENABLED,
                "version": 1,
                "effective_from": timezone.now() - timedelta(days=30),
                "changed_by": self.accountant,
            },
        )

    def _sql_credit_available(self, credit_id):
        with connection.cursor() as cursor:
            cursor.execute("SELECT investment_credit_available(%s)", [str(credit_id)])
            return cursor.fetchone()[0]

    def _make_portal_user(self, login_id, *, must_change=False):
        user = make_user(login_id, tenant=self.company, must_change=must_change)
        mem = TenantMembership.objects.get(user=user, tenant=self.company)
        CompanyRoleGrant.objects.create(
            membership=mem,
            role=CompanyRoleGrant.Role.INVESTOR,
            branch=None,
            assigned_by=self.accountant,
        )
        return user

    def test_c2_reverse_profit_loss_offset_unblocks_reconfirmed_results(self):
        inv, _credit = self._create_investor("C2 Offset Inv", "50000.00", "40.0000", days_ago=25)
        veh_loss = self._create_vehicle("KL01C20001", "10000.00", investor=inv, investor_fund="10000.00", days_ago=20)
        sale_loss = self._sell_vehicle(veh_loss, "9000.00", "9000.00", days_ago=18)
        res_loss = confirm_vehicle_result(
            actor=self.accountant,
            company_id=self.company.pk,
            vehicle_id=veh_loss.pk,
            expected_source_version=get_vehicle_financial_position(
                actor=self.accountant, company_id=self.company.pk, vehicle_id=veh_loss.pk,
            )["source_version"],
            reason="Initial loss",
            investor_loss_amount=Decimal("1000.00"),
            company_loss_amount=Decimal("0.00"),
            key=f"res-loss-{uuid.uuid4().hex[:8]}",
            path="/api/res/",
        )
        self.assertEqual(res_loss.status, 201, res_loss.body)

        veh_prof = self._create_vehicle("KL01C20002", "10000.00", investor=inv, investor_fund="10000.00", days_ago=15)
        sale_prof = self._sell_vehicle(veh_prof, "15000.00", "15000.00", days_ago=12)
        self._recover(veh_prof, sale_prof, reason="Recover profit deal")
        res_prof = self._confirm_result(veh_prof, reason="Initial profit")

        offset_res = create_profit_loss_offset(
            actor=self.accountant,
            company_id=self.company.pk,
            loss_result_id=res_loss.body["id"],
            profit_result_id=res_prof.body["id"],
            amount=Decimal("500.00"),
            reason="Apply 500 loss against profit",
            key=f"off-{uuid.uuid4().hex[:8]}",
            path="/api/offset/",
        )
        self.assertEqual(offset_res.status, 201, offset_res.body)

        from apps.vehicles.services import correct_sale, create_sale_receipt

        # Revise sale price (+1000 receipt) on veh_prof -> confirm_vehicle_result supersedes res_prof, making offset stale.
        sc = correct_sale(
            actor=self.accountant,
            company_id=self.company.pk,
            sale_id=sale_prof.pk,
            sale_price=Decimal("16000.00"),
            reason="Buyer agreed add-on",
            key=f"sc-off-{uuid.uuid4().hex[:8]}",
            path="/api/sc/",
        )
        self.assertEqual(sc.status, 201, sc.body)
        rcpt = create_sale_receipt(
            actor=self.accountant,
            company_id=self.company.pk,
            sale_id=sale_prof.pk,
            account_id=self.cash.pk,
            amount=Decimal("1000.00"),
            reference="OFF-RCPT-1",
            effective_at=timezone.now() - timedelta(days=10),
            key=f"rc-off-{uuid.uuid4().hex[:8]}",
            path="/api/rc/",
        )
        self.assertEqual(rcpt.status, 201, rcpt.body)
        new_conf = confirm_vehicle_result(
            actor=self.accountant,
            company_id=self.company.pk,
            vehicle_id=veh_prof.pk,
            expected_source_version=get_vehicle_financial_position(
                actor=self.accountant, company_id=self.company.pk, vehicle_id=veh_prof.pk,
            )["source_version"],
            reason="Re-confirm updated profit after sale add-on",
            key=f"reconf-off-{uuid.uuid4().hex[:8]}",
            path="/api/reconf/",
        )
        self.assertEqual(new_conf.status, 201, new_conf.body)

        # Before reversing the stale offset, creating another offset is blocked by INVESTOR_PROFIT_OFFSET_REVIEW_REQUIRED.
        with self.assertRaises(DomainConflict) as ctx_off:
            create_profit_loss_offset(
                actor=self.accountant,
                company_id=self.company.pk,
                loss_result_id=res_loss.body["id"],
                profit_result_id=new_conf.body["id"],
                amount=Decimal("500.00"),
                reason="Blocked until old stale offset is reversed",
                key=f"off-blk-{uuid.uuid4().hex[:8]}",
                path="/api/offset/",
            )
        self.assertEqual(ctx_off.exception.detail["code"], "INVESTOR_PROFIT_OFFSET_REVIEW_REQUIRED")

        rev_off = reverse_profit_loss_offset(
            actor=self.accountant,
            company_id=self.company.pk,
            offset_id=uuid.UUID(offset_res.body["offset_id"]),
            reason="Reverse stale offset after vehicle cost change",
            key=f"rev-off-{uuid.uuid4().hex[:8]}",
            path="/api/offset/reverse/",
        )
        self.assertEqual(rev_off.status, 201, rev_off.body)
        self.assertTrue(
            InvestorProfitLossOffsetReversal.objects.filter(
                tenant=self.company, offset_id=offset_res.body["offset_id"],
            ).exists()
        )
        proj_clean = list_investor_profit_period_projection(
            actor=self.accountant, company_id=self.company.pk, investor_id=inv.pk,
        )
        self.assertIsNotNone(proj_clean["periods"][0]["source_version"])

        # Re-applying offset against the new current Profit result succeeds.
        new_prof = get_vehicle_financial_position(
            actor=self.accountant, company_id=self.company.pk, vehicle_id=veh_prof.pk,
        )["confirmed_result"]["id"]
        offset2 = create_profit_loss_offset(
            actor=self.accountant,
            company_id=self.company.pk,
            loss_result_id=res_loss.body["id"],
            profit_result_id=new_prof,
            amount=Decimal("500.00"),
            reason="Re-apply offset on updated profit result",
            key=f"off2-{uuid.uuid4().hex[:8]}",
            path="/api/offset/",
        )
        self.assertEqual(offset2.status, 201, offset2.body)

    def test_c2_reconcile_credit_attribution_correction_clears_portfolio_freeze(self):
        inv_a, credit_a = self._create_investor("C2 Credit A", "10000.00", "40.0000", days_ago=20)
        credit_a2_res = create_fund_credit(
            actor=self.accountant,
            company_id=self.company.pk,
            investor_id=inv_a.pk,
            branch_id=self.branch.pk,
            account_id=self.cash.pk,
            amount=Decimal("10000.00"),
            reference="CRED-A2",
            effective_at=timezone.now() - timedelta(days=19),
            key=f"ca2-{uuid.uuid4().hex[:8]}",
            path="/api/ca2/",
        )
        self.assertEqual(credit_a2_res.status, 201, credit_a2_res.body)
        inv_b, _credit_b = self._create_investor("C2 Credit B", "10000.00", "40.0000", days_ago=20)
        self._create_vehicle("KL01C20003", "4000.00", investor=inv_a, investor_fund="4000.00", days_ago=15)

        corr = correct_fund_credit_investor(
            actor=self.accountant,
            company_id=self.company.pk,
            credit_id=credit_a.pk,
            to_investor_id=inv_b.pk,
            reason="Credit belonged to Investor B",
            key=f"cc-{uuid.uuid4().hex[:8]}",
            path="/api/cc/",
        )
        self.assertEqual(corr.status, 201, corr.body)
        corr_obj = InvestorFundCreditCorrection.objects.filter(tenant=self.company, credit=credit_a).first()
        self.assertIsNotNone(corr_obj)

        # Before reconciliation, portfolio triggers manual review and SQL credit available is NULL.
        self.assertIsNone(self._sql_credit_available(credit_a.pk))
        with self.assertRaises(FundPositionReviewRequired):
            investor_fund_position(company=self.company, investor=inv_a)

        rec = reconcile_credit_attribution_correction(
            actor=self.accountant,
            company_id=self.company.pk,
            correction_id=corr_obj.pk,
            compensating_credit_id=uuid.UUID(credit_a2_res.body["id"]),
            reason="Compensate historical 4000 allocation on re-attributed credit",
            key=f"ccr-{uuid.uuid4().hex[:8]}",
            path="/api/ccr/",
        )
        self.assertEqual(rec.status, 201, rec.body)
        self.assertTrue(
            InvestorFundCreditCorrectionReconciliation.objects.filter(
                tenant=self.company, correction=corr_obj,
            ).exists()
        )
        self.assertIsNotNone(self._sql_credit_available(credit_a.pk))
        pos_b = investor_fund_position(company=self.company, investor=inv_b)
        self.assertEqual(pos_b.available, Decimal("20000.00"))
        pos_a = investor_fund_position(company=self.company, investor=inv_a)
        self.assertEqual(pos_a.available, Decimal("6000.00"))

    def test_c2_reconcile_investor_profit_period_scoped_to_period_end(self):
        inv, _credit = self._create_investor("C2 Period Scope Inv", "40000.00", "40.0000", days_ago=40)
        start_d = timezone.localdate(timezone.now() - timedelta(days=30))
        cal = configure_profit_calendar(
            actor=self.accountant,
            company_id=self.company.pk,
            investor_id=inv.pk,
            effective_start=start_d,
            duration_months=1,
            key=f"cal-{uuid.uuid4().hex[:8]}",
            path="/api/cal/",
        )
        self.assertEqual(cal.status, 201, cal.body)

        # Vehicle 1 confirmed in Period 1.
        v1 = self._create_vehicle("KL01C20004", "10000.00", investor=inv, investor_fund="10000.00", days_ago=28)
        s1 = self._sell_vehicle(v1, "13000.00", "13000.00", days_ago=26)
        self._recover(v1, s1, reason="Recover p1")
        self._confirm_result(v1, reason="Confirm p1")

        # Vehicle 2 sold AFTER Period 1 end (in Period 2+) and left UNCONFIRMED.
        v2 = self._create_vehicle("KL01C20005", "10000.00", investor=inv, investor_fund="10000.00", days_ago=3)
        self._sell_vehicle(v2, "14000.00", "14000.00", days_ago=0)

        proj = list_investor_profit_period_projection(
            actor=self.accountant, company_id=self.company.pk, investor_id=inv.pk,
        )
        p1 = proj["periods"][0]
        rec = reconcile_investor_profit_period(
            actor=self.accountant,
            company_id=self.company.pk,
            investor_id=inv.pk,
            period_start=date.fromisoformat(p1["period_start"]),
            expected_source_version=p1["source_version"],
            reason="Confirm Period 1 independently of Period 2 unconfirmed vehicle",
            key=f"rec-p1-{uuid.uuid4().hex[:8]}",
            path="/api/reconcile/",
        )
        self.assertEqual(rec.status, 201, rec.body)

    def test_c4_interim_catchup_month_versioned_cfg_and_flexible_calendar(self):
        inv, _credit = self._create_investor("C4 Interim Inv", "30000.00", "40.0000", days_ago=60)
        now_ist = timezone.localdate(timezone.now())
        cur_month = now_ist.replace(day=1)
        prev_month = (cur_month - timedelta(days=1)).replace(day=1)

        cfg1 = create_interim_configuration(
            actor=self.accountant,
            company_id=self.company.pk,
            investor_id=inv.pk,
            amount=Decimal("500.00"),
            effective_date=prev_month,
            cycle_day=5,
            key=f"ic1-{uuid.uuid4().hex[:8]}",
            path="/api/ic1/",
        )
        self.assertEqual(cfg1.status, 201, cfg1.body)
        # Same-month revision allowed when no payment recorded for prev_month+
        cfg2 = create_interim_configuration(
            actor=self.accountant,
            company_id=self.company.pk,
            investor_id=inv.pk,
            amount=Decimal("700.00"),
            effective_date=prev_month,
            cycle_day=10,
            key=f"ic2-{uuid.uuid4().hex[:8]}",
            path="/api/ic2/",
        )
        self.assertEqual(cfg2.status, 201, cfg2.body)

        # Catch-up payment executed today (cur_month) attributed to prev_month!
        pay = create_interim_payment(
            actor=self.accountant,
            company_id=self.company.pk,
            investor_id=inv.pk,
            branch_id=self.branch.pk,
            account_id=self.cash.pk,
            amount=Decimal("700.00"),
            effective_at=timezone.now(),
            target_period_month=prev_month,
            key=f"ip-{uuid.uuid4().hex[:8]}",
            path="/api/ip/",
        )
        self.assertEqual(pay.status, 201, pay.body)

        # Flexible Profit Calendar: start at current_period start + update future SCHEDULED calendar
        future_start = cur_month + timedelta(days=40)
        cal1 = configure_profit_calendar(
            actor=self.accountant,
            company_id=self.company.pk,
            investor_id=inv.pk,
            effective_start=future_start,
            duration_months=2,
            key=f"cal-f1-{uuid.uuid4().hex[:8]}",
            path="/api/cal/",
        )
        self.assertEqual(cal1.status, 201, cal1.body)
        cal2 = configure_profit_calendar(
            actor=self.accountant,
            company_id=self.company.pk,
            investor_id=inv.pk,
            effective_start=future_start + timedelta(days=2),
            duration_months=3,
            key=f"cal-f2-{uuid.uuid4().hex[:8]}",
            path="/api/cal/",
        )
        self.assertEqual(cal2.status, 201, cal2.body)

    def test_c4_cross_branch_return_credit_edit_in_exit_overdraft_and_new_cycle(self):
        inv, credit1 = self._create_investor("C4 Exit Inv", "20000.00", "40.0000", days_ago=30)
        portal_u1 = self._make_portal_user("c4-inv-u1", must_change=True)
        portal_u2 = self._make_portal_user("c4-inv-u2", must_change=True)

        # Bind must_change_password=True account + atomic replace_binding!
        b1 = bind_account(
            actor=self.accountant,
            company_id=self.company.pk,
            investor_id=inv.pk,
            account_id=portal_u1.pk,
            key=f"b1-{uuid.uuid4().hex[:8]}",
            path="/api/bind/",
        )
        self.assertEqual(b1.status, 201, b1.body)
        b2 = replace_binding(
            actor=self.accountant,
            company_id=self.company.pk,
            investor_id=inv.pk,
            account_id=portal_u2.pk,
            reason="Replace portal login atomically",
            key=f"b2-{uuid.uuid4().hex[:8]}",
            path="/api/replace-bind/",
        )
        self.assertEqual(b2.status, 201, b2.body)
        # Complete first-login password change before Investor uses self-portal actions.
        portal_u2.must_change_password = False
        portal_u2.save(update_fields=["must_change_password"])

        # Create an unsold vehicle & add an extra Fund credit BEFORE Exit Request, then edit credit DURING Exit!
        veh_unsold = self._create_vehicle("KL01C40001", "5000.00", investor=inv, investor_fund="5000.00", days_ago=10)
        c_extra = create_fund_credit(
            actor=self.accountant,
            company_id=self.company.pk,
            investor_id=inv.pk,
            branch_id=self.branch.pk,
            account_id=self.cash.pk,
            amount=Decimal("2000.00"),
            reference="EX-CRED-1",
            effective_at=timezone.now() - timedelta(days=5),
            key=f"cf-{uuid.uuid4().hex[:8]}",
            path="/api/cf/",
        )
        self.assertEqual(c_extra.status, 201, c_extra.body)
        # Cross-branch ordinary Principal Return from branch2 (credit1 was at branch)!
        ret = create_principal_return(
            actor=self.accountant,
            company_id=self.company.pk,
            investor_id=inv.pk,
            branch_id=self.branch2.pk,
            account_id=self.cash.pk,
            amount=Decimal("1000.00"),
            reference="XBRANCH-RET-1",
            effective_at=timezone.now() - timedelta(days=3),
            key=f"xret-{uuid.uuid4().hex[:8]}",
            path="/api/xret/",
        )
        self.assertEqual(ret.status, 201, ret.body)

        ex1 = submit_exit_request(
            actor=portal_u2,
            company_id=self.company.pk,
            key=f"ex1-{uuid.uuid4().hex[:8]}",
            path="/api/exit/",
        )
        self.assertEqual(ex1.status, 201, ex1.body)
        ex1_id = uuid.UUID(ex1.body["id"])

        # Editing an existing Fund credit during REQUESTED Exit is now allowed!
        edited = edit_fund_credit(
            actor=self.accountant,
            company_id=self.company.pk,
            credit_id=uuid.UUID(c_extra.body["id"]),
            mode="REVERSE_AND_REPLACE",
            reason="Fix wrong credit amount during open exit",
            amount=Decimal("1000.00"),
            account_id=self.cash.pk,
            reference="EX-CRED-1-FIX",
            effective_at=timezone.now() - timedelta(days=4),
            key=f"ecf-{uuid.uuid4().hex[:8]}",
            path="/api/ecf/",
        )
        self.assertEqual(edited.status, 200, edited.body)

        # Partial cross-branch Exit principal payment from branch2 during ex1, followed by Exit cancellation!
        pos_ex1 = exit_settlement_position(
            actor=self.accountant, company_id=self.company.pk, investor_id=inv.pk, exit_request_id=ex1_id,
        )
        ex1_pay = record_exit_principal_payment(
            actor=self.accountant,
            company_id=self.company.pk,
            investor_id=inv.pk,
            exit_request_id=ex1_id,
            branch_id=self.branch2.pk,
            account_id=self.cash.pk,
            amount=Decimal("500.00"),
            reference="EX1-XBRANCH-PARTIAL",
            effective_at=timezone.now() - timedelta(days=2),
            expected_source_version=pos_ex1["source_version"],
            reason="Partial exit principal payment from branch2",
            key=f"ex1pay-{uuid.uuid4().hex[:8]}",
            path="/api/ex1pay/",
        )
        self.assertEqual(ex1_pay.status, 201, ex1_pay.body)

        # Cancel Exit EVEN AFTER principal return was recorded (before closure)!
        can_req = request_exit_cancellation(
            actor=portal_u2,
            company_id=self.company.pk,
            exit_request_id=ex1_id,
            reason="Investor changed mind after partial return",
            key=f"creq-{uuid.uuid4().hex[:8]}",
            path="/api/creq/",
        )
        self.assertEqual(can_req.status, 200, can_req.body)
        can_app = review_exit_cancellation(
            actor=self.accountant,
            company_id=self.company.pk,
            investor_id=inv.pk,
            exit_request_id=ex1_id,
            approve=True,
            reason="Accountant approved cancellation before closure",
            key=f"capp-{uuid.uuid4().hex[:8]}",
            path="/api/capp/",
        )
        self.assertEqual(can_app.status, 200, can_app.body)

        # Re-open Exit, buyout unsold vehicle to Company, return remaining principal, and close Exit!
        ex2 = submit_exit_request(
            actor=portal_u2,
            company_id=self.company.pk,
            key=f"ex2-{uuid.uuid4().hex[:8]}",
            path="/api/ex2/",
        )
        self.assertEqual(ex2.status, 201, ex2.body)
        ex2_id = uuid.UUID(ex2.body["id"])

        buyout = buyout_exit_vehicle_to_company(
            actor=self.accountant,
            company_id=self.company.pk,
            investor_id=inv.pk,
            exit_request_id=ex2_id,
            vehicle_id=veh_unsold.pk,
            reason="Company absorbs unsold stock so Investor can exit cleanly",
            key=f"buyout-{uuid.uuid4().hex[:8]}",
            path="/api/buyout/",
        )
        self.assertEqual(buyout.status, 200, buyout.body)
        self.assertFalse(
            VehicleInvestorResponsibility.objects.filter(
                tenant=self.company, vehicle=veh_unsold, status=VehicleInvestorResponsibility.Status.ACTIVE,
            ).exists()
        )

        # Now return full remaining available principal (20000 - 1000 ordinary - 500 exit1 + 1000 = 19500).
        pos_exit = exit_settlement_position(
            actor=self.accountant, company_id=self.company.pk, investor_id=inv.pk, exit_request_id=ex2_id,
        )
        pay_exit = record_exit_principal_payment(
            actor=self.accountant,
            company_id=self.company.pk,
            investor_id=inv.pk,
            exit_request_id=ex2_id,
            branch_id=self.branch.pk,
            account_id=self.bank.pk,
            amount=Decimal(pos_exit["principal_available"]),
            reference="EXIT-FINAL-PRIN",
            effective_at=timezone.now(),
            expected_source_version=pos_exit["source_version"],
            reason="Full principal settlement at exit",
            key=f"expay-{uuid.uuid4().hex[:8]}",
            path="/api/expay/",
        )
        self.assertEqual(pay_exit.status, 201, pay_exit.body)

        pos_close = exit_settlement_position(
            actor=self.accountant, company_id=self.company.pk, investor_id=inv.pk, exit_request_id=ex2_id,
        )
        closed = close_exit_settlement(
            actor=self.accountant,
            company_id=self.company.pk,
            investor_id=inv.pk,
            exit_request_id=ex2_id,
            expected_source_version=pos_close["source_version"],
            early_closure=True,
            reason="Exit settled 100%",
            key=f"exclose-{uuid.uuid4().hex[:8]}",
            path="/api/exclose/",
        )
        self.assertEqual(closed.status, 201, closed.body)

        # Re-activate via start_investor_new_cycle -> returns fresh Investor that accepts new funding!
        cyc = start_investor_new_cycle(
            actor=self.accountant,
            company_id=self.company.pk,
            investor_id=inv.pk,
            reason="Investor returns for fresh cycle",
            key=f"cyc-{uuid.uuid4().hex[:8]}",
            path="/api/cyc/",
        )
        self.assertEqual(cyc.status, 201, cyc.body)
        new_inv_id = uuid.UUID(cyc.body["id"])
        self.assertNotEqual(new_inv_id, inv.pk)

    def test_c4_exit_overdraft_direct_repayment_clears_negative_principal(self):
        inv, credit = self._create_investor("C4 OD Exit Inv", "5000.00", "40.0000", days_ago=25)
        cal_od = configure_profit_calendar(
            actor=self.accountant,
            company_id=self.company.pk,
            investor_id=inv.pk,
            effective_start=timezone.localdate(timezone.now() - timedelta(days=25)),
            duration_months=1,
            key=f"calod-{uuid.uuid4().hex[:8]}",
            path="/api/cal/",
        )
        self.assertEqual(cal_od.status, 201, cal_od.body)
        portal_u = self._make_portal_user("c4-od-u")
        bind_account(
            actor=self.accountant, company_id=self.company.pk,
            investor_id=inv.pk, account_id=portal_u.pk,
            key=f"bod-{uuid.uuid4().hex[:8]}", path="/api/bind/",
        )
        # Purchase 8000 funded from 5000 credit (-3000 overdraft), sold for 2000 -> -1000 residual overdraft after recovery!
        veh_loss = self._create_vehicle("KL01C40009", "8000.00", investor=inv, investor_fund="8000.00", days_ago=20)
        sale_loss = self._sell_vehicle(veh_loss, "2000.00", "2000.00", days_ago=15)
        res_od = confirm_vehicle_result(
            actor=self.accountant,
            company_id=self.company.pk,
            vehicle_id=veh_loss.pk,
            expected_source_version=get_vehicle_financial_position(
                actor=self.accountant, company_id=self.company.pk, vehicle_id=veh_loss.pk,
            )["source_version"],
            reason="Loss exit overdraft scenario",
            investor_loss_amount=Decimal("6000.00"),
            company_loss_amount=Decimal("0.00"),
            key=f"res-od-{uuid.uuid4().hex[:8]}",
            path="/api/res/",
        )
        self.assertEqual(res_od.status, 201, res_od.body)
        self._recover(veh_loss, sale_loss, reason="Recover 2000 from buyer")
        self.assertEqual(self._sql_credit_available(credit.pk), Decimal("-1000.00"))

        ex = submit_exit_request(
            actor=portal_u, company_id=self.company.pk,
            key=f"exod-{uuid.uuid4().hex[:8]}", path="/api/exit/",
        )
        ex_id = uuid.UUID(ex.body["id"])
        pos_od = exit_settlement_position(
            actor=self.accountant, company_id=self.company.pk, investor_id=inv.pk, exit_request_id=ex_id,
        )
        repay = record_exit_overdraft_repayment(
            actor=self.accountant,
            company_id=self.company.pk,
            investor_id=inv.pk,
            exit_request_id=ex_id,
            source="DIRECT_RECEIPT",
            branch_id=self.branch.pk,
            account_id=self.cash.pk,
            amount=Decimal("1000.00"),
            effective_at=timezone.now(),
            expected_source_version=pos_od["source_version"],
            reason="Investor repaid 1000 capital overdraft at exit",
            key=f"repay-{uuid.uuid4().hex[:8]}",
            path="/api/repay/",
        )
        self.assertEqual(repay.status, 201, repay.body)
        self.assertEqual(self._sql_credit_available(credit.pk), Decimal("0.00"))
        self.assertEqual(investor_fund_position(company=self.company, investor=inv).available, Decimal("0.00"))

        proj_od = list_investor_profit_period_projection(
            actor=self.accountant, company_id=self.company.pk, investor_id=inv.pk,
        )
        for p_row in proj_od["periods"]:
            rec_od = reconcile_investor_profit_period(
                actor=self.accountant,
                company_id=self.company.pk,
                investor_id=inv.pk,
                period_start=date.fromisoformat(p_row["period_start"]),
                expected_source_version=p_row["source_version"],
                reason="Reconcile period for exit overdraft closure",
                key=f"recod-{uuid.uuid4().hex[:8]}",
                path="/api/reconcile/",
            )
            confirm_period_position(
                actor=self.accountant,
                company_id=self.company.pk,
                investor_id=inv.pk,
                reconciliation_id=uuid.UUID(rec_od.body["id"]),
                expected_source_version=p_row["source_version"],
                reason="Confirm period position for exit overdraft closure",
                key=f"posod-{uuid.uuid4().hex[:8]}",
                path="/api/position/",
            )

        pos_close = exit_settlement_position(
            actor=self.accountant, company_id=self.company.pk, investor_id=inv.pk, exit_request_id=ex_id,
        )
        self.assertEqual(Decimal(pos_close["principal_available"]), Decimal("0.00"))
        self.assertEqual(Decimal(pos_close["principal_overdraft"]), Decimal("0.00"))
        self.assertEqual(Decimal(pos_close["residual_confirmed_loss"]), Decimal("0.00"))
        self.assertEqual(pos_close["blockers"], ["EXIT_NOTICE_NOT_EXPIRED"])
        closed = close_exit_settlement(
            actor=self.accountant,
            company_id=self.company.pk,
            investor_id=inv.pk,
            exit_request_id=ex_id,
            expected_source_version=pos_close["source_version"],
            early_closure=True,
            reason="Close exit after overdraft cleared",
            key=f"closeod-{uuid.uuid4().hex[:8]}",
            path="/api/close/",
        )
        self.assertEqual(closed.status, 201, closed.body)

    def test_c4_exit_overpayment_disposition_waive_non_credit_correction_recoverable_period(self):
        inv, _credit = self._create_investor("C4 Waive Exit Inv", "10000.00", "40.0000", days_ago=40)
        cal_w = configure_profit_calendar(
            actor=self.accountant,
            company_id=self.company.pk,
            investor_id=inv.pk,
            effective_start=timezone.localdate(timezone.now() - timedelta(days=30)),
            duration_months=1,
            key=f"calw-{uuid.uuid4().hex[:8]}",
            path="/api/cal/",
        )
        self.assertEqual(cal_w.status, 201, cal_w.body)
        # Interim paid 800 on Profit of 400 (sell 11k vs 10k cost @ 40%) -> 400 RECOVERABLE without any credit correction!
        now_ist = timezone.localdate(timezone.now())
        cur_month = now_ist.replace(day=1)
        ic = create_interim_configuration(
            actor=self.accountant, company_id=self.company.pk, investor_id=inv.pk,
            amount=Decimal("800.00"), effective_date=cur_month, cycle_day=1,
            key=f"icw-{uuid.uuid4().hex[:8]}", path="/api/ic/",
        )
        self.assertEqual(ic.status, 201, ic.body)
        ip = create_interim_payment(
            actor=self.accountant, company_id=self.company.pk, investor_id=inv.pk,
            branch_id=self.branch.pk, account_id=self.cash.pk, amount=Decimal("800.00"),
            effective_at=timezone.now() - timedelta(days=1),
            key=f"ipw-{uuid.uuid4().hex[:8]}", path="/api/ip/",
        )
        self.assertEqual(ip.status, 201, ip.body)

        veh = self._create_vehicle("KL01C40012", "10000.00", investor=inv, investor_fund="10000.00", days_ago=25)
        sale = self._sell_vehicle(veh, "11000.00", "11000.00", days_ago=20)
        self._recover(veh, sale, reason="Recover deal")
        self._confirm_result(veh, reason="Confirm 400 investor profit")

        proj = list_investor_profit_period_projection(
            actor=self.accountant, company_id=self.company.pk, investor_id=inv.pk,
        )
        p_row = proj["periods"][0]
        rec = reconcile_investor_profit_period(
            actor=self.accountant, company_id=self.company.pk, investor_id=inv.pk,
            period_start=date.fromisoformat(p_row["period_start"]),
            expected_source_version=p_row["source_version"],
            reason="Reconcile recoverable overpayment period",
            key=f"recw-{uuid.uuid4().hex[:8]}", path="/api/reconcile/",
        )
        pos_p = confirm_period_position(
            actor=self.accountant, company_id=self.company.pk, investor_id=inv.pk,
            reconciliation_id=uuid.UUID(rec.body["id"]),
            expected_source_version=p_row["source_version"],
            reason="Confirm recoverable 400 position",
            key=f"posw-{uuid.uuid4().hex[:8]}", path="/api/position/",
        )
        self.assertEqual(pos_p.body["kind"], "RECOVERABLE")

        portal_u = self._make_portal_user("c4-waive-u")
        bind_account(
            actor=self.accountant, company_id=self.company.pk,
            investor_id=inv.pk, account_id=portal_u.pk,
            key=f"bw-{uuid.uuid4().hex[:8]}", path="/api/bind/",
        )
        ex = submit_exit_request(
            actor=portal_u, company_id=self.company.pk,
            key=f"exw-{uuid.uuid4().hex[:8]}", path="/api/exit/",
        )
        ex_id = uuid.UUID(ex.body["id"])

        pos_exit = exit_settlement_position(
            actor=self.accountant, company_id=self.company.pk, investor_id=inv.pk, exit_request_id=ex_id,
        )
        self.assertTrue(pos_exit["confirmed_positions"][0]["eligible_for_overpayment_disposition"])

        disp = record_exit_overpayment_disposition(
            actor=self.accountant, company_id=self.company.pk, investor_id=inv.pk, exit_request_id=ex_id,
            position_id=uuid.UUID(pos_p.body["id"]), disposition="WAIVE",
            reason="Company waives 400 interim overpayment for clean exit closure",
            key=f"dispw-{uuid.uuid4().hex[:8]}", path="/api/disp/",
        )
        self.assertEqual(disp.status, 201, disp.body)

        pos_exit2 = exit_settlement_position(
            actor=self.accountant, company_id=self.company.pk, investor_id=inv.pk, exit_request_id=ex_id,
        )
        pay_p = record_exit_principal_payment(
            actor=self.accountant, company_id=self.company.pk, investor_id=inv.pk, exit_request_id=ex_id,
            branch_id=self.branch.pk, account_id=self.cash.pk,
            amount=Decimal(pos_exit2["principal_available"]),
            reference="WAIVE-EXIT-PRIN", effective_at=timezone.now(),
            expected_source_version=pos_exit2["source_version"],
            reason="Return full principal after waiving overpayment",
            key=f"payw-{uuid.uuid4().hex[:8]}", path="/api/pay/",
        )
        self.assertEqual(pay_p.status, 201, pay_p.body)
        pos_exit3 = exit_settlement_position(
            actor=self.accountant, company_id=self.company.pk, investor_id=inv.pk, exit_request_id=ex_id,
        )
        closed = close_exit_settlement(
            actor=self.accountant, company_id=self.company.pk, investor_id=inv.pk, exit_request_id=ex_id,
            expected_source_version=pos_exit3["source_version"], early_closure=True,
            reason="Close exit after broad overpayment WAIVE",
            key=f"clw-{uuid.uuid4().hex[:8]}", path="/api/close/",
        )
        self.assertEqual(closed.status, 201, closed.body)
