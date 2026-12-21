"""Live, RBAC-scoped operational & financial report builders for all 16 VIRMS reports."""
from datetime import datetime, time
from decimal import Decimal, ROUND_HALF_UP
from zoneinfo import ZoneInfo

from django.core.exceptions import ObjectDoesNotExist, PermissionDenied
from django.db.models import DecimalField, Exists, ExpressionWrapper, F, OuterRef, Q, Subquery, Sum, Value
from django.db.models.functions import Coalesce
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.accounting.company_periods import profit_event_expressions
from apps.accounting.models import (
    AccountMovement,
    AccountingEvent,
    CompanyPeriodConfirmation,
    OwnerDistributionPayment,
)
from apps.garage.models import (
    GarageCustomerCost,
    GarageCustomerCostCorrection,
    GarageCustomerReceipt,
    GarageJob,
    LabourPayment,
)
from apps.inventory.models import InventoryProduct, StockBatch, StockMovement
from apps.inventory.services import _exact_out_movement_purchase_total
from apps.investment.models import (
    Investor,
    InvestorExitLossAllocation,
    InvestorExitOverdraftAllocation,
    InvestorFundCredit,
    InvestorFundCreditCorrectionReconciliation,
    InvestorFundUseAdjustment,
    InvestorFundUseAllocation,
    InvestorPrincipalReturnAllocation,
    InvestorProfitOverdraftRefill,
    VehicleCapitalRecovery,
    VehicleCapitalRecoveryCreditAllocation,
    VehicleCompanyLossFundAllocation,
    VehiclePrincipalRefundDebit,
    VehicleResultConfirmation,
)
from apps.investment.selectors import (
    exclude_reversed_fund_credits,
    with_effective_fund_credit_state,
)
from apps.tenants.models import Branch
from apps.vehicles.models import (
    Vehicle,
    VehicleExpense,
    VehicleExpenseCorrection,
    VehicleExpenseRefund,
    VehicleExpenseReversal,
    VehiclePurchase,
    VehiclePurchaseCorrection,
    VehicleSale,
    VehicleSaleCorrection,
    VehicleSaleReceipt,
    VehicleSaleRefund,
)
from apps.vehicles.services import _expense_effective_state, _purchase_effective_state

LOCAL_TZ = ZoneInfo("Asia/Kolkata")
DEC_FIELD = DecimalField(max_digits=38, decimal_places=2)

REPORT_KEY_ALIASES = {
    "company consolidated": "company-consolidated",
    "company-consolidated": "company-consolidated",
    "company result": "company-result",
    "company-result": "company-result",
    "running capital": "running-capital",
    "running-capital": "running-capital",
    "owner distribution": "owner-distribution",
    "owner-distribution": "owner-distribution",
    "company expenses": "company-expenses",
    "company-expenses": "company-expenses",
    "vehicle cost": "vehicle-cost",
    "vehicle-cost": "vehicle-cost",
    "sales": "sales",
    "buyer receivables": "buyer-receivables",
    "buyer-receivables": "buyer-receivables",
    "investor fund report": "investor-fund-report",
    "investor-fund-report": "investor-fund-report",
    "investor fund utilization": "investor-fund-utilization",
    "investor-fund-utilization": "investor-fund-utilization",
    "fund utilization": "investor-fund-utilization",
    "investor income & expense": "investor-income-expense",
    "investor income and expense": "investor-income-expense",
    "investor-income-expense": "investor-income-expense",
    "income & expense": "investor-income-expense",
    "income-expense": "investor-income-expense",
    "garage-wise": "garage-wise",
    "garage jobs": "garage-jobs",
    "garage-jobs": "garage-jobs",
    "customer garage receivables": "customer-garage-receivables",
    "customer-garage-receivables": "customer-garage-receivables",
    "inventory current stock": "inventory-current-stock",
    "inventory-current-stock": "inventory-current-stock",
    "inventory purchases": "inventory-purchases",
    "inventory-purchases": "inventory-purchases",
    "inventory issues": "inventory-issues",
    "inventory-issues": "inventory-issues",
    "product margin": "product-margin",
    "product-margin": "product-margin",
}

COMPANY_WIDE_ONLY_REPORTS = frozenset(
    {"owner-distribution", "investor-fund-report", "investor-fund-utilization"}
)


def normalize_report_key(raw_key: str) -> str:
    key = REPORT_KEY_ALIASES.get((raw_key or "").strip().lower())
    if not key:
        raise ValidationError({"report": f"Unknown report key: {raw_key}"})
    return key


def _q2(value) -> Decimal:
    return Decimal(value or "0.00").quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _fmt(value) -> str:
    return format(_q2(value), ".2f")


def _inr(value) -> str:
    q = _q2(value)
    sign = "-" if q < 0 else ""
    abs_val = abs(q)
    whole, frac = format(abs_val, ".2f").split(".")
    if len(whole) > 3:
        last3 = whole[-3:]
        rest = whole[:-3]
        groups = []
        while len(rest) > 2:
            groups.append(rest[-2:])
            rest = rest[:-2]
        if rest:
            groups.append(rest)
        whole_fmt = ",".join(reversed(groups)) + "," + last3
    else:
        whole_fmt = whole
    return f"{sign}₹{whole_fmt}.{frac}"


def _parse_date_bounds(from_date_str: str | None, to_date_str: str | None):
    starts_at = None
    ends_at = None
    if from_date_str:
        try:
            d = datetime.strptime(from_date_str.strip(), "%Y-%m-%d").date()
        except ValueError as exc:
            raise ValidationError({"from_date": "Use YYYY-MM-DD format."}) from exc
        starts_at = datetime.combine(d, time.min, tzinfo=LOCAL_TZ)
    if to_date_str:
        try:
            d = datetime.strptime(to_date_str.strip(), "%Y-%m-%d").date()
        except ValueError as exc:
            raise ValidationError({"to_date": "Use YYYY-MM-DD format."}) from exc
        ends_at = datetime.combine(d, time.max, tzinfo=LOCAL_TZ)
    if starts_at and ends_at and starts_at > ends_at:
        raise ValidationError({"to_date": "to_date must be on or after from_date."})
    return starts_at, ends_at


def _filter_search(rows: list[dict], search: str) -> list[dict]:
    term = (search or "").strip().lower()
    if not term:
        return rows
    return [
        row
        for row in rows
        if any(term in str(v or "").lower() for v in row.values())
    ]


EXPORT_ROW_CAP = 2000


def cap_export_sections(sections: list[dict], *, limit: int = EXPORT_ROW_CAP) -> list[dict]:
    """Enforce the same global row cap across multi-section payloads as _paginate_rows."""
    remaining = limit
    capped_sections = []
    for sec in sections:
        if remaining <= 0:
            break
        sec_rows = sec.get("rows") or []
        if len(sec_rows) > remaining:
            capped_sections.append({**sec, "rows": sec_rows[:remaining]})
            remaining = 0
        else:
            capped_sections.append(sec)
            remaining -= len(sec_rows)
    return capped_sections


