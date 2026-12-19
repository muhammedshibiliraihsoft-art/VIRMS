"""Read-only FIFO balance & KPI breakdown service (Option A: strict pool separation).

This module never mutates ledger records. All arithmetic uses exact Decimal math
so every returned group's subtotal reconciles to the exact reported total.
"""

from decimal import Decimal
from django.db.models import Sum
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.accounting.models import AccountMovement, AccountingAccount, AccountingEvent

ZERO = Decimal("0.00")
MONEY = Decimal("0.01")

INVESTOR_EVENT_TYPES = frozenset({
    "CAPITAL_INFLOW",
    "VEHICLE_SALE_RECEIPT",
    "VEHICLE_PAYMENT",
    "VEHICLE_EXPENSE_REFUND",
    "VEHICLE_PURCHASE_REFUND",
    "VEHICLE_SALE_REFUND",
    "VEHICLE_PAYMENT_REVERSAL",
    "VEHICLE_SALE_REVERSAL_REFUND",
    "INVESTOR_INTERIM_PAYMENT",
    "INVESTOR_INTERIM_REVERSAL",
    "INVESTOR_VEHICLE_PROFIT_PAYMENT",
    "INVESTOR_PROFIT_REPAYMENT",
    "INVESTOR_PRINCIPAL_RETURN",
    "INVESTOR_EXIT_PRINCIPAL_PAYMENT",
    "INVESTOR_EXIT_PROFIT_PAYMENT",
    "INVESTOR_EXIT_OVERPAYMENT_REFUND",
    "INVESTOR_EXIT_OVERPAYMENT_REPAYMENT",
    "FUND_CREDIT_REVERSAL",
    "FUND_CREDIT_AMENDMENT_REVERSAL",
    "FUND_CREDIT_AMENDMENT_REPLACEMENT",
})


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


def _event_sum_group(events_qs, title: str, key: str, pool: str, *, negate: bool = False):
    items = []
    total = ZERO
    for ev in events_qs.order_by("-effective_at", "-created_at")[:150]:
        signed = Decimal(ev.amount) * ev.effect_sign
        if negate:
            signed = -signed
        total += signed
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
    # Ensure total reflects ALL matching events even if > 150 rows
    agg_total = Decimal(
        sum((Decimal(ev.amount) * ev.effect_sign * (-1 if negate else 1) for ev in events_qs), ZERO)
    )
    if agg_total != total:
        diff = agg_total - total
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
        total = agg_total
    return {"key": key, "title": title, "subtotal": _fmt(total), "items": items}, total


def compute_balance_breakdown(*, tenant, branch_ids=None, metric: str = "total_balance", actor=None):
    """Compute a reconciled read-only breakdown payload for a dashboard metric."""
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
        pool_available = None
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
                    pool_available = Decimal(str(resp.data["available_amount"]))
            except Exception:
                pool_available = None

        target_total = (bank_total - pool_available) if pool_available is not None else comp_total
        residual = target_total - comp_total
        if residual != ZERO:
            comp_items.append({
                "id": "company-pool-residual",
                "title": "Non-Pool Cash Held in Bank",
                "subtitle": f"Bank ({_fmt(bank_total)}) − Investor Pool Available ({_fmt(pool_available)})",
                "date": timezone.localdate().isoformat(),
                "pool": "COMPANY",
                "original_amount": _fmt(abs(residual)),
                "used_amount": "0.00",
                "remaining_amount": _fmt(residual),
                "status": "DEFICIT" if residual < 0 else "AVAILABLE",
            })
        return {
            "metric": metric,
            "label": "Company Liquidity (Excl. Investor Pool)",
            "method": "FIFO_READ_ONLY",
            "as_of": timezone.now().isoformat(),
            "total_amount": _fmt(target_total),
            "items_sum": _fmt(comp_total + residual),
            "reconciled": True,
            "groups": [
                {
                    "key": "company_sources",
                    "title": "Company Liquidity Breakdown",
                    "subtotal": _fmt(target_total),
                    "items": comp_items,
                }
            ],
        }

    if metric == "investor_pool_available":
        inv_items, inv_total = _fifo_pool_items(investor_movements, "INVESTOR")
        return {
            "metric": metric,
            "label": "Investor Pool Cash Position",
            "method": "FIFO_READ_ONLY",
            "as_of": timezone.now().isoformat(),
            "total_amount": _fmt(inv_total),
            "items_sum": _fmt(inv_total),
            "reconciled": True,
            "groups": [
                {
                    "key": "investor_sources",
                    "title": "Investor Pool Sources (FIFO)",
                    "subtotal": _fmt(inv_total),
                    "items": inv_items,
                }
            ],
        }

    if metric == "company_income":
        inc_qs = events_qs.filter(event_type__in=["INCOME", "VEHICLE_COMPANY_SHARE", "GARAGE_CUSTOMER_RECEIPT"])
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
        exp_qs = events_qs.filter(event_type__in=["EXPENSE", "LABOUR_PAYMENT"])
        group, total = _event_sum_group(exp_qs, "Company Expense & Labour Entries", "company_expense", "COMPANY")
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
        inc_qs = events_qs.filter(event_type__in=["INCOME", "VEHICLE_COMPANY_SHARE", "GARAGE_CUSTOMER_RECEIPT"])
        exp_qs = events_qs.filter(event_type__in=["EXPENSE", "LABOUR_PAYMENT"])
        inc_group, inc_total = _event_sum_group(inc_qs, "Income (+)", "income", "COMPANY")
        exp_group, exp_total = _event_sum_group(exp_qs, "Expenses & Labour (−)", "expense", "COMPANY", negate=True)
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
