"""Read-only FIFO balance & KPI breakdown service (Option A: strict pool separation).

This module never mutates ledger records. All arithmetic uses exact Decimal math
so every returned group's subtotal reconciles to the exact reported total.
"""

from decimal import Decimal, localcontext
from django.db.models import Sum
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.accounting.models import AccountMovement, AccountingAccount, AccountingEvent

ZERO = Decimal("0.00")
MONEY = Decimal("0.01")

EventType = AccountingEvent.EventType

INVESTOR_EVENT_TYPES = frozenset({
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
})

COMPANY_INCOME_EVENT_TYPES = (
    EventType.INCOME,
    EventType.VEHICLE_COMPANY_SHARE,
    EventType.GARAGE_RECEIPT,
)

DIRECT_COMPANY_EXPENSE_EVENT_TYPES = (
    EventType.EXPENSE,
    EventType.GARAGE_COST_PAYMENT,
    EventType.LABOUR_PAYMENT,
    EventType.VEHICLE_COMPANY_LOSS,
)


def _fmt(val: Decimal) -> str:
    return format(val.quantize(MONEY), ".2f")


def _pool_for_event_type(event_type: str) -> str:
    return "INVESTOR" if event_type in INVESTOR_EVENT_TYPES else "COMPANY"


def _fifo_pool_items(movements, pool: str):
    """Apply read-only FIFO attribution to one pool's signed Cash/Bank movements."""
    inflows = []
    total_outflow = ZERO

    for m in movements:
        delta = Decimal(m.delta)
        if delta > 0:
            inflows.append(m)
        elif delta < 0:
            total_outflow += -delta

    remaining_outflow = total_outflow
    items = []
    pool_total = ZERO

    for m in inflows:
        ev = m.event
        original = Decimal(m.delta)
        pool_total += original
        if remaining_outflow >= original:
            used = original
            remaining = ZERO
            remaining_outflow -= original
            status = "DEPLETED"
        elif remaining_outflow > 0:
            used = remaining_outflow
            remaining = original - remaining_outflow
            remaining_outflow = ZERO
            status = "PARTIAL"
        else:
            used = ZERO
            remaining = original
            status = "AVAILABLE"

        items.append({
            "id": str(m.id),
            "title": (ev.description or ev.event_type.replace("_", " ")).strip(),
            "subtitle": f"{ev.event_type.replace('_', ' ')} · {m.account.label}",
            "date": ev.effective_at.date().isoformat(),
            "pool": pool,
            "original_amount": _fmt(original),
            "used_amount": _fmt(used),
            "remaining_amount": _fmt(remaining),
            "status": status,
        })

    pool_total -= total_outflow
    if remaining_outflow > 0:
        items.append({
            "id": f"deficit-{pool.lower()}",
            "title": f"{pool.title()} Pool Deficit (Outflows > Inflows)",
            "subtitle": "Spent beyond recorded inflows in this pool",
            "date": timezone.localdate().isoformat(),
            "pool": pool,
            "original_amount": "0.00",
            "used_amount": _fmt(total_outflow),
            "remaining_amount": _fmt(-remaining_outflow),
            "status": "DEFICIT",
        })

    return items, pool_total


def _account_location_items(movements_qs):
    """Aggregate exact held balance per Cash/Bank account."""
    rows = (
        movements_qs
        .values("account_id", "account__label", "account__account_type", "account__is_active")
        .annotate(balance=Coalesce(Sum("delta"), ZERO))
        .order_by("account__account_type", "account__label")
    )
    items = []
    total = ZERO
    for r in rows:
        bal = Decimal(r["balance"])
        total += bal
        items.append({
            "id": str(r["account_id"]),
            "title": r["account__label"],
            "subtitle": f"{r['account__account_type'].title()} · {'Active' if r['account__is_active'] else 'Inactive'}",
            "date": None,
            "pool": "ACCOUNT",
            "original_amount": _fmt(bal),
            "used_amount": "0.00",
            "remaining_amount": _fmt(bal),
            "status": "DEFICIT" if bal < 0 else ("DEPLETED" if bal == 0 else "AVAILABLE"),
        })
    return items, total


