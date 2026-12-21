"""Read-only unified Investor & Vehicle Ledger projection with backend-driven row actions."""
from __future__ import annotations

from datetime import datetime, time
from decimal import Decimal, localcontext
from uuid import UUID
from zoneinfo import ZoneInfo

from django.core.exceptions import ObjectDoesNotExist, PermissionDenied
from django.db.models import Sum
from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError

from apps.accounts.policy import require_action
from apps.investment.models import (
    Investor,
    InvestorFundCredit,
    InvestorFundUseAllocation,
    InvestorInterimPayment,
    InvestorPrincipalReturn,
    InvestorPrincipalReturnAllocation,
    InvestorProfitOverdraftRefill,
    InvestorVehicleProfitPayment,
    VehicleCapitalRecovery,
    VehiclePrincipalRefundDebit,
    VehicleResultConfirmation,
)
from apps.investment.selectors import (
    exclude_reversed_fund_credits,
    with_effective_fund_credit_state,
    with_fund_credit_available,
)
from apps.investment.services import _filter_branch_records, read_scope
from apps.tenants.models import Branch
from apps.vehicles.models import (
    Vehicle,
    VehicleExpense,
    VehiclePurchase,
    VehicleSale,
)
from apps.vehicles.services import (
    _expense_effective_state,
    _expense_totals,
    _purchase_effective_state,
    _sale_effective_state,
    _sale_reversal,
)

LOCAL_TZ = ZoneInfo("Asia/Kolkata")
VALID_DIRECTIONS = {"all", "inflow", "outflow"}
VALID_CATEGORIES = {
    "all",
    "fund_capital",
    "purchase",
    "expense",
    "sale_receipt",
    "profit_interim",
    "refund_reversal",
}


def _fmt(value) -> str:
    if value is None:
        return "0.00"
    return format(Decimal(value).quantize(Decimal("0.01")), ".2f")


def _action(key: str, label: str, enabled: bool, reason: str | None = None) -> dict:
    item = {"key": key, "label": label, "enabled": bool(enabled)}
    if not enabled and reason:
        item["reason"] = reason
    return item


def _has_action(actor, action_code: str, *, company, branch=None) -> bool:
    try:
        require_action(actor, action_code, company=company, branch=branch)
        return True
    except (PermissionDenied, NotFound, ValidationError):
        return False


def _parse_date_bounds(from_date_str: str | None, to_date_str: str | None):
    starts_at = None
    ends_at = None
    if from_date_str:
        try:
            d = datetime.strptime(from_date_str, "%Y-%m-%d").date()
        except ValueError as exc:
            raise ValidationError({"from_date": "Use YYYY-MM-DD format."}) from exc
        starts_at = datetime.combine(d, time.min, tzinfo=LOCAL_TZ)
    if to_date_str:
        try:
            d = datetime.strptime(to_date_str, "%Y-%m-%d").date()
        except ValueError as exc:
            raise ValidationError({"to_date": "Use YYYY-MM-DD format."}) from exc
        ends_at = datetime.combine(d, time.max, tzinfo=LOCAL_TZ)
    if starts_at and ends_at and starts_at > ends_at:
        raise ValidationError({"to_date": "to_date cannot be earlier than from_date."})
    return starts_at, ends_at


def _parse_uuid(value: str | None, field_name: str) -> UUID | None:
    if value is None or value == "":
        return None
    try:
        return UUID(str(value))
    except (ValueError, TypeError) as exc:
        raise ValidationError({field_name: f"Invalid {field_name}."}) from exc


def _resolve_credit_state(credit):
    corrections = sorted(
        credit.attribution_corrections.all(),
        key=lambda row: (row.version, str(row.pk)),
    )
    amendments = sorted(
        credit.amendments.all(),
        key=lambda row: (row.version, str(row.pk)),
    )
    latest_amendment = amendments[-1] if amendments else None
    try:
        reversal = credit.reversal
    except (ObjectDoesNotExist, AttributeError):
        reversal = None
    try:
        link = credit.accounting_source_link
    except (ObjectDoesNotExist, AttributeError):
        link = None

    account = latest_amendment.new_account if latest_amendment else None
    if account is None and link is not None and link.event_id is not None:
        movements = list(link.event.movements.all())
        if movements:
            account = movements[0].account

    current_investor = corrections[-1].to_investor if corrections else credit.investor
    amount = latest_amendment.new_amount if latest_amendment else credit.amount
    effective_at = latest_amendment.new_effective_at if latest_amendment else credit.effective_at
    reference = latest_amendment.new_reference if latest_amendment else credit.reference
    return {
        "investor": current_investor,
        "investor_id": str(current_investor.pk),
        "investor_name": current_investor.name,
        "account_id": str(account.pk) if account else None,
        "account_label": account.label if account else "—",
        "amount": Decimal(amount),
        "effective_at": effective_at,
        "reference": reference or "—",
        "is_reversed": reversal is not None,
    }


def _sale_totals(sale, *, recovery_map: dict, refund_debit_map: dict) -> dict:
    state = _sale_effective_state(sale)
    receipts = sorted(sale.receipts.all(), key=lambda row: (row.effective_at, str(row.pk)))
    refunds = sorted(sale.refunds.all(), key=lambda row: (row.effective_at, str(row.pk)))
    reversal = _sale_reversal(sale)
    with localcontext() as ctx:
        ctx.prec = 80
        price = Decimal(state["sale_price"])
        received = sum((Decimal(r.amount) for r in receipts), Decimal("0.00"))
        refunded = sum((Decimal(r.amount) for r in refunds), Decimal("0.00"))
        net_received = received - refunded
        gross_rec = recovery_map.get(sale.pk, Decimal("0.00"))
        debited = refund_debit_map.get(sale.pk, Decimal("0.00"))
        recovered_investor_principal = max(Decimal("0.00"), gross_rec - debited)
        if reversal is not None:
            receivable = Decimal("0.00")
            refund_payable = Decimal("0.00")
        else:
            receivable = max(Decimal("0.00"), price - net_received)
            refund_payable = max(Decimal("0.00"), net_received - price)
    return {
        "state": state,
        "receipts": receipts,
        "refunds": refunds,
        "is_reversed": reversal is not None,
        "sale_price": price,
        "received": received,
        "refunded": refunded,
        "net_received": net_received,
        "receivable": receivable,
        "refund_payable": refund_payable,
        "recovered_investor_principal": recovered_investor_principal,
    }


