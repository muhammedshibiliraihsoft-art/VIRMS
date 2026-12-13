from decimal import Decimal
from datetime import date, timedelta
import uuid

from django.db import IntegrityError, connection, transaction
from django.test import TestCase
from django.utils import timezone

from apps.accounting.company_periods import (
    confirm_company_period,
    list_confirmations,
    period_bounds,
    source_result,
)
from apps.accounting.models import AccountMovement, AccountingEvent
from apps.accounting.services import AccountingConflict
from apps.accounts.tests.test_users import make_user
from apps.common.domain_mutations import DomainConflict
from apps.investment.fund_position import investor_fund_position
from apps.investment.models import (
    InvestorProfitOverdraftRefill,
    VehicleCapitalRecovery,
    VehicleResultConfirmation,
)
from apps.investment.period_positions import confirm_period_position
from apps.investment.portal import bind_account, fund_history_activity_data, self_fund_history
from apps.investment.services import (
    create_profit_loss_offset,
    create_vehicle_profit_payment,
    fund_summary,
    list_investor_profit_period_projection,
    reconcile_investor_profit_period,
)
from apps.vehicles.models import (
    VehicleExpense,
    VehiclePurchase,
    VehiclePurchaseCorrection,
)
from apps.vehicles.services import (
    correct_purchase,
    correct_vehicle_expense,
    create_expense_installment,
    create_expense_refund,
    get_vehicle_financial_position,
    operational_summary,
    reverse_vehicle_expense,
)
from apps.vehicles.tests.test_phase_a_parity import _PhaseAMixin