def _expense_event_signed_amount(ev) -> Decimal:
    """Match apps.accounting.company_periods.profit_event_expressions() exactly."""
    if ev.event_type == EventType.GARAGE_COST_REFUND:
        refund = getattr(ev, "garage_customer_cost_refund", None)
        applied = Decimal(refund.applied_amount) if refund is not None else ZERO
        return -(applied * ev.effect_sign)
    if ev.event_type == EventType.VEHICLE_REFUND_IN:
        link = getattr(ev, "source_link", None)
        refund = getattr(link, "vehicle_expense_refund", None) if link is not None else None
        applied = Decimal(refund.applied_amount) if refund is not None else ZERO
        return -(applied * ev.effect_sign)
    if ev.event_type == EventType.VEHICLE_PAYMENT_REVERSAL:
        return -(Decimal(ev.amount) * ev.effect_sign)
    return Decimal(ev.amount) * ev.effect_sign


def _company_expense_events_qs(events_qs):
    from django.db.models import Q

    return (
        events_qs.exclude(owner_distribution_payment__isnull=False)
        .filter(
            Q(event_type__in=DIRECT_COMPANY_EXPENSE_EVENT_TYPES)
            | Q(event_type=EventType.GARAGE_COST_REFUND)
            | Q(
                event_type=EventType.VEHICLE_PAYMENT,
                source_link__vehicle_expense_payment__expense__is_post_settlement=True,
            )
            | Q(
                event_type=EventType.VEHICLE_PAYMENT_REVERSAL,
                source_link__reversed_vehicle_expense_payment__expense__is_post_settlement=True,
            )
            | Q(
                event_type=EventType.VEHICLE_REFUND_IN,
                source_link__vehicle_expense_refund__expense__is_post_settlement=True,
            )
        )
        .select_related(
            "garage_customer_cost_refund",
            "source_link__vehicle_expense_refund",
        )
    )


def _event_sum_group(
    events_qs,
    title: str,
    key: str,
    pool: str,
    *,
    negate: bool = False,
    amount_fn=None,
):
    items = []
    shown_total = ZERO
    agg_total = ZERO
    ordered_events = list(events_qs.order_by("-effective_at", "-created_at"))
    for idx, ev in enumerate(ordered_events):
        raw_signed = amount_fn(ev) if amount_fn is not None else (Decimal(ev.amount) * ev.effect_sign)
        if amount_fn is not None and raw_signed == ZERO:
            continue
        signed = -raw_signed if negate else raw_signed
        agg_total += signed
        if idx < 150:
            shown_total += signed
            items.append({
                "id": str(ev.id),
                "title": (ev.description or ev.event_type.replace("_", " ")).strip(),
                "subtitle": f"{ev.event_type.replace('_', ' ')}{' · reversal' if ev.effect_sign == -1 else ''}",
                "date": ev.effective_at.date().isoformat(),
                "pool": pool,
                "original_amount": _fmt(abs(signed)),
                "used_amount": "0.00",
                "remaining_amount": _fmt(signed),
                "status": "DEFICIT" if signed < 0 else "AVAILABLE",
            })
    if agg_total != shown_total:
        diff = agg_total - shown_total
        items.append({
            "id": f"older-{key}",
            "title": "Earlier entries combined",
            "subtitle": "Remaining historical entries beyond latest 150",
            "date": None,
            "pool": pool,
            "original_amount": _fmt(abs(diff)),
            "used_amount": "0.00",
            "remaining_amount": _fmt(diff),
            "status": "DEFICIT" if diff < 0 else "AVAILABLE",
        })
    return {"key": key, "title": title, "subtotal": _fmt(agg_total), "items": items}, agg_total


def _investor_pool_availability(*, tenant, actor, branch_id, branch_ids):
    from apps.investment.services import fund_credit_availability_rows

    credits = fund_credit_availability_rows(
        actor=actor, company_id=tenant.pk, branch_id=branch_id, branch_limit=branch_ids,
    )
    items = []
    total = ZERO
    with localcontext() as context:
        context.prec = 80
        for credit_id, reference, effective_at, amount, available in credits:
            if available < ZERO:
                status = "DEFICIT"
            elif available == ZERO:
                status = "DEPLETED"
            elif available < amount:
                status = "PARTIAL"
            else:
                status = "AVAILABLE"
            total += available
            items.append({
                "id": str(credit_id),
                "title": reference or "Investor Fund Credit",
                "subtitle": "Investor Fund Credit",
                "date": effective_at.date().isoformat(),
                "pool": "INVESTOR",
                "original_amount": _fmt(amount),
                "used_amount": _fmt(amount - available),
                "remaining_amount": _fmt(available),
                "status": status,
            })
        total_amount = _fmt(total)

    return {
        "metric": "investor_pool_available",
        "label": "Investor Pool Available",
        "method": "FUND_AVAILABILITY",
        "as_of": timezone.now().isoformat(),
        "total_amount": total_amount,
        "items_sum": total_amount,
        "reconciled": True,
        "groups": [{
            "key": "investor_sources",
            "title": "Investor Fund Credits",
            "subtotal": total_amount,
            "items": items,
        }],
    }