def get_investor_vehicle_ledger(
    *,
    actor,
    company_id,
    investor_id: str | None = None,
    vehicle_id: str | None = None,
    branch_id: str | None = None,
    from_date: str | None = None,
    to_date: str | None = None,
    direction: str = "all",
    category: str = "all",
    search: str = "",
    page: int = 1,
    page_size: int = 50,
    export: bool = False,
) -> dict:
    """Return strictly scoped, unified Investor & Vehicle ledger entries with row actions."""
    branch_uuid = _parse_uuid(branch_id, "branch_id")
    vehicle_uuid = _parse_uuid(vehicle_id, "vehicle_id")

    raw_investor = (investor_id or "all").strip()
    investor_mode = "all"
    investor_uuid = None
    if raw_investor == "company":
        investor_mode = "company"
    elif raw_investor not in ("", "all"):
        investor_mode = "investor"
        investor_uuid = _parse_uuid(raw_investor, "investor_id")

    direction = (direction or "all").strip().lower()
    if direction not in VALID_DIRECTIONS:
        raise ValidationError({"direction": "Invalid direction filter."})
    category = (category or "all").strip().lower()
    if category not in VALID_CATEGORIES:
        raise ValidationError({"category": "Invalid category filter."})

    starts_at, ends_at = _parse_date_bounds(from_date, to_date)
    page = max(1, int(page or 1))
    page_size = min(200, max(1, int(page_size or 50)))

    company, scope, _ = read_scope(
        actor=actor,
        company_id=company_id,
        action="investment.fund.read",
        branch_id=branch_uuid,
    )
    require_action(actor, "vehicle.read", company=company)
    require_action(actor, "accounting.event.read", company=company)

    branch_obj = None
    if branch_uuid is not None:
        branch_obj = Branch.objects.filter(tenant=company, pk=branch_uuid).first()
        if branch_obj is None:
            raise NotFound("Branch not found.")

    selected_investor = None
    if investor_uuid is not None:
        selected_investor = Investor.objects.filter(tenant=company, pk=investor_uuid).first()
        if selected_investor is None:
            raise NotFound("Investor not found.")

    # Capability flags for backend-driven row actions (exact policy.py action codes)
    can_credit_amend = _has_action(actor, "investment.fund.credit.amend", company=company, branch=branch_obj)
    can_credit_correct = _has_action(actor, "investment.fund.credit.correct", company=company, branch=branch_obj)
    can_credit_reverse = _has_action(actor, "investment.fund.credit.reverse", company=company, branch=branch_obj)
    can_overdraft_refill = _has_action(actor, "investment.profit.overdraft_refill", company=company, branch=branch_obj)
    can_purchase_pay = _has_action(actor, "vehicle.purchase.pay", company=company, branch=branch_obj)
    can_purchase_refund = _has_action(actor, "vehicle.purchase.refund", company=company, branch=branch_obj)
    can_purchase_correct = _has_action(actor, "vehicle.purchase.correct", company=company, branch=branch_obj)
    can_purchase_reverse = _has_action(actor, "vehicle.purchase.reverse", company=company, branch=branch_obj)
    can_expense_pay = _has_action(actor, "vehicle.expense.pay", company=company, branch=branch_obj)
    can_expense_refund = _has_action(actor, "vehicle.expense.refund", company=company, branch=branch_obj)
    can_expense_correct = _has_action(actor, "vehicle.expense.correct", company=company, branch=branch_obj)
    can_expense_reverse = _has_action(actor, "vehicle.expense.reverse", company=company, branch=branch_obj)
    can_sale_receipt = _has_action(actor, "vehicle.sale.receipt", company=company, branch=branch_obj)
    can_sale_refund = _has_action(actor, "vehicle.sale.refund", company=company, branch=branch_obj)
    can_sale_correct = _has_action(actor, "vehicle.sale.correct", company=company, branch=branch_obj)
    can_sale_reverse = _has_action(actor, "vehicle.sale.reverse", company=company, branch=branch_obj)

    # 1. Load stock vehicles & attribute effective investor
    purchase_qs = (
        VehiclePurchase.objects.filter(tenant=company, reversal__isnull=True)
        .select_related("vehicle", "vehicle__current_branch", "vehicle__confirmed_sale", "investor", "branch")
        .prefetch_related("corrections", "corrections__investor", "payments", "payments__account", "refunds", "refunds__account")
    )
    purchase_qs = _filter_branch_records(purchase_qs, scope=scope, branch_id=branch_uuid)
    purchases_all = list(purchase_qs)

    expense_qs = (
        VehicleExpense.objects.filter(tenant=company)
        .select_related("vehicle", "vehicle__current_branch", "investor", "branch", "category", "reversal")
        .prefetch_related("corrections", "corrections__investor", "corrections__category", "payments", "payments__account", "refunds", "refunds__account", "stock_movements")
    )
    expense_qs = _filter_branch_records(expense_qs, scope=scope, branch_id=branch_uuid)
    expenses_all = list(expense_qs)

    expenses_by_vehicle: dict = {}
    for exp in expenses_all:
        expenses_by_vehicle.setdefault(exp.vehicle_id, []).append(exp)

    # Determine investor attribution per stock vehicle
    purchase_by_vehicle: dict = {}
    vehicle_investor_map: dict = {}
    vehicle_options_raw: list[dict] = []

    for purchase in purchases_all:
        v = purchase.vehicle
        if not v.is_active:
            continue
        purchase_by_vehicle[v.pk] = purchase
        p_state = _purchase_effective_state(purchase)
        eff_inv = p_state["investor"]
        eff_inv_id = str(p_state["investor_id"]) if p_state["investor_id"] else None
        if eff_inv_id is None:
            for exp in expenses_by_vehicle.get(v.pk, []):
                e_state = _expense_effective_state(exp)
                if not e_state["is_reversed"] and e_state["investor_id"]:
                    eff_inv = e_state["investor"]
                    eff_inv_id = str(e_state["investor_id"])
                    break
        vehicle_investor_map[v.pk] = (eff_inv_id, eff_inv.name if eff_inv else "Company Stock")

        matches_scope = False
        if investor_mode == "all":
            matches_scope = True
        elif investor_mode == "company":
            matches_scope = eff_inv_id is None
        elif investor_uuid is not None:
            matches_scope = eff_inv_id == str(investor_uuid)

        if matches_scope:
            sale = v.confirmed_sale
            status_label = "IN_STOCK"
            if sale is not None:
                status_label = "SOLD" if v.confirmed_sale_id else "ADVANCED"
            vehicle_options_raw.append({
                "id": str(v.pk),
                "registration": v.registration,
                "model": v.model,
                "branch_id": str(v.current_branch_id),
                "branch_name": v.current_branch.name,
                "is_sold": sale is not None,
                "status": status_label,
                "expected_selling_price": (
                    _fmt(v.expected_selling_price) if v.expected_selling_price is not None else None
                ),
                "investor_id": eff_inv_id,
                "investor_name": eff_inv.name if eff_inv else "Company Stock",
            })

    allowed_vehicle_ids = {UUID(item["id"]) for item in vehicle_options_raw}
    selected_vehicle = None
    if vehicle_uuid is not None:
        selected_vehicle = Vehicle.objects.filter(tenant=company, pk=vehicle_uuid, is_active=True).select_related("current_branch").first()
        if selected_vehicle is None:
            raise NotFound("Vehicle not found.")
        if investor_mode != "all" and vehicle_uuid not in allowed_vehicle_ids:
            raise ValidationError({"vehicle_id": "Selected Vehicle does not belong to the selected Investor."})
        target_vehicle_ids = {vehicle_uuid}
    else:
        target_vehicle_ids = allowed_vehicle_ids

    # Build sales map for target vehicles
    sales_qs = (
        VehicleSale.objects.filter(tenant=company, vehicle_id__in=target_vehicle_ids)
        .select_related("vehicle", "vehicle__current_branch", "branch", "reversal")
        .prefetch_related("corrections", "receipts", "receipts__account", "refunds", "refunds__account")
    )
    sales_qs = _filter_branch_records(sales_qs, scope=scope, branch_id=branch_uuid)
    sales_all = list(sales_qs)
    sale_ids = [s.pk for s in sales_all]
    active_sale_by_vehicle = {}

    recovery_map: dict = {}
    refund_debit_map: dict = {}
    if sale_ids:
        for row in (
            VehicleCapitalRecovery.objects.filter(tenant=company, sale_id__in=sale_ids, reversal__isnull=True)
            .values("sale_id")
            .annotate(total=Sum("investor_principal"))
        ):
            recovery_map[row["sale_id"]] = Decimal(row["total"] or "0.00")
        for row in (
            VehiclePrincipalRefundDebit.objects.filter(tenant=company, refund__sale_id__in=sale_ids)
            .values("refund__sale_id")
            .annotate(total=Sum("amount"))
        ):
            refund_debit_map[row["refund__sale_id"]] = Decimal(row["total"] or "0.00")

    for s in sales_all:
        if _sale_reversal(s) is None:
            active_sale_by_vehicle[s.vehicle_id] = s

    # Update accurate SOLD vs ADVANCED status on vehicle options
    for opt in vehicle_options_raw:
        vid = UUID(opt["id"])
        active_sale = active_sale_by_vehicle.get(vid)
        if active_sale is not None:
            st = _sale_totals(active_sale, recovery_map=recovery_map, refund_debit_map=refund_debit_map)
            opt["status"] = "SOLD" if st["receivable"] <= Decimal("0.00") else "ADVANCED"
            opt["sale_price"] = _fmt(st["sale_price"])
            opt["pending_receivable"] = _fmt(st["receivable"])
        else:
            opt["sale_price"] = None
            opt["pending_receivable"] = "0.00"
    vehicle_options_raw.sort(key=lambda item: (item["registration"], item["model"]))

    rows: list[dict] = []
    fund_credited_total = Decimal("0.00")
    fund_returned_total = Decimal("0.00")
    pending_receivable_total = Decimal("0.00")

    # 2. Investor-level Fund & Capital rows (EXCLUDED in Vehicle-only mode)
    if vehicle_uuid is None and investor_mode != "company":
        credits_qs = (
            InvestorFundCredit.objects.filter(tenant=company)
            .select_related("investor", "branch", "reversal", "accounting_source_link__event")
            .prefetch_related(
                "attribution_corrections",
                "attribution_corrections__to_investor",
                "amendments",
                "amendments__new_account",
                "accounting_source_link__event__movements",
                "accounting_source_link__event__movements__account",
            )
        )
        credits_qs = _filter_branch_records(credits_qs, scope=scope, branch_id=branch_uuid)
        credits_list = list(credits_qs)
        credit_ids = [c.pk for c in credits_list]
        allocated_credit_ids = set()
        if credit_ids:
            allocated_credit_ids.update(
                InvestorFundUseAllocation.objects.filter(tenant=company, credit_id__in=credit_ids).values_list("credit_id", flat=True)
            )
            allocated_credit_ids.update(
                InvestorPrincipalReturnAllocation.objects.filter(tenant=company, credit_id__in=credit_ids).values_list("credit_id", flat=True)
            )

        for credit in credits_list:
            c_state = _resolve_credit_state(credit)
            if investor_uuid is not None and c_state["investor_id"] != str(investor_uuid):
                continue
            has_alloc = credit.pk in allocated_credit_ids
            is_rev = c_state["is_reversed"]
            if not is_rev:
                fund_credited_total += c_state["amount"]
            rows.append({
                "id": f"fc-{credit.pk}",
                "effective_at": c_state["effective_at"].isoformat(),
                "category": "fund_capital",
                "category_label": "Fund Credit (Reversed)" if is_rev else "Fund Credit",
                "direction": "inflow",
                "is_non_cash": False,
                "is_commitment_only": False,
                "investor_id": c_state["investor_id"],
                "investor_name": c_state["investor_name"],
                "vehicle_id": None,
                "vehicle_registration": None,
                "vehicle_model": None,
                "branch_id": str(credit.branch_id),
                "branch_name": credit.branch.name,
                "account_label": c_state["account_label"],
                "reference": c_state["reference"],
                "description": "Investor Fund Credit" + (" (Reversed)" if is_rev else ""),
                "inflow": _fmt(c_state["amount"]) if not is_rev else "0.00",
                "outflow": "0.00",
                "source_type": "fund_credit",
                "source_id": str(credit.pk),
                "available_actions": [
                    _action("fund_credit_edit", "Edit", can_credit_amend and not is_rev, "Reversed credit cannot be edited." if is_rev else "Permission required."),
                    _action("fund_credit_correct_investor", "Correct Investor", can_credit_correct and not is_rev, "Reversed credit cannot be corrected." if is_rev else "Permission required."),
                    _action(
                        "fund_credit_reverse",
                        "Cancel",
                        can_credit_reverse and not is_rev and not has_alloc,
                        "Cannot cancel: credit has active allocations." if has_alloc else ("Already reversed." if is_rev else "Permission required."),
                    ),
                ],
                "action_context": {
                    "credit_id": str(credit.pk),
                    "investor_id": c_state["investor_id"],
                    "branch_id": str(credit.branch_id),
                    "account_id": c_state["account_id"],
                    "amount": _fmt(c_state["amount"]),
                    "reference": c_state["reference"],
                    "effective_at": c_state["effective_at"].isoformat(),
                    "is_reversed": is_rev,
                    "has_allocations": has_alloc,
                },
            })

        returns_qs = (
            InvestorPrincipalReturn.objects.filter(tenant=company)
            .select_related("investor", "branch")
        )
        if investor_uuid is not None:
            returns_qs = returns_qs.filter(investor_id=investor_uuid)
        returns_qs = _filter_branch_records(returns_qs, scope=scope, branch_id=branch_uuid)
        for ret in returns_qs:
            fund_returned_total += Decimal(ret.amount)
            rows.append({
                "id": f"pr-{ret.pk}",
                "effective_at": ret.effective_at.isoformat(),
                "category": "fund_capital",
                "category_label": "Principal Return",
                "direction": "outflow",
                "is_non_cash": False,
                "is_commitment_only": False,
                "investor_id": str(ret.investor_id),
                "investor_name": ret.investor.name,
                "vehicle_id": None,
                "vehicle_registration": None,
                "vehicle_model": None,
                "branch_id": str(ret.branch_id),
                "branch_name": ret.branch.name,
                "account_label": "—",
                "reference": ret.reference or "—",
                "description": "Investor Principal Return",
                "inflow": "0.00",
                "outflow": _fmt(ret.amount),
                "source_type": "principal_return",
                "source_id": str(ret.pk),
                "available_actions": [],
                "action_context": {},
            })

        refills_qs = (
            InvestorProfitOverdraftRefill.objects.filter(tenant=company)
            .select_related("investor", "sale__vehicle", "sale__vehicle__current_branch")
        )
        if investor_uuid is not None:
            refills_qs = refills_qs.filter(investor_id=investor_uuid)
        for ref in refills_qs:
            v = ref.sale.vehicle
            rows.append({
                "id": f"od-{ref.pk}",
                "effective_at": ref.effective_at.isoformat(),
                "category": "fund_capital",
                "category_label": "Overdraft Refill (Non-Cash)",
                "direction": "inflow",
                "is_non_cash": True,
                "is_commitment_only": False,
                "investor_id": str(ref.investor_id),
                "investor_name": ref.investor.name,
                "vehicle_id": str(v.pk),
                "vehicle_registration": v.registration,
                "vehicle_model": v.model,
                "branch_id": str(v.current_branch_id),
                "branch_name": v.current_branch.name,
                "account_label": "Non-cash Profit Refill",
                "reference": v.registration,
                "description": ref.reason or "Profit applied to Investor Fund overdraft",
                "inflow": _fmt(ref.amount),
                "outflow": "0.00",
                "source_type": "overdraft_refill",
                "source_id": str(ref.pk),
                "available_actions": [
                    _action("open_workspace", "Workspace", True),
                ],
                "action_context": {"vehicle_id": str(v.pk)},
            })

        interim_qs = (
            InvestorInterimPayment.objects.filter(tenant=company)
            .select_related("investor", "branch", "account")
            .prefetch_related("reversal")
        )
        if investor_uuid is not None:
            interim_qs = interim_qs.filter(investor_id=investor_uuid)
        interim_qs = _filter_branch_records(interim_qs, scope=scope, branch_id=branch_uuid)
        for pay in interim_qs:
            try:
                rev = pay.reversal
            except (ObjectDoesNotExist, AttributeError):
                rev = None
            rows.append({
                "id": f"ip-{pay.pk}",
                "effective_at": pay.effective_at.isoformat(),
                "category": "profit_interim",
                "category_label": "Interim Payout (Reversed)" if rev else "Interim Payout",
                "direction": "outflow",
                "is_non_cash": False,
                "is_commitment_only": False,
                "investor_id": str(pay.investor_id),
                "investor_name": pay.investor.name,
                "vehicle_id": None,
                "vehicle_registration": None,
                "vehicle_model": None,
                "branch_id": str(pay.branch_id),
                "branch_name": pay.branch.name,
                "account_label": pay.account.label if pay.account else "—",
                "reference": pay.source_reference or "—",
                "description": pay.description or f"Monthly interim ({pay.period_month.strftime('%Y-%m')})",
                "inflow": "0.00",
                "outflow": _fmt(pay.amount),
                "source_type": "interim_payment",
                "source_id": str(pay.pk),
                "available_actions": [],
                "action_context": {},
            })

    # 3. Vehicle Purchases (Payments, Refunds, Unpaid Purchase Commitment)
    for purchase in purchases_all:
        if purchase.vehicle_id not in target_vehicle_ids:
            continue
        v = purchase.vehicle
        p_state = _purchase_effective_state(purchase)
        inv_id, inv_name = vehicle_investor_map.get(v.pk, (None, "Company Stock"))
        has_sale = v.pk in active_sale_by_vehicle
        payments = list(purchase.payments.all())
        refunds = list(purchase.refunds.all())
        with localcontext() as ctx:
            ctx.prec = 80
            seller_paid = sum((Decimal(p.amount) for p in payments), Decimal("0.00"))
            seller_refunded = sum((Decimal(r.amount) for r in refunds), Decimal("0.00"))
            net_paid = seller_paid - seller_refunded
            seller_payable = max(Decimal("0.00"), Decimal(p_state["purchase_cost"]) - net_paid)

        purchase_actions = [
            _action("purchase_pay", "Pay", can_purchase_pay and seller_payable > 0, "No seller payable remaining." if seller_payable <= 0 else "Permission required."),
            _action("purchase_refund", "Refund", can_purchase_refund and net_paid > 0, "No paid amount to refund." if net_paid <= 0 else "Permission required."),
            _action("purchase_correct", "Correct", can_purchase_correct, "Permission required."),
            _action("purchase_reverse", "Reverse", can_purchase_reverse and not has_sale, "Cannot reverse a sold vehicle purchase." if has_sale else "Permission required."),
            _action("open_workspace", "Workspace", True),
        ]
        purchase_ctx = {
            "purchase_id": str(purchase.pk),
            "vehicle_id": str(v.pk),
            "purchase_cost": _fmt(p_state["purchase_cost"]),
            "seller_name": p_state["seller_name"],
            "seller_phone": p_state["seller_phone"] or "",
            "investor_id": str(p_state["investor_id"]) if p_state["investor_id"] else "",
            "investor_fund_amount": _fmt(p_state["investor_fund_amount"]),
            "running_capital_amount": _fmt(p_state["running_capital_amount"]),
            "purchased_at": p_state["purchased_at"].isoformat() if p_state["purchased_at"] else None,
            "seller_paid": _fmt(net_paid),
            "seller_payable": _fmt(seller_payable),
        }

        for pay in payments:
            rows.append({
                "id": f"pp-{pay.pk}",
                "effective_at": pay.effective_at.isoformat(),
                "category": "purchase",
                "category_label": "Purchase Payment",
                "direction": "outflow",
                "is_non_cash": False,
                "is_commitment_only": False,
                "investor_id": inv_id,
                "investor_name": inv_name,
                "vehicle_id": str(v.pk),
                "vehicle_registration": v.registration,
                "vehicle_model": v.model,
                "branch_id": str(purchase.branch_id),
                "branch_name": purchase.branch.name,
                "account_label": pay.account.label if pay.account else "—",
                "reference": pay.reference or v.registration,
                "description": f"Seller payment · {p_state['seller_name']}",
                "inflow": "0.00",
                "outflow": _fmt(pay.amount),
                "source_type": "purchase",
                "source_id": str(purchase.pk),
                "available_actions": purchase_actions,
                "action_context": purchase_ctx,
            })

        if not payments:
            rows.append({
                "id": f"pu-{purchase.pk}",
                "effective_at": (p_state["purchased_at"] or purchase.created_at).isoformat(),
                "category": "purchase",
                "category_label": "Purchase (Unpaid)",
                "direction": "outflow",
                "is_non_cash": False,
                "is_commitment_only": True,
                "investor_id": inv_id,
                "investor_name": inv_name,
                "vehicle_id": str(v.pk),
                "vehicle_registration": v.registration,
                "vehicle_model": v.model,
                "branch_id": str(purchase.branch_id),
                "branch_name": purchase.branch.name,
                "account_label": "Payable",
                "reference": v.registration,
                "description": f"Purchase · {p_state['seller_name']} (Cost {_fmt(p_state['purchase_cost'])})",
                "inflow": "0.00",
                "outflow": _fmt(p_state["purchase_cost"]),
                "source_type": "purchase",
                "source_id": str(purchase.pk),
                "available_actions": purchase_actions,
                "action_context": purchase_ctx,
            })

        for ref in refunds:
            rows.append({
                "id": f"prf-{ref.pk}",
                "effective_at": ref.effective_at.isoformat(),
                "category": "refund_reversal",
                "category_label": "Purchase Refund",
                "direction": "inflow",
                "is_non_cash": False,
                "is_commitment_only": False,
                "investor_id": inv_id,
                "investor_name": inv_name,
                "vehicle_id": str(v.pk),
                "vehicle_registration": v.registration,
                "vehicle_model": v.model,
                "branch_id": str(purchase.branch_id),
                "branch_name": purchase.branch.name,
                "account_label": ref.account.label if ref.account else "—",
                "reference": v.registration,
                "description": f"Seller refund received · {p_state['seller_name']}",
                "inflow": _fmt(ref.amount),
                "outflow": "0.00",
                "source_type": "purchase",
                "source_id": str(purchase.pk),
                "available_actions": purchase_actions,
                "action_context": purchase_ctx,
            })

    # 4. Vehicle Expenses (Payments, Refunds, Unpaid Expense)
    for exp in expenses_all:
        if exp.vehicle_id not in target_vehicle_ids:
            continue
        v = exp.vehicle
        e_state = _expense_effective_state(exp)
        paid_amt, refunded_amt, net_paid, payable = _expense_totals(exp)
        is_rev = e_state["is_reversed"]
        inv_id, inv_name = vehicle_investor_map.get(v.pk, (None, "Company Stock"))
        if e_state["investor_id"]:
            inv_id = str(e_state["investor_id"])
            inv_name = e_state["investor"].name if e_state["investor"] else inv_name
        cat_name = e_state["category"].label if e_state["category"] else "Vehicle Expense"

        exp_actions = [
            _action("expense_pay", "Pay", can_expense_pay and not is_rev and payable > 0, "Already paid or reversed." if (is_rev or payable <= 0) else "Permission required."),
            _action("expense_refund", "Refund", can_expense_refund and not is_rev and net_paid > 0, "No paid amount to refund." if (is_rev or net_paid <= 0) else "Permission required."),
            _action("expense_correct", "Correct", can_expense_correct and not is_rev, "Reversed expense cannot be corrected." if is_rev else "Permission required."),
            _action("expense_reverse", "Delete", can_expense_reverse and not is_rev, "Already reversed." if is_rev else "Permission required."),
            _action("open_workspace", "Workspace", True),
        ]
        exp_ctx = {
            "expense_id": str(exp.pk),
            "vehicle_id": str(v.pk),
            "amount": _fmt(e_state["amount"]),
            "description": e_state["description"] or cat_name,
            "category_id": str(e_state["category_id"]) if e_state["category_id"] else "",
            "net_paid": _fmt(net_paid),
            "payable": _fmt(payable),
            "investor_id": str(e_state["investor_id"]) if e_state["investor_id"] else "",
            "company_only": bool(getattr(exp, "is_post_settlement", False) or (not e_state["investor_id"])),
            "effective_at": e_state["effective_at"].isoformat() if e_state["effective_at"] else None,
        }

        exp_payments = list(exp.payments.all())
        for pay in exp_payments:
            rows.append({
                "id": f"ep-{pay.pk}",
                "effective_at": pay.effective_at.isoformat(),
                "category": "expense",
                "category_label": f"{cat_name} (Reversed)" if is_rev else cat_name,
                "direction": "outflow",
                "is_non_cash": False,
                "is_commitment_only": False,
                "investor_id": inv_id,
                "investor_name": inv_name,
                "vehicle_id": str(v.pk),
                "vehicle_registration": v.registration,
                "vehicle_model": v.model,
                "branch_id": str(exp.branch_id),
                "branch_name": exp.branch.name,
                "account_label": pay.account.label if pay.account else "—",
                "reference": pay.reference or v.registration,
                "description": e_state["description"] or cat_name,
                "inflow": "0.00",
                "outflow": _fmt(pay.amount),
                "source_type": "expense",
                "source_id": str(exp.pk),
                "available_actions": exp_actions,
                "action_context": exp_ctx,
            })

        if not exp_payments and not is_rev:
            rows.append({
                "id": f"eu-{exp.pk}",
                "effective_at": (e_state["effective_at"] or exp.created_at).isoformat(),
                "category": "expense",
                "category_label": f"{cat_name} (Unpaid)",
                "direction": "outflow",
                "is_non_cash": False,
                "is_commitment_only": True,
                "investor_id": inv_id,
                "investor_name": inv_name,
                "vehicle_id": str(v.pk),
                "vehicle_registration": v.registration,
                "vehicle_model": v.model,
                "branch_id": str(exp.branch_id),
                "branch_name": exp.branch.name,
                "account_label": "Payable",
                "reference": v.registration,
                "description": e_state["description"] or cat_name,
                "inflow": "0.00",
                "outflow": _fmt(e_state["amount"]),
                "source_type": "expense",
                "source_id": str(exp.pk),
                "available_actions": exp_actions,
                "action_context": exp_ctx,
            })

        for ref in exp.refunds.all():
            rows.append({
                "id": f"er-{ref.pk}",
                "effective_at": ref.effective_at.isoformat(),
                "category": "refund_reversal",
                "category_label": "Expense Refund",
                "direction": "inflow",
                "is_non_cash": False,
                "is_commitment_only": False,
                "investor_id": inv_id,
                "investor_name": inv_name,
                "vehicle_id": str(v.pk),
                "vehicle_registration": v.registration,
                "vehicle_model": v.model,
                "branch_id": str(exp.branch_id),
                "branch_name": exp.branch.name,
                "account_label": ref.account.label if ref.account else "—",
                "reference": v.registration,
                "description": f"Refund · {e_state['description'] or cat_name}",
                "inflow": _fmt(ref.amount),
                "outflow": "0.00",
                "source_type": "expense",
                "source_id": str(exp.pk),
                "available_actions": exp_actions,
                "action_context": exp_ctx,
            })

    # 5. Vehicle Sales (Receipts, Refunds, Unpaid Sale Agreement)
    for sale in sales_all:
        v = sale.vehicle
        st = _sale_totals(sale, recovery_map=recovery_map, refund_debit_map=refund_debit_map)
        s_state = st["state"]
        is_rev = st["is_reversed"]
        inv_id, inv_name = vehicle_investor_map.get(v.pk, (None, "Company Stock"))
        if not is_rev:
            pending_receivable_total += st["receivable"]

        sale_actions = [
            _action("sale_receipt", "Add Receipt", can_sale_receipt and not is_rev and st["receivable"] > 0, "Fully paid or reversed." if (is_rev or st["receivable"] <= 0) else "Permission required."),
            _action("sale_refund", "Buyer Refund", can_sale_refund and not is_rev and st["refund_payable"] > 0, "No refund payable." if (is_rev or st["refund_payable"] <= 0) else "Permission required."),
            _action("sale_correct", "Correct Sale", can_sale_correct and not is_rev, "Reversed sale cannot be corrected." if is_rev else "Permission required."),
            _action("sale_reverse", "Return to Unsold", can_sale_reverse and not is_rev, "Already reversed." if is_rev else "Permission required."),
            _action("open_workspace", "Workspace", True),
        ]
        sale_ctx = {
            "sale_id": str(sale.pk),
            "vehicle_id": str(v.pk),
            "sale_price": _fmt(st["sale_price"]),
            "buyer_name": s_state["buyer_name"] or "",
            "buyer_phone": s_state["buyer_phone"] or "",
            "sold_at": s_state["sold_at"].isoformat() if s_state["sold_at"] else None,
            "is_handed_over": bool(s_state["is_handed_over"]),
            "handover_at": s_state["handover_at"].isoformat() if s_state["handover_at"] else None,
            "net_received": _fmt(st["net_received"]),
            "receivable": _fmt(st["receivable"]),
            "refund_payable": _fmt(st["refund_payable"]),
            "recovered_investor_principal": _fmt(st["recovered_investor_principal"]),
            "investor_funded": bool(inv_id is not None),
        }

        for rcpt in st["receipts"]:
            rows.append({
                "id": f"sr-{rcpt.pk}",
                "effective_at": rcpt.effective_at.isoformat(),
                "category": "sale_receipt",
                "category_label": "Buyer Receipt (Reversed)" if is_rev else "Buyer Receipt",
                "direction": "inflow",
                "is_non_cash": False,
                "is_commitment_only": False,
                "investor_id": inv_id,
                "investor_name": inv_name,
                "vehicle_id": str(v.pk),
                "vehicle_registration": v.registration,
                "vehicle_model": v.model,
                "branch_id": str(sale.branch_id),
                "branch_name": sale.branch.name,
                "account_label": rcpt.account.label if rcpt.account else "—",
                "reference": rcpt.reference or v.registration,
                "description": f"Buyer payment · {s_state['buyer_name']}",
                "inflow": _fmt(rcpt.amount),
                "outflow": "0.00",
                "source_type": "sale",
                "source_id": str(sale.pk),
                "available_actions": sale_actions,
                "action_context": sale_ctx,
            })

        if not st["receipts"] and not is_rev:
            rows.append({
                "id": f"su-{sale.pk}",
                "effective_at": (s_state["sold_at"] or sale.created_at).isoformat(),
                "category": "sale_receipt",
                "category_label": "Sale (Unpaid)",
                "direction": "inflow",
                "is_non_cash": False,
                "is_commitment_only": True,
                "investor_id": inv_id,
                "investor_name": inv_name,
                "vehicle_id": str(v.pk),
                "vehicle_registration": v.registration,
                "vehicle_model": v.model,
                "branch_id": str(sale.branch_id),
                "branch_name": sale.branch.name,
                "account_label": "Receivable",
                "reference": v.registration,
                "description": f"Sale · {s_state['buyer_name']} (Price {_fmt(st['sale_price'])})",
                "inflow": _fmt(st["sale_price"]),
                "outflow": "0.00",
                "source_type": "sale",
                "source_id": str(sale.pk),
                "available_actions": sale_actions,
                "action_context": sale_ctx,
            })

        for ref in st["refunds"]:
            rows.append({
                "id": f"sf-{ref.pk}",
                "effective_at": ref.effective_at.isoformat(),
                "category": "refund_reversal",
                "category_label": "Buyer Refund",
                "direction": "outflow",
                "is_non_cash": False,
                "is_commitment_only": False,
                "investor_id": inv_id,
                "investor_name": inv_name,
                "vehicle_id": str(v.pk),
                "vehicle_registration": v.registration,
                "vehicle_model": v.model,
                "branch_id": str(sale.branch_id),
                "branch_name": sale.branch.name,
                "account_label": ref.account.label if ref.account else "—",
                "reference": v.registration,
                "description": f"Buyer refund · {s_state['buyer_name']}",
                "inflow": "0.00",
                "outflow": _fmt(ref.amount),
                "source_type": "sale",
                "source_id": str(sale.pk),
                "available_actions": sale_actions,
                "action_context": sale_ctx,
            })

    # 6. Vehicle Profit Payments
    profit_qs = (
        InvestorVehicleProfitPayment.objects.filter(
            tenant=company,
            result_confirmation__vehicle_id__in=target_vehicle_ids,
        )
        .select_related("investor", "branch", "account", "result_confirmation__vehicle")
    )
    if investor_uuid is not None:
        profit_qs = profit_qs.filter(investor_id=investor_uuid)
    profit_qs = _filter_branch_records(profit_qs, scope=scope, branch_id=branch_uuid)
    for pay in profit_qs:
        v = pay.result_confirmation.vehicle
        rows.append({
            "id": f"vp-{pay.pk}",
            "effective_at": pay.effective_at.isoformat(),
            "category": "profit_interim",
            "category_label": "Vehicle Profit Payout",
            "direction": "outflow",
            "is_non_cash": False,
            "is_commitment_only": False,
            "investor_id": str(pay.investor_id),
            "investor_name": pay.investor.name,
            "vehicle_id": str(v.pk),
            "vehicle_registration": v.registration,
            "vehicle_model": v.model,
            "branch_id": str(pay.branch_id),
            "branch_name": pay.branch.name,
            "account_label": pay.account.label if pay.account else "—",
            "reference": pay.source_reference or v.registration,
            "description": pay.description or f"Investor profit paid · {v.registration}",
            "inflow": "0.00",
            "outflow": _fmt(pay.amount),
            "source_type": "vehicle_profit_payment",
            "source_id": str(pay.pk),
            "available_actions": [
                _action("open_workspace", "Workspace", True),
            ],
            "action_context": {"vehicle_id": str(v.pk)},
        })

    # 7. Overdraft Refill eligibility when a single Investor is selected
    available_fund = None
    overdraft_refill = {"available": False, "overdraft_amount": "0.00", "eligible_results": []}
    if investor_uuid is not None:
        credits_pos = with_fund_credit_available(
            with_effective_fund_credit_state(
                exclude_reversed_fund_credits(
                    InvestorFundCredit.objects.filter(tenant=company)
                )
            )
        ).filter(current_investor_id=investor_uuid)
        credits_pos = _filter_branch_records(credits_pos, scope=scope, branch_id=branch_uuid)
        avail_sum = credits_pos.aggregate(total=Sum("fund_available"))["total"] or Decimal("0.00")
        available_fund = Decimal(avail_sum)
        if available_fund < Decimal("0.00"):
            confirmations = (
                VehicleResultConfirmation.objects.filter(
                    tenant=company,
                    investor_id=investor_uuid,
                )
                .select_related("vehicle")
                .prefetch_related("profit_payments", "overdraft_refills")
                .order_by("vehicle_id", "-version", "-id")
            )
            latest_by_vehicle = {}
            for conf in confirmations:
                if conf.vehicle_id not in latest_by_vehicle:
                    latest_by_vehicle[conf.vehicle_id] = conf
            eligible = []
            for conf in latest_by_vehicle.values():
                if conf.result_kind != VehicleResultConfirmation.ResultKind.PROFIT:
                    continue
                paid_profit = sum((Decimal(p.amount) for p in conf.profit_payments.all()), Decimal("0.00"))
                refilled_profit = sum((Decimal(r.amount) for r in conf.overdraft_refills.all()), Decimal("0.00"))
                remaining = Decimal(conf.investor_share_amount) - paid_profit - refilled_profit
                if remaining > Decimal("0.00"):
                    eligible.append({
                        "result_id": str(conf.pk),
                        "vehicle_id": str(conf.vehicle_id),
                        "registration": conf.vehicle.registration,
                        "remaining_profit": _fmt(remaining),
                    })
            if eligible and can_overdraft_refill:
                overdraft_refill = {
                    "available": True,
                    "overdraft_amount": _fmt(abs(available_fund)),
                    "eligible_results": eligible,
                }

    # 8. Apply filters & sort newest-first
    search_term = (search or "").strip().lower()
    filtered: list[dict] = []
    for row in rows:
        dt = datetime.fromisoformat(row["effective_at"])
        if timezone.is_naive(dt):
            dt = timezone.make_aware(dt, LOCAL_TZ)
        if starts_at and dt < starts_at:
            continue
        if ends_at and dt > ends_at:
            continue
        if direction != "all" and row["direction"] != direction:
            continue
        if category != "all" and row["category"] != category:
            continue
        if search_term:
            hay = " ".join([
                row.get("vehicle_registration") or "",
                row.get("vehicle_model") or "",
                row.get("investor_name") or "",
                row.get("description") or "",
                row.get("reference") or "",
                row.get("category_label") or "",
                row.get("account_label") or "",
            ]).lower()
            if search_term not in hay:
                continue
        filtered.append(row)

    filtered.sort(key=lambda r: (r["effective_at"], r["id"]), reverse=True)

    # 9. Compute summary KPIs strictly over cash rows (excluding commitment-only placeholders)
    with localcontext() as ctx:
        ctx.prec = 80
        total_inflow = sum(
            (Decimal(r["inflow"]) for r in filtered if not r["is_commitment_only"] and not r["is_non_cash"]),
            Decimal("0.00"),
        )
        total_outflow = sum(
            (Decimal(r["outflow"]) for r in filtered if not r["is_commitment_only"] and not r["is_non_cash"]),
            Decimal("0.00"),
        )
        net_flow = total_inflow - total_outflow

    total_count = len(filtered)
    if export:
        page_rows = filtered[:500]
        total_pages = 1
        current_page = 1
    else:
        total_pages = max(1, (total_count + page_size - 1) // page_size)
        current_page = min(page, total_pages)
        start_idx = (current_page - 1) * page_size
        page_rows = filtered[start_idx : start_idx + page_size]

    asking_price = None
    if selected_vehicle is not None and selected_vehicle.confirmed_sale_id is None and selected_vehicle.expected_selling_price is not None:
        asking_price = _fmt(selected_vehicle.expected_selling_price)

    return {
        "scope": {
            "mode": "vehicle" if selected_vehicle is not None else investor_mode,
            "investor_id": str(investor_uuid) if investor_uuid else (investor_mode if investor_mode == "company" else "all"),
            "investor_name": selected_investor.name if selected_investor else ("Company Stock" if investor_mode == "company" else "All Investors"),
            "vehicle_id": str(selected_vehicle.pk) if selected_vehicle else None,
            "vehicle_registration": selected_vehicle.registration if selected_vehicle else None,
            "vehicle_model": selected_vehicle.model if selected_vehicle else None,
            "branch_id": str(branch_uuid) if branch_uuid else None,
        },
        "summary": {
            "total_inflow": _fmt(total_inflow),
            "total_outflow": _fmt(total_outflow),
            "net_flow": _fmt(net_flow),
            "entry_count": total_count,
            "fund_credited": _fmt(fund_credited_total),
            "fund_returned": _fmt(fund_returned_total),
            "available_fund": _fmt(available_fund) if available_fund is not None else None,
            "vehicle_count": len(vehicle_options_raw),
            "pending_receivable": _fmt(pending_receivable_total),
            "asking_price": asking_price,
        },
        "overdraft_refill": overdraft_refill,
        "vehicles": vehicle_options_raw,
        "count": total_count,
        "page": current_page,
        "page_size": page_size,
        "total_pages": total_pages,
        "results": page_rows,
    }