class PhaseBSoldExpenseOverdraftTests(_PhaseAMixin, TestCase):
    def setUp(self):
        self._setup_tenant()

    def _sql_credit_available(self, credit_id):
        with connection.cursor() as cursor:
            cursor.execute("SELECT investment_credit_available(%s)", [str(credit_id)])
            return cursor.fetchone()[0]

    def _sql_period_source_version(self, reconciliation_id):
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT investment_profit_period_source_version(%s)",
                [str(reconciliation_id)],
            )
            return cursor.fetchone()[0]

    def test_b1_single_and_batch_post_recovery_expenses_auto_reconcile(self):
        inv, credit = self._create_investor("B1 Exp Inv", "50000.00", "40.0000", days_ago=15)
        veh = self._create_vehicle("KL01B10001", "10000.00", investor=inv, investor_fund="10000.00", days_ago=10)
        sale = self._sell_vehicle(veh, "20000.00", "20000.00", days_ago=5)
        rec1_id = self._recover(veh, sale, reason="Initial recovery")
        conf1 = self._confirm_result(veh, reason="Initial profit")
        res1_id = conf1.body["id"]

        # Add a single post-recovery expense on the recovered & confirmed vehicle.
        r1 = self._v_post(
            f"vehicles/{veh.pk}/expenses/",
            {
                "amount": "1000.00",
                "description": "Pre-settlement polish",
                "investor_id": str(inv.pk),
                "effective_at": (timezone.now() - timedelta(days=4)).isoformat(),
            },
        )
        self.assertEqual(r1.status_code, 201, r1.content)
        exp1 = VehicleExpense.objects.get(pk=r1.data["id"])
        self.assertTrue(exp1.is_post_recovery_reconciled)
        self.assertFalse(exp1.is_post_settlement)

        # Old recovery is reversed and replaced by reconciled 11000.00 recovery; old result is stale.
        old_rec = VehicleCapitalRecovery.objects.get(pk=rec1_id)
        self.assertTrue(hasattr(old_rec, "reversal"))
        current_rec = VehicleCapitalRecovery.objects.filter(sale=sale, reversal__isnull=True).get()
        self.assertEqual(current_rec.investor_principal, Decimal("11000.00"))
        pos_after_1 = get_vehicle_financial_position(actor=self.accountant, company_id=self.company.pk, vehicle_id=veh.pk)
        self.assertTrue(pos_after_1["confirmed_result"]["is_current"])
        self.assertNotEqual(pos_after_1["confirmed_result"]["id"], str(res1_id))
        res2_id = pos_after_1["confirmed_result"]["id"]

        # Confirm/read current state and add a batch of 2 expenses in one request (without manual re-confirm needed!).
        rec2_id = current_rec.pk
        r_batch = self._v_post(
            f"vehicles/{veh.pk}/expenses/batch/",
            {
                "items": [
                    {
                        "amount": "500.00",
                        "description": "Batch Detailing",
                        "investor_id": str(inv.pk),
                        "effective_at": (timezone.now() - timedelta(days=4)).isoformat(),
                    },
                    {
                        "amount": "500.00",
                        "description": "Batch Paperwork",
                        "investor_id": str(inv.pk),
                        "effective_at": (timezone.now() - timedelta(days=4)).isoformat(),
                    },
                ]
            },
        )
        self.assertEqual(r_batch.status_code, 201, r_batch.content)
        self.assertEqual(VehicleExpense.objects.filter(vehicle=veh, is_post_recovery_reconciled=True).count(), 3)
        # Only ONE active recovery exists (batch did not create duplicate unreversed recoveries).
        self.assertEqual(VehicleCapitalRecovery.objects.filter(sale=sale, reversal__isnull=True).count(), 1)
        self.assertTrue(hasattr(VehicleCapitalRecovery.objects.get(pk=rec2_id), "reversal"))
        latest_rec = VehicleCapitalRecovery.objects.filter(sale=sale, reversal__isnull=True).get()
        self.assertEqual(latest_rec.investor_principal, Decimal("12000.00"))
        pos_after_batch = get_vehicle_financial_position(actor=self.accountant, company_id=self.company.pk, vehicle_id=veh.pk)
        self.assertTrue(pos_after_batch["confirmed_result"]["is_current"])
        self.assertNotEqual(pos_after_batch["confirmed_result"]["id"], res2_id)
        self.assertEqual(self._sql_credit_available(credit.pk), Decimal("50000.00"))

    def test_b1_post_recovery_purchase_correction_reconciles_without_phantom_principal(self):
        inv, credit = self._create_investor("B1 Purch Inv", "50000.00", "40.0000", days_ago=15)
        veh = self._create_vehicle("KL01B10002", "10000.00", investor=inv, investor_fund="10000.00", days_ago=10)
        purchase = VehiclePurchase.objects.get(vehicle=veh)
        sale = self._sell_vehicle(veh, "18000.00", "18000.00", days_ago=5)
        self._recover(veh, sale, reason="Before purchase edit")

        # Reduce purchase cost from 10000 to 8000 post-recovery.
        corr_resp = self._v_post(
            f"purchases/{purchase.pk}/corrections/",
            {
                "purchase_cost": "8000.00",
                "investor_id": str(inv.pk),
                "investor_fund_amount": "8000.00",
                "running_capital_amount": "0.00",
                "reason": "Seller price discount after deal",
            },
        )
        self.assertEqual(corr_resp.status_code, 201, corr_resp.content)
        latest_corr = VehiclePurchaseCorrection.objects.filter(purchase=purchase).order_by("-version").first()
        self.assertTrue(latest_corr.is_post_recovery_reconciled)

        # Recovered principal is reconciled to 8000.00 and available fund has NO phantom +2000.
        latest_rec = VehicleCapitalRecovery.objects.filter(sale=sale, reversal__isnull=True).get()
        self.assertEqual(latest_rec.investor_principal, Decimal("8000.00"))
        self.assertEqual(self._sql_credit_available(credit.pk), Decimal("50000.00"))
        pos = investor_fund_position(company=self.company, investor=inv)
        self.assertEqual(pos.available, Decimal("50000.00"))

        # Confirm result and end responsibility -> cost-changing purchase correction is blocked.
        self._confirm_result(veh, reason="Confirmed profit")
        end_resp = self._v_post(
            f"vehicles/{veh.pk}/investor-responsibility/end/",
            {"reason": "Close investor responsibility"},
        )
        self.assertEqual(end_resp.status_code, 200, end_resp.content)
        blocked_corr = self._v_post(
            f"purchases/{purchase.pk}/corrections/",
            {
                "purchase_cost": "7000.00",
                "investor_id": str(inv.pk),
                "investor_fund_amount": "7000.00",
                "running_capital_amount": "0.00",
                "reason": "Should fail after responsibility ended",
            },
        )
        self.assertEqual(blocked_corr.status_code, 409, blocked_corr.content)

    def test_b1_metadata_only_edits_bypass_recovery_churn(self):
        inv, credit = self._create_investor("B1 Meta Inv", "50000.00", "40.0000", days_ago=15)
        veh = self._create_vehicle("KL01B10003", "10000.00", investor=inv, investor_fund="10000.00", days_ago=10)
        purchase = VehiclePurchase.objects.get(vehicle=veh)

        exp_resp = self._v_post(
            f"vehicles/{veh.pk}/expenses/",
            {
                "amount": "1000.00",
                "description": "Old description",
                "investor_id": str(inv.pk),
                "effective_at": (timezone.now() - timedelta(days=8)).isoformat(),
            },
        )
        self.assertEqual(exp_resp.status_code, 201, exp_resp.content)
        exp = VehicleExpense.objects.get(pk=exp_resp.data["id"])

        sale = self._sell_vehicle(veh, "16000.00", "16000.00", days_ago=5)
        rec_id = self._recover(veh, sale, reason="Capital recovery")
        conf = self._confirm_result(veh, reason="Result confirmation")
        res = VehicleResultConfirmation.objects.get(pk=conf.body["id"])

        # Pay Investor Profit (normal financial edits would be blocked now).
        pay_res = create_vehicle_profit_payment(
            actor=self.accountant,
            company_id=self.company.pk,
            result_confirmation_id=res.pk,
            account_id=self.cash.pk,
            amount=Decimal("500.00"),
            description="Partial profit payout",
            effective_at=timezone.now() - timedelta(days=4),
            key=uuid.uuid4().hex,
            path="/profit-pay/",
        )
        self.assertEqual(pay_res.status, 201, pay_res.body)

        # Metadata-only edit on Expense succeeds with zero recovery/result churn.
        exp_meta = correct_vehicle_expense(
            actor=self.accountant,
            company_id=self.company.pk,
            expense_id=exp.pk,
            description="Updated cleaning note",
            reason="Clarify voucher wording",
            key=uuid.uuid4().hex,
            path="/exp-meta/",
        )
        self.assertEqual(exp_meta.status, 201, exp_meta.body)

        # Metadata-only edit on Purchase succeeds too.
        pur_meta = correct_purchase(
            actor=self.accountant,
            company_id=self.company.pk,
            purchase_id=purchase.pk,
            purchase_cost=purchase.purchase_cost,
            investor_id=inv.pk,
            investor_fund_amount=Decimal("10000.00"),
            running_capital_amount=Decimal("0.00"),
            seller_name="Corrected Seller Name",
            seller_phone="9876501234",
            reason="Fix seller typo",
            key=uuid.uuid4().hex,
            path="/pur-meta/",
        )
        self.assertEqual(pur_meta.status, 201, pur_meta.body)

        self.assertFalse(hasattr(VehicleCapitalRecovery.objects.get(pk=rec_id), "reversal"))
        pos_meta = get_vehicle_financial_position(actor=self.accountant, company_id=self.company.pk, vehicle_id=veh.pk)
        self.assertTrue(pos_meta["confirmed_result"]["is_current"])
        self.assertEqual(self._sql_credit_available(credit.pk), Decimal("50000.00"))
        proj = list_investor_profit_period_projection(actor=self.accountant, company_id=self.company.pk, investor_id=inv.pk)
        p0 = proj["periods"][0]
        rec_res = reconcile_investor_profit_period(
            actor=self.accountant,
            company_id=self.company.pk,
            investor_id=inv.pk,
            period_start=date.fromisoformat(p0["period_start"]),
            expected_source_version=p0["source_version"],
            reason="Reconcile after metadata edit",
            key=uuid.uuid4().hex,
            path="/reconcile-meta/",
        )
        self.assertEqual(rec_res.status, 201, rec_res.body)
        self.assertEqual(self._sql_period_source_version(rec_res.body["id"]), p0["source_version"])

    def test_b1_full_vendor_refund_expense_reversal_zero_cash_movement(self):
        inv, credit = self._create_investor("B1 Ref Inv", "30000.00", "40.0000", days_ago=15)
        veh = self._create_vehicle("KL01B10004", "10000.00", investor=inv, investor_fund="10000.00", days_ago=10)

        exp_resp = self._v_post(
            f"vehicles/{veh.pk}/expenses/",
            {
                "amount": "2000.00",
                "description": "Vendor service",
                "investor_id": str(inv.pk),
                "effective_at": (timezone.now() - timedelta(days=8)).isoformat(),
            },
        )
        self.assertEqual(exp_resp.status_code, 201, exp_resp.content)
        exp = VehicleExpense.objects.get(pk=exp_resp.data["id"])

        pay_res = create_expense_installment(
            actor=self.accountant,
            company_id=self.company.pk,
            expense_id=exp.pk,
            account_id=self.cash.pk,
            amount=Decimal("2000.00"),
            reference="EXP-PAY-1",
            effective_at=timezone.now() - timedelta(days=7),
            key=uuid.uuid4().hex,
            path="/exp-pay/",
        )
        self.assertEqual(pay_res.status, 201, pay_res.body)

        ref_res = create_expense_refund(
            actor=self.accountant,
            company_id=self.company.pk,
            expense_id=exp.pk,
            account_id=self.cash.pk,
            amount=Decimal("2000.00"),
            effective_at=timezone.now() - timedelta(days=6),
            key=uuid.uuid4().hex,
            path="/exp-ref/",
        )
        self.assertEqual(ref_res.status, 201, ref_res.body)

        rev_events_before = AccountingEvent.objects.filter(
            tenant=self.company, event_type=AccountingEvent.EventType.VEHICLE_PAYMENT_REVERSAL
        ).count()
        rev_res = reverse_vehicle_expense(
            actor=self.accountant,
            company_id=self.company.pk,
            expense_id=exp.pk,
            reason="Vendor refunded 100%, cancel expense from vehicle cost",
            effective_at=timezone.now() - timedelta(days=5),
            key=uuid.uuid4().hex,
            path="/exp-rev/",
        )
        self.assertEqual(rev_res.status, 201, rev_res.body)

        # Zero extra cash reversal movements posted because net_paid was already 0.00.
        rev_events_after = AccountingEvent.objects.filter(
            tenant=self.company, event_type=AccountingEvent.EventType.VEHICLE_PAYMENT_REVERSAL
        ).count()
        self.assertEqual(rev_events_before, rev_events_after)

        pos = get_vehicle_financial_position(actor=self.accountant, company_id=self.company.pk, vehicle_id=veh.pk)
        self.assertEqual(pos["vehicle_expense_cost"], "0.00")
        self.assertEqual(pos["investor_fund_cost"], "10000.00")
        # Full 2000 allocation released back to Investor Credit.
        self.assertEqual(self._sql_credit_available(credit.pk), Decimal("20000.00"))

    def test_b2_post_settlement_company_only_expense_pnl_and_constraints(self):
        inv, _ = self._create_investor("B2 Inv", "50000.00", "40.0000", days_ago=20)
        veh = self._create_vehicle("KL01B20001", "10000.00", investor=inv, investor_fund="10000.00", days_ago=15)
        sale = self._sell_vehicle(veh, "15000.00", "15000.00", days_ago=10)
        self._recover(veh, sale)
        conf = self._confirm_result(veh, reason="Settled vehicle result")
        res = VehicleResultConfirmation.objects.get(pk=conf.body["id"])

        # Pay Investor Profit in full & End Responsibility.
        pay_res = create_vehicle_profit_payment(
            actor=self.accountant,
            company_id=self.company.pk,
            result_confirmation_id=res.pk,
            account_id=self.cash.pk,
            amount=Decimal("2000.00"),
            description="Full investor profit payout",
            effective_at=timezone.now() - timedelta(days=9),
            key=uuid.uuid4().hex,
            path="/profit-pay/",
        )
        self.assertEqual(pay_res.status, 201, pay_res.body)
        end_resp = self._v_post(
            f"vehicles/{veh.pk}/investor-responsibility/end/",
            {"reason": "Deal settled"},
        )
        self.assertEqual(end_resp.status_code, 200, end_resp.content)

        # Confirm current Company Accounting Period BEFORE post-settlement expense.
        yr = timezone.localdate().year
        _sd, _ed, starts_at, ends_at = period_bounds("annual", yr)
        _inc_pre, _exp_pre, pre_net, pre_src = source_result(
            company=self.company, starts_at=starts_at, ends_at=ends_at
        )
        conf_period = confirm_company_period(
            actor=self.accountant,
            company_id=self.company.pk,
            period_type="annual",
            year=yr,
            expected_source_version=pre_src,
            distributable_amount=Decimal("0.00"),
            liabilities_reviewed=True,
            liability_review_reason="Liabilities checked before late RTO fee",
            reason="Annual close before late RTO fee",
            key=uuid.uuid4().hex,
            path="/acc-conf/",
        )
        self.assertEqual(conf_period.status, 201, conf_period.body)
        conf_id = conf_period.body["id"]

        # 1) API & DB constraint reject post_settlement with an investor link.
        bad_api = self._v_post(
            f"vehicles/{veh.pk}/expenses/",
            {
                "amount": "1000.00",
                "description": "Invalid investor post-settlement",
                "investor_id": str(inv.pk),
                "post_settlement": True,
                "effective_at": (timezone.now() - timedelta(days=1)).isoformat(),
            },
        )
        self.assertEqual(bad_api.status_code, 400, bad_api.content)

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                VehicleExpense.objects.create(
                tenant=self.company,
                vehicle=veh,
                branch=self.branch,
                amount=Decimal("500.00"),
                description="Constraint test",
                investor=inv,
                investor_fund_amount=Decimal("500.00"),
                running_capital_amount=Decimal("0.00"),
                is_post_settlement=True,
                effective_at=timezone.now(),
                actor=self.accountant,
            )

        # 2) Post Company-only post_settlement=True expense (1000), pay (1000), refund (200) -> net 800.
        pos_before = get_vehicle_financial_position(actor=self.accountant, company_id=self.company.pk, vehicle_id=veh.pk)
        ps_resp = self._v_post(
            f"vehicles/{veh.pk}/expenses/",
            {
                "amount": "1000.00",
                "description": "Late RTO fine",
                "post_settlement": True,
                "company_only": True,
                "effective_at": (timezone.now() - timedelta(days=1)).isoformat(),
            },
        )
        self.assertEqual(ps_resp.status_code, 201, ps_resp.content)
        ps_exp = VehicleExpense.objects.get(pk=ps_resp.data["id"])
        self.assertTrue(ps_exp.is_post_settlement)
        self.assertIsNone(ps_exp.investor)

        create_expense_installment(
            actor=self.accountant,
            company_id=self.company.pk,
            expense_id=ps_exp.pk,
            account_id=self.bank.pk,
            amount=Decimal("1000.00"),
            reference="RTO-FINE-1",
            effective_at=timezone.now() - timedelta(days=1),
            key=uuid.uuid4().hex,
            path="/ps-pay/",
        )
        create_expense_refund(
            actor=self.accountant,
            company_id=self.company.pk,
            expense_id=ps_exp.pk,
            account_id=self.bank.pk,
            amount=Decimal("200.00"),
            effective_at=timezone.now() - timedelta(days=1),
            key=uuid.uuid4().hex,
            path="/ps-ref/",
        )

        # Investor source_version & is_current & Running Capital outstanding are UNCHANGED.
        pos_after = get_vehicle_financial_position(actor=self.accountant, company_id=self.company.pk, vehicle_id=veh.pk)
        self.assertEqual(pos_after["source_version"], pos_before["source_version"])
        self.assertTrue(pos_after["confirmed_result"]["is_current"])
        self.assertEqual(pos_after["post_settlement_company_cost"], "1000.00")

        op = operational_summary(actor=self.accountant, company_id=self.company.pk)
        self.assertEqual(op["running_capital_outstanding"], "0.00")

        # Company P&L reduced by net 800.00 (1000 expense - 200 refund) & matches SQL accounting_period_confirmation_current!
        _inc_post, _exp_post, post_net, _post_src = source_result(
            company=self.company, starts_at=starts_at, ends_at=ends_at
        )
        self.assertEqual(pre_net - post_net, Decimal("800.00"))
        confs = list_confirmations(actor=self.accountant, company_id=self.company.pk)["confirmations"]
        matched = [c for c in confs if c["id"] == conf_id][0]
        self.assertFalse(matched["source_current"])
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT accounting_period_confirmation_current(%s, %s)",
                [conf_id, None],
            )
            self.assertFalse(cursor.fetchone()[0])

        # Tenant company-result report endpoint includes the post-settlement payment/refund parity.
        rep = self.client.get(f"/api/v1/tenants/{self.company.pk}/reports/company-result/")
        self.assertEqual(rep.status_code, 200, rep.content)
        self.assertEqual(Decimal(rep.data["totals"]["net_amount"]), post_net)
        rc_rep = self.client.get(f"/api/v1/tenants/{self.company.pk}/reports/running-capital/")
        self.assertEqual(rc_rep.status_code, 200, rc_rep.content)
        self.assertEqual(Decimal(rc_rep.data["totals"]["outstanding"]), Decimal("0.00"))

    def test_b3_investor_profit_overdraft_refill_non_cash_and_unblocks_payout(self):
        # 10,000 fund credit; 8,000 Veh1 (sold for 28,000 => Profit 20,000, Investor 40% = 8,000)
        # + 6,000 Veh2 (unsold, putting credit lot into -4,000 overdraft AFTER Veh1 recovers +8,000;
        # specifically: credit 10,000 -> Veh1 uses 8,000 (avail +2,000) -> Veh2 uses 6,000 (avail -4,000)!
        # Wait: when Veh1 recovers 8,000, lot = 10,000 - 8,000 - 6,000 + 8,000 = +4,000.
        # So instead give Veh2 cost 14,000: 10,000 - 8,000 - 14,000 + 8,000 = -4,000 after Veh1 recovery!)
        inv, credit = self._create_investor("B3 Overdraft Inv", "10000.00", "50.0000", days_ago=15)
        veh1 = self._create_vehicle("KL01B30001", "8000.00", investor=inv, investor_fund="8000.00", days_ago=12)
        self._create_vehicle("KL01B30002", "14000.00", investor=inv, investor_fund="14000.00", days_ago=11)

        sale1 = self._sell_vehicle(veh1, "28000.00", "28000.00", days_ago=6)
        self._recover(veh1, sale1, reason="Recover Veh1 principal")
        conf1 = self._confirm_result(veh1, reason="Confirm Veh1 20000 profit")
        res1 = VehicleResultConfirmation.objects.get(pk=conf1.body["id"])
        # Investor share = 50% of 20000 = 10000.00; Fund available = 10000 - 8000 - 14000 + 8000 = -4000.00!
        self.assertEqual(self._sql_credit_available(credit.pk), Decimal("-4000.00"))
        self.assertEqual(fund_summary(actor=self.accountant, company_id=self.company.pk, investor_id=inv.pk)["available_amount"], "-4000.00")

        # Cash profit payout is BLOCKED while Company Capital overdraft (-4000.00) exists.
        with self.assertRaises(DomainConflict):
            create_vehicle_profit_payment(
                actor=self.accountant,
                company_id=self.company.pk,
                result_confirmation_id=res1.pk,
                account_id=self.cash.pk,
                amount=Decimal("1000.00"),
                description="Should fail due to overdraft",
                effective_at=timezone.now() - timedelta(days=5),
                key=uuid.uuid4().hex,
                path="/blocked-pay/",
            )

        # Exceeding overdraft (-4000) is rejected.
        over_cap = self._i_post(
            f"vehicle-results/{res1.pk}/overdraft-refills/",
            {"amount": "4500.00", "reason": "Too much"},
        )
        self.assertEqual(over_cap.status_code, 409, over_cap.content)

        movements_before = AccountMovement.objects.filter(tenant=self.company).count()
        events_before = AccountingEvent.objects.filter(tenant=self.company).count()

        # Apply exact 4000.00 Profit to refill overdraft (non-cash).
        refill_resp = self._i_post(
            f"vehicle-results/{res1.pk}/overdraft-refills/",
            {
                "amount": "4000.00",
                "reason": "Clear negative fund lot before payout",
                "effective_at": (timezone.now() - timedelta(days=5)).isoformat(),
            },
        )
        self.assertEqual(refill_resp.status_code, 201, refill_resp.content)
        self.assertEqual(refill_resp.data["applied_amount"], "4000.00")
        self.assertEqual(AccountMovement.objects.filter(tenant=self.company).count(), movements_before)
        self.assertEqual(AccountingEvent.objects.filter(tenant=self.company).count(), events_before)

        # Immutable history check on InvestorProfitOverdraftRefill.
        refill_obj = InvestorProfitOverdraftRefill.objects.get(result_confirmation=res1)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE investment_investorprofitoverdraftrefill SET amount = 1.00 WHERE id = %s",
                        [str(refill_obj.pk)],
                    )

        # Overdraft cleared to 0.00 across SQL, fund_position, fund_summary.
        self.assertEqual(self._sql_credit_available(credit.pk), Decimal("0.00"))
        self.assertEqual(investor_fund_position(company=self.company, investor=inv).available, Decimal("0.00"))
        self.assertEqual(fund_summary(actor=self.accountant, company_id=self.company.pk, investor_id=inv.pk)["available_amount"], "0.00")

        # Remaining Profit = 6000.00 (10000 - 4000) across vehicle position, period projection & portal.
        veh_pos = get_vehicle_financial_position(actor=self.accountant, company_id=self.company.pk, vehicle_id=veh1.pk)
        self.assertEqual(veh_pos["confirmed_result"]["investor_overdraft_refill_applied"], "4000.00")
        self.assertEqual(veh_pos["confirmed_result"]["investor_profit_remaining"], "6000.00")

        proj = list_investor_profit_period_projection(actor=self.accountant, company_id=self.company.pk, investor_id=inv.pk)
        p0 = proj["periods"][0]
        self.assertEqual(p0["overdraft_refill_applied"], "4000.00")
        rec_p = reconcile_investor_profit_period(
            actor=self.accountant,
            company_id=self.company.pk,
            investor_id=inv.pk,
            period_start=date.fromisoformat(p0["period_start"]),
            expected_source_version=p0["source_version"],
            reason="Reconcile after overdraft refill",
            key=uuid.uuid4().hex,
            path="/reconcile-b3/",
        )
        self.assertEqual(rec_p.status, 201, rec_p.body)
        self.assertEqual(rec_p.body["net_position"], "10000.00")
        pos_p = confirm_period_position(
            actor=self.accountant,
            company_id=self.company.pk,
            investor_id=inv.pk,
            reconciliation_id=rec_p.body["id"],
            expected_source_version=p0["source_version"],
            reason="Confirm net position after overdraft refill",
            key=uuid.uuid4().hex,
            path="/conf-pos-b3/",
        )
        self.assertEqual(pos_p.status, 201, pos_p.body)
        self.assertEqual(pos_p.body["overdraft_refill_applied"], "4000.00")
        self.assertEqual(pos_p.body["amount"], "6000.00")
        with connection.cursor() as cursor:
            cursor.execute("SELECT investment_period_position_net(%s)", [pos_p.body["id"]])
            self.assertEqual(cursor.fetchone()[0], Decimal("6000.00"))

        # Cannot double-spend the 4000 used for overdraft refill: 6000.01 fails, 6000.00 succeeds!
        with self.assertRaises(AccountingConflict):
            create_vehicle_profit_payment(
                actor=self.accountant,
                company_id=self.company.pk,
                result_confirmation_id=res1.pk,
                account_id=self.cash.pk,
                amount=Decimal("6000.01"),
                description="Attempt double spend",
                effective_at=timezone.now() - timedelta(days=4),
                key=uuid.uuid4().hex,
                path="/double-spend/",
            )

        ok_pay = create_vehicle_profit_payment(
            actor=self.accountant,
            company_id=self.company.pk,
            result_confirmation_id=res1.pk,
            account_id=self.cash.pk,
            amount=Decimal("6000.00"),
            description="Pay net remaining profit after overdraft refill",
            effective_at=timezone.now() - timedelta(days=4),
            key=uuid.uuid4().hex,
            path="/ok-pay/",
        )
        self.assertEqual(ok_pay.status, 201, ok_pay.body)

        # Portal history emits PROFIT_OVERDRAFT_REFILL and loss offset works cleanly on period/non-overdraft flows.
        inv_user = make_user("phaseb-inv-b3", role="investor", tenant=self.company)
        bind_account(
            actor=self.accountant,
            company_id=self.company.pk,
            investor_id=inv.pk,
            key=uuid.uuid4().hex,
            path="/bind-b3/",
            account_id=inv_user.pk,
        )
        hist = [fund_history_activity_data(r) for r in self_fund_history(actor=inv_user, company_id=self.company.pk)]
        self.assertTrue(any(row["activity_type"] == "PROFIT_OVERDRAFT_REFILL" and row["amount"] == "4000.00" for row in hist))

        # Also verify non-cash Loss Offset works EVEN IF an overdraft re-appears on another vehicle.
        veh_loss = self._create_vehicle("KL01B30003", "10000.00", investor=inv, investor_fund="10000.00", days_ago=10)
        sale_loss = self._sell_vehicle(veh_loss, "8000.00", "8000.00", days_ago=5)
        conf_loss = self._confirm_result(
            veh_loss,
            reason="Confirm loss",
            investor_loss_amount=Decimal("2000.00"),
            company_loss_amount=Decimal("0.00"),
        )
        veh_gain = self._create_vehicle("KL01B30004", "5000.00", investor=inv, investor_fund="5000.00", days_ago=10)
        sale_gain = self._sell_vehicle(veh_gain, "15000.00", "15000.00", days_ago=3)
        self._recover(veh_gain, sale_gain, reason="Recover gain sale")
        conf_gain = self._confirm_result(veh_gain, reason="Confirm gain for non-cash offset")

        # Overdraft still exists from veh2, yet non-cash Loss Offset MUST succeed!
        offset_res = create_profit_loss_offset(
            actor=self.accountant,
            company_id=self.company.pk,
            loss_result_id=uuid.UUID(conf_loss.body["id"]),
            profit_result_id=uuid.UUID(conf_gain.body["id"]),
            amount=Decimal("2000.00"),
            reason="Non-cash offset permitted despite overdraft",
            key=uuid.uuid4().hex,
            path="/loss-offset/",
        )
        self.assertEqual(offset_res.status, 201, offset_res.body)