def compute_balance_breakdown(*, tenant, branch_ids=None, branch_id=None, metric: str = "total_balance", actor=None):
    """Compute a reconciled read-only breakdown payload for a dashboard metric."""
    if metric == "investor_pool_available":
        return _investor_pool_availability(
            tenant=tenant, actor=actor, branch_id=branch_id, branch_ids=branch_ids,
        )

    movements_qs = AccountMovement.objects.filter(tenant=tenant).select_related("event", "account")
    events_qs = AccountingEvent.objects.filter(tenant=tenant)
    if branch_ids is not None:
        movements_qs = movements_qs.filter(event__branch_id__in=branch_ids)
        events_qs = events_qs.filter(branch_id__in=branch_ids)

    ordered_movements = list(movements_qs.order_by("event__effective_at", "event__created_at", "id"))
    investor_movements = [m for m in ordered_movements if _pool_for_event_type(m.event.event_type) == "INVESTOR"]
    company_movements = [m for m in ordered_movements if _pool_for_event_type(m.event.event_type) == "COMPANY"]

    if metric == "total_balance":
        inv_items, inv_total = _fifo_pool_items(investor_movements, "INVESTOR")
        comp_items, comp_total = _fifo_pool_items(company_movements, "COMPANY")
        acct_items, acct_total = _account_location_items(movements_qs)
        combined_items = inv_items + comp_items
        combined_total = inv_total + comp_total
        return {
            "metric": metric,
            "label": "Total Balance",
            "method": "FIFO_READ_ONLY",
            "as_of": timezone.now().isoformat(),
            "total_amount": _fmt(acct_total),
            "items_sum": _fmt(combined_total),
            "reconciled": acct_total == combined_total,
            "groups": [
                {
                    "key": "sources_fifo",
                    "title": "By Source (FIFO — Pool Separated)",
                    "subtotal": _fmt(combined_total),
                    "items": combined_items,
                },
                {
                    "key": "bank_locations",
                    "title": "By Cash / Bank Account",
                    "subtotal": _fmt(acct_total),
                    "items": acct_items,
                },
            ],
        }

    if metric == "company_liquidity":
        comp_items, comp_total = _fifo_pool_items(company_movements, "COMPANY")
        bank_total = Decimal(
            movements_qs.aggregate(s=Coalesce(Sum("delta"), ZERO))["s"]
        )
        pool_summary = None
        pool_error_code = None
        if actor is not None:
            try:
                from apps.investment.views import InvestorPoolSummaryView
                from django.test import RequestFactory
                rf = RequestFactory()
                query = f"?branch_id={branch_ids[0]}" if branch_ids and len(branch_ids) == 1 else ""
                req = rf.get(f"/api/v1/tenants/{tenant.pk}/investment/pool-summary/{query}")
                req.user = actor
                resp = InvestorPoolSummaryView.as_view()(req, company_id=tenant.pk)
                if resp.status_code == 200 and resp.data.get("available_amount") is not None:
                    pool_summary = resp.data
                else:
                    pool_error_code = (
                        resp.data.get("code")
                        if isinstance(getattr(resp, "data", None), dict) and resp.data.get("code")
                        else "INVESTOR_POOL_UNAVAILABLE"
                    )
            except Exception:
                pool_summary = None
                pool_error_code = "INVESTOR_POOL_UNAVAILABLE"

        if pool_summary is not None:
            pool_available = Decimal(str(pool_summary["available_amount"]))
            used_net = Decimal(str(pool_summary.get("used_total") or "0.00"))
            credit_total = Decimal(str(pool_summary.get("credit_total") or "0.00"))
            target_total = bank_total - pool_available

            # Compute exact cash-movement bridges that explain Bank - Investor Pool Available
            def _sum_types(event_types):
                return Decimal(
                    movements_qs.filter(event__event_type__in=event_types)
                    .aggregate(s=Coalesce(Sum("delta"), ZERO))["s"]
                )

            cap_in = _sum_types([
                EventType.CAPITAL_INFLOW,
                EventType.CAPITAL_INFLOW_REVERSAL,
                EventType.CAPITAL_INFLOW_AMENDMENT,
            ])
            sale_rcpt = _sum_types([
                EventType.VEHICLE_SALE_RECEIPT,
                EventType.VEHICLE_SALE_REFUND,
            ])
            veh_pay = _sum_types([
                EventType.VEHICLE_PAYMENT,
                EventType.VEHICLE_REFUND_IN,
                EventType.PURCHASE_REFUND_IN,
                EventType.VEHICLE_PAYMENT_REVERSAL,
            ])
            interim_net = _sum_types([
                EventType.INVESTOR_INTERIM_PAYMENT,
                EventType.INVESTOR_INTERIM_REVERSAL,
            ])

            from apps.investment.models import InvestorFundUse
            fund_uses_qs = InvestorFundUse.objects.filter(tenant=tenant)
            if branch_ids is not None:
                fund_uses_qs = fund_uses_qs.filter(branch_id__in=branch_ids)
            gross_fund_uses = Decimal(fund_uses_qs.aggregate(s=Coalesce(Sum("amount"), ZERO))["s"])
            recovered_principal = gross_fund_uses - used_net
            non_fund_veh_pay = (-veh_pay) - gross_fund_uses  # positive means paid from non-pool cash

            detailed_items = list(comp_items)
            running_sum = comp_total

            if sale_rcpt != ZERO:
                detailed_items.append({
                    "id": "cl-sale-receipts",
                    "title": "Vehicle Sale Receipts (Collected)",
                    "subtitle": "Cash/Bank received from buyers",
                    "date": timezone.localdate().isoformat(),
                    "pool": "COMPANY",
                    "original_amount": _fmt(abs(sale_rcpt)),
                    "used_amount": "0.00",
                    "remaining_amount": _fmt(sale_rcpt),
                    "status": "AVAILABLE" if sale_rcpt >= 0 else "DEFICIT",
                })
                running_sum += sale_rcpt

            if recovered_principal != ZERO:
                detailed_items.append({
                    "id": "cl-principal-recovered",
                    "title": "Investor Principal Returned to Pool",
                    "subtitle": f"Gross Fund Use ({_fmt(gross_fund_uses)}) − Active Used ({_fmt(used_net)})",
                    "date": timezone.localdate().isoformat(),
                    "pool": "INVESTOR",
                    "original_amount": _fmt(gross_fund_uses),
                    "used_amount": _fmt(abs(recovered_principal)),
                    "remaining_amount": _fmt(-recovered_principal),
                    "status": "DEFICIT" if recovered_principal > 0 else "AVAILABLE",
                })
                running_sum -= recovered_principal

            if non_fund_veh_pay != ZERO:
                detailed_items.append({
                    "id": "cl-non-fund-veh-pay",
                    "title": "Vehicle Payments (Non-Pool Cash)",
                    "subtitle": f"Total Vehicle Payments ({_fmt(-veh_pay)}) − Investor Fund Uses ({_fmt(gross_fund_uses)})",
                    "date": timezone.localdate().isoformat(),
                    "pool": "COMPANY",
                    "original_amount": _fmt(abs(-veh_pay)),
                    "used_amount": _fmt(abs(non_fund_veh_pay)),
                    "remaining_amount": _fmt(-non_fund_veh_pay),
                    "status": "DEFICIT" if non_fund_veh_pay > 0 else "AVAILABLE",
                })
                running_sum -= non_fund_veh_pay

            if interim_net != ZERO:
                detailed_items.append({
                    "id": "cl-interim-net",
                    "title": "Investor Interim Payouts (Net)",
                    "subtitle": "Monthly interim payments minus reversals",
                    "date": timezone.localdate().isoformat(),
                    "pool": "INVESTOR",
                    "original_amount": _fmt(abs(interim_net)),
                    "used_amount": _fmt(abs(interim_net)) if interim_net < 0 else "0.00",
                    "remaining_amount": _fmt(interim_net),
                    "status": "DEFICIT" if interim_net < 0 else "AVAILABLE",
                })
                running_sum += interim_net

            if cap_in != credit_total:
                cap_diff = cap_in - credit_total
                detailed_items.append({
                    "id": "cl-capital-diff",
                    "title": "Capital Inflow vs Pool Credit Timing",
                    "subtitle": f"Bank Capital Inflow ({_fmt(cap_in)}) − Pool Credit ({_fmt(credit_total)})",
                    "date": timezone.localdate().isoformat(),
                    "pool": "COMPANY",
                    "original_amount": _fmt(abs(cap_diff)),
                    "used_amount": "0.00",
                    "remaining_amount": _fmt(cap_diff),
                    "status": "DEFICIT" if cap_diff < 0 else "AVAILABLE",
                })
                running_sum += cap_diff

            residual = target_total - running_sum
            if residual != ZERO:
                detailed_items.append({
                    "id": "cl-other-residual",
                    "title": "Other Investor / Ledger Adjustments",
                    "subtitle": "Remaining difference to match exact Bank − Pool Available",
                    "date": timezone.localdate().isoformat(),
                    "pool": "COMPANY",
                    "original_amount": _fmt(abs(residual)),
                    "used_amount": "0.00",
                    "remaining_amount": _fmt(residual),
                    "status": "DEFICIT" if residual < 0 else "AVAILABLE",
                })
                running_sum += residual

            return {
                "metric": metric,
                "label": "Company Liquidity (Excl. Investor Pool)",
                "method": "FIFO_READ_ONLY",
                "as_of": timezone.now().isoformat(),
                "total_amount": _fmt(target_total),
                "items_sum": _fmt(running_sum),
                "reconciled": running_sum == target_total,
                "groups": [
                    {
                        "key": "company_sources",
                        "title": "Exact Garage / Company Balance Breakdown",
                        "subtotal": _fmt(running_sum),
                        "items": detailed_items,
                    }
                ],
            }

        return {
            "metric": metric,
            "label": "Company Liquidity (Excl. Investor Pool)",
            "method": "FIFO_READ_ONLY",
            "as_of": timezone.now().isoformat(),
            "total_amount": _fmt(comp_total),
            "items_sum": _fmt(comp_total),
            "reconciled": False,
            "pool_unavailable": True,
            "pool_unavailable_code": pool_error_code or "INVESTOR_POOL_UNAVAILABLE",
            "groups": [
                {
                    "key": "company_sources",
                    "title": "Unreconciled Fallback — Investor Pool Review Required",
                    "subtotal": _fmt(comp_total),
                    "items": comp_items,
                }
            ],
        }

    if metric == "company_income":
        inc_qs = events_qs.exclude(owner_distribution_payment__isnull=False).filter(
            event_type__in=COMPANY_INCOME_EVENT_TYPES
        )
        group, total = _event_sum_group(inc_qs, "Company Income Entries", "company_income", "COMPANY")
        return {
            "metric": metric,
            "label": "Company Income",
            "method": "EXACT_LEDGER",
            "as_of": timezone.now().isoformat(),
            "total_amount": _fmt(total),
            "items_sum": _fmt(total),
            "reconciled": True,
            "groups": [group],
        }

    if metric == "company_expense":
        exp_qs = _company_expense_events_qs(events_qs)
        group, total = _event_sum_group(
            exp_qs,
            "Company Expense & Labour Entries",
            "company_expense",
            "COMPANY",
            amount_fn=_expense_event_signed_amount,
        )
        return {
            "metric": metric,
            "label": "Company Expenses & Labour",
            "method": "EXACT_LEDGER",
            "as_of": timezone.now().isoformat(),
            "total_amount": _fmt(total),
            "items_sum": _fmt(total),
            "reconciled": True,
            "groups": [group],
        }

    if metric == "company_net_result":
        inc_qs = events_qs.exclude(owner_distribution_payment__isnull=False).filter(
            event_type__in=COMPANY_INCOME_EVENT_TYPES
        )
        exp_qs = _company_expense_events_qs(events_qs)
        inc_group, inc_total = _event_sum_group(inc_qs, "Income (+)", "income", "COMPANY")
        exp_group, exp_total = _event_sum_group(
            exp_qs,
            "Expenses & Labour (−)",
            "expense",
            "COMPANY",
            negate=True,
            amount_fn=_expense_event_signed_amount,
        )
        net = inc_total + exp_total
        return {
            "metric": metric,
            "label": "Company Net Result",
            "method": "EXACT_LEDGER",
            "as_of": timezone.now().isoformat(),
            "total_amount": _fmt(net),
            "items_sum": _fmt(net),
            "reconciled": True,
            "groups": [inc_group, exp_group],
        }

    # Fallback: default to total_balance breakdown
    return compute_balance_breakdown(tenant=tenant, branch_ids=branch_ids, metric="total_balance")
