"""Regression tests ensuring balance_breakdown.py stays aligned with AccountingEvent enums and profit_event_expressions()."""

from datetime import datetime, timezone as dt_tz
from decimal import Decimal
import pathlib
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase

from apps.accounting import balance_breakdown
from apps.accounting.models import AccountingEvent

EventType = AccountingEvent.EventType


class BalanceBreakdownEnumAndParityTests(SimpleTestCase):
    def test_event_type_sets_contain_only_valid_enum_members(self):
        valid = {choice.value for choice in EventType}
        for name, values in (
            ("INVESTOR_EVENT_TYPES", balance_breakdown.INVESTOR_EVENT_TYPES),
            ("COMPANY_INCOME_EVENT_TYPES", balance_breakdown.COMPANY_INCOME_EVENT_TYPES),
            ("DIRECT_COMPANY_EXPENSE_EVENT_TYPES", balance_breakdown.DIRECT_COMPANY_EXPENSE_EVENT_TYPES),
        ):
            self.assertTrue(values, f"{name} must not be empty")
            unknown = set(values) - valid
            self.assertEqual(unknown, set(), f"{name} contains unknown EventType values: {sorted(unknown)}")

    def test_no_stale_event_type_literals_remain_in_source(self):
        src = pathlib.Path(balance_breakdown.__file__).read_text(encoding="utf-8")
        stale = (
            "FUND_CREDIT_AMENDMENT_REPLACEMENT",
            "FUND_CREDIT_AMENDMENT_REVERSAL",
            "FUND_CREDIT_REVERSAL",
            "INVESTOR_EXIT_OVERPAYMENT_REFUND",
            "INVESTOR_EXIT_OVERPAYMENT_REPAYMENT",
            "INVESTOR_EXIT_PRINCIPAL_PAYMENT",
            "INVESTOR_PRINCIPAL_RETURN",
            "INVESTOR_PROFIT_REPAYMENT",
            "INVESTOR_VEHICLE_PROFIT_PAYMENT",
            "VEHICLE_EXPENSE_REFUND",
            "VEHICLE_PURCHASE_REFUND",
            "VEHICLE_SALE_REVERSAL_REFUND",
            "GARAGE_CUSTOMER_RECEIPT",
        )
        present = [name for name in stale if name in src]
        self.assertEqual(present, [], f"Stale event type literals found: {present}")

    def test_pool_classification_separates_investor_and_company_events(self):
        investor_expected = (
            EventType.CAPITAL_INFLOW,
            EventType.CAPITAL_OUTFLOW,
            EventType.CAPITAL_INFLOW_REVERSAL,
            EventType.CAPITAL_INFLOW_AMENDMENT,
            EventType.VEHICLE_SALE_RECEIPT,
            EventType.VEHICLE_SALE_REFUND,
            EventType.VEHICLE_PAYMENT,
            EventType.VEHICLE_PAYMENT_REVERSAL,
            EventType.VEHICLE_REFUND_IN,
            EventType.PURCHASE_REFUND_IN,
            EventType.INVESTOR_PROFIT_PAYMENT,
            EventType.INVESTOR_INTERIM_PAYMENT,
            EventType.INVESTOR_INTERIM_REVERSAL,
            EventType.INVESTOR_PROFIT_RECOVERY,
            EventType.INVESTOR_EXIT_LOSS_RECOVERY,
            EventType.INVESTOR_EXIT_OVERDRAFT_RECOVERY,
            EventType.INVESTOR_EXIT_PROFIT_PAYMENT,
            EventType.EXIT_OVERPAY_REPAY,
            EventType.EXIT_OVERPAY_REFUND,
        )
        for et in investor_expected:
            self.assertEqual(balance_breakdown._pool_for_event_type(et), "INVESTOR", et)

        company_expected = (
            EventType.INCOME,
            EventType.EXPENSE,
            EventType.RECEIPT,
            EventType.PAYMENT,
            EventType.OPENING_BALANCE,
            EventType.TRANSFER,
            EventType.VEHICLE_COMPANY_SHARE,
            EventType.VEHICLE_COMPANY_LOSS,
            EventType.GARAGE_RECEIPT,
            EventType.GARAGE_COST_PAYMENT,
            EventType.GARAGE_COST_REFUND,
            EventType.LABOUR_PAYMENT,
            EventType.OWNER_DISTRIBUTION_PAYMENT,
        )
        for et in company_expected:
            self.assertEqual(balance_breakdown._pool_for_event_type(et), "COMPANY", et)

    def test_income_and_expense_types_match_profit_event_expressions(self):
        self.assertEqual(
            set(balance_breakdown.COMPANY_INCOME_EVENT_TYPES),
            {
                EventType.INCOME,
                EventType.VEHICLE_COMPANY_SHARE,
                EventType.GARAGE_RECEIPT,
            },
        )
        self.assertEqual(
            set(balance_breakdown.DIRECT_COMPANY_EXPENSE_EVENT_TYPES),
            {
                EventType.EXPENSE,
                EventType.GARAGE_COST_PAYMENT,
                EventType.LABOUR_PAYMENT,
                EventType.VEHICLE_COMPANY_LOSS,
            },
        )

    def test_expense_event_signed_amount_matches_profit_rules(self):
        fn = balance_breakdown._expense_event_signed_amount
        # Standard direct expense & reversal
        self.assertEqual(
            fn(SimpleNamespace(event_type=EventType.EXPENSE, amount=Decimal("100.00"), effect_sign=1)),
            Decimal("100.00"),
        )
        self.assertEqual(
            fn(SimpleNamespace(event_type=EventType.GARAGE_COST_PAYMENT, amount=Decimal("250.00"), effect_sign=-1)),
            Decimal("-250.00"),
        )
        self.assertEqual(
            fn(SimpleNamespace(event_type=EventType.LABOUR_PAYMENT, amount=Decimal("500.00"), effect_sign=1)),
            Decimal("500.00"),
        )
        self.assertEqual(
            fn(SimpleNamespace(event_type=EventType.VEHICLE_COMPANY_LOSS, amount=Decimal("1200.00"), effect_sign=1)),
            Decimal("1200.00"),
        )
        # Post-settlement vehicle payment reversal uses effect_sign=1, negated in P&L
        self.assertEqual(
            fn(SimpleNamespace(event_type=EventType.VEHICLE_PAYMENT_REVERSAL, amount=Decimal("300.00"), effect_sign=1)),
            Decimal("-300.00"),
        )
        # Garage cost refund uses applied_amount only, negated in P&L
        ev_gcr = SimpleNamespace(
            event_type=EventType.GARAGE_COST_REFUND,
            amount=Decimal("900.00"),
            effect_sign=1,
            garage_customer_cost_refund=SimpleNamespace(applied_amount=Decimal("400.00")),
        )
        self.assertEqual(fn(ev_gcr), Decimal("-400.00"))
        # Vehicle refund uses applied_amount only, negated in P&L
        ev_vref = SimpleNamespace(
            event_type=EventType.VEHICLE_REFUND_IN,
            amount=Decimal("700.00"),
            effect_sign=1,
            source_link=SimpleNamespace(
                vehicle_expense_refund=SimpleNamespace(applied_amount=Decimal("250.00"))
            ),
        )
        self.assertEqual(fn(ev_vref), Decimal("-250.00"))
        # Missing refund link yields zero instead of full event amount
        self.assertEqual(
            fn(SimpleNamespace(event_type=EventType.GARAGE_COST_REFUND, amount=Decimal("900.00"), effect_sign=1)),
            Decimal("0.00"),
        )

    def test_event_sum_group_skips_zero_net_refunds_and_negates_for_net_result(self):
        ts = datetime(2026, 12, 15, 10, 0, tzinfo=dt_tz.utc)
        rows = [
            SimpleNamespace(
                id="ev-1",
                event_type=EventType.GARAGE_COST_PAYMENT,
                description="Garage part",
                amount=Decimal("1000.00"),
                effect_sign=1,
                effective_at=ts,
            ),
            SimpleNamespace(
                id="ev-2",
                event_type=EventType.GARAGE_COST_REFUND,
                description="Excess-only refund",
                amount=Decimal("200.00"),
                effect_sign=1,
                effective_at=ts,
                garage_customer_cost_refund=SimpleNamespace(applied_amount=Decimal("0.00")),
            ),
            SimpleNamespace(
                id="ev-3",
                event_type=EventType.GARAGE_COST_REFUND,
                description="Applied refund",
                amount=Decimal("500.00"),
                effect_sign=1,
                effective_at=ts,
                garage_customer_cost_refund=SimpleNamespace(applied_amount=Decimal("300.00")),
            ),
        ]
        qs = MagicMock()
        qs.order_by.return_value = rows
        group, total = balance_breakdown._event_sum_group(
            qs,
            "Expenses",
            "expense",
            "COMPANY",
            negate=True,
            amount_fn=balance_breakdown._expense_event_signed_amount,
        )
        self.assertEqual(total, Decimal("-700.00"))
        self.assertEqual(group["subtotal"], "-700.00")
        self.assertEqual([item["id"] for item in group["items"]], ["ev-1", "ev-3"])

    def test_company_liquidity_fallback_is_unreconciled_when_pool_review_required(self):
        fake_resp = SimpleNamespace(
            status_code=409,
            data={"code": "FUND_RECOVERY_REVIEW_REQUIRED"},
        )
        fake_view = MagicMock(return_value=fake_resp)
        tenant = SimpleNamespace(pk="00000000-0000-0000-0000-000000000001")
        actor = SimpleNamespace(pk="00000000-0000-0000-0000-000000000002")

        empty_qs = MagicMock()
        empty_qs.filter.return_value = empty_qs
        empty_qs.select_related.return_value = empty_qs
        empty_qs.order_by.return_value = []
        empty_qs.aggregate.return_value = {"s": Decimal("0.00")}

        with patch("apps.accounting.balance_breakdown.AccountingEvent.objects") as mock_ev, \
             patch("apps.accounting.balance_breakdown.AccountMovement.objects") as mock_am, \
             patch("apps.investment.views.InvestorPoolSummaryView.as_view", return_value=fake_view), \
             patch("apps.accounting.balance_breakdown._fifo_pool_items", return_value=([], Decimal("125.00"))):
            mock_ev.filter.return_value = empty_qs
            mock_am.select_related.return_value = empty_qs
            mock_am.filter.return_value = empty_qs
            result = balance_breakdown.compute_balance_breakdown(
                tenant=tenant,
                metric="company_liquidity",
                actor=actor,
            )

        self.assertFalse(result["reconciled"])
        self.assertTrue(result["pool_unavailable"])
        self.assertEqual(result["pool_unavailable_code"], "FUND_RECOVERY_REVIEW_REQUIRED")
        self.assertIn("Unreconciled Fallback", result["groups"][0]["title"])
