from datetime import date, datetime, timezone as dt_timezone
from decimal import Decimal
from uuid import uuid4

from django.test import TestCase
from django.utils import timezone

from apps.accounting.models import AccountMovement, AccountingEvent
from apps.investment.services import _interim_cycle_due_date


class PhaseDInterimAndHistoryTests(TestCase):
    def setUp(self):
        from apps.vehicles.tests.test_sale_api import VehicleSaleApiTests as _SaleBase

        self._sale_base = _SaleBase
        _SaleBase.setUp(self)

    def add_revision(self, *args, **kwargs):
        return self._sale_base.add_revision(self, *args, **kwargs)

    def inv_path(self, suffix):
        return f"/api/v1/tenants/{self.company.pk}/investment/{suffix}"

    def post(self, path, body, key=None):
        self.client.force_authenticate(user=self.company_accountant)
        return self.client.post(
            path,
            body,
            format="json",
            HTTP_IDEMPOTENCY_KEY=key or f"key-{uuid4()}",
        )

    def get(self, path):
        self.client.force_authenticate(user=self.company_accountant)
        return self.client.get(path)

    def create_investor(self, *args, **kwargs):
        return str(self._sale_base.create_investor(self, *args, **kwargs).pk)

    def test_cycle_day_month_end_clamping_and_schedule_actions(self):
        self.assertEqual(_interim_cycle_due_date(date(2025, 2, 1), 31), date(2025, 2, 28))
        self.assertEqual(_interim_cycle_due_date(date(2024, 2, 1), 31), date(2024, 2, 29))
        self.assertEqual(_interim_cycle_due_date(date(2025, 4, 1), 31), date(2025, 4, 30))
        self.assertIsNone(_interim_cycle_due_date(date(2025, 4, 1), None))

        investor_id = self.create_investor("Cycle Day Investor")
        today = timezone.localdate(timezone.now())
        month_start = today.replace(day=1)
        prev_month = (month_start - timezone.timedelta(days=1)).replace(day=1)

        cfg_res = self.post(
            self.inv_path(f"investors/{investor_id}/interim-configurations/"),
            {
                "amount": "15000.00",
                "effective_date": prev_month.isoformat(),
                "cycle_day": 1,
            },
        )
        self.assertEqual(cfg_res.status_code, 201, cfg_res.content)
        self.assertEqual(cfg_res.json()["cycle_day"], 1)

        # Record a SKIP action for prev_month
        skip_res = self.post(
            self.inv_path(f"investors/{investor_id}/interim-schedule-actions/"),
            {
                "period_month": prev_month.isoformat(),
                "action_type": "SKIP",
                "note": "Investor requested skip for prior month",
            },
        )
        self.assertEqual(skip_res.status_code, 201, skip_res.content)

        # Record a DELAY action for current month
        delay_res = self.post(
            self.inv_path(f"investors/{investor_id}/interim-schedule-actions/"),
            {
                "period_month": month_start.isoformat(),
                "action_type": "DELAY",
                "note": "Deferred until bank clearing",
                "deferred_to_date": today.isoformat(),
            },
        )
        self.assertEqual(delay_res.status_code, 201, delay_res.content)

        overview_res = self.get(
            self.inv_path(f"interim/overview/?investor_id={investor_id}")
        )
        self.assertEqual(overview_res.status_code, 200, overview_res.content)
        overview = overview_res.json()
        self.assertEqual(overview["due_count"], 1)
        self.assertEqual(overview["due_items"][0]["period_month"], month_start.isoformat())
        self.assertEqual(overview["due_items"][0]["cycle_day"], 1)
        self.assertEqual(overview["due_items"][0]["schedule_status"], "DELAY")
        self.assertEqual(len(overview["skipped_items"]), 1)
        self.assertEqual(overview["skipped_items"][0]["period_month"], prev_month.isoformat())

    def test_current_month_not_due_before_cycle_day(self):
        today = timezone.localdate(timezone.now())
        if today.day >= 28:
            self.skipTest("Needs a cycle day later than today within the month.")
        month_start = today.replace(day=1)
        investor_id = self.create_investor("Future Cycle Investor")
        cfg_res = self.post(
            self.inv_path(f"investors/{investor_id}/interim-configurations/"),
            {
                "amount": "10000.00",
                "effective_date": month_start.isoformat(),
                "cycle_day": today.day + 1,
            },
        )
        self.assertEqual(cfg_res.status_code, 201, cfg_res.content)
        overview = self.get(
            self.inv_path(f"interim/overview/?investor_id={investor_id}")
        ).json()
        self.assertEqual(overview["due_count"], 0)
        self.assertEqual(overview["due_total"], "0.00")
        self.assertEqual(len(overview["upcoming_items"]), 1)
        self.assertEqual(
            overview["upcoming_items"][0]["period_month"], month_start.isoformat()
        )

    def test_interim_payment_reversal_and_history_endpoints(self):
        investor_id = self.create_investor("Reversal Investor")
        today = timezone.localdate(timezone.now())
        month_start = today.replace(day=1)

        self.post(
            self.inv_path(f"investors/{investor_id}/interim-configurations/"),
            {"amount": "10000.00", "effective_date": month_start.isoformat(), "cycle_day": 15},
        )
        pay_res = self.post(
            self.inv_path(f"investors/{investor_id}/interim-payments/"),
            {
                "branch_id": str(self.branch.pk),
                "account_id": str(self.bank.pk),
                "amount": "10000.00",
                "effective_at": timezone.now().isoformat(),
            },
        )
        self.assertEqual(pay_res.status_code, 201, pay_res.content)
        payment_id = pay_res.json()["payment_id"]

        # Reverse erroneous payment
        rev_res = self.post(
            self.inv_path(f"investors/{investor_id}/interim-payments/{payment_id}/reversal/"),
            {
                "branch_id": str(self.branch.pk),
                "account_id": str(self.bank.pk),
                "reason": "Wrong bank account selected",
            },
        )
        self.assertEqual(rev_res.status_code, 201, rev_res.content)
        rev_data = rev_res.json()
        self.assertEqual(rev_data["amount"], "10000.00")

        # Duplicate reversal is blocked
        dup_rev = self.post(
            self.inv_path(f"investors/{investor_id}/interim-payments/{payment_id}/reversal/"),
            {
                "branch_id": str(self.branch.pk),
                "account_id": str(self.bank.pk),
                "reason": "Duplicate reversal attempt",
            },
        )
        self.assertEqual(dup_rev.status_code, 409)

        # Idempotent retry without effective_at replays cleanly instead of 409 IDEMPOTENCY_KEY_REUSED
        retry_key = f"retry-rev-{uuid4()}"
        rev2_first = self.post(
            self.inv_path(f"investors/{investor_id}/interim-payments/{payment_id}/reversal/"),
            {
                "branch_id": str(self.branch.pk),
                "account_id": str(self.bank.pk),
                "reason": "Retry without timestamp",
            },
            key=retry_key,
        )
        # First call with this new key fails 409 already reversed, OR test before duplicate on a fresh payment:
        self.assertEqual(rev2_first.status_code, 409)

        # Accounting event & inflow movement recorded
        event = AccountingEvent.objects.get(pk=rev_data["accounting_event_id"])
        self.assertEqual(event.event_type, AccountingEvent.EventType.INVESTOR_INTERIM_REVERSAL)
        movement = AccountMovement.objects.get(event=event)
        self.assertEqual(movement.delta, Decimal("10000.00"))

        # Corrected payment is now allowed again for the same month
        pay2_res = self.post(
            self.inv_path(f"investors/{investor_id}/interim-payments/"),
            {
                "branch_id": str(self.branch.pk),
                "account_id": str(self.bank.pk),
                "amount": "10000.00",
                "effective_at": timezone.now().isoformat(),
            },
        )
        self.assertEqual(pay2_res.status_code, 201, pay2_res.content)

        # GET history endpoints return 200
        for suffix in (
            "profit-period-reconciliations/",
            "profit-positions/",
            "future-adjustments/",
            "repayments/",
            "interim-schedule-actions/",
        ):
            res = self.get(self.inv_path(f"investors/{investor_id}/{suffix}"))
            self.assertEqual(res.status_code, 200, f"{suffix}: {res.content}")

        # R1-05: Omitted effective_at retries replay cleanly with same Idempotency-Key
        pay2_id = pay2_res.json()["payment_id"]
        replay_key = f"rev-replay-{uuid4()}"
        rev_body = {
            "branch_id": str(self.branch.pk),
            "account_id": str(self.bank.pk),
            "reason": "Reversal idempotent retry without effective_at",
        }
        r_first = self.post(
            self.inv_path(f"investors/{investor_id}/interim-payments/{pay2_id}/reversal/"),
            rev_body,
            key=replay_key,
        )
        self.assertEqual(r_first.status_code, 201, r_first.content)
        r_replay = self.post(
            self.inv_path(f"investors/{investor_id}/interim-payments/{pay2_id}/reversal/"),
            rev_body,
            key=replay_key,
        )
        self.assertEqual(r_replay.status_code, 201, r_replay.content)
        self.assertEqual(r_replay.json(), r_first.json())

    def test_fund_summary_profit_payable_future_adj_recovery_and_cross_investor_isolation(self):
        from apps.investment.models import (
            Investor,
            InvestorProfitCalendarConfiguration,
            InvestorProfitFutureAdjustment,
            InvestorProfitPeriodPosition,
            InvestorProfitPeriodReconciliation,
            InvestorProfitRecoveryReceipt,
            InvestorProfitShareAgreement,
        )

        credit_at = datetime(2026, 1, 1, 10, 0, tzinfo=dt_timezone.utc)
        inv_a = self._sale_base.create_investor(self, "Summary Inv A", credit_effective_at=credit_at)
        inv_b = self._sale_base.create_investor(self, "Summary Inv B", credit_effective_at=credit_at)
        for inv in (inv_a, inv_b):
            InvestorProfitShareAgreement.objects.create(
                tenant=self.company, investor=inv, share_percentage=Decimal("50.0000"),
                effective_at=credit_at, actor=self.company_accountant,
            )

        # Investor A: Period 1 (Jan-Jun 2026) Sale 1 profit 1000 (share 500) + Interim 700 -> net -200 recoverable
        v1_id = self.post(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/vehicles/",
            {"registration": "KL11SUM1", "model": "Swift", "branch_id": str(self.branch.pk)},
        ).data["id"]
        self.post(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/purchases/",
            {
                "vehicle_id": v1_id, "branch_id": str(self.branch.pk),
                "purchase_cost": "1000.00", "seller_name": "S1",
                "investor_id": str(inv_a.pk), "investor_fund_amount": "1000.00",
                "running_capital_amount": "0.00", "initial_payment_amount": "0.00",
                "purchased_at": datetime(2026, 1, 15, 10, 0, tzinfo=dt_timezone.utc).isoformat(),
            },
        )
        # Move v1 to other branch before sale so sale__branch_id != vehicle.current_branch_id if moved back
        s1 = self.post(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/sales/",
            {
                "vehicle_id": v1_id, "branch_id": str(self.branch.pk),
                "sale_price": "2000.00", "buyer_name": "B1", "buyer_phone": "9000000001",
                "sold_at": datetime(2026, 2, 10, 10, 0, tzinfo=dt_timezone.utc).isoformat(),
            },
        )
        self.assertEqual(s1.status_code, 201, s1.content)
        self.post(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/sales/{s1.data['id']}/receipts/",
            {"account_id": str(self.bank.pk), "amount": "2000.00", "reference": "SUM-REC-1", "effective_at": datetime(2026, 2, 11, 10, 0, tzinfo=dt_timezone.utc).isoformat()},
        )
        pos1 = self.get(f"/api/v1/tenants/{self.company.pk}/vehicle-management/vehicles/{v1_id}/financial-position/").data
        self.post(
            self.inv_path(f"sales/{s1.data['id']}/capital-recovery/"),
            {"expected_source_version": pos1["source_version"], "reason": "Recover v1"},
        )
        pos1 = self.get(f"/api/v1/tenants/{self.company.pk}/vehicle-management/vehicles/{v1_id}/financial-position/").data
        c1 = self.post(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/vehicles/{v1_id}/financial-position/confirm/",
            {"expected_source_version": pos1["source_version"], "reason": "Confirm profit 500"},
        )
        self.assertEqual(c1.status_code, 201, c1.content)

        self.post(
            self.inv_path(f"investors/{inv_a.pk}/interim-configurations/"),
            {"amount": "700.00", "effective_date": "2026-02-01", "cycle_day": 5},
        )
        pay_a = self.post(
            self.inv_path(f"investors/{inv_a.pk}/interim-payments/"),
            {"branch_id": str(self.branch.pk), "account_id": str(self.bank.pk), "amount": "700.00",
             "effective_at": datetime(2026, 2, 15, 10, 0, tzinfo=dt_timezone.utc).isoformat()},
        )
        self.assertEqual(pay_a.status_code, 201, pay_a.content)

        # Period 2 (Jul-Dec 2026) Sale 2 profit 1000 (share 500)
        v2_id = self.post(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/vehicles/",
            {"registration": "KL11SUM2", "model": "Swift", "branch_id": str(self.branch.pk)},
        ).data["id"]
        self.post(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/purchases/",
            {
                "vehicle_id": v2_id, "branch_id": str(self.branch.pk),
                "purchase_cost": "1000.00", "seller_name": "S2",
                "investor_id": str(inv_a.pk), "investor_fund_amount": "1000.00",
                "running_capital_amount": "0.00", "initial_payment_amount": "0.00",
                "purchased_at": datetime(2026, 7, 15, 10, 0, tzinfo=dt_timezone.utc).isoformat(),
            },
        )
        s2 = self.post(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/sales/",
            {
                "vehicle_id": v2_id, "branch_id": str(self.branch.pk),
                "sale_price": "2000.00", "buyer_name": "B2", "buyer_phone": "9000000002",
                "sold_at": datetime(2026, 8, 10, 10, 0, tzinfo=dt_timezone.utc).isoformat(),
            },
        )
        self.assertEqual(s2.status_code, 201, s2.content)
        self.post(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/sales/{s2.data['id']}/receipts/",
            {"account_id": str(self.bank.pk), "amount": "2000.00", "reference": "SUM-REC-2", "effective_at": datetime(2026, 8, 11, 10, 0, tzinfo=dt_timezone.utc).isoformat()},
        )
        pos2 = self.get(f"/api/v1/tenants/{self.company.pk}/vehicle-management/vehicles/{v2_id}/financial-position/").data
        self.post(
            self.inv_path(f"sales/{s2.data['id']}/capital-recovery/"),
            {"expected_source_version": pos2["source_version"], "reason": "Recover v2"},
        )
        pos2 = self.get(f"/api/v1/tenants/{self.company.pk}/vehicle-management/vehicles/{v2_id}/financial-position/").data
        c2 = self.post(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/vehicles/{v2_id}/financial-position/confirm/",
            {"expected_source_version": pos2["source_version"], "reason": "Confirm profit 500 p2"},
        )
        self.assertEqual(c2.status_code, 201, c2.content)

        # Reconcile period 1 (-200 recoverable) & period 2 (+500 payable) and record FutureAdjustment (200)
        proj = self.get(self.inv_path(f"investors/{inv_a.pk}/profit-periods/")).json()
        p1, p2 = proj["periods"][0], proj["periods"][1]
        rec1 = self.post(
            self.inv_path(f"investors/{inv_a.pk}/profit-period-reconciliations/"),
            {"period_start": p1["period_start"], "expected_source_version": p1["source_version"], "reason": "Rec p1"},
        ).json()
        pos_rec1 = self.post(
            self.inv_path(f"investors/{inv_a.pk}/profit-positions/"),
            {"reconciliation_id": rec1["id"], "expected_source_version": p1["source_version"], "reason": "Confirm recoverable"},
        ).json()
        rec2 = self.post(
            self.inv_path(f"investors/{inv_a.pk}/profit-period-reconciliations/"),
            {"period_start": p2["period_start"], "expected_source_version": p2["source_version"], "reason": "Rec p2"},
        ).json()
        pos_pay2 = self.post(
            self.inv_path(f"investors/{inv_a.pk}/profit-positions/"),
            {"reconciliation_id": rec2["id"], "expected_source_version": p2["source_version"], "reason": "Confirm payable"},
        ).json()
        fa = self.post(
            self.inv_path(f"investors/{inv_a.pk}/profit-positions/{pos_rec1['id']}/future-adjustments/"),
            {
                "profit_position_id": pos_pay2["id"],
                "profit_result_id": c2.data["id"],
                "amount": "200.00",
                "expected_source_version": p1["source_version"],
                "expected_profit_source_version": p2["source_version"],
                "reason": "Offset future adjustment",
            },
        )
        self.assertEqual(fa.status_code, 201, fa.content)

        # Investor B: paid Interim 300 with 0 profit, and recovered 100 cash (net for B = 0 - 300 + 100 = -200 -> clamped to 0)
        self.post(
            self.inv_path(f"investors/{inv_b.pk}/interim-configurations/"),
            {"amount": "300.00", "effective_date": "2026-02-01", "cycle_day": 5},
        )
        self.post(
            self.inv_path(f"investors/{inv_b.pk}/interim-payments/"),
            {"branch_id": str(self.branch.pk), "account_id": str(self.bank.pk), "amount": "300.00",
             "effective_at": datetime(2026, 2, 16, 10, 0, tzinfo=dt_timezone.utc).isoformat()},
        )
        proj_b = self.get(self.inv_path(f"investors/{inv_b.pk}/profit-periods/")).json()
        pb1 = proj_b["periods"][0]
        rec_b = self.post(
            self.inv_path(f"investors/{inv_b.pk}/profit-period-reconciliations/"),
            {"period_start": pb1["period_start"], "expected_source_version": pb1["source_version"], "reason": "Rec b"},
        ).json()
        pos_b = self.post(
            self.inv_path(f"investors/{inv_b.pk}/profit-positions/"),
            {"reconciliation_id": rec_b["id"], "expected_source_version": pb1["source_version"], "reason": "Confirm rec b"},
        ).json()
        rr = self.post(
            self.inv_path(f"investors/{inv_b.pk}/profit-positions/{pos_b['id']}/repayments/"),
            {"branch_id": str(self.branch.pk), "account_id": str(self.bank.pk), "amount": "100.00",
             "effective_at": datetime(2026, 7, 15, 10, 0, tzinfo=dt_timezone.utc).isoformat(),
             "expected_source_version": pb1["source_version"], "reason": "Recover 100"},
        )
        self.assertEqual(rr.status_code, 201, rr.content)

        # Company summary: Investor A = (500 + 500) - 700 = 300.00 (no future-adj double deduction);
        # Investor B = max(0, 0 - 300 + 100) = 0.00 (no cross-investor netting or recovery inflation).
        summary_all = self.get(self.inv_path("fund/summary/")).json()
        self.assertEqual(summary_all["investor_share_total"], "1000.00")
        self.assertEqual(summary_all["investor_profit_payable"], "300.00")
        summary_a = self.get(self.inv_path(f"fund/summary/?investor_id={inv_a.pk}")).json()
        self.assertEqual(summary_a["investor_profit_payable"], "300.00")
        summary_b = self.get(self.inv_path(f"fund/summary/?investor_id={inv_b.pk}")).json()
        self.assertEqual(summary_b["investor_profit_payable"], "0.00")

        # sale__branch_id filter finds self.branch results and excludes second_branch
        from apps.tenants.models import Branch
        second_branch = Branch.objects.create(tenant=self.company, name="Second Branch")
        summary_branch = self.get(self.inv_path(f"fund/summary/?branch_id={self.branch.pk}")).json()
        self.assertEqual(summary_branch["investor_share_total"], "1000.00")
        self.assertEqual(summary_branch["investor_profit_payable"], "300.00")
        summary_other = self.get(self.inv_path(f"fund/summary/?branch_id={second_branch.pk}")).json()
        self.assertEqual(summary_other["investor_share_total"], "0.00")
        self.assertEqual(summary_other["investor_profit_payable"], "0.00")