def _paginate_rows(rows: list[dict], *, page: int, page_size: int, export: bool):
    total_count = len(rows)
    if export:
        capped = rows[:EXPORT_ROW_CAP]
        return capped, {
            "page": 1,
            "page_size": len(capped),
            "total_count": total_count,
            "total_pages": 1,
            "exported": True,
        }
    total_pages = max(1, (total_count + page_size - 1) // page_size)
    safe_page = min(max(1, page), total_pages)
    start_idx = (safe_page - 1) * page_size
    return rows[start_idx : start_idx + page_size], {
        "page": safe_page,
        "page_size": page_size,
        "total_count": total_count,
        "total_pages": total_pages,
        "exported": False,
    }


def _authorized_branches(company, scope, branch):
    qs = Branch.objects.filter(tenant=company).order_by("name")
    if branch is not None:
        return qs.filter(pk=branch.pk)
    if not scope.is_company_reader:
        return qs.filter(pk__in=scope.allowed_branch_ids)
    return qs


def _branch_filter_kwargs(scope, branch, field_name="branch_id"):
    if branch is not None:
        return {field_name: branch.pk}
    if not scope.is_company_reader:
        return {f"{field_name}__in": scope.allowed_branch_ids}
    return {}


def build_report(
    *,
    company,
    scope,
    report_key: str,
    branch=None,
    from_date: str | None = None,
    to_date: str | None = None,
    search: str = "",
    entry_type: str = "all",
    investor_id: str | None = None,
    detail_mode: str = "summary",
    include_reversed: bool = False,
    page: int = 1,
    page_size: int = 50,
    export: bool = False,
):
    key = normalize_report_key(report_key)
    if key in COMPANY_WIDE_ONLY_REPORTS and not scope.is_company_reader:
        raise PermissionDenied("This report is restricted to Company-wide Owner or Accountant.")

    starts_at, ends_at = _parse_date_bounds(from_date, to_date)
    builder = REPORT_BUILDERS[key]
    builder_kwargs = {
        "company": company,
        "scope": scope,
        "branch": branch,
        "starts_at": starts_at,
        "ends_at": ends_at,
    }
    if key == "investor-income-expense":
        builder_kwargs["entry_type"] = entry_type
        builder_kwargs["investor_id"] = investor_id
    elif key in ("investor-fund-report", "investor-fund-utilization"):
        builder_kwargs["investor_id"] = investor_id
        builder_kwargs["detail_mode"] = detail_mode
    elif key == "vehicle-cost":
        builder_kwargs["investor_id"] = investor_id
        builder_kwargs["detail_mode"] = detail_mode
    elif key == "sales":
        builder_kwargs["include_reversed"] = include_reversed
    meta = builder(**builder_kwargs)
    filtered_rows = _filter_search(meta["rows"], search)
    paged_rows, pagination = _paginate_rows(
        filtered_rows, page=page, page_size=page_size, export=export
    )

    summary = meta["summary"]
    totals = meta.get("totals")
    term = (search or "").strip().lower()
    if term:
        # Recompute totals from filtered_rows for currency and summable number columns
        if isinstance(totals, dict):
            new_totals = dict(totals)
            for col in meta["columns"]:
                col_key = col["key"]
                col_fmt = col.get("format")
                existing_total = totals.get(col_key)
                if col_fmt == "currency" or (col_fmt == "number" and existing_total not in (None, "")):
                    col_sum = Decimal("0.00")
                    for r in filtered_rows:
                        raw_v = r.get(col_key)
                        if raw_v not in (None, "", "—", "Unsold"):
                            try:
                                col_sum += _q2(raw_v)
                            except Exception:
                                pass
                    if isinstance(existing_total, int) or (
                        isinstance(existing_total, str) and existing_total.lstrip("-").isdigit()
                    ):
                        new_totals[col_key] = int(col_sum)
                    else:
                        new_totals[col_key] = _fmt(col_sum)
            totals = new_totals

    filtered_sections = None
    if meta.get("sections") is not None:
        if term:
            filtered_sections = []
            for sec in meta["sections"]:
                title_match = term in (sec.get("title") or "").lower() or term in (sec.get("subtitle") or "").lower()
                sec_rows = sec["rows"] if title_match else _filter_search(sec["rows"], search)
                if sec_rows:
                    filtered_sections.append({**sec, "rows": sec_rows})
        else:
            filtered_sections = meta["sections"]

    if term:
        custom_updater = meta.get("search_summary_builder")
        if callable(custom_updater):
            summary = custom_updater(filtered_rows, totals, filtered_sections)
        else:
            summary = _recompute_search_summary(
                report_key=key,
                summary=summary,
                filtered_rows=filtered_rows,
                totals=totals,
            )

    response_payload = {
        "report_key": key,
        "name": meta["name"],
        "description": meta["description"],
        "generated_at": timezone.now().astimezone(LOCAL_TZ).isoformat(),
        "filters": {
            "branch_id": str(branch.pk) if branch else None,
            "branch_name": branch.name if branch else "All Authorized Branches",
            "from_date": from_date or None,
            "to_date": to_date or None,
            "search": search or "",
            "entry_type": entry_type or "all",
            "investor_id": investor_id or None,
            "investor_label": meta.get("investor_label") or "All Investors",
            "detail_mode": detail_mode or "summary",
        },
        "summary": summary,
        "columns": meta["columns"],
        "rows": paged_rows,
        "totals": totals,
        "pagination": pagination,
    }
    if filtered_sections is not None:
        response_payload["sections"] = cap_export_sections(filtered_sections) if export else filtered_sections
    return response_payload


_COUNT_SUMMARY_LABELS = frozenset(
    {"entries", "expense entries", "vehicles", "jobs in view", "products", "records"}
)

_SUMMARY_TOTAL_COLUMN_MAP = {
    "company-consolidated": {
        "recognized income": ("currency", "income"),
        "recognized expense": ("currency", "expense"),
        "net result": ("currency", "net_result"),
        "cash inflow": ("currency", "cash_inflow"),
        "cash outflow": ("currency", "cash_outflow"),
    },
    "running-capital": {
        "total deployed": ("currency", "deployed"),
        "total recovered": ("currency", "recovered"),
        "active outstanding": ("currency", "outstanding"),
        "confirmed loss": ("currency", "confirmed_loss"),
    },
    "owner-distribution": {
        "confirmed distributable": ("currency", "allocated"),
        "total paid": ("currency", "paid"),
        "outstanding": ("currency", "outstanding"),
    },
    "company-expenses": {
        "total net expenses": ("currency", "amount"),
    },
    "vehicle-cost": {
        "total purchase cost": ("currency", "purchase_cost"),
        "total net expenses": ("currency", "net_expenses"),
        "combined cost": ("currency", "total_cost"),
        "total from investor": ("currency", "from_investor"),
        "total from running capital": ("currency", "from_running"),
        "total sales": ("currency", "sale_price"),
    },
    "sales": {
        "total sales value": ("currency", "sale_price"),
        "net received": ("currency", "received"),
        "balance receivable": ("currency", "balance_due"),
    },
    "buyer-receivables": {
        "total sales value": ("currency", "sale_price"),
        "net received": ("currency", "received"),
        "balance receivable": ("currency", "balance_due"),
    },
    "investor-fund-report": {
        "total fund invested": ("currency", "credited"),
        "currently spent": ("currency", "deployed"),
        "available fund": ("currency", "available"),
        "available fund (company-wide)": ("currency", "available"),
    },
    "investor-income-expense": {
        "total income": ("currency", "income"),
        "total expense": ("currency", "expense"),
    },
    "garage-wise": {
        "total jobs": ("number", "job_count"),
        "garage receipts": ("currency", "receipts"),
        "customer costs": ("currency", "customer_costs"),
        "labour paid": ("currency", "labour_paid"),
        "net margin": ("currency", "net_margin"),
    },
    "garage-jobs": {
        "total billed": ("currency", "billed"),
        "total received": ("currency", "received"),
        "balance due": ("currency", "balance_due"),
    },
    "customer-garage-receivables": {
        "total billed": ("currency", "billed"),
        "total received": ("currency", "received"),
        "balance due": ("currency", "balance_due"),
    },
    "inventory-current-stock": {
        "total units": ("number", "stock_qty"),
        "total fifo stock value": ("currency", "fifo_value"),
    },
    "inventory-purchases": {
        "total quantity": ("number", "quantity"),
        "total fifo cost": ("currency", "total_cost"),
    },
    "inventory-issues": {
        "total quantity": ("number", "quantity"),
        "total fifo cost": ("currency", "total_cost"),
    },
    "product-margin": {
        "issued qty": ("number", "issued_qty"),
        "total fifo cost": ("currency", "fifo_cost"),
        "total retail value": ("currency", "retail_value"),
        "realized margin": ("currency", "margin"),
    },
}


def _recompute_search_summary(*, report_key: str, summary: list[dict], filtered_rows: list[dict], totals: dict | None):
    col_map = _SUMMARY_TOTAL_COLUMN_MAP.get(report_key, {})
    new_summary = []
    for card in summary:
        lbl = (card.get("label") or "").strip().lower()
        if lbl in _COUNT_SUMMARY_LABELS:
            new_summary.append({"label": card["label"], "value": str(len(filtered_rows))})
        elif lbl == "net balance" and isinstance(totals, dict) and "income" in totals and "expense" in totals:
            net_bal = _q2(totals.get("income")) - _q2(totals.get("expense"))
            new_summary.append({"label": card["label"], "value": _inr(net_bal)})
        elif lbl in col_map and isinstance(totals, dict) and col_map[lbl][1] in totals:
            fmt_kind, total_key = col_map[lbl]
            raw_val = totals.get(total_key)
            if fmt_kind == "currency":
                new_summary.append({"label": card["label"], "value": _inr(raw_val)})
            else:
                new_summary.append({"label": card["label"], "value": str(raw_val)})
        else:
            new_summary.append(card)
    return new_summary


def _apply_date_range(qs, field: str, starts_at, ends_at):
    if starts_at is not None:
        qs = qs.filter(**{f"{field}__gte": starts_at})
    if ends_at is not None:
        qs = qs.filter(**{f"{field}__lte": ends_at})
    return qs


def _build_company_consolidated(*, company, scope, branch, starts_at, ends_at):
    branches = list(_authorized_branches(company, scope, branch))
    branch_ids = [b.pk for b in branches]
    include_company_wide = branch is None and scope.is_company_reader
    income_expr, expense_expr = profit_event_expressions()

    ev_scope = (
        Q(tenant=company) & (Q(branch_id__in=branch_ids) | Q(branch__isnull=True))
        if include_company_wide
        else Q(tenant=company, branch_id__in=branch_ids)
    )
    ev_rows = {
        row["branch_id"]: row
        for row in _apply_date_range(
            AccountingEvent.objects.filter(ev_scope).exclude(owner_distribution_payment__isnull=False),
            "effective_at",
            starts_at,
            ends_at,
        )
        .values("branch_id")
        .annotate(income=income_expr, expense=expense_expr)
    }

    mv_scope = (
        Q(tenant=company) & (Q(event__branch_id__in=branch_ids) | Q(event__branch__isnull=True))
        if include_company_wide
        else Q(tenant=company, event__branch_id__in=branch_ids)
    )
    mv_rows = {
        row["event__branch_id"]: row
        for row in _apply_date_range(
            AccountMovement.objects.filter(mv_scope).exclude(
                event__event_type=AccountingEvent.EventType.OPENING_BALANCE
            ),
            "event__effective_at",
            starts_at,
            ends_at,
        )
        .values("event__branch_id")
        .annotate(
            inflow=Sum(ExpressionWrapper(F("delta"), output_field=DEC_FIELD), filter=Q(delta__gt=0)),
            outflow=Sum(ExpressionWrapper(-F("delta"), output_field=DEC_FIELD), filter=Q(delta__lt=0)),
        )
    }

    rows = []
    tot_inc = tot_exp = tot_in = tot_out = Decimal("0.00")

    def _append_bucket(label: str, bucket_key):
        nonlocal tot_inc, tot_exp, tot_in, tot_out
        ev_agg = ev_rows.get(bucket_key) or {}
        mv_agg = mv_rows.get(bucket_key) or {}
        inc = _q2(ev_agg.get("income"))
        exp = _q2(ev_agg.get("expense"))
        inflow = _q2(mv_agg.get("inflow"))
        outflow = _q2(mv_agg.get("outflow"))
        if bucket_key is None and inc == Decimal("0.00") and exp == Decimal("0.00") and inflow == Decimal("0.00") and outflow == Decimal("0.00"):
            return
        res = _q2(inc - exp)
        tot_inc += inc
        tot_exp += exp
        tot_in += inflow
        tot_out += outflow
        rows.append(
            {
                "branch_name": label,
                "income": _fmt(inc),
                "expense": _fmt(exp),
                "net_result": _fmt(res),
                "cash_inflow": _fmt(inflow),
                "cash_outflow": _fmt(outflow),
                "net_cash": _fmt(inflow - outflow),
            }
        )

    for b in branches:
        _append_bucket(b.name, b.pk)
    if include_company_wide:
        _append_bucket("Company-wide / Unassigned", None)
    tot_res = _q2(tot_inc - tot_exp)
    return {
        "name": "Company Consolidated",
        "description": "Combined operational results, revenues and expenses by branch",
        "summary": [
            {"label": "Recognized Income", "value": _inr(tot_inc)},
            {"label": "Recognized Expense", "value": _inr(tot_exp)},
            {"label": "Net Result", "value": _inr(tot_res)},
            {"label": "Cash Inflow", "value": _inr(tot_in)},
            {"label": "Cash Outflow", "value": _inr(tot_out)},
        ],
        "columns": [
            {"key": "branch_name", "label": "Branch", "align": "left", "format": "text"},
            {"key": "income", "label": "Income", "align": "right", "format": "currency"},
            {"key": "expense", "label": "Expense", "align": "right", "format": "currency"},
            {"key": "net_result", "label": "Net Result", "align": "right", "format": "currency"},
            {"key": "cash_inflow", "label": "Cash Inflow", "align": "right", "format": "currency"},
            {"key": "cash_outflow", "label": "Cash Outflow", "align": "right", "format": "currency"},
            {"key": "net_cash", "label": "Net Cash", "align": "right", "format": "currency"},
        ],
        "rows": rows,
        "totals": {
            "branch_name": "Total",
            "income": _fmt(tot_inc),
            "expense": _fmt(tot_exp),
            "net_result": _fmt(tot_res),
            "cash_inflow": _fmt(tot_in),
            "cash_outflow": _fmt(tot_out),
            "net_cash": _fmt(tot_in - tot_out),
        },
    }


def _build_company_result(*, company, scope, branch, starts_at, ends_at):
    qs = AccountingEvent.objects.filter(
        tenant=company, **_branch_filter_kwargs(scope, branch, "branch_id")
    ).exclude(owner_distribution_payment__isnull=False)
    qs = _apply_date_range(qs, "effective_at", starts_at, ends_at)
    income_expr, expense_expr = profit_event_expressions()
    totals = qs.aggregate(income=income_expr, expense=expense_expr)
    inc = _q2(totals["income"])
    exp = _q2(totals["expense"])
    res = _q2(inc - exp)

    pnl_types = (
        AccountingEvent.EventType.INCOME,
        AccountingEvent.EventType.VEHICLE_COMPANY_SHARE,
        AccountingEvent.EventType.VEHICLE_REFUND_IN,
        AccountingEvent.EventType.GARAGE_RECEIPT,
        AccountingEvent.EventType.EXPENSE,
        AccountingEvent.EventType.VEHICLE_PAYMENT,
        AccountingEvent.EventType.VEHICLE_PAYMENT_REVERSAL,
        AccountingEvent.EventType.GARAGE_COST_PAYMENT,
        AccountingEvent.EventType.LABOUR_PAYMENT,
        AccountingEvent.EventType.VEHICLE_COMPANY_LOSS,
        AccountingEvent.EventType.GARAGE_COST_REFUND,
    )
    row_income_expr, row_expense_expr = profit_event_expressions()
    zero_val = Value(Decimal("0.00"), output_field=DEC_FIELD)
    by_type = (
        qs.filter(event_type__in=pnl_types)
        .values("event_type")
        .annotate(
            net=ExpressionWrapper(
                Coalesce(row_income_expr, zero_val, output_field=DEC_FIELD)
                - Coalesce(row_expense_expr, zero_val, output_field=DEC_FIELD),
                output_field=DEC_FIELD,
            )
        )
        .order_by("event_type")
    )
    rows = [
        {
            "event_type": row["event_type"],
            "net_amount": _fmt(row["net"]),
        }
        for row in by_type
        if _q2(row["net"]) != Decimal("0.00")
    ]
    def _company_result_search_summary(filtered_rows, _totals, _sections):
        income_types = set(_INCOME_EVENT_TYPES)
        f_inc = f_exp = Decimal("0.00")
        for r in filtered_rows:
            amt = _q2(r.get("net_amount"))
            if r.get("event_type") in income_types:
                f_inc += amt
            else:
                f_exp += -amt
        f_res = _q2(f_inc - f_exp)
        return [
            {"label": "Recognized Income", "value": _inr(f_inc)},
            {"label": "Recognized Expense", "value": _inr(f_exp)},
            {"label": "Net Accounting Result", "value": _inr(f_res)},
        ]

    return {
        "name": "Operational Cash Result",
        "description": "Operating cash flow and margin components by event type",
        "summary": [
            {"label": "Recognized Income", "value": _inr(inc)},
            {"label": "Recognized Expense", "value": _inr(exp)},
            {"label": "Net Accounting Result", "value": _inr(res)},
        ],
        "search_summary_builder": _company_result_search_summary,
        "columns": [
            {"key": "event_type", "label": "Event Type", "align": "left", "format": "text"},
            {"key": "net_amount", "label": "Net Amount", "align": "right", "format": "currency"},
        ],
        "rows": rows,
        "totals": {"event_type": "Net Accounting Result", "net_amount": _fmt(res)},
    }


def _build_running_capital(*, company, scope, branch, starts_at, ends_at):
    latest_purchase_rc = (
        VehiclePurchaseCorrection.objects.filter(purchase_id=OuterRef("pk"))
        .order_by("-version", "-id")
        .values("running_capital_amount")[:1]
    )
    purchases = (
        VehiclePurchase.objects.filter(
            tenant=company, reversal__isnull=True, **_branch_filter_kwargs(scope, branch, "branch_id")
        )
        .select_related("vehicle", "branch")
        .annotate(
            effective_running_capital=Coalesce(
                Subquery(latest_purchase_rc, output_field=DEC_FIELD),
                F("running_capital_amount"),
            )
        )
    )
    purchases = _apply_date_range(purchases, "purchased_at", starts_at, ends_at)
    purchase_list = list(purchases.order_by("-purchased_at"))
    vehicle_ids = [p.vehicle_id for p in purchase_list]

    returned_exp_qs = StockMovement.objects.filter(
        vehicle_expense_id=OuterRef("pk"),
        movement_type=StockMovement.MovementType.RETURN_IN,
    )
    latest_exp_rc = (
        VehicleExpenseCorrection.objects.filter(expense_id=OuterRef("pk"))
        .order_by("-version", "-id")
        .values("running_capital_amount")[:1]
    )
    exp_qs = _apply_date_range(
        VehicleExpense.objects.filter(tenant=company, reversal__isnull=True, is_post_settlement=False)
        .filter(~Exists(returned_exp_qs)),
        "effective_at",
        starts_at,
        ends_at,
    )
    exp_by_vehicle = dict(
        exp_qs.annotate(
            effective_rc=Coalesce(
                Subquery(latest_exp_rc, output_field=DEC_FIELD),
                F("running_capital_amount"),
            )
        )
        .values("vehicle_id")
        .annotate(total=Sum("effective_rc"))
        .values_list("vehicle_id", "total")
    )
    rec_qs = _apply_date_range(
        VehicleCapitalRecovery.objects.filter(tenant=company, reversal__isnull=True),
        "created_at",
        starts_at,
        ends_at,
    )
    rec_by_vehicle = dict(
        rec_qs.values("sale__vehicle_id")
        .annotate(total=Sum("running_capital"))
        .values_list("sale__vehicle_id", "total")
    )

    conf_by_vehicle = {}
    if vehicle_ids:
        for conf in (
            VehicleResultConfirmation.objects.filter(
                tenant=company, vehicle_id__in=vehicle_ids, sale__reversal__isnull=True
            )
            .order_by("vehicle_id", "-version", "-id")
        ):
            conf_by_vehicle.setdefault(conf.vehicle_id, conf)

    rows = []
    tot_deployed = tot_recovered = tot_outstanding = tot_confirmed_loss = Decimal("0.00")
    for p in purchase_list:
        deployed = _q2(p.effective_running_capital) + _q2(exp_by_vehicle.get(p.vehicle_id))
        recovered = _q2(rec_by_vehicle.get(p.vehicle_id))
        raw_shortfall = _q2(max(Decimal("0.00"), deployed - recovered))
        conf = conf_by_vehicle.get(p.vehicle_id)
        is_confirmed_loss = (
            conf is not None
            and conf.result_kind == VehicleResultConfirmation.ResultKind.LOSS
            and raw_shortfall > Decimal("0.00")
        )
        confirmed_loss = raw_shortfall if is_confirmed_loss else Decimal("0.00")
        outstanding = Decimal("0.00") if is_confirmed_loss else raw_shortfall
        status_label = (
            "Confirmed Loss"
            if is_confirmed_loss
            else ("Settled" if outstanding == Decimal("0.00") else "Active")
        )
        tot_deployed += deployed
        tot_recovered += recovered
        tot_outstanding += outstanding
        tot_confirmed_loss += confirmed_loss
        rows.append(
            {
                "vehicle": f"{p.vehicle.registration} — {p.vehicle.model}",
                "branch_name": p.branch.name,
                "purchased_at": p.purchased_at.astimezone(LOCAL_TZ).strftime("%Y-%m-%d"),
                "status": status_label,
                "deployed": _fmt(deployed),
                "recovered": _fmt(recovered),
                "outstanding": _fmt(outstanding),
                "confirmed_loss": _fmt(confirmed_loss),
            }
        )
    return {
        "name": "Running Capital Ledger",
        "description": "Vehicle-linked company capital deployed and recovered",
        "summary": [
            {"label": "Total Deployed", "value": _inr(tot_deployed)},
            {"label": "Total Recovered", "value": _inr(tot_recovered)},
            {"label": "Active Outstanding", "value": _inr(tot_outstanding)},
            {"label": "Confirmed Loss", "value": _inr(tot_confirmed_loss)},
        ],
        "columns": [
            {"key": "vehicle", "label": "Vehicle", "align": "left", "format": "text"},
            {"key": "branch_name", "label": "Branch", "align": "left", "format": "text"},
            {"key": "purchased_at", "label": "Purchased", "align": "center", "format": "text"},
            {"key": "status", "label": "Status", "align": "center", "format": "text"},
            {"key": "deployed", "label": "Deployed", "align": "right", "format": "currency"},
            {"key": "recovered", "label": "Recovered", "align": "right", "format": "currency"},
            {"key": "outstanding", "label": "Outstanding", "align": "right", "format": "currency"},
            {"key": "confirmed_loss", "label": "Confirmed Loss", "align": "right", "format": "currency"},
        ],
        "rows": rows,
        "totals": {
            "vehicle": "Total",
            "branch_name": "",
            "purchased_at": "",
            "status": "",
            "deployed": _fmt(tot_deployed),
            "recovered": _fmt(tot_recovered),
            "outstanding": _fmt(tot_outstanding),
            "confirmed_loss": _fmt(tot_confirmed_loss),
        },
    }


def _build_owner_distribution(*, company, scope, branch, starts_at, ends_at):
    confirmations = CompanyPeriodConfirmation.objects.filter(tenant=company).order_by(
        "period_start", "period_end", "-version"
    )
    latest_by_period = {}
    for c in confirmations:
        key = (c.period_start, c.period_end)
        if key not in latest_by_period:
            latest_by_period[key] = c

    paid_rows = OwnerDistributionPayment.objects.filter(tenant=company).values(
        "confirmation__period_start", "confirmation__period_end", "recipient_id"
    ).annotate(total=Sum("amount"))
    paid_map = {
        (r["confirmation__period_start"], r["confirmation__period_end"], str(r["recipient_id"])): _q2(r["total"])
        for r in paid_rows
    }

    rows = []
    tot_dist = tot_paid = tot_out = Decimal("0.00")
    for c in latest_by_period.values():
        if starts_at and c.period_end < starts_at.date():
            continue
        if ends_at and c.period_start > ends_at.date():
            continue
        for alloc in c.owner_allocation_snapshot:
            alloc_amt = _q2(alloc["amount"])
            paid_amt = paid_map.get((c.period_start, c.period_end, alloc["recipient_id"]), Decimal("0.00"))
            out_amt = _q2(max(Decimal("0.00"), alloc_amt - paid_amt))
            tot_dist += alloc_amt
            tot_paid += paid_amt
            tot_out += out_amt
            rows.append(
                {
                    "period": f"{c.period_type.upper()} {c.period_start.year} (v{c.version})",
                    "owner": alloc.get("recipient_label", "Company Owner"),
                    "share_pct": f"{alloc.get('percentage', '0')}%",
                    "allocated": _fmt(alloc_amt),
                    "paid": _fmt(paid_amt),
                    "outstanding": _fmt(out_amt),
                }
            )
    return {
        "name": "Owner Distribution",
        "description": "Confirmed Company periods, Owner snapshots and partial payouts",
        "summary": [
            {"label": "Confirmed Distributable", "value": _inr(tot_dist)},
            {"label": "Total Paid", "value": _inr(tot_paid)},
            {"label": "Outstanding", "value": _inr(tot_out)},
        ],
        "columns": [
            {"key": "period", "label": "Period", "align": "left", "format": "text"},
            {"key": "owner", "label": "Owner", "align": "left", "format": "text"},
            {"key": "share_pct", "label": "Share %", "align": "right", "format": "text"},
            {"key": "allocated", "label": "Allocated", "align": "right", "format": "currency"},
            {"key": "paid", "label": "Paid", "align": "right", "format": "currency"},
            {"key": "outstanding", "label": "Outstanding", "align": "right", "format": "currency"},
        ],
        "rows": rows,
        "totals": {
            "period": "Total",
            "owner": "",
            "share_pct": "",
            "allocated": _fmt(tot_dist),
            "paid": _fmt(tot_paid),
            "outstanding": _fmt(tot_out),
        },
    }


def _build_company_expenses(*, company, scope, branch, starts_at, ends_at):
    qs = (
        AccountingEvent.objects.filter(
            tenant=company,
            **_branch_filter_kwargs(scope, branch, "branch_id"),
        )
        .filter(
            Q(
                event_type__in=(
                    AccountingEvent.EventType.EXPENSE,
                    AccountingEvent.EventType.GARAGE_COST_PAYMENT,
                    AccountingEvent.EventType.LABOUR_PAYMENT,
                    AccountingEvent.EventType.VEHICLE_COMPANY_LOSS,
                    AccountingEvent.EventType.GARAGE_COST_REFUND,
                )
            )
            | Q(
                event_type=AccountingEvent.EventType.VEHICLE_PAYMENT,
                source_link__vehicle_expense_payment__expense__is_post_settlement=True,
            )
            | Q(
                event_type=AccountingEvent.EventType.VEHICLE_PAYMENT_REVERSAL,
                source_link__reversed_vehicle_expense_payment__expense__is_post_settlement=True,
            )
            | Q(
                event_type=AccountingEvent.EventType.VEHICLE_REFUND_IN,
                source_link__vehicle_expense_refund__expense__is_post_settlement=True,
            )
        )
        .exclude(owner_distribution_payment__isnull=False)
        .select_related(
            "branch",
            "category",
            "garage_customer_cost_refund",
            "source_link__vehicle_expense_refund",
        )
    )
    qs = _apply_date_range(qs, "effective_at", starts_at, ends_at).order_by("-effective_at")

    rows = []
    total = Decimal("0.00")
    for ev in qs:
        if ev.event_type == AccountingEvent.EventType.GARAGE_COST_REFUND:
            refund = getattr(ev, "garage_customer_cost_refund", None)
            applied = refund.applied_amount if refund is not None else Decimal("0.00")
            net = _q2(-(applied * ev.effect_sign))
            if net == Decimal("0.00"):
                continue
        elif ev.event_type == AccountingEvent.EventType.VEHICLE_REFUND_IN:
            link = getattr(ev, "source_link", None)
            refund = getattr(link, "vehicle_expense_refund", None) if link is not None else None
            applied = refund.applied_amount if refund is not None else Decimal("0.00")
            net = _q2(-(applied * ev.effect_sign))
            if net == Decimal("0.00"):
                continue
        elif ev.event_type == AccountingEvent.EventType.VEHICLE_PAYMENT_REVERSAL:
            net = _q2(-(ev.amount * ev.effect_sign))
        else:
            net = _q2(ev.amount * ev.effect_sign)
        total += net
        rows.append(
            {
                "date": ev.effective_at.astimezone(LOCAL_TZ).strftime("%Y-%m-%d"),
                "branch_name": ev.branch.name if ev.branch else "Company",
                "event_type": ev.event_type,
                "category": ev.category.label if ev.category else "—",
                "reference": ev.source_reference or "—",
                "description": ev.description or "—",
                "amount": _fmt(net),
            }
        )
    return {
        "name": "Expense Register",
        "description": "Company operational, garage cost and labour expenses",
        "summary": [
            {"label": "Total Net Expenses", "value": _inr(total)},
            {"label": "Expense Entries", "value": str(len(rows))},
        ],
        "columns": [
            {"key": "date", "label": "Date", "align": "center", "format": "text"},
            {"key": "branch_name", "label": "Branch", "align": "left", "format": "text"},
            {"key": "event_type", "label": "Type", "align": "left", "format": "text"},
            {"key": "category", "label": "Category", "align": "left", "format": "text"},
            {"key": "reference", "label": "Reference", "align": "left", "format": "text"},
            {"key": "description", "label": "Description", "align": "left", "format": "text"},
            {"key": "amount", "label": "Amount", "align": "right", "format": "currency"},
        ],
        "rows": rows,
        "totals": {
            "date": "Total",
            "branch_name": "",
            "event_type": "",
            "category": "",
            "reference": "",
            "description": "",
            "amount": _fmt(total),
        },
    }


def _filter_and_attribute_vehicles(
    vehicles_qs, *, company, investor_id=None, include_company_only=False
):
    """Filter vehicles and resolve purchase/expense investor attribution using has_investor_override."""
    vehicle_list = list(
        vehicles_qs.select_related(
            "current_branch", "purchase", "purchase__investor", "purchase__reversal", "confirmed_sale"
        ).prefetch_related(
            "purchase__corrections",
            "purchase__corrections__investor",
            "purchase__corrections__investor_share_agreement",
            "confirmed_sale__corrections",
        )
    )
    if not vehicle_list:
        return [], {}, {}, {}, {}

    v_ids = [v.pk for v in vehicle_list]
    returned_exp_qs = StockMovement.objects.filter(
        vehicle_expense_id=OuterRef("pk"),
        movement_type=StockMovement.MovementType.RETURN_IN,
    )
    exp_qs = (
        VehicleExpense.objects.filter(
            tenant=company, vehicle_id__in=v_ids, reversal__isnull=True
        )
        .filter(~Exists(returned_exp_qs))
        .select_related("branch", "category", "inventory_product", "investor")
        .prefetch_related("corrections", "corrections__investor", "corrections__category")
        .order_by("effective_at", "id")
    )
    active_exps_by_vehicle = {}
    exp_total_by_vehicle = {}
    eff_inv_ids_by_vehicle = {}
    for exp in exp_qs:
        e_state = _expense_effective_state(exp)
        amt = _q2(e_state["amount"])
        exp_total_by_vehicle[exp.vehicle_id] = exp_total_by_vehicle.get(exp.vehicle_id, Decimal("0.00")) + amt
        active_exps_by_vehicle.setdefault(exp.vehicle_id, []).append((exp, e_state))
        if e_state["investor_id"] is not None:
            eff_inv_ids_by_vehicle.setdefault(exp.vehicle_id, set()).add(e_state["investor_id"])

    filtered = []
    purchase_state_by_vehicle = {}
    all_invs_by_vehicle = {}
    for v in vehicle_list:
        has_reversed_purchase = False
        if hasattr(v, "purchase") and v.purchase is not None:
            try:
                has_reversed_purchase = v.purchase.reversal is not None
            except (ObjectDoesNotExist, AttributeError):
                has_reversed_purchase = False
            if has_reversed_purchase:
                p_inv_id = None
            else:
                p_state = _purchase_effective_state(v.purchase)
                purchase_state_by_vehicle[v.pk] = p_state
                p_inv_id = p_state["investor_id"]
        else:
            p_inv_id = None
        if include_company_only and has_reversed_purchase and v.pk not in active_exps_by_vehicle:
            continue
        all_invs = set(eff_inv_ids_by_vehicle.get(v.pk, set()))
        if p_inv_id is not None:
            all_invs.add(p_inv_id)
        if investor_id == "company":
            if include_company_only and all_invs:
                continue
        elif investor_id and investor_id not in ("all", "company"):
            if not any(str(iid) == str(investor_id) for iid in all_invs):
                continue
        elif not include_company_only and not all_invs:
            continue
        all_invs_by_vehicle[v.pk] = all_invs
        filtered.append(v)
    return filtered, purchase_state_by_vehicle, exp_total_by_vehicle, active_exps_by_vehicle, all_invs_by_vehicle


def _split_funding(amount, investor_fund):
    """Split a vehicle cost into (from Investor Fund, from Company Running Capital).

    Expenses always satisfy amount == investor_fund + running_capital. A Purchase may leave
    an unfunded remainder (deferred funding); that remainder is borne by the Company, so it
    is reported under Running Capital and the two parts always add up to the cost.
    """
    total = _q2(amount)
    inv = min(max(_q2(investor_fund), Decimal("0.00")), total)
    return inv, _q2(total - inv)


def _vehicle_funding_split(p_state, active_exps):
    """Return (purchase_inv, purchase_rc, expense_inv, expense_rc) for one vehicle."""
    if p_state is not None:
        p_inv, p_rc = _split_funding(p_state["purchase_cost"], p_state["investor_fund_amount"])
    else:
        p_inv = p_rc = Decimal("0.00")
    e_inv = e_rc = Decimal("0.00")
    for _exp, e_state in active_exps:
        i, r = _split_funding(e_state["amount"], e_state["investor_fund_amount"])
        e_inv += i
        e_rc += r
    return p_inv, p_rc, e_inv, e_rc


def _funding_tag(purchase_part, expense_part):
    """Return a short tag when a funding-split cell includes Expense (EX) or Purchase + Expense (P+EX)."""
    p_amt = _q2(purchase_part)
    e_amt = _q2(expense_part)
    if p_amt > 0 and e_amt > 0:
        return "P+EX"
    if e_amt > 0:
        return "EX"
    return ""


def _build_vehicle_cost(
    *, company, scope, branch, starts_at, ends_at, investor_id=None, detail_mode="summary"
):
    vehicles = Vehicle.objects.filter(
        tenant=company, is_active=True, **_branch_filter_kwargs(scope, branch, "current_branch_id")
    )
    if starts_at:
        vehicles = vehicles.filter(created_at__gte=starts_at)
    if ends_at:
        vehicles = vehicles.filter(created_at__lte=ends_at)

    vehicle_list, p_state_map, exp_map, active_exps_by_vehicle, _ = _filter_and_attribute_vehicles(
        vehicles.order_by("-created_at"),
        company=company,
        investor_id=investor_id,
        include_company_only=True,
    )

    expenses_by_vehicle = {}
    if detail_mode == "detailed" and vehicle_list:
        for v in vehicle_list:
            for exp, e_state in active_exps_by_vehicle.get(v.pk, []):
                net_amt = _q2(e_state["amount"])
                corr = e_state["correction"]
                desc = (corr.description if corr and getattr(corr, "description", None) else exp.description) or "—"
                if exp.inventory_product is not None:
                    qty = exp.inventory_quantity or Decimal("1.00")
                    desc = f"{exp.inventory_product.name} × {qty}"
                    if exp.fitting_charge and exp.fitting_charge > Decimal("0.00"):
                        desc = f"{desc} (+ Fitting {_inr(exp.fitting_charge)})"
                if exp.is_post_settlement:
                    desc = f"{desc} [Post-Settlement]"
                cat_label = (
                    corr.category.label
                    if corr and getattr(corr, "category", None)
                    else (exp.category.label if exp.category else "Vehicle Expense")
                )
                eff_inv = e_state["investor"]
                x_inv, x_rc = _split_funding(net_amt, e_state["investor_fund_amount"])
                expenses_by_vehicle.setdefault(exp.vehicle_id, []).append(
                    {
                        "date": exp.effective_at.astimezone(LOCAL_TZ).strftime("%Y-%m-%d"),
                        "category": cat_label,
                        "description": desc,
                        "investor_name": eff_inv.name if eff_inv else "Company / Pool",
                        "amount": _fmt(net_amt),
                        "from_investor": _fmt(x_inv),
                        "from_running": _fmt(x_rc),
                        "_net": net_amt,
                    }
                )

    rows = []
    sections = []
    tot_purchase = tot_exp = tot_cost = tot_sale = Decimal("0.00")
    tot_from_inv = tot_from_rc = Decimal("0.00")
    for v in vehicle_list:
        p_state = p_state_map.get(v.pk)
        if p_state is not None:
            p_cost = _q2(p_state["purchase_cost"])
            inv_name = p_state["investor"].name if p_state["investor"] else "Company"
            p_inv, p_rc = _split_funding(p_cost, p_state["investor_fund_amount"])
        else:
            p_cost = Decimal("0.00")
            inv_name = "Customer / Company"
            p_inv = p_rc = Decimal("0.00")
        e_cost = _q2(exp_map.get(v.pk))
        e_inv = e_rc = Decimal("0.00")
        for _exp, _e_state in active_exps_by_vehicle.get(v.pk, []):
            _i, _r = _split_funding(_e_state["amount"], _e_state["investor_fund_amount"])
            e_inv += _i
            e_rc += _r
        v_from_inv = _q2(p_inv + e_inv)
        v_from_rc = _q2(p_rc + e_rc)
        tot_from_inv += v_from_inv
        tot_from_rc += v_from_rc
        total_v = _q2(p_cost + e_cost)
        if getattr(v, "confirmed_sale", None) is not None:
            s_corr = max(v.confirmed_sale.corrections.all(), key=lambda row: (row.version, str(row.pk)), default=None)
            sale_price = _q2(s_corr.sale_price if s_corr else v.confirmed_sale.sale_price)
        else:
            sale_price = None
        tot_purchase += p_cost
        tot_exp += e_cost
        tot_cost += total_v
        if sale_price is not None:
            tot_sale += sale_price

        if detail_mode == "detailed":
            v_label = f"{v.registration} — {v.model}"
            sale_label = _inr(sale_price) if sale_price is not None else "Unsold"
            v_items = []
            if p_cost > Decimal("0.00"):
                v_items.append(
                    {
                        "vehicle": v_label,
                        "date": (
                            p_state["purchased_at"].astimezone(LOCAL_TZ).strftime("%Y-%m-%d")
                            if p_state is not None and p_state["purchased_at"] is not None
                            else "—"
                        ),
                        "item_type": "Purchase Cost",
                        "description": f"Vehicle Purchase ({inv_name})",
                        "amount": _fmt(p_cost),
                        "from_investor": _fmt(p_inv),
                        "from_running": _fmt(p_rc),
                    }
                )
            for item in expenses_by_vehicle.get(v.pk, []):
                v_items.append(
                    {
                        "vehicle": v_label,
                        "date": item["date"],
                        "item_type": item["category"],
                        "description": item["description"],
                        "amount": item["amount"],
                        "from_investor": item["from_investor"],
                        "from_running": item["from_running"],
                    }
                )
            if not v_items:
                v_items.append(
                    {
                        "vehicle": v_label,
                        "date": "—",
                        "item_type": "No Expenses",
                        "description": "No purchase or expense recorded",
                        "amount": "0.00",
                        "from_investor": "0.00",
                        "from_running": "0.00",
                    }
                )
            rows.extend(v_items)
            sections.append(
                {
                    "title": f"{v_label} · {v.current_branch.name}",
                    "subtitle": (
                        f"Investor: {inv_name} | Purchase: {_inr(p_cost)} | "
                        f"Expenses: {_inr(e_cost)} | Total Cost: {_inr(total_v)} | "
                        f"From Investor: {_inr(v_from_inv)} | From Running Capital: {_inr(v_from_rc)} | Sale: {sale_label}"
                    ),
                    "columns": [
                        {"key": "date", "label": "Date", "align": "center", "format": "text"},
                        {"key": "item_type", "label": "Category", "align": "left", "format": "text"},
                        {"key": "description", "label": "Expense Details", "align": "left", "format": "text"},
                        {"key": "amount", "label": "Amount", "align": "right", "format": "currency"},
                        {"key": "from_investor", "label": "From Investor", "align": "right", "format": "currency"},
                        {"key": "from_running", "label": "From Running Capital", "align": "right", "format": "currency"},
                    ],
                    "rows": [
                        {k: r[k] for k in ("date", "item_type", "description", "amount", "from_investor", "from_running")}
                        for r in v_items
                    ],
                    "totals": {
                        "date": "Total Cost",
                        "item_type": f"Sale: {sale_label}",
                        "description": "",
                        "amount": _fmt(total_v),
                        "from_investor": _fmt(v_from_inv),
                        "from_running": _fmt(v_from_rc),
                    },
                }
            )
        else:
            rows.append(
                {
                    "vehicle": f"{v.registration} — {v.model}",
                    "branch_name": v.current_branch.name,
                    "investor_name": inv_name,
                    "purchase_cost": _fmt(p_cost),
                    "net_expenses": _fmt(e_cost),
                    "total_cost": _fmt(total_v),
                    "from_investor": _fmt(v_from_inv),
                    "from_investor_tag": _funding_tag(p_inv, e_inv),
                    "from_running": _fmt(v_from_rc),
                    "from_running_tag": _funding_tag(p_rc, e_rc),
                    "sale_price": _fmt(sale_price) if sale_price is not None else "Unsold",
                }
            )

    if detail_mode == "detailed":
        return {
            "name": "Vehicle Cost Ledger (Detailed)",
            "description": "Per-vehicle purchase cost, individual expense breakdown and sale price",
            "summary": [
                {"label": "Vehicles", "value": str(len(vehicle_list))},
                {"label": "Total Purchase Cost", "value": _inr(tot_purchase)},
                {"label": "Total Net Expenses", "value": _inr(tot_exp)},
                {"label": "Combined Cost", "value": _inr(tot_cost)},
                {"label": "Total from Investor", "value": _inr(tot_from_inv)},
                {"label": "Total from Running Capital", "value": _inr(tot_from_rc)},
                {"label": "Total Sales", "value": _inr(tot_sale)},
            ],
            "columns": [
                {"key": "vehicle", "label": "Vehicle", "align": "left", "format": "text"},
                {"key": "date", "label": "Date", "align": "center", "format": "text"},
                {"key": "item_type", "label": "Category", "align": "left", "format": "text"},
                {"key": "description", "label": "Expense Details", "align": "left", "format": "text"},
                {"key": "amount", "label": "Amount", "align": "right", "format": "currency"},
                {"key": "from_investor", "label": "From Investor", "align": "right", "format": "currency"},
                {"key": "from_running", "label": "From Running Capital", "align": "right", "format": "currency"},
            ],
            "rows": rows,
            "sections": sections,
            "totals": {
                "vehicle": "Grand Total",
                "date": "",
                "item_type": "",
                "description": f"Sales: {_inr(tot_sale)}",
                "amount": _fmt(tot_cost),
                "from_investor": _fmt(tot_from_inv),
                "from_running": _fmt(tot_from_rc),
            },
        }

    return {
        "name": "Vehicle Cost Ledger (Summary)",
        "description": "Undetailed per-vehicle summary of purchase cost, net expenses, total cost and sale price",
        "summary": [
            {"label": "Vehicles", "value": str(len(rows))},
            {"label": "Total Purchase Cost", "value": _inr(tot_purchase)},
            {"label": "Total Net Expenses", "value": _inr(tot_exp)},
            {"label": "Combined Cost", "value": _inr(tot_cost)},
            {"label": "Total from Investor", "value": _inr(tot_from_inv)},
            {"label": "Total from Running Capital", "value": _inr(tot_from_rc)},
            {"label": "Total Sales", "value": _inr(tot_sale)},
        ],
        "columns": [
            {"key": "vehicle", "label": "Vehicle", "align": "left", "format": "text"},
            {"key": "branch_name", "label": "Branch", "align": "left", "format": "text"},
            {"key": "investor_name", "label": "Investor", "align": "left", "format": "text"},
            {"key": "purchase_cost", "label": "Purchase Cost", "align": "right", "format": "currency"},
            {"key": "net_expenses", "label": "Net Expenses", "align": "right", "format": "currency"},
            {"key": "total_cost", "label": "Total Cost", "align": "right", "format": "currency"},
            {"key": "from_investor", "label": "From Investor", "align": "right", "format": "currency"},
            {"key": "from_running", "label": "From Running Capital", "align": "right", "format": "currency"},
            {"key": "sale_price", "label": "Sale Price", "align": "right", "format": "currency"},
        ],
        "rows": rows,
        "totals": {
            "vehicle": "Total",
            "branch_name": "",
            "investor_name": "",
            "purchase_cost": _fmt(tot_purchase),
            "net_expenses": _fmt(tot_exp),
            "total_cost": _fmt(tot_cost),
            "from_investor": _fmt(tot_from_inv),
            "from_running": _fmt(tot_from_rc),
            "sale_price": _fmt(tot_sale),
        },
    }


def _build_sales_and_receivables(*, company, scope, branch, starts_at, ends_at, only_receivables: bool, include_reversed: bool = False):
    latest_sold_at_sq = (
        VehicleSaleCorrection.objects.filter(
            sale_id=OuterRef("pk"),
            has_sold_at_override=True,
            new_sold_at__isnull=False,
        )
        .order_by("-version", "-id")
        .values("new_sold_at")[:1]
    )
    sales = VehicleSale.objects.filter(
        tenant=company, **_branch_filter_kwargs(scope, branch, "branch_id")
    )
    if not include_reversed or only_receivables:
        sales = sales.filter(reversal__isnull=True)
    sales = (
        sales.select_related("vehicle", "branch", "reversal")
        .prefetch_related("corrections")
        .annotate(effective_sold_at=Coalesce(Subquery(latest_sold_at_sq), F("sold_at")))
    )
    sales = _apply_date_range(sales, "effective_sold_at", starts_at, ends_at).order_by("-effective_sold_at")

    rec_map = dict(
        VehicleSaleReceipt.objects.filter(tenant=company)
        .values("sale_id")
        .annotate(total=Sum("amount"))
        .values_list("sale_id", "total")
    )
    ref_map = dict(
        VehicleSaleRefund.objects.filter(tenant=company)
        .values("sale_id")
        .annotate(total=Sum("amount"))
        .values_list("sale_id", "total")
    )

    today = timezone.now().astimezone(LOCAL_TZ).date()
    rows = []
    tot_sale = tot_rec = tot_bal = Decimal("0.00")
    for s in sales:
        is_rev = getattr(s, "reversal", None) is not None
        corrs = list(s.corrections.all())
        s_corr = max(corrs, key=lambda row: (row.version, str(row.pk)), default=None)
        s_sold_corr = max(
            (r for r in corrs if getattr(r, "has_sold_at_override", False) and r.new_sold_at is not None),
            key=lambda row: (row.version, str(row.pk)),
            default=None,
        )
        effective_sale_price = _q2(s_corr.sale_price if s_corr else s.sale_price)
        effective_sold_at = s_sold_corr.new_sold_at if s_sold_corr else s.sold_at
        net_rec = _q2(_q2(rec_map.get(s.pk)) - _q2(ref_map.get(s.pk)))
        bal = Decimal("0.00") if is_rev else _q2(max(Decimal("0.00"), effective_sale_price - net_rec))
        if only_receivables and bal <= 0:
            continue
        if not is_rev:
            tot_sale += effective_sale_price
            tot_rec += net_rec
            tot_bal += bal
        sold_date = effective_sold_at.astimezone(LOCAL_TZ).date()
        row = {
            "sold_at": sold_date.isoformat(),
            "vehicle": f"{s.vehicle.registration} — {s.vehicle.model}",
            "branch_name": s.branch.name,
            "buyer": f"{s.buyer_name} ({s.buyer_phone})",
            "sale_price": _fmt(effective_sale_price),
            "received": _fmt(net_rec),
            "balance_due": _fmt(bal),
            "aging_days": (today - sold_date).days,
        }
        if include_reversed and not only_receivables:
            row["status"] = "Reversed" if is_rev else "Active"
            row["is_reversed"] = is_rev
        rows.append(row)
    columns = [
        {"key": "sold_at", "label": "Sold Date", "align": "center", "format": "text"},
        {"key": "vehicle", "label": "Vehicle", "align": "left", "format": "text"},
        {"key": "branch_name", "label": "Branch", "align": "left", "format": "text"},
        {"key": "buyer", "label": "Buyer", "align": "left", "format": "text"},
        {"key": "sale_price", "label": "Sale Price", "align": "right", "format": "currency"},
        {"key": "received", "label": "Received", "align": "right", "format": "currency"},
        {"key": "balance_due", "label": "Balance Due", "align": "right", "format": "currency"},
        {"key": "aging_days", "label": "Aging (Days)", "align": "right", "format": "number"},
    ]
    totals = {
        "sold_at": "Total",
        "vehicle": "",
        "branch_name": "",
        "buyer": "",
        "sale_price": _fmt(tot_sale),
        "received": _fmt(tot_rec),
        "balance_due": _fmt(tot_bal),
        "aging_days": "",
    }
    if include_reversed and not only_receivables:
        columns.append({"key": "status", "label": "Status", "align": "center", "format": "text"})
        totals["status"] = ""
    return {
        "name": "Buyer Receivables Aging" if only_receivables else "Vehicle Sales Register",
        "description": (
            "Outstanding balances on vehicle sales"
            if only_receivables
            else "Vehicle sales agreements, receipts and balances"
        ),
        "summary": [
            {"label": "Total Sales Value", "value": _inr(tot_sale)},
            {"label": "Net Received", "value": _inr(tot_rec)},
            {"label": "Balance Receivable", "value": _inr(tot_bal)},
        ],
        "columns": columns,
        "rows": rows,
        "totals": totals,
    }


def _sum_credit_movements_by_owner(qs, credit_field: str, amount_field: str, owner_map: dict):
    totals = {}
    for credit_id, amount in (
        qs.values(credit_field).annotate(total=Sum(amount_field)).values_list(credit_field, "total")
    ):
        owner_id = owner_map.get(credit_id)
        if owner_id is not None:
            totals[owner_id] = totals.get(owner_id, Decimal("0.00")) + _q2(amount)
    return totals


def _active_company_loss_restored_qs(*, company):
    newer_loss_res = VehicleResultConfirmation.objects.filter(
        tenant=company,
        vehicle_id=OuterRef("result_confirmation__vehicle_id"),
    ).filter(
        Q(version__gt=OuterRef("result_confirmation__version"))
        | (
            Q(version=OuterRef("result_confirmation__version"))
            & Q(id__gt=OuterRef("result_confirmation_id"))
        )
    )
    return (
        VehicleCompanyLossFundAllocation.objects.filter(
            tenant=company,
            recovery__reversal__isnull=True,
            result_confirmation__sale__reversal__isnull=True,
        )
        .filter(~Exists(newer_loss_res))
    )


def _investor_fund_movements_by_owner(*, company, credits_all, credit_owner_map, starts_at, ends_at):
    credit_map = {}
    for row in credits_all:
        if starts_at is not None and row.effective_effective_at < starts_at:
            continue
        if ends_at is not None and row.effective_effective_at > ends_at:
            continue
        credit_map[row.current_investor_id] = (
            credit_map.get(row.current_investor_id, Decimal("0.00")) + _q2(row.effective_amount)
        )

    return_map = _sum_credit_movements_by_owner(
        _apply_date_range(
            InvestorPrincipalReturnAllocation.objects.filter(tenant=company),
            "principal_return__effective_at",
            starts_at,
            ends_at,
        ),
        "credit_id",
        "amount",
        credit_owner_map,
    )
    use_map = _sum_credit_movements_by_owner(
        _apply_date_range(
            InvestorFundUseAllocation.objects.filter(tenant=company),
            "fund_use__effective_at",
            starts_at,
            ends_at,
        ),
        "credit_id",
        "amount",
        credit_owner_map,
    )
    adj_map = _sum_credit_movements_by_owner(
        _apply_date_range(
            InvestorFundUseAdjustment.objects.filter(tenant=company),
            "effective_at",
            starts_at,
            ends_at,
        ),
        "credit_id",
        "amount_delta",
        credit_owner_map,
    )
    rec_map = _sum_credit_movements_by_owner(
        _apply_date_range(
            VehicleCapitalRecoveryCreditAllocation.objects.filter(tenant=company, recovery__reversal__isnull=True),
            "recovery__created_at",
            starts_at,
            ends_at,
        ),
        "credit_id",
        "amount",
        credit_owner_map,
    )
    debit_map = _sum_credit_movements_by_owner(
        _apply_date_range(
            VehiclePrincipalRefundDebit.objects.filter(
                tenant=company, recovery_allocation__recovery__reversal__isnull=True
            ),
            "created_at",
            starts_at,
            ends_at,
        ),
        "fund_credit_id",
        "amount",
        credit_owner_map,
    )
    exit_loss_map = _sum_credit_movements_by_owner(
        _apply_date_range(
            InvestorExitLossAllocation.objects.filter(tenant=company),
            "created_at",
            starts_at,
            ends_at,
        ),
        "credit_id",
        "amount",
        credit_owner_map,
    )
    refill_map = _sum_credit_movements_by_owner(
        _apply_date_range(
            InvestorProfitOverdraftRefill.objects.filter(tenant=company),
            "effective_at",
            starts_at,
            ends_at,
        ),
        "credit_id",
        "amount",
        credit_owner_map,
    )
    loss_restored_map = _sum_credit_movements_by_owner(
        _apply_date_range(
            _active_company_loss_restored_qs(company=company),
            "created_at",
            starts_at,
            ends_at,
        ),
        "credit_id",
        "amount",
        credit_owner_map,
    )
    corr_recon_plus_map = _sum_credit_movements_by_owner(
        _apply_date_range(
            InvestorFundCreditCorrectionReconciliation.objects.filter(tenant=company),
            "created_at",
            starts_at,
            ends_at,
        ),
        "credit_id",
        "credit_adjustment_amount",
        credit_owner_map,
    )
    corr_recon_minus_map = _sum_credit_movements_by_owner(
        _apply_date_range(
            InvestorFundCreditCorrectionReconciliation.objects.filter(
                tenant=company, compensating_credit__isnull=False
            ),
            "created_at",
            starts_at,
            ends_at,
        ),
        "compensating_credit_id",
        "credit_adjustment_amount",
        credit_owner_map,
    )
    exit_od_map = _sum_credit_movements_by_owner(
        _apply_date_range(
            InvestorExitOverdraftAllocation.objects.filter(tenant=company),
            "settlement__effective_at",
            starts_at,
            ends_at,
        ),
        "credit_id",
        "amount",
        credit_owner_map,
    )
    return {
        "credit_map": credit_map,
        "return_map": return_map,
        "use_map": use_map,
        "adj_map": adj_map,
        "rec_map": rec_map,
        "debit_map": debit_map,
        "exit_loss_map": exit_loss_map,
        "refill_map": refill_map,
        "loss_restored_map": loss_restored_map,
        "corr_recon_plus_map": corr_recon_plus_map,
        "corr_recon_minus_map": corr_recon_minus_map,
        "exit_od_map": exit_od_map,
    }


def _net_deployed_from_movements(movements: dict, inv_id) -> Decimal:
    u_amt = movements["use_map"].get(inv_id, Decimal("0.00"))
    adj_amt = movements["adj_map"].get(inv_id, Decimal("0.00"))
    rec_amt = movements["rec_map"].get(inv_id, Decimal("0.00"))
    debit_amt = movements["debit_map"].get(inv_id, Decimal("0.00"))
    refill_amt = movements["refill_map"].get(inv_id, Decimal("0.00"))
    loss_res_amt = movements["loss_restored_map"].get(inv_id, Decimal("0.00"))
    corr_plus = movements["corr_recon_plus_map"].get(inv_id, Decimal("0.00"))
    corr_minus = movements["corr_recon_minus_map"].get(inv_id, Decimal("0.00"))
    exit_od = movements["exit_od_map"].get(inv_id, Decimal("0.00"))
    return u_amt + adj_amt - rec_amt + debit_amt - refill_amt - loss_res_amt - corr_plus + corr_minus - exit_od


def _build_investor_fund_report(
    *, company, scope, branch, starts_at, ends_at, investor_id=None, detail_mode="summary"
):
    investors = Investor.objects.filter(tenant=company).order_by("name")
    if investor_id and investor_id not in ("all", "company"):
        investors = investors.filter(pk=investor_id)
    credits_all = list(
        with_effective_fund_credit_state(
            exclude_reversed_fund_credits(
                InvestorFundCredit.objects.filter(tenant=company).select_related("investor", "branch")
            )
        )
    )
    credit_owner_map = {row.pk: row.current_investor_id for row in credits_all}
    period = _investor_fund_movements_by_owner(
        company=company,
        credits_all=credits_all,
        credit_owner_map=credit_owner_map,
        starts_at=starts_at,
        ends_at=ends_at,
    )
    # W6-DEC-03: Pool available balance is always cumulative up to ends_at (not clipped at starts_at)
    cumulative = (
        period
        if starts_at is None
        else _investor_fund_movements_by_owner(
            company=company,
            credits_all=credits_all,
            credit_owner_map=credit_owner_map,
            starts_at=None,
            ends_at=ends_at,
        )
    )

    # Vehicle counts & full lifecycle data per Investor (using has_investor_override)
    inv_vehicles = Vehicle.objects.filter(
        tenant=company, is_active=True, **_branch_filter_kwargs(scope, branch, "current_branch_id")
    )
    if starts_at:
        inv_vehicles = inv_vehicles.filter(created_at__gte=starts_at)
    if ends_at:
        inv_vehicles = inv_vehicles.filter(created_at__lte=ends_at)
    inv_vehicle_list, p_state_map, exp_map, active_exps_by_vehicle, all_invs_by_vehicle = (
        _filter_and_attribute_vehicles(
            inv_vehicles.order_by("purchase__investor__name", "created_at", "id"),
            company=company,
            investor_id=investor_id,
            include_company_only=False,
        )
    )

    veh_counts_by_inv = {}
    vehicles_by_inv = {}
    for v in inv_vehicle_list:
        p_state = p_state_map.get(v.pk)
        v_inv_id = p_state["investor_id"] if p_state else None
        if v_inv_id is None:
            exp_invs = sorted(all_invs_by_vehicle.get(v.pk, set()), key=str)
            v_inv_id = exp_invs[0] if exp_invs else None
        if v_inv_id is None:
            continue
        is_sold = getattr(v, "confirmed_sale", None) is not None
        cnt = veh_counts_by_inv.setdefault(v_inv_id, {"total": 0, "in_stock": 0, "sold": 0})
        cnt["total"] += 1
        if is_sold:
            cnt["sold"] += 1
        else:
            cnt["in_stock"] += 1
        vehicles_by_inv.setdefault(v_inv_id, []).append(v)

    rows = []
    tot_cred = tot_ret = tot_dep = tot_avail = Decimal("0.00")
    tot_veh = tot_in_stock = tot_sold = 0
    for inv in investors:
        c_amt = period["credit_map"].get(inv.pk, Decimal("0.00"))
        r_amt = period["return_map"].get(inv.pk, Decimal("0.00"))
        raw_deployed = _net_deployed_from_movements(period, inv.pk)
        deployed = _q2(max(Decimal("0.00"), raw_deployed))

        cum_c = cumulative["credit_map"].get(inv.pk, Decimal("0.00"))
        cum_r = cumulative["return_map"].get(inv.pk, Decimal("0.00"))
        cum_raw_deployed = _net_deployed_from_movements(cumulative, inv.pk)
        cum_loss = cumulative["exit_loss_map"].get(inv.pk, Decimal("0.00"))
        available = _q2(cum_c - cum_r - cum_raw_deployed - cum_loss)
        cnt = veh_counts_by_inv.get(inv.pk, {"total": 0, "in_stock": 0, "sold": 0})
        tot_cred += c_amt
        tot_ret += r_amt
        tot_dep += deployed
        tot_avail += available
        tot_veh += cnt["total"]
        tot_in_stock += cnt["in_stock"]
        tot_sold += cnt["sold"]
        rows.append(
            {
                "investor": inv.name,
                "status": "Active" if inv.is_active else "Inactive",
                "credited": _fmt(c_amt),
                "vehicles_count": cnt["total"],
                "in_stock_count": cnt["in_stock"],
                "sold_count": cnt["sold"],
                "returned": _fmt(r_amt),
                "deployed": _fmt(deployed),
                "available": _fmt(available),
            }
        )
    available_col_label = "Available (Company-wide)" if branch is not None else "Available"
    available_kpi_label = "Available Fund (Company-wide)" if branch is not None else "Available Fund"
    summary_columns = [
        {"key": "investor", "label": "Investor", "align": "left", "format": "text"},
        {"key": "status", "label": "Status", "align": "center", "format": "text"},
        {"key": "credited", "label": "Fund Invested", "align": "right", "format": "currency"},
        {"key": "vehicles_count", "label": "Vehicles", "align": "right", "format": "number"},
        {"key": "in_stock_count", "label": "In Stock", "align": "right", "format": "number"},
        {"key": "sold_count", "label": "Sold", "align": "right", "format": "number"},
        {"key": "deployed", "label": "Currently Spent", "align": "right", "format": "currency"},
        {"key": "returned", "label": "Returned", "align": "right", "format": "currency"},
        {"key": "available", "label": available_col_label, "align": "right", "format": "currency"},
    ]
    summary_totals = {
        "investor": "Total",
        "status": "",
        "credited": _fmt(tot_cred),
        "vehicles_count": tot_veh,
        "in_stock_count": tot_in_stock,
        "sold_count": tot_sold,
        "deployed": _fmt(tot_dep),
        "returned": _fmt(tot_ret),
        "available": _fmt(tot_avail),
    }
    summary_kpis = [
        {"label": "Total Fund Invested", "value": _inr(tot_cred)},
        {"label": "Vehicles (Stock / Sold)", "value": f"{tot_veh} ({tot_in_stock} / {tot_sold})"},
        {"label": "Currently Spent", "value": _inr(tot_dep)},
        {"label": available_kpi_label, "value": _inr(tot_avail)},
    ]

    def _fund_report_search_summary(filtered_rows, filtered_totals, _sections):
        if not isinstance(filtered_totals, dict):
            return summary_kpis
        s_in = sum((int(r.get("in_stock_count") or 0) for r in filtered_rows), 0)
        s_sold = sum((int(r.get("sold_count") or 0) for r in filtered_rows), 0)
        s_veh = sum((int(r.get("vehicles_count") or 0) for r in filtered_rows), 0)
        return [
            {"label": "Total Fund Invested", "value": _inr(filtered_totals.get("credited"))},
            {"label": "Vehicles (Stock / Sold)", "value": f"{s_veh} ({s_in} / {s_sold})"},
            {"label": "Currently Spent", "value": _inr(filtered_totals.get("deployed"))},
            {"label": available_kpi_label, "value": _inr(filtered_totals.get("available"))},
        ]

    scope_note = f" | Pool: Company-wide · Vehicles: {branch.name}" if branch is not None else ""
    summary_section = {
        "title": "Investor Fund Summary",
        "subtitle": (
            f"Total Added: {_inr(tot_cred)} | Vehicles: {tot_veh} (In Stock: {tot_in_stock}, Sold: {tot_sold}) | "
            f"Available: {_inr(tot_avail)}{scope_note}"
        ),
        "columns": summary_columns,
        "rows": rows,
        "totals": summary_totals,
    }

    # Latest confirmed VehicleResultConfirmation per vehicle for Company & Investor Profit columns
    conf_map = {}
    if inv_vehicle_list:
        v_ids = [v.pk for v in inv_vehicle_list]
        for conf in (
            VehicleResultConfirmation.objects.filter(tenant=company, vehicle_id__in=v_ids)
            .order_by("vehicle_id", "-version", "-id")
        ):
            conf_map.setdefault(conf.vehicle_id, conf)

    combined_sections = [summary_section]

    if detail_mode == "detailed":
        # Fetch all individual expenses for matched vehicles
        expenses_by_vehicle = {}
        for v in inv_vehicle_list:
            for exp, e_state in active_exps_by_vehicle.get(v.pk, []):
                net_amt = _q2(e_state["amount"])
                corr = e_state["correction"]
                desc = (corr.description if corr and getattr(corr, "description", None) else exp.description) or "—"
                if exp.inventory_product is not None:
                    qty = exp.inventory_quantity or Decimal("1.00")
                    desc = f"{exp.inventory_product.name} × {qty}"
                    if exp.fitting_charge and exp.fitting_charge > Decimal("0.00"):
                        desc = f"{desc} (+ Fitting {_inr(exp.fitting_charge)})"
                if exp.is_post_settlement:
                    desc = f"{desc} [Post-Settlement]"
                cat_label = (
                    corr.category.label
                    if corr and getattr(corr, "category", None)
                    else (exp.category.label if exp.category else "Expense")
                )
                x_inv, x_rc = _split_funding(net_amt, e_state["investor_fund_amount"])
                expenses_by_vehicle.setdefault(exp.vehicle_id, []).append(
                    {
                        "date": exp.effective_at.astimezone(LOCAL_TZ).strftime("%Y-%m-%d"),
                        "stage": "Expense",
                        "category": cat_label,
                        "description": desc,
                        "amount": _fmt(net_amt),
                        "from_investor": _fmt(x_inv),
                        "from_running": _fmt(x_rc),
                    }
                )

        detailed_flat_rows = []
        for inv in investors:
            for v in vehicles_by_inv.get(inv.pk, []):
                p_state = p_state_map.get(v.pk)
                p_cost = _q2(p_state["purchase_cost"]) if p_state is not None else Decimal("0.00")
                e_cost = _q2(exp_map.get(v.pk))
                total_v = _q2(p_cost + e_cost)
                p_inv, p_rc, e_inv, e_rc = _vehicle_funding_split(p_state, active_exps_by_vehicle.get(v.pk, []))
                v_from_inv = _q2(p_inv + e_inv)
                v_from_rc = _q2(p_rc + e_rc)
                is_sold = getattr(v, "confirmed_sale", None) is not None
                conf = conf_map.get(v.pk)
                if is_sold:
                    s_corr = max(v.confirmed_sale.corrections.all(), key=lambda row: (row.version, str(row.pk)), default=None)
                    sale_price = _q2(s_corr.sale_price if s_corr else v.confirmed_sale.sale_price)
                    sale_date = v.confirmed_sale.sold_at.astimezone(LOCAL_TZ).strftime("%Y-%m-%d")
                    sale_label = _inr(sale_price)
                    full_profit = _q2(sale_price - total_v)
                    comp_profit = _q2(conf.company_share_amount) if conf else None
                    inv_profit = _q2(conf.investor_share_amount) if conf else None
                else:
                    sale_price = None
                    sale_date = "—"
                    sale_label = "Unsold"
                    full_profit = comp_profit = inv_profit = None

                profit_subtitle = (
                    f"Full Profit: {_inr(full_profit)} | "
                    f"Company: {_inr(comp_profit) if comp_profit is not None else 'Pending'} | "
                    f"Investor: {_inr(inv_profit) if inv_profit is not None else 'Pending'}"
                    if is_sold
                    else "Unsold"
                )

                v_rows = []
                if p_state is not None and p_cost > Decimal("0.00"):
                    v_rows.append(
                        {
                            "date": (
                                p_state["purchased_at"].astimezone(LOCAL_TZ).strftime("%Y-%m-%d")
                                if p_state["purchased_at"] is not None
                                else "—"
                            ),
                            "stage": "Purchase",
                            "category": "Vehicle Purchase",
                            "description": f"Purchased ({p_state['seller_name'] or inv.name})",
                            "amount": _fmt(p_cost),
                            "from_investor": _fmt(p_inv),
                            "from_running": _fmt(p_rc),
                        }
                    )
                v_rows.extend(expenses_by_vehicle.get(v.pk, []))
                if sale_price is not None:
                    v_rows.append(
                        {
                            "date": sale_date,
                            "stage": "Sale",
                            "category": "Vehicle Sale",
                            "description": f"Sold ({v.confirmed_sale.buyer_name or 'Buyer'})",
                            "amount": _fmt(sale_price),
                            "from_investor": "",
                            "from_running": "",
                        }
                    )
                for r in v_rows:
                    detailed_flat_rows.append(
                        {
                            "investor": inv.name,
                            "vehicle": f"{v.registration} — {v.model}",
                            **r,
                        }
                    )

                combined_sections.append(
                    {
                        "title": f"{inv.name} · {v.registration} — {v.model}",
                        "subtitle": (
                            f"Branch: {v.current_branch.name} | Status: {'Sold' if is_sold else 'In Stock'} | "
                            f"Purchase: {_inr(p_cost)} | Expenses: {_inr(e_cost)} | Total Cost: {_inr(total_v)} | "
                            f"From Investor: {_inr(v_from_inv)} | From Running Capital: {_inr(v_from_rc)} | "
                            f"Sale: {sale_label} | {profit_subtitle}"
                        ),
                        "columns": [
                            {"key": "date", "label": "Date", "align": "center", "format": "text"},
                            {"key": "stage", "label": "Stage", "align": "center", "format": "text"},
                            {"key": "category", "label": "Category", "align": "left", "format": "text"},
                            {"key": "description", "label": "Expense / Lifecycle Details", "align": "left", "format": "text"},
                            {"key": "amount", "label": "Amount", "align": "right", "format": "currency"},
                            {"key": "from_investor", "label": "From Investor", "align": "right", "format": "currency"},
                            {"key": "from_running", "label": "From Running Capital", "align": "right", "format": "currency"},
                        ],
                        "rows": v_rows,
                        "totals": {
                            "date": "Total Cost",
                            "stage": "Sold" if is_sold else "In Stock",
                            "category": f"Sale: {sale_label}",
                            "description": "",
                            "amount": _fmt(total_v),
                            "from_investor": _fmt(v_from_inv),
                            "from_running": _fmt(v_from_rc),
                        },
                    }
                )

        investor_label = investors[0].name if (investor_id and investor_id not in ("all", "company") and investors) else "All Investors"
        return {
            "name": "Investor Fund Report (Detailed)",
            "description": "Investor capital summary and full purchase-to-sale lifecycle with expense & profit details",
            "investor_label": investor_label,
            "summary": summary_kpis,
            "search_summary_builder": _fund_report_search_summary,
            "columns": [
                {"key": "investor", "label": "Investor", "align": "left", "format": "text"},
                {"key": "vehicle", "label": "Vehicle", "align": "left", "format": "text"},
                {"key": "date", "label": "Date", "align": "center", "format": "text"},
                {"key": "stage", "label": "Stage", "align": "center", "format": "text"},
                {"key": "category", "label": "Category", "align": "left", "format": "text"},
                {"key": "description", "label": "Details", "align": "left", "format": "text"},
                {"key": "amount", "label": "Amount", "align": "right", "format": "currency"},
                {"key": "from_investor", "label": "From Investor", "align": "right", "format": "currency"},
                {"key": "from_running", "label": "From Running Capital", "align": "right", "format": "currency"},
            ],
            "rows": detailed_flat_rows,
            "sections": combined_sections,
            "totals": None,
        }

    # Undetailed mode: per-Investor vehicle summary with single "Expense" total column
    for inv in investors:
        v_list = vehicles_by_inv.get(inv.pk, [])
        if not v_list:
            continue
        inv_rows = []
        inv_p = inv_e = inv_t = inv_s = inv_fp = inv_cp = inv_ip = Decimal("0.00")
        inv_fi = inv_fr = Decimal("0.00")
        for v in v_list:
            p_state = p_state_map.get(v.pk)
            p_cost = _q2(p_state["purchase_cost"]) if p_state is not None else Decimal("0.00")
            e_cost = _q2(exp_map.get(v.pk))
            total_v = _q2(p_cost + e_cost)
            p_inv, p_rc, e_inv, e_rc = _vehicle_funding_split(p_state, active_exps_by_vehicle.get(v.pk, []))
            v_from_inv = _q2(p_inv + e_inv)
            v_from_rc = _q2(p_rc + e_rc)
            inv_fi += v_from_inv
            inv_fr += v_from_rc
            is_sold = getattr(v, "confirmed_sale", None) is not None
            conf = conf_map.get(v.pk)
            if is_sold:
                s_corr = max(v.confirmed_sale.corrections.all(), key=lambda row: (row.version, str(row.pk)), default=None)
                sale_price = _q2(s_corr.sale_price if s_corr else v.confirmed_sale.sale_price)
                inv_s += sale_price
                full_profit = _q2(sale_price - total_v)
                inv_fp += full_profit
                comp_profit = _q2(conf.company_share_amount) if conf else None
                inv_profit = _q2(conf.investor_share_amount) if conf else None
                if comp_profit is not None:
                    inv_cp += comp_profit
                if inv_profit is not None:
                    inv_ip += inv_profit
            else:
                sale_price = None
                full_profit = comp_profit = inv_profit = None
            inv_p += p_cost
            inv_e += e_cost
            inv_t += total_v
            inv_rows.append(
                {
                    "vehicle": f"{v.registration} — {v.model}",
                    "status": "Sold" if is_sold else "In Stock",
                    "branch_name": v.current_branch.name,
                    "purchase_cost": _fmt(p_cost),
                    "expense_cost": _fmt(e_cost),
                    "total_cost": _fmt(total_v),
                    "from_investor": _fmt(v_from_inv),
                    "from_investor_tag": _funding_tag(p_inv, e_inv),
                    "from_running": _fmt(v_from_rc),
                    "from_running_tag": _funding_tag(p_rc, e_rc),
                    "sale_price": _fmt(sale_price) if sale_price is not None else "Unsold",
                    "full_profit": _fmt(full_profit) if full_profit is not None else "—",
                    "company_profit": _fmt(comp_profit) if comp_profit is not None else ("Pending" if is_sold else "—"),
                    "investor_profit": _fmt(inv_profit) if inv_profit is not None else ("Pending" if is_sold else "—"),
                }
            )
        cnt = veh_counts_by_inv.get(inv.pk, {"total": 0, "in_stock": 0, "sold": 0})
        combined_sections.append(
            {
                "title": f"{inv.name} — Vehicles (In Stock: {cnt['in_stock']} · Sold: {cnt['sold']})",
                "subtitle": (
                    f"Purchase: {_inr(inv_p)} | Expense: {_inr(inv_e)} | Total Cost: {_inr(inv_t)} | "
                    f"From Investor: {_inr(inv_fi)} | From Running Capital: {_inr(inv_fr)} | "
                    f"Sales: {_inr(inv_s)} | Full Profit: {_inr(inv_fp)}"
                ),
                "columns": [
                    {"key": "vehicle", "label": "Vehicle", "align": "left", "format": "text"},
                    {"key": "status", "label": "Status", "align": "center", "format": "text"},
                    {"key": "branch_name", "label": "Branch", "align": "left", "format": "text"},
                    {"key": "purchase_cost", "label": "Purchase", "align": "right", "format": "currency"},
                    {"key": "expense_cost", "label": "Expense", "align": "right", "format": "currency"},
                    {"key": "total_cost", "label": "Total Cost", "align": "right", "format": "currency"},
                    {"key": "from_investor", "label": "From Investor", "align": "right", "format": "currency"},
                    {"key": "from_running", "label": "From Running Capital", "align": "right", "format": "currency"},
                    {"key": "sale_price", "label": "Sale Price", "align": "right", "format": "currency"},
                    {"key": "full_profit", "label": "Full Profit", "align": "right", "format": "currency"},
                    {"key": "company_profit", "label": "Company Profit", "align": "right", "format": "currency"},
                    {"key": "investor_profit", "label": "Investor Profit", "align": "right", "format": "currency"},
                ],
                "rows": inv_rows,
                "totals": {
                    "vehicle": "Subtotal",
                    "status": "",
                    "branch_name": "",
                    "purchase_cost": _fmt(inv_p),
                    "expense_cost": _fmt(inv_e),
                    "total_cost": _fmt(inv_t),
                    "from_investor": _fmt(inv_fi),
                    "from_running": _fmt(inv_fr),
                    "sale_price": _fmt(inv_s),
                    "full_profit": _fmt(inv_fp),
                    "company_profit": _fmt(inv_cp),
                    "investor_profit": _fmt(inv_ip),
                },
            }
        )

    investor_label = investors[0].name if (investor_id and investor_id not in ("all", "company") and investors) else "All Investors"
    return {
        "name": "Investor Fund Report (Undetailed)",
        "description": "Investor capital summary and per-vehicle purchase, expense, sale & profit summary",
        "investor_label": investor_label,
        "summary": summary_kpis,
        "search_summary_builder": _fund_report_search_summary,
        "columns": summary_columns,
        "rows": rows,
        "sections": combined_sections,
        "totals": summary_totals,
    }


def _build_garage_wise(*, company, scope, branch, starts_at, ends_at):
    branches = list(_authorized_branches(company, scope, branch))
    branch_ids = [b.pk for b in branches]

    from django.db.models import Count

    job_count_map = dict(
        _apply_date_range(
            GarageJob.objects.filter(tenant=company, branch_id__in=branch_ids),
            "created_at",
            starts_at,
            ends_at,
        )
        .values("branch_id")
        .annotate(total=Count("id"))
        .values_list("branch_id", "total")
    )
    net_event_expr = Sum(
        ExpressionWrapper(F("amount") * F("effect_sign"), output_field=DEC_FIELD)
    )
    rec_map = dict(
        _apply_date_range(
            AccountingEvent.objects.filter(
                tenant=company,
                branch_id__in=branch_ids,
                event_type=AccountingEvent.EventType.GARAGE_RECEIPT,
            ),
            "effective_at",
            starts_at,
            ends_at,
        )
        .values("branch_id")
        .annotate(total=net_event_expr)
        .values_list("branch_id", "total")
    )
    returned_cost_qs = StockMovement.objects.filter(
        garage_cost_id=OuterRef("pk"),
        movement_type=StockMovement.MovementType.RETURN_IN,
    )
    latest_cost_amt = (
        GarageCustomerCostCorrection.objects.filter(cost_id=OuterRef("pk"))
        .order_by("-version", "-id")
        .values("amount")[:1]
    )
    cost_map = dict(
        _apply_date_range(
            GarageCustomerCost.objects.filter(
                job__tenant=company,
                job__branch_id__in=branch_ids,
                cancellation__isnull=True,
            ).filter(~Exists(returned_cost_qs)),
            "created_at",
            starts_at,
            ends_at,
        )
        .annotate(
            current_amount=Coalesce(Subquery(latest_cost_amt, output_field=DEC_FIELD), F("amount"))
        )
        .values("job__branch_id")
        .annotate(total=Sum("current_amount"))
        .values_list("job__branch_id", "total")
    )
    lab_map = dict(
        _apply_date_range(
            AccountingEvent.objects.filter(
                tenant=company,
                branch_id__in=branch_ids,
                event_type=AccountingEvent.EventType.LABOUR_PAYMENT,
            ),
            "effective_at",
            starts_at,
            ends_at,
        )
        .values("branch_id")
        .annotate(total=net_event_expr)
        .values_list("branch_id", "total")
    )

    rows = []
    tot_jobs = 0
    tot_rec = tot_cost = tot_lab = Decimal("0.00")
    for b in branches:
        job_count = job_count_map.get(b.pk, 0)
        rec = _q2(rec_map.get(b.pk))
        cost = _q2(cost_map.get(b.pk))
        lab = _q2(lab_map.get(b.pk))
        margin = _q2(rec - cost - lab)
        tot_jobs += job_count
        tot_rec += rec
        tot_cost += cost
        tot_lab += lab
        rows.append(
            {
                "branch_name": b.name,
                "job_count": job_count,
                "receipts": _fmt(rec),
                "customer_costs": _fmt(cost),
                "labour_paid": _fmt(lab),
                "net_margin": _fmt(margin),
            }
        )
    return {
        "name": "Garage-wise Performance",
        "description": "Attributed garage receipts, costs, labour and margin by branch",
        "summary": [
            {"label": "Total Jobs", "value": str(tot_jobs)},
            {"label": "Garage Receipts", "value": _inr(tot_rec)},
            {"label": "Customer Costs", "value": _inr(tot_cost)},
            {"label": "Labour Paid", "value": _inr(tot_lab)},
        ],
        "columns": [
            {"key": "branch_name", "label": "Garage / Branch", "align": "left", "format": "text"},
            {"key": "job_count", "label": "Jobs", "align": "right", "format": "number"},
            {"key": "receipts", "label": "Receipts", "align": "right", "format": "currency"},
            {"key": "customer_costs", "label": "Costs", "align": "right", "format": "currency"},
            {"key": "labour_paid", "label": "Labour Paid", "align": "right", "format": "currency"},
            {"key": "net_margin", "label": "Net Margin", "align": "right", "format": "currency"},
        ],
        "rows": rows,
        "totals": {
            "branch_name": "Total",
            "job_count": tot_jobs,
            "receipts": _fmt(tot_rec),
            "customer_costs": _fmt(tot_cost),
            "labour_paid": _fmt(tot_lab),
            "net_margin": _fmt(tot_rec - tot_cost - tot_lab),
        },
    }


def _build_garage_jobs_and_receivables(*, company, scope, branch, starts_at, ends_at, only_receivables: bool):
    from apps.garage.models import GarageCustomerCharge, GarageReceiptCorrection

    zero = Value(Decimal("0.00"), output_field=DEC_FIELD)
    latest_charge_amount = (
        GarageCustomerCharge.objects.filter(job_id=OuterRef("pk"))
        .order_by("-version", "-id")
        .values("amount")[:1]
    )
    receipts_original = (
        GarageCustomerReceipt.objects.filter(job_id=OuterRef("pk"))
        .order_by()
        .values("job_id")
        .annotate(total=Sum("event__amount"))
        .values("total")[:1]
    )
    receipts_adjustments = (
        GarageReceiptCorrection.objects.filter(receipt__job_id=OuterRef("pk"))
        .order_by()
        .values("receipt__job_id")
        .annotate(
            total=Sum(
                Coalesce(F("replacement_event__amount"), zero, output_field=DEC_FIELD)
                - F("previous_event__amount")
            )
        )
        .values("total")[:1]
    )
    jobs = (
        GarageJob.objects.filter(
            tenant=company, **_branch_filter_kwargs(scope, branch, "branch_id")
        )
        .select_related("branch", "vehicle")
        .annotate(
            annotated_charge=Coalesce(Subquery(latest_charge_amount, output_field=DEC_FIELD), zero, output_field=DEC_FIELD),
            annotated_received=ExpressionWrapper(
                Coalesce(Subquery(receipts_original, output_field=DEC_FIELD), zero, output_field=DEC_FIELD)
                + Coalesce(Subquery(receipts_adjustments, output_field=DEC_FIELD), zero, output_field=DEC_FIELD),
                output_field=DEC_FIELD,
            ),
        )
    )
    if only_receivables:
        jobs = jobs.filter(context=GarageJob.Context.EXTERNAL_CUSTOMER)
    jobs = _apply_date_range(jobs, "created_at", starts_at, ends_at).order_by("-created_at")

    rows = []
    tot_billed = tot_rec = tot_bal = Decimal("0.00")
    for j in jobs:
        billed = _q2(j.annotated_charge)
        received = _q2(j.annotated_received)
        bal = _q2(max(Decimal("0.00"), billed - received))
        if only_receivables and bal <= 0:
            continue
        tot_billed += billed
        tot_rec += received
        tot_bal += bal
        rows.append(
            {
                "created_at": j.created_at.astimezone(LOCAL_TZ).strftime("%Y-%m-%d"),
                "branch_name": j.branch.name,
                "context": j.context,
                "vehicle": f"{j.vehicle.registration} — {j.vehicle.model}",
                "contact": j.contact_name or "Internal Stock",
                "status": j.status,
                "billed": _fmt(billed),
                "received": _fmt(received),
                "balance_due": _fmt(bal),
            }
        )
    return {
        "name": "Customer Garage Receivables" if only_receivables else "Garage Jobs & Work Orders",
        "description": (
            "Unpaid customer repair and service invoices"
            if only_receivables
            else "Work order billings, receipts and balances"
        ),
        "summary": [
            {"label": "Jobs in View", "value": str(len(rows))},
            {"label": "Total Billed", "value": _inr(tot_billed)},
            {"label": "Total Received", "value": _inr(tot_rec)},
            {"label": "Balance Due", "value": _inr(tot_bal)},
        ],
        "columns": [
            {"key": "created_at", "label": "Date", "align": "center", "format": "text"},
            {"key": "branch_name", "label": "Branch", "align": "left", "format": "text"},
            {"key": "context", "label": "Context", "align": "center", "format": "text"},
            {"key": "vehicle", "label": "Vehicle", "align": "left", "format": "text"},
            {"key": "contact", "label": "Contact", "align": "left", "format": "text"},
            {"key": "status", "label": "Status", "align": "center", "format": "text"},
            {"key": "billed", "label": "Billed", "align": "right", "format": "currency"},
            {"key": "received", "label": "Received", "align": "right", "format": "currency"},
            {"key": "balance_due", "label": "Balance Due", "align": "right", "format": "currency"},
        ],
        "rows": rows,
        "totals": {
            "created_at": "Total",
            "branch_name": "",
            "context": "",
            "vehicle": "",
            "contact": "",
            "status": "",
            "billed": _fmt(tot_billed),
            "received": _fmt(tot_rec),
            "balance_due": _fmt(tot_bal),
        },
    }


def _build_inventory_current_stock(*, company, scope, branch, starts_at, ends_at):
    products = InventoryProduct.objects.filter(
        company=company, **_branch_filter_kwargs(scope, branch, "branch_id")
    ).select_related("branch").order_by("name")

    batch_vals = dict(
        StockBatch.objects.filter(company=company, remaining_qty__gt=0)
        .values("product_id")
        .annotate(
            val=Sum(
                ExpressionWrapper(
                    F("remaining_qty") * F("unit_purchase_price"), output_field=DEC_FIELD
                )
            )
        )
        .values_list("product_id", "val")
    )

    rows = []
    tot_qty = tot_val = Decimal("0.00")
    for p in products:
        qty = _q2(p.stock_qty)
        val = _q2(batch_vals.get(p.pk, qty * _q2(p.purchase_price)))
        tot_qty += qty
        tot_val += val
        rows.append(
            {
                "name": p.name,
                "sku": p.sku or "—",
                "branch_name": p.branch.name,
                "unit": p.unit,
                "stock_qty": _fmt(qty),
                "purchase_price": _fmt(p.purchase_price),
                "retail_price": _fmt(p.retail_price),
                "fifo_value": _fmt(val),
            }
        )
    return {
        "name": "Inventory Current Stock",
        "description": "FIFO batch costs, stock quantities and remaining valuations",
        "summary": [
            {"label": "Products", "value": str(len(rows))},
            {"label": "Total Units", "value": _fmt(tot_qty)},
            {"label": "Total FIFO Stock Value", "value": _inr(tot_val)},
        ],
        "columns": [
            {"key": "name", "label": "Product", "align": "left", "format": "text"},
            {"key": "sku", "label": "SKU", "align": "left", "format": "text"},
            {"key": "branch_name", "label": "Branch", "align": "left", "format": "text"},
            {"key": "unit", "label": "Unit", "align": "center", "format": "text"},
            {"key": "stock_qty", "label": "Stock Qty", "align": "right", "format": "number"},
            {"key": "purchase_price", "label": "Next FIFO Cost", "align": "right", "format": "currency"},
            {"key": "retail_price", "label": "Retail Price", "align": "right", "format": "currency"},
            {"key": "fifo_value", "label": "FIFO Value", "align": "right", "format": "currency"},
        ],
        "rows": rows,
        "totals": {
            "name": "Total",
            "sku": "",
            "branch_name": "",
            "unit": "",
            "stock_qty": _fmt(tot_qty),
            "purchase_price": "",
            "retail_price": "",
            "fifo_value": _fmt(tot_val),
        },
    }


def _active_inventory_issue_movements(*, company, scope, branch, starts_at, ends_at):
    """Return non-returned VEHICLE_OUT / GARAGE_OUT movements for issue & margin reports."""
    ret_veh_qs = StockMovement.objects.filter(
        company=company,
        movement_type=StockMovement.MovementType.RETURN_IN,
        vehicle_expense_id__isnull=False,
        vehicle_expense_id=OuterRef("vehicle_expense_id"),
    )
    ret_gar_qs = StockMovement.objects.filter(
        company=company,
        movement_type=StockMovement.MovementType.RETURN_IN,
        garage_cost_id__isnull=False,
        garage_cost_id=OuterRef("garage_cost_id"),
    )
    if ends_at is not None:
        ret_veh_qs = ret_veh_qs.filter(created_at__lte=ends_at)
        ret_gar_qs = ret_gar_qs.filter(created_at__lte=ends_at)
    qs = StockMovement.objects.filter(
        company=company,
        movement_type__in=(StockMovement.MovementType.VEHICLE_OUT, StockMovement.MovementType.GARAGE_OUT),
        **_branch_filter_kwargs(scope, branch, "branch_id"),
    ).filter(
        ~(
            (Q(vehicle_expense_id__isnull=False) & Exists(ret_veh_qs))
            | (Q(garage_cost_id__isnull=False) & Exists(ret_gar_qs))
        )
    ).select_related("product", "branch").prefetch_related("batch_allocations")
    return _apply_date_range(qs, "created_at", starts_at, ends_at)


def _build_inventory_movements(*, company, scope, branch, starts_at, ends_at, is_purchase: bool):
    if is_purchase:
        qs = StockMovement.objects.filter(
            company=company,
            movement_type__in=(StockMovement.MovementType.OPENING, StockMovement.MovementType.PURCHASE_IN),
            **_branch_filter_kwargs(scope, branch, "branch_id"),
        ).select_related("product", "branch")
        qs = _apply_date_range(qs, "created_at", starts_at, ends_at).order_by("-created_at")
    else:
        qs = _active_inventory_issue_movements(
            company=company, scope=scope, branch=branch, starts_at=starts_at, ends_at=ends_at
        ).order_by("-created_at")

    rows = []
    tot_qty = tot_cost = tot_retail = Decimal("0.00")
    for m in qs:
        qty = _q2(m.quantity)
        if not is_purchase:
            exact_cost = _exact_out_movement_purchase_total(m, qty, _q2(m.unit_purchase_price))
            cost_total = _q2(exact_cost) if exact_cost is not None else _q2(qty * _q2(m.unit_purchase_price))
        else:
            cost_total = _q2(qty * _q2(m.unit_purchase_price))
        retail_total = _q2(qty * _q2(m.unit_retail_price))
        tot_qty += qty
        tot_cost += cost_total
        tot_retail += retail_total
        unit_cost_display = _q2(cost_total / qty) if qty > Decimal("0.00") else _q2(m.unit_purchase_price)
        rows.append(
            {
                "date": m.created_at.astimezone(LOCAL_TZ).strftime("%Y-%m-%d"),
                "branch_name": m.branch.name,
                "product": m.product.name,
                "movement_type": m.movement_type,
                "quantity": _fmt(qty),
                "unit_cost": _fmt(unit_cost_display),
                "total_cost": _fmt(cost_total),
                "reference": m.reference or "—",
            }
        )
    return {
        "name": "Inventory Purchases" if is_purchase else "Inventory Issues",
        "description": (
            "Procurement history and received FIFO batches"
            if is_purchase
            else "Parts dispensed to vehicles and garage job cards (FIFO cost)"
        ),
        "summary": [
            {"label": "Entries", "value": str(len(rows))},
            {"label": "Total Quantity", "value": _fmt(tot_qty)},
            {"label": "Total FIFO Cost", "value": _inr(tot_cost)},
        ],
        "columns": [
            {"key": "date", "label": "Date", "align": "center", "format": "text"},
            {"key": "branch_name", "label": "Branch", "align": "left", "format": "text"},
            {"key": "product", "label": "Product", "align": "left", "format": "text"},
            {"key": "movement_type", "label": "Type", "align": "center", "format": "text"},
            {"key": "quantity", "label": "Qty", "align": "right", "format": "number"},
            {"key": "unit_cost", "label": "Unit Cost", "align": "right", "format": "currency"},
            {"key": "total_cost", "label": "Total Cost", "align": "right", "format": "currency"},
            {"key": "reference", "label": "Reference", "align": "left", "format": "text"},
        ],
        "rows": rows,
        "totals": {
            "date": "Total",
            "branch_name": "",
            "product": "",
            "movement_type": "",
            "quantity": _fmt(tot_qty),
            "unit_cost": "",
            "total_cost": _fmt(tot_cost),
            "reference": "",
        },
    }


def _build_product_margin(*, company, scope, branch, starts_at, ends_at):
    qs = _active_inventory_issue_movements(
        company=company, scope=scope, branch=branch, starts_at=starts_at, ends_at=ends_at
    )

    grouped = {}
    for m in qs:
        key = m.product_id
        entry = grouped.setdefault(
            key,
            {
                "product": m.product.name,
                "branch_name": m.branch.name,
                "issued_qty": Decimal("0.00"),
                "fifo_cost": Decimal("0.00"),
                "retail_value": Decimal("0.00"),
            },
        )
        qty = _q2(m.quantity)
        exact_cost = _exact_out_movement_purchase_total(m, qty, _q2(m.unit_purchase_price))
        cost_total = _q2(exact_cost) if exact_cost is not None else _q2(qty * _q2(m.unit_purchase_price))
        entry["issued_qty"] += qty
        entry["fifo_cost"] += cost_total
        entry["retail_value"] += _q2(qty * _q2(m.unit_retail_price))

    rows = []
    tot_cost = tot_retail = Decimal("0.00")
    for entry in sorted(grouped.values(), key=lambda x: x["product"]):
        cost = _q2(entry["fifo_cost"])
        retail = _q2(entry["retail_value"])
        margin = _q2(retail - cost)
        pct = _q2((margin / retail) * Decimal("100")) if retail > 0 else Decimal("0.00")
        tot_cost += cost
        tot_retail += retail
        rows.append(
            {
                "product": entry["product"],
                "branch_name": entry["branch_name"],
                "issued_qty": _fmt(entry["issued_qty"]),
                "fifo_cost": _fmt(cost),
                "retail_value": _fmt(retail),
                "margin": _fmt(margin),
                "margin_pct": f"{_fmt(pct)}%",
            }
        )
    tot_margin = _q2(tot_retail - tot_cost)
    return {
        "name": "Product Margin Analysis",
        "description": "Realized parts markup and FIFO profit margin",
        "summary": [
            {"label": "Total FIFO Cost", "value": _inr(tot_cost)},
            {"label": "Total Retail Value", "value": _inr(tot_retail)},
            {"label": "Realized Margin", "value": _inr(tot_margin)},
        ],
        "columns": [
            {"key": "product", "label": "Product", "align": "left", "format": "text"},
            {"key": "branch_name", "label": "Branch", "align": "left", "format": "text"},
            {"key": "issued_qty", "label": "Issued Qty", "align": "right", "format": "number"},
            {"key": "fifo_cost", "label": "FIFO Cost", "align": "right", "format": "currency"},
            {"key": "retail_value", "label": "Retail Value", "align": "right", "format": "currency"},
            {"key": "margin", "label": "Margin", "align": "right", "format": "currency"},
            {"key": "margin_pct", "label": "Margin %", "align": "right", "format": "text"},
        ],
        "rows": rows,
        "totals": {
            "product": "Total",
            "branch_name": "",
            "issued_qty": "",
            "fifo_cost": _fmt(tot_cost),
            "retail_value": _fmt(tot_retail),
            "margin": _fmt(tot_margin),
            "margin_pct": "",
        },
    }


_INCOME_EVENT_TYPES = (
    AccountingEvent.EventType.INCOME,
    AccountingEvent.EventType.GARAGE_RECEIPT,
    AccountingEvent.EventType.VEHICLE_SALE_RECEIPT,
    AccountingEvent.EventType.VEHICLE_REFUND_IN,
    AccountingEvent.EventType.PURCHASE_REFUND_IN,
    AccountingEvent.EventType.VEHICLE_PAYMENT_REVERSAL,
    AccountingEvent.EventType.INVESTOR_PROFIT_RECOVERY,
    AccountingEvent.EventType.INVESTOR_INTERIM_REVERSAL,
    AccountingEvent.EventType.INVESTOR_EXIT_LOSS_RECOVERY,
    AccountingEvent.EventType.EXIT_OVERPAY_REPAY,
)

_EXPENSE_EVENT_TYPES = (
    AccountingEvent.EventType.EXPENSE,
    AccountingEvent.EventType.GARAGE_COST_PAYMENT,
    AccountingEvent.EventType.LABOUR_PAYMENT,
    AccountingEvent.EventType.GARAGE_COST_REFUND,
    AccountingEvent.EventType.VEHICLE_PAYMENT,
    AccountingEvent.EventType.VEHICLE_SALE_REFUND,
    AccountingEvent.EventType.INVESTOR_PROFIT_PAYMENT,
    AccountingEvent.EventType.INVESTOR_INTERIM_PAYMENT,
    AccountingEvent.EventType.INVESTOR_EXIT_PROFIT_PAYMENT,
    AccountingEvent.EventType.EXIT_OVERPAY_REFUND,
)


def _resolve_event_investor_and_vehicle(ev, *, exp_rev_map=None):
    link = getattr(ev, "source_link", None)
    if link is None:
        interim_rev = getattr(ev, "interim_payment_reversal", None)
        if interim_rev is not None:
            p = interim_rev.payment
            return str(p.investor_id), p.investor.name, "—"
        overpay_repay = getattr(ev, "exit_overpayment_repayment", None)
        if overpay_repay is not None:
            inv = overpay_repay.disposition.exit_request.investor
            return str(inv.pk), inv.name, "—"
        overpay_refund = getattr(ev, "exit_overpayment_refund", None)
        if overpay_refund is not None:
            inv = overpay_refund.disposition.exit_request.investor
            return str(inv.pk), inv.name, "—"
        if (
            ev.event_type == AccountingEvent.EventType.VEHICLE_PAYMENT_REVERSAL
            and exp_rev_map
            and (ev.source_reference or "").startswith("VEHICLE-EXP-REV-")
        ):
            rev_id_str = ev.source_reference[len("VEHICLE-EXP-REV-"):].rsplit("-", 1)[0]
            rev = exp_rev_map.get(rev_id_str)
            if rev is not None:
                inv = _expense_effective_state(rev.expense)["investor"]
                return (
                    (str(inv.pk) if inv else None),
                    (inv.name if inv else "Company"),
                    rev.expense.vehicle.registration,
                )
        return None, "Company", "—"

    if link.vehicle_purchase_payment_id:
        purchase = link.vehicle_purchase_payment.purchase
        inv = _purchase_effective_state(purchase)["investor"]
        return (str(inv.pk) if inv else None), (inv.name if inv else "Company"), purchase.vehicle.registration
    if link.vehicle_expense_payment_id:
        expense = link.vehicle_expense_payment.expense
        inv = _expense_effective_state(expense)["investor"]
        return (str(inv.pk) if inv else None), (inv.name if inv else "Company"), expense.vehicle.registration
    if link.vehicle_expense_refund_id:
        expense = link.vehicle_expense_refund.expense
        inv = _expense_effective_state(expense)["investor"]
        return (str(inv.pk) if inv else None), (inv.name if inv else "Company"), expense.vehicle.registration
    if link.vehicle_purchase_refund_id:
        purchase = link.vehicle_purchase_refund.purchase
        inv = _purchase_effective_state(purchase)["investor"]
        return (str(inv.pk) if inv else None), (inv.name if inv else "Company"), purchase.vehicle.registration
    if link.vehicle_sale_receipt_id:
        vehicle = link.vehicle_sale_receipt.sale.vehicle
        purchase = getattr(vehicle, "purchase", None)
        inv = _purchase_effective_state(purchase)["investor"] if purchase else None
        return (str(inv.pk) if inv else None), (inv.name if inv else "Company"), vehicle.registration
    if link.vehicle_sale_refund_id:
        vehicle = link.vehicle_sale_refund.sale.vehicle
        purchase = getattr(vehicle, "purchase", None)
        inv = _purchase_effective_state(purchase)["investor"] if purchase else None
        return (str(inv.pk) if inv else None), (inv.name if inv else "Company"), vehicle.registration
    if link.vehicle_result_confirmation_id:
        vehicle = link.vehicle_result_confirmation.vehicle
        purchase = getattr(vehicle, "purchase", None)
        inv = _purchase_effective_state(purchase)["investor"] if purchase else None
        return (str(inv.pk) if inv else None), (inv.name if inv else "Company"), vehicle.registration
    if link.investor_vehicle_profit_payment_id:
        p = link.investor_vehicle_profit_payment
        return str(p.investor_id), p.investor.name, p.result_confirmation.vehicle.registration
    if link.investor_interim_payment_id:
        p = link.investor_interim_payment
        return str(p.investor_id), p.investor.name, "—"
    if link.investor_profit_recovery_receipt_id:
        p = link.investor_profit_recovery_receipt
        inv = p.position.reconciliation.investor
        return str(inv.pk), inv.name, "—"
    if link.investor_exit_loss_application_id:
        p = link.investor_exit_loss_application
        inv = p.exit_request.investor
        return str(inv.pk), inv.name, "—"
    if link.investor_exit_profit_payment_id:
        p = link.investor_exit_profit_payment
        inv = p.exit_request.investor
        return str(inv.pk), inv.name, "—"
    return None, "Company", "—"


def _build_investor_income_expense(
    *,
    company,
    scope,
    branch,
    starts_at,
    ends_at,
    entry_type: str = "all",
    investor_id: str | None = None,
):
    allowed_types = _INCOME_EVENT_TYPES + _EXPENSE_EVENT_TYPES
    qs = (
        AccountingEvent.objects.filter(
            tenant=company,
            event_type__in=allowed_types,
            **_branch_filter_kwargs(scope, branch, "branch_id"),
        )
        .exclude(owner_distribution_payment__isnull=False)
        .select_related(
            "branch",
            "category",
            "garage_customer_cost_refund",
            "interim_payment_reversal__payment__investor",
            "exit_overpayment_repayment__disposition__exit_request__investor",
            "exit_overpayment_refund__disposition__exit_request__investor",
            "source_link",
            "source_link__vehicle_purchase_payment__purchase__investor",
            "source_link__vehicle_purchase_payment__purchase__vehicle",
            "source_link__vehicle_purchase_payment__purchase__reversal",
            "source_link__vehicle_expense_payment__expense__investor",
            "source_link__vehicle_expense_payment__expense__vehicle",
            "source_link__vehicle_expense_payment__expense__reversal",
            "source_link__vehicle_expense_refund__expense__investor",
            "source_link__vehicle_expense_refund__expense__vehicle",
            "source_link__vehicle_expense_refund__expense__reversal",
            "source_link__vehicle_purchase_refund__purchase__investor",
            "source_link__vehicle_purchase_refund__purchase__vehicle",
            "source_link__vehicle_purchase_refund__purchase__reversal",
            "source_link__vehicle_sale_receipt__sale__vehicle__purchase__investor",
            "source_link__vehicle_sale_receipt__sale__vehicle__purchase__reversal",
            "source_link__vehicle_sale_refund__sale__vehicle__purchase__investor",
            "source_link__vehicle_sale_refund__sale__vehicle__purchase__reversal",
            "source_link__vehicle_result_confirmation__vehicle__purchase__investor",
            "source_link__vehicle_result_confirmation__vehicle__purchase__reversal",
            "source_link__investor_vehicle_profit_payment__investor",
            "source_link__investor_vehicle_profit_payment__result_confirmation__vehicle",
            "source_link__investor_interim_payment__investor",
            "source_link__investor_profit_recovery_receipt__position__reconciliation__investor",
            "source_link__investor_exit_loss_application__exit_request__investor",
            "source_link__investor_exit_profit_payment__exit_request__investor",
        )
        .prefetch_related(
            "source_link__vehicle_purchase_payment__purchase__corrections__investor",
            "source_link__vehicle_purchase_refund__purchase__corrections__investor",
            "source_link__vehicle_expense_payment__expense__corrections__investor",
            "source_link__vehicle_expense_refund__expense__corrections__investor",
            "source_link__vehicle_sale_receipt__sale__vehicle__purchase__corrections__investor",
            "source_link__vehicle_sale_refund__sale__vehicle__purchase__corrections__investor",
            "source_link__vehicle_result_confirmation__vehicle__purchase__corrections__investor",
        )
    )
    exp_rev_map = {
        str(rev.pk): rev
        for rev in VehicleExpenseReversal.objects.filter(tenant=company)
        .select_related("expense__vehicle", "expense__investor", "expense__reversal")
        .prefetch_related("expense__corrections__investor")
    }
    # Chronological exact added order (oldest to newest by recorded_at, id)
    qs = _apply_date_range(qs, "effective_at", starts_at, ends_at).order_by("recorded_at", "id")

    income_set = set(_INCOME_EVENT_TYPES)
    rows = []
    total_income = Decimal("0.00")
    total_expense = Decimal("0.00")

    for ev in qs:
        is_income = ev.event_type in income_set
        if entry_type == "income" and not is_income:
            continue
        if entry_type == "expense" and is_income:
            continue

        row_investor_id, row_investor_name, vehicle_reg = _resolve_event_investor_and_vehicle(
            ev, exp_rev_map=exp_rev_map
        )
        if investor_id == "company" and row_investor_id is not None:
            continue
        if investor_id and investor_id not in ("all", "company") and row_investor_id != investor_id:
            continue

        if ev.event_type == AccountingEvent.EventType.GARAGE_COST_REFUND:
            refund = getattr(ev, "garage_customer_cost_refund", None)
            applied = refund.applied_amount if refund is not None else Decimal("0.00")
            net = _q2(-(applied * ev.effect_sign))
            if net == Decimal("0.00"):
                continue
        else:
            net = _q2(ev.amount * ev.effect_sign)

        inc_amt = net if is_income else Decimal("0.00")
        exp_amt = net if not is_income else Decimal("0.00")
        total_income += inc_amt
        total_expense += exp_amt

        rows.append(
            {
                "recorded_at": ev.recorded_at.astimezone(LOCAL_TZ).strftime("%Y-%m-%d %H:%M"),
                "branch_name": ev.branch.name if ev.branch else "Company",
                "investor_name": row_investor_name,
                "entry_type": "Income" if is_income else "Expense",
                "category": ev.category.label if ev.category else ev.event_type.replace("_", " ").title(),
                "reference": vehicle_reg if vehicle_reg != "—" else (ev.source_reference or "—"),
                "description": ev.description or "—",
                "income": _fmt(inc_amt) if is_income else "",
                "expense": _fmt(exp_amt) if not is_income else "",
            }
        )

    net_balance = _q2(total_income - total_expense)
    return {
        "name": "Investor Income & Expense",
        "description": "Chronological register of Income and Expenses filterable by type and Investor",
        "summary": [
            {"label": "Total Income", "value": _inr(total_income)},
            {"label": "Total Expense", "value": _inr(total_expense)},
            {"label": "Net Balance", "value": _inr(net_balance)},
            {"label": "Entries", "value": str(len(rows))},
        ],
        "columns": [
            {"key": "recorded_at", "label": "Added At", "align": "center", "format": "text"},
            {"key": "branch_name", "label": "Branch", "align": "left", "format": "text"},
            {"key": "investor_name", "label": "Investor", "align": "left", "format": "text"},
            {"key": "entry_type", "label": "Type", "align": "center", "format": "text"},
            {"key": "category", "label": "Category / Event", "align": "left", "format": "text"},
            {"key": "reference", "label": "Vehicle / Ref", "align": "left", "format": "text"},
            {"key": "description", "label": "Description", "align": "left", "format": "text"},
            {"key": "income", "label": "Income", "align": "right", "format": "currency"},
            {"key": "expense", "label": "Expense", "align": "right", "format": "currency"},
        ],
        "rows": rows,
        "totals": {
            "recorded_at": "Total",
            "branch_name": "",
            "investor_name": "",
            "entry_type": "",
            "category": "",
            "reference": "",
            "description": "",
            "income": _fmt(total_income),
            "expense": _fmt(total_expense),
        },
    }


def _build_investor_fund_utilization(
    *, company, scope, branch, starts_at, ends_at, investor_id=None, detail_mode="detailed"
):
    timeline = []
    tot_invested = Decimal("0.00")
    tot_used = Decimal("0.00")
    tot_recovered = Decimal("0.00")
    tot_returned = Decimal("0.00")

    def _matches_investor(inv_uuid) -> bool:
        if not investor_id or investor_id in ("all", "company"):
            return True
        return str(inv_uuid) == investor_id

    investor_map = {inv.pk: inv for inv in Investor.objects.filter(tenant=company)}

    credits_all = list(
        with_effective_fund_credit_state(
            exclude_reversed_fund_credits(
                InvestorFundCredit.objects.filter(tenant=company).select_related(
                    "investor", "branch"
                )
            )
        )
    )
    credit_owner_map = {
        row.pk: (investor_map.get(row.current_investor_id) or row.investor)
        for row in credits_all
    }

    for cr in credits_all:
        owner = credit_owner_map.get(cr.pk)
        if owner is None or not _matches_investor(owner.pk):
            continue
        if branch is not None and cr.branch_id != branch.pk:
            continue
        ts = cr.effective_effective_at
        if starts_at is not None and ts < starts_at:
            continue
        if ends_at is not None and ts > ends_at:
            continue
        amt = _q2(cr.effective_amount)
        tot_invested += amt
        timeline.append(
            {
                "_ts": ts,
                "_id": f"0:{cr.pk}",
                "date": ts.astimezone(LOCAL_TZ).strftime("%Y-%m-%d %H:%M"),
                "investor_name": owner.name,
                "branch_name": cr.branch.name if cr.branch else "Company",
                "entry_type": "Fund Invested",
                "vehicle": "—",
                "description": cr.reference or "Fund Credit",
                "invested_amount": _fmt(amt),
                "used_amount": "",
            }
        )

    use_qs = InvestorFundUseAllocation.objects.filter(tenant=company).select_related(
        "fund_use",
        "fund_use__branch",
        "fund_use__purchase__vehicle",
        "fund_use__expense__vehicle",
        "fund_use__expense__category",
    )
    if branch is not None:
        use_qs = use_qs.filter(fund_use__branch_id=branch.pk)
    use_qs = _apply_date_range(use_qs, "fund_use__effective_at", starts_at, ends_at)

    for alloc in use_qs:
        owner = credit_owner_map.get(alloc.credit_id)
        if owner is None or not _matches_investor(owner.pk):
            continue
        fu = alloc.fund_use
        amt = _q2(alloc.amount)
        tot_used += amt
        if fu.purchase_id is not None and fu.purchase is not None:
            veh = fu.purchase.vehicle
            veh_label = f"{veh.registration} — {veh.model}"
            etype = "Vehicle Purchase"
            desc = f"Purchase commitment ({veh.registration})"
        elif fu.expense_id is not None and fu.expense is not None:
            veh = fu.expense.vehicle
            veh_label = f"{veh.registration} — {veh.model}"
            etype = "Vehicle Expense"
            cat = fu.expense.category.label if fu.expense.category else "Expense"
            desc = f"{cat}: {fu.expense.description or veh.registration}"
        else:
            veh_label = "—"
            etype = "Fund Use"
            desc = "Allocated fund use"
        timeline.append(
            {
                "_ts": fu.effective_at,
                "_id": f"1:{alloc.pk}",
                "date": fu.effective_at.astimezone(LOCAL_TZ).strftime("%Y-%m-%d %H:%M"),
                "investor_name": owner.name,
                "branch_name": fu.branch.name if fu.branch else "Company",
                "entry_type": etype,
                "vehicle": veh_label,
                "description": desc,
                "invested_amount": "",
                "used_amount": _fmt(amt),
            }
        )

    adj_qs = InvestorFundUseAdjustment.objects.filter(tenant=company).select_related(
        "purchase_correction__purchase__vehicle",
        "purchase_correction__purchase__branch",
        "purchase_reversal__purchase__vehicle",
        "purchase_reversal__purchase__branch",
        "expense_correction__expense__vehicle",
        "expense_correction__expense__branch",
        "expense_reversal__expense__vehicle",
        "expense_reversal__expense__branch",
        "expense_refund__expense__vehicle",
        "expense_refund__expense__branch",
    )
    adj_qs = _apply_date_range(adj_qs, "effective_at", starts_at, ends_at)
    for adj in adj_qs:
        owner = credit_owner_map.get(adj.credit_id)
        if owner is None or not _matches_investor(owner.pk):
            continue
        veh_label = "—"
        branch_obj = None
        desc = "Cost correction adjustment"
        if adj.purchase_correction_id and adj.purchase_correction:
            veh = adj.purchase_correction.purchase.vehicle
            veh_label = f"{veh.registration} — {veh.model}"
            branch_obj = adj.purchase_correction.purchase.branch
        elif adj.purchase_reversal_id and adj.purchase_reversal:
            veh = adj.purchase_reversal.purchase.vehicle
            veh_label = f"{veh.registration} — {veh.model}"
            branch_obj = adj.purchase_reversal.purchase.branch
            desc = "Purchase reversal fund release"
        elif adj.expense_correction_id and adj.expense_correction:
            veh = adj.expense_correction.expense.vehicle
            veh_label = f"{veh.registration} — {veh.model}"
            branch_obj = adj.expense_correction.expense.branch
        elif adj.expense_reversal_id and adj.expense_reversal:
            veh = adj.expense_reversal.expense.vehicle
            veh_label = f"{veh.registration} — {veh.model}"
            branch_obj = adj.expense_reversal.expense.branch
            desc = "Expense reversal fund release"
        elif adj.expense_refund_id and adj.expense_refund:
            veh = adj.expense_refund.expense.vehicle
            veh_label = f"{veh.registration} — {veh.model}"
            branch_obj = adj.expense_refund.expense.branch
            desc = "Stock return fund release"
        if branch is not None and (branch_obj is None or branch_obj.pk != branch.pk):
            continue
        delta = _q2(adj.amount_delta)
        tot_used += delta
        timeline.append(
            {
                "_ts": adj.effective_at,
                "_id": f"2:{adj.pk}",
                "date": adj.effective_at.astimezone(LOCAL_TZ).strftime("%Y-%m-%d %H:%M"),
                "investor_name": owner.name,
                "branch_name": branch_obj.name if branch_obj else "Company",
                "entry_type": "Fund Adjustment",
                "vehicle": veh_label,
                "description": desc,
                "invested_amount": "",
                "used_amount": _fmt(delta),
            }
        )

    rec_qs = VehicleCapitalRecoveryCreditAllocation.objects.filter(
        tenant=company, recovery__reversal__isnull=True
    ).select_related("recovery__sale__vehicle", "recovery__sale__vehicle__current_branch")
    rec_qs = _apply_date_range(rec_qs, "recovery__created_at", starts_at, ends_at)
    for rec_alloc in rec_qs:
        owner = credit_owner_map.get(rec_alloc.credit_id)
        if owner is None or not _matches_investor(owner.pk):
            continue
        veh = rec_alloc.recovery.sale.vehicle
        if branch is not None and veh.current_branch_id != branch.pk:
            continue
        amt = _q2(rec_alloc.amount)
        tot_recovered += amt
        timeline.append(
            {
                "_ts": rec_alloc.recovery.created_at,
                "_id": f"3:{rec_alloc.pk}",
                "date": rec_alloc.recovery.created_at.astimezone(LOCAL_TZ).strftime("%Y-%m-%d %H:%M"),
                "investor_name": owner.name,
                "branch_name": veh.current_branch.name,
                "entry_type": "Capital Recovered",
                "vehicle": f"{veh.registration} — {veh.model}",
                "description": "Capital recovered from vehicle sale",
                "invested_amount": _fmt(amt),
                "used_amount": "",
            }
        )

    ret_qs = InvestorPrincipalReturnAllocation.objects.filter(tenant=company).select_related(
        "principal_return__branch"
    )
    if branch is not None:
        ret_qs = ret_qs.filter(principal_return__branch_id=branch.pk)
    ret_qs = _apply_date_range(ret_qs, "principal_return__effective_at", starts_at, ends_at)
    for ret_alloc in ret_qs:
        owner = credit_owner_map.get(ret_alloc.credit_id)
        if owner is None or not _matches_investor(owner.pk):
            continue
        pr = ret_alloc.principal_return
        amt = _q2(ret_alloc.amount)
        tot_returned += amt
        timeline.append(
            {
                "_ts": pr.effective_at,
                "_id": f"4:{ret_alloc.pk}",
                "date": pr.effective_at.astimezone(LOCAL_TZ).strftime("%Y-%m-%d %H:%M"),
                "investor_name": owner.name,
                "branch_name": pr.branch.name if pr.branch else "Company",
                "entry_type": "Principal Returned",
                "vehicle": "—",
                "description": pr.reference or "Principal return to Investor",
                "invested_amount": "",
                "used_amount": _fmt(amt),
            }
        )

    tot_refund_debit = Decimal("0.00")
    debit_qs = VehiclePrincipalRefundDebit.objects.filter(
        tenant=company, recovery_allocation__recovery__reversal__isnull=True
    ).select_related("refund__sale__vehicle", "refund__branch")
    if branch is not None:
        debit_qs = debit_qs.filter(refund__branch_id=branch.pk)
    debit_qs = _apply_date_range(debit_qs, "refund__effective_at", starts_at, ends_at)
    for debit in debit_qs:
        owner = credit_owner_map.get(debit.fund_credit_id)
        if owner is None or not _matches_investor(owner.pk):
            continue
        ref = debit.refund
        veh = ref.sale.vehicle
        amt = _q2(debit.amount)
        tot_refund_debit += amt
        timeline.append(
            {
                "_ts": ref.effective_at,
                "_id": f"5:{debit.pk}",
                "date": ref.effective_at.astimezone(LOCAL_TZ).strftime("%Y-%m-%d %H:%M"),
                "investor_name": owner.name,
                "branch_name": ref.branch.name if ref.branch else "Company",
                "entry_type": "Principal Refund Debit",
                "vehicle": f"{veh.registration} — {veh.model}",
                "description": "Principal refund debit from recovered lot",
                "invested_amount": "",
                "used_amount": _fmt(amt),
            }
        )

    tot_exit_loss = Decimal("0.00")
    exit_loss_qs = InvestorExitLossAllocation.objects.filter(tenant=company).select_related(
        "application__branch", "application__loss_result__vehicle"
    )
    if branch is not None:
        exit_loss_qs = exit_loss_qs.filter(application__branch_id=branch.pk)
    exit_loss_qs = _apply_date_range(exit_loss_qs, "application__effective_at", starts_at, ends_at)
    for loss_alloc in exit_loss_qs:
        owner = credit_owner_map.get(loss_alloc.credit_id)
        if owner is None or not _matches_investor(owner.pk):
            continue
        app_obj = loss_alloc.application
        veh = app_obj.loss_result.vehicle
        amt = _q2(loss_alloc.amount)
        tot_exit_loss += amt
        timeline.append(
            {
                "_ts": app_obj.effective_at,
                "_id": f"6:{loss_alloc.pk}",
                "date": app_obj.effective_at.astimezone(LOCAL_TZ).strftime("%Y-%m-%d %H:%M"),
                "investor_name": owner.name,
                "branch_name": app_obj.branch.name if app_obj.branch else "Company",
                "entry_type": "Exit Loss Allocation",
                "vehicle": f"{veh.registration} — {veh.model}",
                "description": app_obj.reason or "Investor Exit Loss applied to fund credit",
                "invested_amount": "",
                "used_amount": _fmt(amt),
            }
        )

    tot_refill = Decimal("0.00")
    refill_qs = InvestorProfitOverdraftRefill.objects.filter(tenant=company).select_related(
        "sale__branch", "sale__vehicle"
    )
    if branch is not None:
        refill_qs = refill_qs.filter(sale__branch_id=branch.pk)
    refill_qs = _apply_date_range(refill_qs, "effective_at", starts_at, ends_at)
    for refill in refill_qs:
        owner = credit_owner_map.get(refill.credit_id)
        if owner is None or not _matches_investor(owner.pk):
            continue
        veh = refill.sale.vehicle
        amt = _q2(refill.amount)
        tot_refill += amt
        timeline.append(
            {
                "_ts": refill.effective_at,
                "_id": f"7:{refill.pk}",
                "date": refill.effective_at.astimezone(LOCAL_TZ).strftime("%Y-%m-%d %H:%M"),
                "investor_name": owner.name,
                "branch_name": refill.sale.branch.name if refill.sale.branch else "Company",
                "entry_type": "Profit Overdraft Refill",
                "vehicle": f"{veh.registration} — {veh.model}",
                "description": refill.reason or "Earned Investor Profit applied to refill overdraft",
                "invested_amount": _fmt(amt),
                "used_amount": "",
            }
        )

    tot_loss_restored = Decimal("0.00")
    loss_res_qs = _active_company_loss_restored_qs(company=company).select_related(
        "result_confirmation__vehicle",
        "result_confirmation__sale__branch",
    )
    if branch is not None:
        loss_res_qs = loss_res_qs.filter(result_confirmation__sale__branch_id=branch.pk)
    loss_res_qs = _apply_date_range(loss_res_qs, "created_at", starts_at, ends_at)
    for lres in loss_res_qs:
        owner = credit_owner_map.get(lres.credit_id)
        if owner is None or not _matches_investor(owner.pk):
            continue
        rc = lres.result_confirmation
        veh = rc.vehicle
        amt = _q2(lres.amount)
        tot_loss_restored += amt
        timeline.append(
            {
                "_ts": lres.created_at,
                "_id": f"8:{lres.pk}",
                "date": lres.created_at.astimezone(LOCAL_TZ).strftime("%Y-%m-%d %H:%M"),
                "investor_name": owner.name,
                "branch_name": rc.sale.branch.name if rc.sale and rc.sale.branch else "Company",
                "entry_type": "Company Loss Restoration",
                "vehicle": f"{veh.registration} — {veh.model}",
                "description": "Company loss share restored to Investor Fund",
                "invested_amount": _fmt(amt),
                "used_amount": "",
            }
        )

    tot_corr_recon_plus = Decimal("0.00")
    tot_corr_recon_minus = Decimal("0.00")
    corr_recon_qs = InvestorFundCreditCorrectionReconciliation.objects.filter(
        tenant=company
    ).select_related("credit__branch", "compensating_credit__branch")
    corr_recon_qs = _apply_date_range(corr_recon_qs, "created_at", starts_at, ends_at)
    for crecon in corr_recon_qs:
        amt = _q2(crecon.credit_adjustment_amount)
        if amt <= Decimal("0.00"):
            continue
        owner_plus = credit_owner_map.get(crecon.credit_id)
        if (
            owner_plus is not None
            and _matches_investor(owner_plus.pk)
            and (branch is None or (crecon.credit.branch_id == branch.pk))
        ):
            tot_corr_recon_plus += amt
            timeline.append(
                {
                    "_ts": crecon.created_at,
                    "_id": f"9a:{crecon.pk}",
                    "date": crecon.created_at.astimezone(LOCAL_TZ).strftime("%Y-%m-%d %H:%M"),
                    "investor_name": owner_plus.name,
                    "branch_name": crecon.credit.branch.name if crecon.credit.branch else "Company",
                    "entry_type": "Credit Recon Release",
                    "vehicle": "—",
                    "description": "Reconciled Fund credit reassignment adjustment (+)",
                    "invested_amount": _fmt(amt),
                    "used_amount": "",
                }
            )
        if crecon.compensating_credit_id is not None:
            owner_minus = credit_owner_map.get(crecon.compensating_credit_id)
            if (
                owner_minus is not None
                and _matches_investor(owner_minus.pk)
                and (branch is None or (crecon.compensating_credit.branch_id == branch.pk))
            ):
                tot_corr_recon_minus += amt
                timeline.append(
                    {
                        "_ts": crecon.created_at,
                        "_id": f"9b:{crecon.pk}",
                        "date": crecon.created_at.astimezone(LOCAL_TZ).strftime("%Y-%m-%d %H:%M"),
                        "investor_name": owner_minus.name,
                        "branch_name": (
                            crecon.compensating_credit.branch.name
                            if crecon.compensating_credit.branch
                            else "Company"
                        ),
                        "entry_type": "Credit Recon Charge",
                        "vehicle": "—",
                        "description": "Compensating Fund credit adjustment (-)",
                        "invested_amount": "",
                        "used_amount": _fmt(amt),
                    }
                )

    tot_exit_od = Decimal("0.00")
    exit_od_qs = InvestorExitOverdraftAllocation.objects.filter(tenant=company).select_related(
        "settlement__branch"
    )
    if branch is not None:
        exit_od_qs = exit_od_qs.filter(settlement__branch_id=branch.pk)
    exit_od_qs = _apply_date_range(exit_od_qs, "settlement__effective_at", starts_at, ends_at)
    for od_alloc in exit_od_qs:
        owner = credit_owner_map.get(od_alloc.credit_id)
        if owner is None or not _matches_investor(owner.pk):
            continue
        sett = od_alloc.settlement
        amt = _q2(od_alloc.amount)
        tot_exit_od += amt
        timeline.append(
            {
                "_ts": sett.effective_at,
                "_id": f"10:{od_alloc.pk}",
                "date": sett.effective_at.astimezone(LOCAL_TZ).strftime("%Y-%m-%d %H:%M"),
                "investor_name": owner.name,
                "branch_name": sett.branch.name if sett.branch else "Company",
                "entry_type": "Exit Overdraft Settlement",
                "vehicle": "—",
                "description": sett.reason or "Exit overdraft settled into Fund credit",
                "invested_amount": _fmt(amt),
                "used_amount": "",
            }
        )

    timeline.sort(key=lambda row: (row["investor_name"].lower(), row["_ts"], row["_id"]))
    net_available = _q2(
        tot_invested
        + tot_recovered
        + tot_refill
        + tot_loss_restored
        + tot_corr_recon_plus
        + tot_exit_od
        - tot_used
        - tot_returned
        - tot_refund_debit
        - tot_exit_loss
        - tot_corr_recon_minus
    )

    if detail_mode == "summary":
        vehicles = Vehicle.objects.filter(
            tenant=company, **_branch_filter_kwargs(scope, branch, "current_branch_id")
        )
        if starts_at:
            vehicles = vehicles.filter(created_at__gte=starts_at)
        if ends_at:
            vehicles = vehicles.filter(created_at__lte=ends_at)
        vehicle_list, p_state_map, exp_map, _, _ = _filter_and_attribute_vehicles(
            vehicles.order_by("purchase__investor__name", "created_at", "id"),
            company=company,
            investor_id=investor_id,
            include_company_only=False,
        )

        grouped_summary = {}
        tot_purchase = tot_exp = tot_sale = Decimal("0.00")
        for v in vehicle_list:
            p_state = p_state_map.get(v.pk)
            if p_state is not None:
                p_cost = _q2(p_state["purchase_cost"])
                inv_name = p_state["investor"].name if p_state["investor"] else "Investor Pool"
            else:
                p_cost = Decimal("0.00")
                inv_name = "Investor Pool"
            e_cost = _q2(exp_map.get(v.pk))
            if getattr(v, "confirmed_sale", None) is not None:
                s_corr = max(v.confirmed_sale.corrections.all(), key=lambda row: (row.version, str(row.pk)), default=None)
                sale_price = _q2(s_corr.sale_price if s_corr else v.confirmed_sale.sale_price)
            else:
                sale_price = None
            tot_purchase += p_cost
            tot_exp += e_cost
            if sale_price is not None:
                tot_sale += sale_price
            row_dict = {
                "vehicle": f"{v.registration} — {v.model}",
                "investor_name": inv_name,
                "branch_name": v.current_branch.name,
                "purchase_cost": _fmt(p_cost),
                "expense_cost": _fmt(e_cost),
                "sale_price": _fmt(sale_price) if sale_price is not None else "Unsold",
            }
            bucket = grouped_summary.setdefault(
                inv_name,
                {
                    "rows": [],
                    "purchase": Decimal("0.00"),
                    "expense": Decimal("0.00"),
                    "sale": Decimal("0.00"),
                },
            )
            bucket["rows"].append(row_dict)
            bucket["purchase"] += p_cost
            bucket["expense"] += e_cost
            if sale_price is not None:
                bucket["sale"] += sale_price

        summary_rows = []
        sections = []
        for inv_name in sorted(grouped_summary.keys(), key=lambda s: s.lower()):
            bucket = grouped_summary[inv_name]
            summary_rows.extend(bucket["rows"])
            sections.append(
                {
                    "title": inv_name,
                    "subtitle": (
                        f"Vehicles: {len(bucket['rows'])} | Purchase: {_inr(bucket['purchase'])} | "
                        f"Expense: {_inr(bucket['expense'])} | Sales: {_inr(bucket['sale'])}"
                    ),
                    "columns": [
                        {"key": "vehicle", "label": "Vehicle", "align": "left", "format": "text"},
                        {"key": "branch_name", "label": "Branch", "align": "left", "format": "text"},
                        {"key": "purchase_cost", "label": "Purchase", "align": "right", "format": "currency"},
                        {"key": "expense_cost", "label": "Expense", "align": "right", "format": "currency"},
                        {"key": "sale_price", "label": "Sale Price", "align": "right", "format": "currency"},
                    ],
                    "rows": [
                        {k: r[k] for k in ("vehicle", "branch_name", "purchase_cost", "expense_cost", "sale_price")}
                        for r in bucket["rows"]
                    ],
                    "totals": {
                        "vehicle": "Subtotal",
                        "branch_name": "",
                        "purchase_cost": _fmt(bucket["purchase"]),
                        "expense_cost": _fmt(bucket["expense"]),
                        "sale_price": _fmt(bucket["sale"]),
                    },
                }
            )
        return {
            "name": "Investor Fund Utilization (Undetailed)",
            "description": "Per-Investor vehicle purchase, expense and sale price summary",
            "summary": [
                {"label": "Total Invested", "value": _inr(tot_invested)},
                {"label": "Total Purchase", "value": _inr(tot_purchase)},
                {"label": "Total Expense", "value": _inr(tot_exp)},
                {"label": "Total Sales", "value": _inr(tot_sale)},
                {"label": "Net Available", "value": _inr(net_available)},
            ],
            "columns": [
                {"key": "investor_name", "label": "Investor", "align": "left", "format": "text"},
                {"key": "vehicle", "label": "Vehicle", "align": "left", "format": "text"},
                {"key": "branch_name", "label": "Branch", "align": "left", "format": "text"},
                {"key": "purchase_cost", "label": "Purchase", "align": "right", "format": "currency"},
                {"key": "expense_cost", "label": "Expense", "align": "right", "format": "currency"},
                {"key": "sale_price", "label": "Sale Price", "align": "right", "format": "currency"},
            ],
            "rows": summary_rows,
            "sections": sections,
            "totals": {
                "investor_name": "Total",
                "vehicle": "",
                "branch_name": "",
                "purchase_cost": _fmt(tot_purchase),
                "expense_cost": _fmt(tot_exp),
                "sale_price": _fmt(tot_sale),
            },
        }

    grouped_detailed = {}
    rows = []
    for row in timeline:
        clean_row = {
            k: row[k]
            for k in (
                "date",
                "investor_name",
                "branch_name",
                "entry_type",
                "vehicle",
                "description",
                "invested_amount",
                "used_amount",
            )
        }
        rows.append(clean_row)
        inv_bucket = grouped_detailed.setdefault(
            row["investor_name"],
            {"rows": [], "in_amt": Decimal("0.00"), "out_amt": Decimal("0.00")},
        )
        inv_bucket["rows"].append(clean_row)
        if row["invested_amount"]:
            inv_bucket["in_amt"] += _q2(row["invested_amount"])
        if row["used_amount"]:
            inv_bucket["out_amt"] += _q2(row["used_amount"])

    detailed_sections = []
    for inv_name in sorted(grouped_detailed.keys(), key=lambda s: s.lower()):
        inv_bucket = grouped_detailed[inv_name]
        detailed_sections.append(
            {
                "title": inv_name,
                "subtitle": (
                    f"Entries: {len(inv_bucket['rows'])} | In / Recovered: {_inr(inv_bucket['in_amt'])} | "
                    f"Used / Returned: {_inr(inv_bucket['out_amt'])}"
                ),
                "columns": [
                    {"key": "date", "label": "Date", "align": "center", "format": "text"},
                    {"key": "branch_name", "label": "Branch", "align": "left", "format": "text"},
                    {"key": "entry_type", "label": "Activity", "align": "center", "format": "text"},
                    {"key": "vehicle", "label": "Vehicle", "align": "left", "format": "text"},
                    {"key": "description", "label": "Details / Purpose", "align": "left", "format": "text"},
                    {"key": "invested_amount", "label": "In / Recovered", "align": "right", "format": "currency"},
                    {"key": "used_amount", "label": "Used / Returned", "align": "right", "format": "currency"},
                ],
                "rows": [
                    {k: r[k] for k in ("date", "branch_name", "entry_type", "vehicle", "description", "invested_amount", "used_amount")}
                    for r in inv_bucket["rows"]
                ],
                "totals": {
                    "date": "Subtotal",
                    "branch_name": "",
                    "entry_type": "",
                    "vehicle": "",
                    "description": "",
                    "invested_amount": _fmt(inv_bucket["in_amt"]),
                    "used_amount": _fmt(inv_bucket["out_amt"]),
                },
            }
        )

    return {
        "name": "Investor Fund Utilization (Detailed)",
        "description": "Per-Investor detailed breakdown of fund invested and where it was used",
        "summary": [
            {"label": "Total Invested", "value": _inr(tot_invested)},
            {"label": "Used on Vehicles", "value": _inr(tot_used)},
            {"label": "Capital Recovered", "value": _inr(tot_recovered)},
            {"label": "Principal Returned", "value": _inr(tot_returned)},
            {"label": "Net Available", "value": _inr(net_available)},
        ],
        "columns": [
            {"key": "investor_name", "label": "Investor", "align": "left", "format": "text"},
            {"key": "date", "label": "Date", "align": "center", "format": "text"},
            {"key": "branch_name", "label": "Branch", "align": "left", "format": "text"},
            {"key": "entry_type", "label": "Activity", "align": "center", "format": "text"},
            {"key": "vehicle", "label": "Vehicle", "align": "left", "format": "text"},
            {"key": "description", "label": "Details / Purpose", "align": "left", "format": "text"},
            {"key": "invested_amount", "label": "In / Recovered", "align": "right", "format": "currency"},
            {"key": "used_amount", "label": "Used / Returned", "align": "right", "format": "currency"},
        ],
        "rows": rows,
        "sections": detailed_sections,
        "totals": {
            "investor_name": "Total",
            "date": "",
            "branch_name": "",
            "entry_type": "",
            "vehicle": "",
            "description": f"Net Available: {_inr(net_available)}",
            "invested_amount": _fmt(
                _q2(
                    tot_invested
                    + tot_recovered
                    + tot_refill
                    + tot_loss_restored
                    + tot_corr_recon_plus
                    + tot_exit_od
                )
            ),
            "used_amount": _fmt(
                _q2(
                    tot_used
                    + tot_returned
                    + tot_refund_debit
                    + tot_exit_loss
                    + tot_corr_recon_minus
                )
            ),
        },
    }


REPORT_BUILDERS = {
    "company-consolidated": _build_company_consolidated,
    "company-result": _build_company_result,
    "running-capital": _build_running_capital,
    "owner-distribution": _build_owner_distribution,
    "company-expenses": _build_company_expenses,
    "vehicle-cost": _build_vehicle_cost,
    "sales": lambda **kw: _build_sales_and_receivables(**kw, only_receivables=False),
    "buyer-receivables": lambda **kw: _build_sales_and_receivables(**kw, only_receivables=True),
    "investor-fund-report": _build_investor_fund_report,
    "investor-fund-utilization": _build_investor_fund_utilization,
    "investor-income-expense": _build_investor_income_expense,
    "garage-wise": _build_garage_wise,
    "garage-jobs": lambda **kw: _build_garage_jobs_and_receivables(**kw, only_receivables=False),
    "customer-garage-receivables": lambda **kw: _build_garage_jobs_and_receivables(
        **kw, only_receivables=True
    ),
    "inventory-current-stock": _build_inventory_current_stock,
    "inventory-purchases": lambda **kw: _build_inventory_movements(**kw, is_purchase=True),
    "inventory-issues": lambda **kw: _build_inventory_movements(**kw, is_purchase=False),
    "product-margin": _build_product_margin,
}
