from contextlib import contextmanager
import hashlib
import itertools
import json
from datetime import date, datetime, time
from decimal import Decimal, ROUND_HALF_UP, localcontext
from zoneinfo import ZoneInfo

from django.core.exceptions import ObjectDoesNotExist
from django.core.paginator import EmptyPage, Paginator
from django.db import IntegrityError, transaction
from django.db.models import (
    BooleanField,
    Case,
    CharField,
    Count,
    DecimalField,
    Exists,
    ExpressionWrapper,
    F,
    OuterRef,
    Q,
    Subquery,
    Sum,
    UUIDField,
    Value,
    When,
)
from django.db.models.functions import Coalesce, Greatest
from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError

VEHICLE_FINANCIAL_TIME_ZONE = ZoneInfo("Asia/Kolkata")

from apps.accounts.audit import record_event
from apps.accounts.policy import require_action
from apps.common.business_scope import business_scope
from apps.common.domain_mutations import (
    DomainConflict,
    DomainMutationResult,
    execute_domain_mutation,
)
from apps.accounting.models import (
    AccountMovement,
    AccountingApplication,
    AccountingAccount,
    AccountingCategory,
    AccountingEvent,
    AccountingSourceLink,
)
from apps.accounting.services import _event_row, event_data, record_vehicle_expense_payment_reversal
from apps.investment.models import (
    Investor,
    InvestorFundCredit,
    InvestorFundUse,
    InvestorFundUseAllocation,
    InvestorFundUseAdjustment,
    InvestorProfitShareAgreement,
    InvestorPrincipalReturnAllocation,
)
from apps.investment.selectors import (
    exclude_reversed_fund_credits,
    with_effective_fund_credit_state,
    with_fund_credit_available,
)
from apps.tenants.models import Branch, CompanyModuleCode, Tenant
from apps.vehicles.models import (
    Vehicle,
    VehicleBranchMovement,
    VehicleIdempotencyRecord,
    VehicleInvestorResponsibility,
    VehiclePurchase,
    VehiclePurchaseCorrection,
    VehiclePurchasePayment,
    VehiclePurchaseRefund,
    VehiclePurchaseReversal,
    VehicleSale,
    VehicleSaleCorrection,
    VehicleSaleHandover,
    VehicleSaleReceipt,
    VehicleSaleRefund,
    VehicleSaleReversal,
    VehiclePaymentAccountPreference,
    VehicleExpense,
    VehicleExpenseCorrection,
    VehicleExpensePayment,
    VehicleExpenseRefund,
    VehicleExpenseReversal,
    normalize_registration,
)


_UNSET = object()


def _money(value):
    raw = Decimal(value)
    with localcontext() as context:
        context.prec = max(80, len(raw.as_tuple().digits) + abs(raw.as_tuple().exponent) + 4)
        return raw.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _money_diff(initial, *deductions):
    with localcontext() as context:
        context.prec = 80
        result = Decimal(initial)
        for item in deductions:
            result -= Decimal(item)
        return result


def _money_sum(*values):
    with localcontext() as context:
        context.prec = 80
        total = Decimal("0.00")
        for item in values:
            total += Decimal(item)
        return total


def _purchase_source_values(purchase):
    correction = purchase.corrections.order_by("-version", "-id").first()
    return (
        correction.purchase_cost if correction else purchase.purchase_cost,
        correction.investor_fund_amount if correction else purchase.investor_fund_amount,
        correction.running_capital_amount if correction else purchase.running_capital_amount,
    )


def _purchase_effective_state(purchase):
    cache = getattr(purchase, "_prefetched_objects_cache", {})
    if "corrections" in cache:
        corrections = sorted(
            cache["corrections"],
            key=lambda row: (row.version, str(row.pk)),
            reverse=True,
        )
    else:
        correction_qs = getattr(purchase, "corrections", None)
        if correction_qs is None:
            corrections = []
        elif hasattr(correction_qs, "select_related"):
            corrections = list(
                correction_qs.select_related("investor", "investor_share_agreement").order_by("-version", "-id")
            )
        elif hasattr(correction_qs, "order_by"):
            corrections = list(correction_qs.order_by("-version", "-id"))
        elif hasattr(correction_qs, "all"):
            corrections = list(correction_qs.all())
        elif hasattr(correction_qs, "__iter__"):
            corrections = list(correction_qs)
        else:
            corrections = []
    latest = corrections[0] if corrections else None
    investor_override = next(
        (row for row in corrections if getattr(row, "has_investor_override", False)),
        None,
    )
    agreement_override = next(
        (
            row
            for row in corrections
            if getattr(row, "has_investor_override", False)
            or getattr(row, "investor_share_agreement_id", None) is not None
            or getattr(row, "investor_share_percentage_snapshot", None) is not None
        ),
        None,
    )
    seller_name_row = next((row for row in corrections if getattr(row, "seller_name", None) is not None), None)
    seller_phone_row = next((row for row in corrections if getattr(row, "seller_phone", None) is not None), None)
    purchased_at_row = next((row for row in corrections if getattr(row, "purchased_at", None) is not None), None)
    discount_row = next((row for row in corrections if getattr(row, "discount_amount", None) is not None), None)
    discount_reason_row = next((row for row in corrections if getattr(row, "discount_reason", None) is not None), None)
    return {
        "purchase_cost": latest.purchase_cost if latest else purchase.purchase_cost,
        "discount_amount": discount_row.discount_amount if discount_row else (getattr(purchase, "discount_amount", None) or Decimal("0.00")),
        "discount_reason": discount_reason_row.discount_reason if discount_reason_row else (getattr(purchase, "discount_reason", None) or ""),
        "investor_fund_amount": latest.investor_fund_amount if latest else purchase.investor_fund_amount,
        "running_capital_amount": latest.running_capital_amount if latest else purchase.running_capital_amount,
        "investor": getattr(investor_override, "investor", None) if investor_override else getattr(purchase, "investor", None),
        "investor_id": investor_override.investor_id if investor_override else purchase.investor_id,
        "investor_share_agreement_id": (
            agreement_override.investor_share_agreement_id
            if agreement_override
            else getattr(purchase, "investor_share_agreement_id", None)
        ),
        "investor_share_percentage_snapshot": (
            agreement_override.investor_share_percentage_snapshot
            if agreement_override
            else getattr(purchase, "investor_share_percentage_snapshot", None)
        ),
        "seller_name": seller_name_row.seller_name if seller_name_row else getattr(purchase, "seller_name", ""),
        "seller_phone": seller_phone_row.seller_phone if seller_phone_row else getattr(purchase, "seller_phone", ""),
        "purchased_at": purchased_at_row.purchased_at if purchased_at_row else getattr(purchase, "purchased_at", None),
        "correction": latest,
    }


def _validate_purchase_funding_limits(*, purchase_cost, investor_fund_amount, running_capital_amount, net_paid):
    if investor_fund_amount < 0 or running_capital_amount < 0:
        raise ValidationError("Funding allocations cannot be negative.")
    funded_total = _money_sum(investor_fund_amount, running_capital_amount)
    if funded_total > purchase_cost:
        raise ValidationError({"funding": "Investor Fund and Company Running Capital cannot exceed the Purchase cost."})
    if net_paid > funded_total:
        raise ValidationError({"funding": "Paid amount requires explicit Investor Fund or Company Running Capital allocation."})
    return funded_total


def _purchase_payable(purchase, *, paid=None, refunded=None):
    if paid is None:
        paid = purchase.payments.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    if refunded is None:
        refunded = purchase.refunds.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    current_cost = _purchase_source_values(purchase)[0]
    with localcontext() as context:
        context.prec = 80
        return max(Decimal("0.00"), Decimal(current_cost) - Decimal(paid) + Decimal(refunded))


def _vehicle_investor_ids(*, company, vehicle):
    ids = set()
    purchase = (
        VehiclePurchase.objects.filter(tenant=company, vehicle=vehicle, reversal__isnull=True)
        .select_related("investor", "investor_share_agreement")
        .prefetch_related("corrections", "corrections__investor", "corrections__investor_share_agreement")
        .first()
    )
    if purchase is not None:
        effective_investor_id = _purchase_effective_state(purchase)["investor_id"]
        if effective_investor_id is not None:
            ids.add(effective_investor_id)
    from apps.inventory.models import StockMovement

    returned_expense_qs = StockMovement.objects.filter(
        vehicle_expense_id=OuterRef("pk"),
        movement_type=StockMovement.MovementType.RETURN_IN,
    )
    active_expenses = list(
        VehicleExpense.objects.filter(
            tenant=company, vehicle=vehicle, reversal__isnull=True,
        ).filter(~Exists(returned_expense_qs)).prefetch_related("corrections")
    )
    for exp in active_expenses:
        eff_inv_id = _expense_effective_state(exp)["investor_id"]
        if eff_inv_id is not None:
            ids.add(eff_inv_id)
    return ids


def _vehicle_has_active_investor_responsibility(*, company, vehicle):
    resp = (
        VehicleInvestorResponsibility.objects.filter(tenant=company, vehicle=vehicle)
        .exclude(status=VehicleInvestorResponsibility.Status.SUPERSEDED)
        .first()
    )
    if resp is not None:
        return resp.status == VehicleInvestorResponsibility.Status.ACTIVE
    return bool(_vehicle_investor_ids(company=company, vehicle=vehicle))


def _ensure_vehicle_investor_responsibility(*, company, vehicle, investor, actor, revision, started_at):
    if investor is None:
        return None
    existing = (
        VehicleInvestorResponsibility.objects.select_for_update()
        .filter(tenant=company, vehicle=vehicle)
        .exclude(status=VehicleInvestorResponsibility.Status.SUPERSEDED)
        .first()
    )
    if existing is not None:
        if existing.status == VehicleInvestorResponsibility.Status.ENDED:
            raise DomainConflict(
                "Investor responsibility for this Vehicle has already ended.",
                code="INVESTOR_RESPONSIBILITY_ENDED",
            )
        if existing.investor_id != investor.pk:
            raise DomainConflict(
                "A Stock Vehicle may use Investor Fund from only one Investor.",
                code="VEHICLE_INVESTOR_MISMATCH",
            )
        return existing
    return VehicleInvestorResponsibility.objects.create(
        tenant=company,
        vehicle=vehicle,
        investor=investor,
        status=VehicleInvestorResponsibility.Status.ACTIVE,
        started_at=started_at,
        started_by=actor,
        vehicle_module_revision=revision,
    )


def _vehicle_investor_responsibility_data(*, company, vehicle):
    resp = (
        VehicleInvestorResponsibility.objects.filter(tenant=company, vehicle=vehicle)
        .exclude(status=VehicleInvestorResponsibility.Status.SUPERSEDED)
        .select_related("investor")
        .first()
    )
    if resp is not None:
        return {
            "status": resp.status,
            "investor_id": str(resp.investor_id),
            "investor_name": resp.investor.name,
            "started_at": resp.started_at.isoformat(),
            "ended_at": resp.ended_at.isoformat() if resp.ended_at else None,
            "ended_by_id": str(resp.ended_by_id) if resp.ended_by_id else None,
            "end_reason": resp.end_reason or None,
        }
    investor_ids = _vehicle_investor_ids(company=company, vehicle=vehicle)
    if not investor_ids:
        return {
            "status": "NONE",
            "investor_id": None,
            "investor_name": None,
            "started_at": None,
            "ended_at": None,
            "ended_by_id": None,
            "end_reason": None,
        }
    investor = Investor.objects.filter(tenant=company, pk=next(iter(investor_ids))).first()
    return {
        "status": "ACTIVE",
        "investor_id": str(investor.pk) if investor else None,
        "investor_name": investor.name if investor else None,
        "started_at": None,
        "ended_at": None,
        "ended_by_id": None,
        "end_reason": None,
    }


def _ensure_expense_garage_job_open(expense, *, allow_completed_override=False, locked_actor=None, company=None):
    from apps.garage.models import GarageJob, GarageStockCostLink

    link = GarageStockCostLink.objects.select_related("job").filter(expense=expense).first()
    if link is not None and link.job.status == GarageJob.Status.COMPLETED:
        if allow_completed_override and locked_actor is not None and company is not None:
            require_action(locked_actor, "garage.job.post_completion_correction", company=company)
            return link.job
        raise DomainConflict(
            "Reopen the linked Garage Job before modifying its Stock cost.",
            code="GARAGE_JOB_COMPLETED",
        )
    return None


def _is_expense_stock_returned(expense):
    if not getattr(expense, "inventory_product_id", None):
        return False
    from apps.inventory.models import StockMovement

    cache = getattr(expense, "_prefetched_objects_cache", {})
    if "stock_movements" in cache:
        return any(
            row.movement_type == StockMovement.MovementType.RETURN_IN
            for row in cache["stock_movements"]
        )
    return StockMovement.objects.filter(
        vehicle_expense=expense,
        movement_type=StockMovement.MovementType.RETURN_IN,
    ).exists()


def _ensure_expense_inventory_not_returned(expense, *, action_label):
    if _is_expense_stock_returned(expense):
        raise DomainConflict(
            f"Cannot {action_label} a Vehicle Expense whose inventory stock has already been returned.",
            code="VEHICLE_EXPENSE_STOCK_RETURNED",
        )


def _ensure_expense_not_reversed(expense, *, action_label):
    if _expense_reversal(expense) is not None:
        raise DomainConflict(
            f"A reversed Vehicle Expense cannot be {action_label}.",
            code="VEHICLE_EXPENSE_REVERSED",
        )


def _as_aware_datetime(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        return timezone.make_aware(value, VEHICLE_FINANCIAL_TIME_ZONE) if timezone.is_naive(value) else value
    if isinstance(value, date):
        return datetime.combine(value, time(12, 0), tzinfo=VEHICLE_FINANCIAL_TIME_ZONE)
    raise ValidationError({"effective_at": "Provide a valid effective date/time."})


def _vehicle_uses_investor_fund(vehicle):
    purchase = VehiclePurchase.objects.filter(
        tenant_id=vehicle.tenant_id, vehicle_id=vehicle.pk, reversal__isnull=True
    ).first()
    if purchase and _purchase_source_values(purchase)[1] > 0:
        return True

    from apps.inventory.models import StockMovement

    returned_expense_qs = StockMovement.objects.filter(
        vehicle_expense_id=OuterRef("pk"),
        movement_type=StockMovement.MovementType.RETURN_IN,
    )
    latest_correction = VehicleExpenseCorrection.objects.filter(
        expense_id=OuterRef("pk")
    ).order_by("-version", "-id")
    return VehicleExpense.objects.filter(
        tenant_id=vehicle.tenant_id,
        vehicle_id=vehicle.pk,
        reversal__isnull=True,
    ).filter(
        ~Exists(returned_expense_qs)
    ).annotate(
        current_fund_amount=Coalesce(
            Subquery(latest_correction.values("investor_fund_amount")[:1]),
            "investor_fund_amount",
        )
    ).filter(current_fund_amount__gt=0).exists()


def _purchase_reversal(purchase):
    try:
        return purchase.reversal
    except (ObjectDoesNotExist, AttributeError):
        return None


def _purchase_data(purchase):
    paid = purchase.payments.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    refunded = purchase.refunds.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    state = _purchase_effective_state(purchase)
    correction = state["correction"]
    reversal = _purchase_reversal(purchase)
    cost = state["purchase_cost"]
    discount_amount = state["discount_amount"]
    discount_reason = state["discount_reason"]
    investor_fund_amount = state["investor_fund_amount"]
    running_capital_amount = state["running_capital_amount"]
    funded_amount = _money_sum(investor_fund_amount, running_capital_amount)
    unfunded_amount = max(Decimal("0.00"), _money_diff(cost, funded_amount))
    payable = _purchase_payable(purchase, paid=paid, refunded=refunded)
    with localcontext() as context:
        context.prec = 80
        seller_paid = Decimal(paid) - Decimal(refunded)
        gross_purchase_cost = Decimal(cost) + Decimal(discount_amount)
    payload = {
        "id": str(purchase.pk),
        "vehicle_id": str(purchase.vehicle_id),
        "company_id": str(purchase.tenant_id),
        "branch_id": str(purchase.branch_id),
        "purchase_cost": format(cost, ".2f"),
        "discount_amount": format(discount_amount, ".2f"),
        "discount_reason": discount_reason,
        "gross_purchase_cost": format(gross_purchase_cost, ".2f"),
        "seller_name": state["seller_name"],
        "seller_phone": state["seller_phone"],
        "investor_id": str(state["investor_id"]) if state["investor_id"] else None,
        "investor_fund_amount": format(investor_fund_amount, ".2f"),
        "running_capital_amount": format(running_capital_amount, ".2f"),
        "unfunded_amount": format(unfunded_amount, ".2f"),
        "investor_share_agreement_id": (
            str(state["investor_share_agreement_id"])
            if state["investor_share_agreement_id"] else None
        ),
        "investor_share_percentage_snapshot": (
            format(state["investor_share_percentage_snapshot"], ".4f")
            if state["investor_share_percentage_snapshot"] is not None else None
        ),
        "seller_paid": format(seller_paid, ".2f"),
        "seller_payable": format(max(Decimal("0.00"), payable), ".2f"),
        "no_advance_warning": paid == 0,
        "purchased_at": state["purchased_at"].isoformat(),
        "created_at": purchase.created_at.isoformat(),
        "payments": [
            {
                "id": str(row.pk),
                "amount": format(row.amount, ".2f"),
                "account_id": str(row.account_id),
                "reference": row.reference,
                "effective_at": row.effective_at.isoformat(),
            }
            for row in purchase.payments.select_related("account").order_by("effective_at", "id")
        ],
        "refunds": [
            {
                "id": str(row.pk),
                "amount": format(row.amount, ".2f"),
                "account_id": str(row.account_id),
                "effective_at": row.effective_at.isoformat(),
            }
            for row in purchase.refunds.select_related("account").order_by("effective_at", "id")
        ],
        "correction_version": correction.version if correction else 0,
        "corrected_at": correction.created_at.isoformat() if correction else None,
        "is_reversed": reversal is not None,
        "reversal": (
            {
                "id": str(reversal.pk),
                "reversed_purchase_cost": format(reversal.reversed_purchase_cost, ".2f"),
                "reversed_paid_amount": format(reversal.reversed_paid_amount, ".2f"),
                "reason": reversal.reason,
                "effective_at": reversal.effective_at.isoformat(),
                "recorded_at": reversal.created_at.isoformat(),
            }
            if reversal is not None
            else None
        ),
    }
    return payload


def _expense_reversal(expense):
    try:
        return expense.reversal
    except (ObjectDoesNotExist, AttributeError):
        return None


def _expense_effective_state(expense):
    cache = getattr(expense, "_prefetched_objects_cache", {})
    if "corrections" in cache:
        corrections = list(cache["corrections"])
    else:
        corrections = list(expense.corrections.all())
    corrections.sort(key=lambda row: (row.version, str(row.pk)), reverse=True)
    latest = corrections[0] if corrections else None
    cat_override = next((row for row in corrections if getattr(row, "has_category_override", False)), None)
    desc_override = next((row for row in corrections if getattr(row, "has_description_override", False)), None)
    date_override = next((row for row in corrections if getattr(row, "new_effective_at", None) is not None), None)
    inv_override = next((row for row in corrections if getattr(row, "has_investor_override", False)), None)
    discount_override = next((row for row in corrections if getattr(row, "discount_amount", None) is not None), None)
    discount_reason_override = next((row for row in corrections if getattr(row, "discount_reason", None) is not None), None)
    reversal = _expense_reversal(expense)
    return {
        "amount": latest.amount if latest else expense.amount,
        "discount_amount": discount_override.discount_amount if discount_override else (getattr(expense, "discount_amount", None) or Decimal("0.00")),
        "discount_reason": discount_reason_override.discount_reason if discount_reason_override else (getattr(expense, "discount_reason", None) or ""),
        "investor_fund_amount": latest.investor_fund_amount if latest else getattr(expense, "investor_fund_amount", Decimal("0.00")),
        "running_capital_amount": latest.running_capital_amount if latest else getattr(expense, "running_capital_amount", Decimal("0.00")),
        "category": cat_override.category if cat_override else getattr(expense, "category", None),
        "category_id": cat_override.category_id if cat_override else getattr(expense, "category_id", None),
        "description": desc_override.description if desc_override else getattr(expense, "description", ""),
        "effective_at": date_override.new_effective_at if date_override else getattr(expense, "effective_at", None),
        "investor": inv_override.investor if inv_override else getattr(expense, "investor", None),
        "investor_id": inv_override.investor_id if inv_override else getattr(expense, "investor_id", None),
        "correction": latest,
        "reversal": reversal,
        "is_reversed": reversal is not None,
    }


def _expense_totals(expense):
    cache = getattr(expense, "_prefetched_objects_cache", {})
    state = _expense_effective_state(expense)
    raw_amount = state["amount"]
    stock_returned = _is_expense_stock_returned(expense)
    is_reversed = state["is_reversed"]
    with localcontext() as context:
        context.prec = 80
        if "payments" in cache:
            paid = sum((Decimal(row.amount) for row in cache["payments"]), Decimal("0.00"))
        else:
            paid = expense.payments.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        if "refunds" in cache:
            applied_refunds = sum((Decimal(row.applied_amount) for row in cache["refunds"]), Decimal("0.00"))
        else:
            applied_refunds = expense.refunds.aggregate(total=Sum("applied_amount"))["total"] or Decimal("0.00")
        net_paid = max(Decimal("0.00"), Decimal(paid) - Decimal(applied_refunds))
        if stock_returned or is_reversed:
            return Decimal(paid), Decimal(applied_refunds), net_paid, Decimal("0.00")
        amount = Decimal(raw_amount)
        return Decimal(paid), Decimal(applied_refunds), net_paid, max(Decimal("0.00"), amount - net_paid)


def _expense_inventory_pricing(expense):
    if not expense.inventory_product_id:
        return None, None
    from apps.inventory.models import StockMovement

    cache = getattr(expense, "_prefetched_objects_cache", {})
    if "stock_movements" in cache:
        out_movement = next(
            (row for row in cache["stock_movements"] if row.movement_type == StockMovement.MovementType.VEHICLE_OUT),
            None,
        )
    else:
        out_movement = expense.stock_movements.filter(
            movement_type=StockMovement.MovementType.VEHICLE_OUT,
        ).order_by("created_at", "id").first()
    product = expense.inventory_product
    retail_unit = (
        out_movement.unit_retail_price
        if out_movement is not None
        else (product.retail_price if product is not None else None)
    )
    purchase_unit = (
        out_movement.unit_purchase_price
        if out_movement is not None
        else (
            expense.inventory_unit_price
            if expense.inventory_price_type == "PURCHASE" and expense.inventory_unit_price is not None
            else (product.purchase_price if product is not None else None)
        )
    )
    return retail_unit, purchase_unit


def _expense_data(expense):
    paid, applied_refunds, net_paid, payable = _expense_totals(expense)
    state = _expense_effective_state(expense)
    correction = state["correction"]
    reversal = state["reversal"]
    stock_returned = _is_expense_stock_returned(expense)
    is_reversed = state["is_reversed"]
    raw_amount = state["amount"]
    raw_fund = state["investor_fund_amount"]
    raw_running = state["running_capital_amount"]
    inactive = stock_returned or is_reversed
    amount = Decimal("0.00") if inactive else raw_amount
    eff_discount = Decimal("0.00") if inactive else state["discount_amount"]
    eff_discount_reason = "" if inactive else state["discount_reason"]
    with localcontext() as context:
        context.prec = 80
        gross_amount = Decimal(amount) + Decimal(eff_discount)
    fund_amount = Decimal("0.00") if inactive else raw_fund
    running_amount = Decimal("0.00") if inactive else raw_running
    cache = getattr(expense, "_prefetched_objects_cache", {})
    payments = list(cache["payments"]) if "payments" in cache else list(expense.payments.all())
    refunds = list(cache["refunds"]) if "refunds" in cache else list(expense.refunds.all())
    payments.sort(key=lambda row: (row.effective_at, row.pk))
    refunds.sort(key=lambda row: (row.effective_at, row.pk))
    product = expense.inventory_product
    expense_category = state["category"]
    from apps.inventory.models import StockMovement
    from apps.inventory.services import inventory_item_pricing_summary, supplier_link_summary

    retail_unit, purchase_unit, retail_total, purchase_total = inventory_item_pricing_summary(
        expense, movement_type=StockMovement.MovementType.VEHICLE_OUT
    )
    supplier_info = supplier_link_summary(company=expense.tenant, vehicle_expense=expense)
    try:
        garage_link = expense.garage_cost_link
    except ObjectDoesNotExist:
        garage_link = None
    return {
        "id": str(expense.pk),
        "vehicle_id": str(expense.vehicle_id),
        "company_id": str(expense.tenant_id),
        "branch_id": str(expense.branch_id),
        "amount": format(amount, ".2f"),
        "original_amount": format(raw_amount, ".2f"),
        "discount_amount": format(eff_discount, ".2f"),
        "discount_reason": eff_discount_reason,
        "gross_amount": format(gross_amount, ".2f"),
        "stock_returned": stock_returned,
        "is_reversed": is_reversed,
        "is_post_settlement": bool(getattr(expense, "is_post_settlement", False)),
        "reversed_at": reversal.created_at.isoformat() if reversal else None,
        "reversal_reason": reversal.reason if reversal else None,
        "description": state["description"],
        "category_id": str(state["category_id"]) if state["category_id"] else None,
        "category_name": expense_category.label if expense_category else None,
        "inventory_product_id": str(expense.inventory_product_id) if expense.inventory_product_id else None,
        "inventory_product_name": product.name if product else None,
        "inventory_product_unit": product.unit if product else None,
        "inventory_quantity": format(expense.inventory_quantity, ".2f") if expense.inventory_quantity is not None else None,
        "inventory_price_type": expense.inventory_price_type,
        "inventory_unit_price": format(expense.inventory_unit_price, ".2f") if expense.inventory_unit_price is not None else None,
        "inventory_retail_unit_price": format(retail_unit, ".2f") if retail_unit is not None else None,
        "inventory_purchase_unit_price": format(purchase_unit, ".2f") if purchase_unit is not None else None,
        "inventory_retail_total": format(retail_total, ".2f") if retail_total is not None else None,
        "inventory_purchase_total": format(purchase_total, ".2f") if purchase_total is not None else None,
        "fitting_charge": format(expense.fitting_charge, ".2f"),
        "supplier_id": supplier_info["supplier_id"],
        "supplier_name": supplier_info["supplier_name"],
        "supplier_entry_id": supplier_info["supplier_entry_id"],
        "supplier_purchase_total": supplier_info["supplier_purchase_total"],
        "supplier_return_total": supplier_info["supplier_return_total"],
        "supplier_net_credit": supplier_info["supplier_net_credit"],
        "investor_id": str(state["investor_id"]) if state["investor_id"] else None,
        "investor_fund_amount": format(fund_amount, ".2f"),
        "running_capital_amount": format(running_amount, ".2f"),
        "paid_total": format(paid, ".2f"),
        "applied_refund_total": format(applied_refunds, ".2f"),
        "net_paid": format(net_paid, ".2f"),
        "payable": format(payable, ".2f"),
        "effective_at": state["effective_at"].isoformat(),
        "created_at": expense.created_at.isoformat(),
        "corrected_at": correction.created_at.isoformat() if correction else None,
        "garage_job_id": str(garage_link.job_id) if garage_link else None,
        "garage_job_status": garage_link.job.status if garage_link else None,
        "payments": [
            {
                "id": str(row.pk),
                "amount": format(row.amount, ".2f"),
                "reference": row.reference,
                "account_id": str(row.account_id),
                "effective_at": row.effective_at.isoformat(),
            }
            for row in payments
        ],
        "refunds": [
            {
                "id": str(row.pk),
                "amount": format(row.amount, ".2f"),
                "applied_amount": format(row.applied_amount, ".2f"),
                "excess_amount": format(_money_diff(row.amount, row.applied_amount), ".2f"),
                "account_id": str(row.account_id),
                "effective_at": row.effective_at.isoformat(),
                "excess_income_event_id": str(row.excess_income_event_id) if row.excess_income_event_id else None,
            }
            for row in refunds
        ],
    }


def _sale_effective_state(sale):
    if sale is None:
        return None
    corr_mgr = getattr(sale, "corrections", None)
    corrections = sorted(corr_mgr.all(), key=lambda row: (row.version, str(row.pk))) if corr_mgr is not None else []
    latest = corrections[-1] if corrections else None
    buyer_corr = next((row for row in reversed(corrections) if getattr(row, "has_buyer_override", False)), None)
    sold_at_corr = next((row for row in reversed(corrections) if getattr(row, "has_sold_at_override", False)), None)
    handover_corr = next((row for row in reversed(corrections) if getattr(row, "has_handover_override", False)), None)
    discount_corr = next((row for row in reversed(corrections) if getattr(row, "discount_amount", None) is not None), None)
    discount_reason_corr = next((row for row in reversed(corrections) if getattr(row, "discount_reason", None) is not None), None)

    try:
        handover_record = sale.handover_record
    except (ObjectDoesNotExist, AttributeError):
        handover_record = None

    if handover_corr is not None and (
        handover_record is None or handover_corr.created_at >= handover_record.created_at
    ):
        is_handed_over = bool(handover_corr.new_is_handed_over)
        handover_at = (handover_corr.new_handover_at or (sold_at_corr.new_sold_at if sold_at_corr else sale.sold_at)) if is_handed_over else None
    elif handover_record is not None:
        is_handed_over = True
        handover_at = handover_record.handover_at
    elif getattr(sale, "is_handed_over", False):
        is_handed_over = True
        handover_at = getattr(sale, "handover_at", None) or (sold_at_corr.new_sold_at if sold_at_corr else sale.sold_at)
    else:
        is_handed_over = False
        handover_at = None

    return {
        "correction": latest,
        "correction_version": latest.version if latest else 0,
        "sale_price": Decimal(latest.sale_price if latest else getattr(sale, "sale_price", Decimal("0.00"))),
        "discount_amount": Decimal(discount_corr.discount_amount if discount_corr else (getattr(sale, "discount_amount", None) or Decimal("0.00"))),
        "discount_reason": discount_reason_corr.discount_reason if discount_reason_corr else (getattr(sale, "discount_reason", None) or ""),
        "buyer_name": buyer_corr.buyer_name if buyer_corr else getattr(sale, "buyer_name", ""),
        "buyer_phone": buyer_corr.buyer_phone if buyer_corr else getattr(sale, "buyer_phone", ""),
        "sold_at": sold_at_corr.new_sold_at if sold_at_corr else getattr(sale, "sold_at", None),
        "is_handed_over": is_handed_over,
        "handover_at": handover_at,
    }


def _sale_handover_state(sale):
    state = _sale_effective_state(sale)
    if state is None:
        return {"is_handed_over": False, "handover_at": None}
    return {"is_handed_over": state["is_handed_over"], "handover_at": state["handover_at"]}


def _record_purchase_payment(*, company, branch, purchase, actor, account_id, amount, effective_at, reference, accounting_revision, payment_kind=None):
    amount = _money(amount)
    if amount <= 0:
        raise ValidationError({"amount": "Payment must be greater than zero."})
    if effective_at > timezone.now():
        raise ValidationError({"effective_at": "Actual seller payment cannot be future-dated."})
    account = AccountingAccount.objects.filter(
        tenant=company, pk=account_id, is_active=True
    ).first()
    if account is None:
        raise NotFound("Cash/Bank account not found.")
    if payment_kind is None:
        prior_paid = purchase.payments.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        effective_cost = _purchase_effective_state(purchase)["purchase_cost"]
        if prior_paid == Decimal("0.00"):
            payment_kind = (
                VehiclePurchasePayment.PaymentKind.ADVANCE
                if amount < effective_cost
                else VehiclePurchasePayment.PaymentKind.FULL
            )
        else:
            payment_kind = VehiclePurchasePayment.PaymentKind.BALANCE
    payment = VehiclePurchasePayment.objects.create(
        tenant=company,
        purchase=purchase,
        branch=branch,
        amount=amount,
        payment_kind=payment_kind,
        account=account,
        reference=(reference or "").strip(),
        effective_at=effective_at,
        actor=actor,
        accounting_module_revision=accounting_revision,
    )
    event = _event_row(
        tenant=company,
        branch=branch,
        event_type=AccountingEvent.EventType.VEHICLE_PAYMENT,
        amount=amount,
        actor=actor,
        revision=accounting_revision,
        description=f"Vehicle purchase payment: {purchase.seller_name}",
        source_reference=(payment.reference or f"VEHICLE-PURCHASE-PAYMENT-{payment.pk}"),
        effective_at=effective_at,
    )
    movement = AccountMovement.objects.create(
        tenant=company, event=event, account=account, delta=Decimal(amount).copy_negate()
    )
    AccountingSourceLink.objects.create(
        tenant=company, event=event, vehicle_purchase_payment=payment
    )
    _save_payment_account_preference(company=company, actor=actor, account=account)
    record_event(
        action="vehicle.purchase.payment",
        actor=actor,
        subject=actor,
        company=company,
        branch=branch,
        resource=purchase,
        metadata={
            "purchase_id": str(purchase.pk),
            "payment_id": str(payment.pk),
            "accounting_event_id": str(event.pk),
            "account_id": str(account.pk),
            "amount": format(amount, ".2f"),
        },
    )
    return payment, event, movement


def _available_credit(credit):
    if not hasattr(credit, "fund_available"):
        raise RuntimeError("Fund credit availability must be selected under the transaction lock.")
    if credit.fund_available is None:
        raise DomainConflict("Fund recovery sources require review.", code="FUND_RECOVERY_REVIEW_REQUIRED")
    return credit.fund_available


def _allocate_fund_use(
    *, company, investor, branch, amount, actor, revision, effective_at,
    purchase=None, expense=None,
):
    if (purchase is None) == (expense is None):
        raise ValidationError("Investor Fund use must have exactly one Vehicle source.")
    credits = list(
        with_fund_credit_available(with_effective_fund_credit_state(
            exclude_reversed_fund_credits(
                InvestorFundCredit.objects.select_for_update().filter(tenant=company)
            )
        ))
        .filter(current_investor_id=investor.pk)
        .order_by("effective_effective_at", "id")
    )
    available = {credit.pk: Decimal(_available_credit(credit)) for credit in credits}
    amount = _money(amount)
    if amount <= 0 or not credits:
        raise DomainConflict(
            "The Investor must have at least one active Fund credit lot for this Vehicle allocation.",
            code="FUND_AVAILABLE_INSUFFICIENT",
        )
    fund_use = InvestorFundUse.objects.create(
        tenant=company,
        investor=investor,
        branch=branch,
        purchase=purchase,
        expense=expense,
        amount=amount,
        effective_at=effective_at,
        actor=actor,
        module_revision=revision,
    )
    with localcontext() as context:
        context.prec = 80
        remaining = Decimal(amount)
        allocations = {}
        for credit in credits:
            part = min(max(available[credit.pk], Decimal("0.00")), remaining)
            if part > 0:
                allocations[credit.pk] = part
                remaining -= part
            if remaining == 0:
                break
        if remaining > 0:
            latest_credit = credits[-1]
            allocations[latest_credit.pk] = allocations.get(latest_credit.pk, Decimal("0.00")) + remaining
            remaining = Decimal("0.00")
        for credit in credits:
            part = allocations.get(credit.pk, Decimal("0.00"))
            if part > 0:
                InvestorFundUseAllocation.objects.create(
                    tenant=company,
                    fund_use=fund_use,
                    credit=credit,
                    amount=part,
                    actor=actor,
                )


def _sale_payment_status(sale):
    if sale is None:
        return None
    corrections = list(sale.corrections.all())
    latest_correction = max(corrections, key=lambda row: (row.version, str(row.pk)), default=None)
    current_price = Decimal(latest_correction.sale_price if latest_correction else sale.sale_price)
    received = sum((Decimal(row.amount) for row in sale.receipts.all()), Decimal("0.00"))
    refunded = sum((Decimal(row.amount) for row in sale.refunds.all()), Decimal("0.00"))
    net_received = received - refunded
    receivable = current_price - net_received
    if net_received - current_price > 0:
        return "REFUND_PENDING"
    if receivable <= 0:
        return "PAID"
    if net_received > 0:
        return "PARTIAL"
    return "UNPAID"


def get_vehicle_image_url(vehicle):
    image = getattr(vehicle, "image", None)
    if not image:
        return None
    try:
        return image.url or None
    except Exception:
        return None


def _vehicle_data(vehicle):
    sale = getattr(vehicle, "confirmed_sale", None)
    payment_status = _sale_payment_status(sale)
    handover = _sale_handover_state(sale)
    return {
        "id": str(vehicle.pk),
        "company_id": str(vehicle.tenant_id),
        "branch_id": str(vehicle.current_branch_id),
        "branch_name": vehicle.current_branch.name,
        "registration": vehicle.registration,
        "model": vehicle.model,
        "expected_selling_price": (
            format(vehicle.expected_selling_price, ".2f")
            if vehicle.expected_selling_price is not None
            else None
        ),
        "image_url": get_vehicle_image_url(vehicle),
        "is_active": vehicle.is_active,
        "is_sold": sale is not None,
        "is_fully_paid_sold": sale is not None and payment_status == "PAID",
        "sale_id": str(sale.pk) if sale else None,
        "sale_payment_status": payment_status,
        "is_handed_over": handover["is_handed_over"],
        "handover_at": handover["handover_at"].isoformat() if handover["handover_at"] else None,
        "created_at": vehicle.created_at.isoformat(),
        "updated_at": vehicle.updated_at.isoformat(),
    }


def _sale_reversal(sale):
    if sale is None:
        return None
    try:
        return sale.reversal
    except (ObjectDoesNotExist, AttributeError):
        return None


def _sale_data(sale):
    from apps.investment.models import (
        VehicleCapitalRecovery,
        VehiclePrincipalRefundDebit,
        VehicleResultConfirmation,
    )

    state = _sale_effective_state(sale)
    corrections = sorted(sale.corrections.all(), key=lambda row: (row.version, str(row.pk)))
    receipts = sorted(sale.receipts.all(), key=lambda row: (row.effective_at, str(row.pk)))
    refunds = sorted(sale.refunds.all(), key=lambda row: (row.effective_at, str(row.pk)))
    reversal = _sale_reversal(sale)
    cache = getattr(sale, "_prefetched_objects_cache", {})
    if isinstance(sale, VehicleSale):
        if "result_confirmations" in cache:
            has_confirmed_result = bool(cache["result_confirmations"])
        else:
            has_confirmed_result = VehicleResultConfirmation.objects.filter(
                tenant_id=sale.tenant_id, sale_id=sale.pk,
            ).exists()
        recovery_rows = list(
            VehicleCapitalRecovery.objects.filter(
                tenant_id=sale.tenant_id, sale_id=sale.pk, reversal__isnull=True,
            )
        )
        has_capital_recovery = bool(recovery_rows)
        refund_debited = (
            VehiclePrincipalRefundDebit.objects.filter(
                tenant_id=sale.tenant_id, refund__sale_id=sale.pk,
            ).aggregate(total=Sum("amount"))["total"]
            or Decimal("0.00")
        )
    else:
        has_confirmed_result = False
        recovery_rows = []
        has_capital_recovery = False
        refund_debited = Decimal("0.00")
    with localcontext() as context:
        context.prec = 80
        gross_recovered_investor = sum(
            (Decimal(row.investor_principal) for row in recovery_rows),
            Decimal("0.00"),
        )
        recovered_investor_principal = max(Decimal("0.00"), gross_recovered_investor - Decimal(refund_debited))
        price = Decimal(state["sale_price"])
        discount_amount = Decimal(state["discount_amount"])
        discount_reason = state["discount_reason"]
        gross_sale_price = price + discount_amount
        received = sum((Decimal(row.amount) for row in receipts), Decimal("0.00"))
        refunded = sum((Decimal(row.amount) for row in refunds), Decimal("0.00"))
        net_received = received - refunded
        receivable = max(Decimal("0.00"), price - net_received)
        refund_payable = max(Decimal("0.00"), net_received - price)
    return {
        "id": str(sale.pk),
        "company_id": str(sale.tenant_id),
        "vehicle_id": str(sale.vehicle_id),
        "vehicle_registration": sale.vehicle.registration,
        "vehicle_model": sale.vehicle.model,
        "vehicle_image_url": get_vehicle_image_url(sale.vehicle),
        "branch_id": str(sale.branch_id),
        "branch_name": sale.branch.name,
        "sale_price": format(price, ".2f"),
        "discount_amount": format(discount_amount, ".2f"),
        "discount_reason": discount_reason,
        "gross_sale_price": format(gross_sale_price, ".2f"),
        "investor_funded": _vehicle_uses_investor_fund(sale.vehicle),
        "buyer_name": state["buyer_name"],
        "buyer_phone": state["buyer_phone"],
        "sold_at": state["sold_at"].isoformat(),
        "is_handed_over": state["is_handed_over"],
        "handover_at": state["handover_at"].isoformat() if state["handover_at"] else None,
        "sale_payment_status": _sale_payment_status(sale),
        "received_total": format(received, ".2f"),
        "refunded_total": format(refunded, ".2f"),
        "net_received": format(net_received, ".2f"),
        "receivable": format(receivable, ".2f"),
        "refund_payable": format(refund_payable, ".2f"),
        # Keep the legacy field while correcting its meaning to the actual
        # Buyer refund liability, rather than all net money received.
        "refund_available": format(refund_payable, ".2f"),
        "correction_version": state["correction_version"],
        "is_reversed": reversal is not None,
        "reversal": (
            {
                "id": str(reversal.pk),
                "reversed_sale_price": format(reversal.reversed_sale_price, ".2f"),
                "reversed_received_amount": format(reversal.reversed_received_amount, ".2f"),
                "cancellation_fee": format(reversal.cancellation_fee, ".2f"),
                "refund_amount": format(Decimal(reversal.reversed_received_amount) - Decimal(reversal.cancellation_fee), ".2f"),
                "cancellation_income_event_id": (
                    str(reversal.cancellation_income_event_id) if reversal.cancellation_income_event_id else None
                ),
                "reason": reversal.reason,
                "effective_at": reversal.effective_at.isoformat(),
                "recorded_at": reversal.created_at.isoformat(),
            }
            if reversal is not None
            else None
        ),
        "has_confirmed_result": has_confirmed_result,
        "has_capital_recovery": has_capital_recovery,
        "recovered_investor_principal": format(recovered_investor_principal, ".2f"),
        "gross_recovered_investor_principal": format(gross_recovered_investor, ".2f"),
        "principal_refund_debited": format(refund_debited, ".2f"),
        "created_at": sale.created_at.isoformat(),
        "corrections": [
            {
                "id": str(row.pk),
                "version": row.version,
                "previous_sale_price": format(row.previous_sale_price, ".2f"),
                "sale_price": format(row.sale_price, ".2f"),
                "reason": row.reason,
                "effective_at": row.effective_at.isoformat(),
                "recorded_at": row.created_at.isoformat(),
            }
            for row in corrections
        ],
        "receipts": [
            {
                "id": str(row.pk),
                "amount": format(row.amount, ".2f"),
                "account_id": str(row.account_id),
                "reference": row.reference,
                "effective_at": row.effective_at.isoformat(),
            }
            for row in receipts
        ],
        "refunds": [
            {
                "id": str(row.pk),
                "amount": format(row.amount, ".2f"),
                "account_id": str(row.account_id),
                "effective_at": row.effective_at.isoformat(),
            }
            for row in refunds
        ],
    }


def read_scope(*, actor, company_id, action, branch_id=None):
    company = Tenant.objects.filter(pk=company_id, is_active=True).first()
    if company is None:
        raise NotFound("Company not found.")
    branch = None
    if branch_id is not None:
        branch = Branch.objects.filter(pk=branch_id, tenant=company).first()
        if branch is None:
            raise NotFound("Branch not found.")
    current_actor = require_action(actor, action, company=company, branch=branch)
    return company, business_scope(actor=current_actor, company=company), branch


def _queryset_for_scope(queryset, *, scope, branch_id):
    if branch_id is not None:
        if not scope.is_company_reader and branch_id not in scope.allowed_branch_ids:
            raise NotFound("Branch not found.")
        return queryset.filter(current_branch_id=branch_id)
    if scope.is_company_reader:
        return queryset
    return queryset.filter(current_branch_id__in=scope.allowed_branch_ids)


def _effective_purchase_investor_ids_qs(investor_id):
    latest_override = VehiclePurchaseCorrection.objects.filter(
        purchase_id=OuterRef("pk"),
        has_investor_override=True,
    ).order_by("-version", "-id")
    return VehiclePurchase.objects.filter(reversal__isnull=True).annotate(
        effective_investor_id=Case(
            When(Exists(latest_override), then=Subquery(latest_override.values("investor_id")[:1])),
            default=F("investor_id"),
            output_field=UUIDField(null=True),
        )
    ).filter(effective_investor_id=investor_id).values("pk")


def _effective_expense_investor_ids_qs(investor_id):
    from apps.inventory.models import StockMovement

    returned_expense_qs = StockMovement.objects.filter(
        vehicle_expense_id=OuterRef("pk"),
        movement_type=StockMovement.MovementType.RETURN_IN,
    )
    latest_override = VehicleExpenseCorrection.objects.filter(
        expense_id=OuterRef("pk"),
        has_investor_override=True,
    ).order_by("-version", "-id")
    return VehicleExpense.objects.filter(
        reversal__isnull=True,
    ).filter(
        ~Exists(returned_expense_qs)
    ).annotate(
        effective_investor_id=Case(
            When(Exists(latest_override), then=Subquery(latest_override.values("investor_id")[:1])),
            default=F("investor_id"),
            output_field=UUIDField(null=True),
        )
    ).filter(effective_investor_id=investor_id).values("pk")


def _vehicle_matches_investor_q(investor_id):
    return (
        Q(purchase__pk__in=_effective_purchase_investor_ids_qs(investor_id))
        | Q(direct_expenses__pk__in=_effective_expense_investor_ids_qs(investor_id))
    )


def _apply_has_workers_filter(queryset, *, actor, company, scope, has_workers, work_date=None):
    if has_workers is None and work_date is None:
        return queryset
    from apps.garage.models import VehicleWorkMember
    require_action(actor, "labour.person.read", company=company)
    work_qs = VehicleWorkMember.objects.filter(
        work_day__tenant=company,
        work_day__vehicle_id=OuterRef("pk"),
        is_active=True,
    )
    if work_date is not None:
        work_qs = work_qs.filter(work_day__work_date=work_date)
    if not scope.is_company_reader:
        work_qs = work_qs.filter(
            work_day__branch_id__in=scope.allowed_branch_ids,
            person__branch_id__in=scope.allowed_branch_ids,
        )
    queryset = queryset.annotate(_has_active_workers=Exists(work_qs))
    target = True if has_workers is None else bool(has_workers)
    return queryset.filter(_has_active_workers=target)


def list_vehicles(*, actor, company_id, branch_id=None, investor_id=None, search="", is_sold=None, has_workers=None, work_date=None, context=None):
    company, scope, _ = read_scope(
        actor=actor,
        company_id=company_id,
        action="vehicle.read",
        branch_id=branch_id,
    )
    queryset = Vehicle.objects.filter(tenant=company, is_active=True).select_related(
        "current_branch", "confirmed_sale", "confirmed_sale__handover_record"
    ).prefetch_related(
        "confirmed_sale__receipts", "confirmed_sale__refunds", "confirmed_sale__corrections"
    )
    queryset = _queryset_for_scope(queryset, scope=scope, branch_id=branch_id)
    if context == "stock":
        from apps.garage.models import GarageJob
        customer_jobs = GarageJob.objects.filter(
            tenant=company,
            vehicle_id=OuterRef("pk"),
            context=GarageJob.Context.EXTERNAL_CUSTOMER,
        )
        stock_purchases = VehiclePurchase.objects.filter(
            tenant=company,
            vehicle_id=OuterRef("pk"),
            reversal__isnull=True,
        )
        queryset = queryset.annotate(
            _has_customer_job=Exists(customer_jobs),
            _has_stock_purchase=Exists(stock_purchases),
        ).filter(Q(_has_stock_purchase=True) | Q(_has_customer_job=False))
    elif context == "customer":
        from apps.garage.models import GarageJob
        customer_jobs = GarageJob.objects.filter(
            tenant=company,
            vehicle_id=OuterRef("pk"),
            context=GarageJob.Context.EXTERNAL_CUSTOMER,
        )
        queryset = queryset.filter(Exists(customer_jobs))
    if investor_id is not None:
        queryset = queryset.filter(_vehicle_matches_investor_q(investor_id)).distinct()
    if is_sold is True:
        queryset = queryset.filter(confirmed_sale__isnull=False)
    elif is_sold is False:
        queryset = queryset.filter(confirmed_sale__isnull=True)
    queryset = _apply_has_workers_filter(
        queryset, actor=actor, company=company, scope=scope, has_workers=has_workers, work_date=work_date
    )
    if search:
        queryset = queryset.filter(
            Q(normalized_registration__icontains=normalize_registration(search))
            | Q(model__icontains=search.strip())
        )
    return queryset.order_by("-created_at", "-id")


def vehicle_register_projection(
    *, actor, company_id, branch_id=None, investor_id=None, search="", context="all", status="all", has_workers=None, work_date=None, page=1,
):
    """Project Vehicle, Purchase and Garage context for the Main Vehicle register.

    The Vehicle remains the only identity. Garage and Purchase data are read-only
    context; inaccessible historical Branch sources are omitted or marked
    unavailable instead of being partially added to a cost.
    """
    from apps.garage.models import (
        GarageCustomerCharge,
        GarageCustomerCost,
        GarageCustomerCostCorrection,
        GarageCustomerReceipt,
        GarageJob,
        GarageReceiptCorrection,
    )

    company, scope, _ = read_scope(
        actor=actor, company_id=company_id, action="vehicle.read", branch_id=branch_id,
    )
    vehicles = Vehicle.objects.filter(tenant=company, is_active=True).select_related(
        "current_branch", "confirmed_sale", "confirmed_sale__handover_record",
    ).prefetch_related(
        "confirmed_sale__receipts", "confirmed_sale__refunds", "confirmed_sale__corrections",
    )
    vehicles = _queryset_for_scope(vehicles, scope=scope, branch_id=branch_id)

    money = DecimalField(max_digits=38, decimal_places=2)
    zero = Value(Decimal("0.00"), output_field=money)
    latest_sale_price_sq = VehicleSaleCorrection.objects.filter(
        sale_id=OuterRef("confirmed_sale_id")
    ).order_by("-version", "-id").values("sale_price")[:1]
    sale_received_sq = VehicleSaleReceipt.objects.filter(
        sale_id=OuterRef("confirmed_sale_id")
    ).order_by().values("sale_id").annotate(total=Sum("amount")).values("total")[:1]
    sale_refunded_sq = VehicleSaleRefund.objects.filter(
        sale_id=OuterRef("confirmed_sale_id")
    ).order_by().values("sale_id").annotate(total=Sum("amount")).values("total")[:1]

    purchases = VehiclePurchase.objects.filter(tenant=company, reversal__isnull=True)
    jobs = GarageJob.objects.filter(tenant=company)
    if not scope.is_company_reader:
        allowed_branch_ids = scope.allowed_branch_ids
        purchases = purchases.filter(branch_id__in=allowed_branch_ids)
        jobs = jobs.filter(branch_id__in=allowed_branch_ids)
    if branch_id is not None:
        jobs = jobs.filter(branch_id=branch_id)
    stock_jobs = jobs.filter(context=GarageJob.Context.STOCK)
    customer_jobs = jobs.filter(context=GarageJob.Context.EXTERNAL_CUSTOMER)

    vehicles = vehicles.annotate(
        has_stock_purchase=Exists(purchases.filter(vehicle_id=OuterRef("pk"))),
        has_customer_job=Exists(customer_jobs.filter(vehicle_id=OuterRef("pk"))),
        has_open_stock_job=Exists(stock_jobs.filter(vehicle_id=OuterRef("pk"), status=GarageJob.Status.OPEN)),
        has_completed_stock_job=Exists(stock_jobs.filter(vehicle_id=OuterRef("pk"), status=GarageJob.Status.COMPLETED)),
        has_open_customer_job=Exists(customer_jobs.filter(vehicle_id=OuterRef("pk"), status=GarageJob.Status.OPEN)),
        effective_sale_price=Coalesce(
            Subquery(latest_sale_price_sq, output_field=money),
            F("confirmed_sale__sale_price"),
            zero,
            output_field=money,
        ),
        net_sale_received=ExpressionWrapper(
            Coalesce(Subquery(sale_received_sq, output_field=money), zero, output_field=money)
            - Coalesce(Subquery(sale_refunded_sq, output_field=money), zero, output_field=money),
            output_field=money,
        ),
    ).annotate(
        is_fully_paid_sold=Case(
            When(
                confirmed_sale__isnull=False,
                net_sale_received=F("effective_sale_price"),
                then=Value(True),
            ),
            default=Value(False),
            output_field=BooleanField(),
        ),
    )

    if context == "stock":
        vehicles = vehicles.filter(has_stock_purchase=True)
    elif context == "customer":
        vehicles = vehicles.filter(has_customer_job=True)
    if status == "in_work":
        if context == "stock":
            vehicles = vehicles.filter(has_open_stock_job=True)
        elif context == "customer":
            vehicles = vehicles.filter(has_open_customer_job=True)
        else:
            vehicles = vehicles.filter(Q(has_open_stock_job=True) | Q(has_open_customer_job=True))
    elif status == "unsold":
        vehicles = vehicles.filter(confirmed_sale__isnull=True)
    elif status == "sold":
        vehicles = vehicles.filter(confirmed_sale__isnull=False, is_fully_paid_sold=True)
    elif status == "advanced":
        vehicles = vehicles.filter(confirmed_sale__isnull=False, is_fully_paid_sold=False)
    elif status == "unpaid":
        from apps.garage.models import GarageCustomerCharge, GarageCustomerReceipt, GarageReceiptCorrection
        cust_charge_sq = GarageCustomerCharge.objects.filter(
            job_id=OuterRef("pk")
        ).order_by("-version").values("amount")[:1]
        cust_rec_orig_sq = GarageCustomerReceipt.objects.filter(
            job_id=OuterRef("pk")
        ).order_by().values("job_id").annotate(total=Sum("event__amount")).values("total")[:1]
        cust_rec_adj_sq = GarageReceiptCorrection.objects.filter(
            receipt__job_id=OuterRef("pk")
        ).order_by().values("receipt__job_id").annotate(
            total=Sum(
                Coalesce(F("replacement_event__amount"), zero, output_field=money)
                - F("previous_event__amount")
            )
        ).values("total")[:1]
        unpaid_customer_jobs = customer_jobs.annotate(
            _c_charge=Subquery(cust_charge_sq, output_field=money),
            _c_received=ExpressionWrapper(
                Coalesce(Subquery(cust_rec_orig_sq, output_field=money), zero, output_field=money)
                + Coalesce(Subquery(cust_rec_adj_sq, output_field=money), zero, output_field=money),
                output_field=money,
            ),
        ).filter(_c_charge__isnull=False, _c_charge__gt=F("_c_received"))
        vehicles = vehicles.annotate(
            has_unpaid_customer_job=Exists(unpaid_customer_jobs.filter(vehicle_id=OuterRef("pk"))),
        ).filter(
            Q(confirmed_sale__isnull=False, is_fully_paid_sold=False)
            | Q(has_unpaid_customer_job=True)
        )
    elif status == "purchased":
        vehicles = vehicles.filter(
            has_stock_purchase=True,
            confirmed_sale__isnull=True,
            has_open_stock_job=False,
            has_completed_stock_job=False,
            has_customer_job=False,
        )
    elif status == "customer_vehicles":
        vehicles = vehicles.filter(has_customer_job=True)

    if investor_id is not None:
        vehicles = vehicles.filter(_vehicle_matches_investor_q(investor_id)).distinct()
    vehicles = _apply_has_workers_filter(
        vehicles, actor=actor, company=company, scope=scope, has_workers=has_workers, work_date=work_date
    )
    if search:
        search_term = search.strip()
        latest_seller_corr = VehiclePurchaseCorrection.objects.filter(
            purchase_id=OuterRef("pk"),
            seller_name__isnull=False,
        ).order_by("-version", "-id").values("seller_name")[:1]
        latest_investor_override = VehiclePurchaseCorrection.objects.filter(
            purchase_id=OuterRef("pk"),
            has_investor_override=True,
        ).order_by("-version", "-id")
        search_jobs = customer_jobs.filter(contact_name__icontains=search_term).values("vehicle_id")
        search_purchases = purchases.annotate(
            effective_seller_name=Coalesce(
                Subquery(latest_seller_corr, output_field=CharField()),
                F("seller_name"),
                output_field=CharField(),
            ),
            effective_investor_name=Case(
                When(
                    Exists(latest_investor_override),
                    then=Subquery(latest_investor_override.values("investor__name")[:1], output_field=CharField(null=True)),
                ),
                default=F("investor__name"),
                output_field=CharField(null=True),
            ),
        ).filter(
            Q(effective_seller_name__icontains=search_term)
            | Q(effective_investor_name__icontains=search_term)
        ).values("vehicle_id")
        vehicles = vehicles.filter(
            Q(normalized_registration__icontains=normalize_registration(search_term))
            | Q(model__icontains=search_term)
            | Q(pk__in=search_jobs)
            | Q(pk__in=search_purchases)
        )

    # The page rows can be filtered and paginated, while the side-panel counts
    # continue to describe the full authorized Branch scope as before.
    summary_vehicles = Vehicle.objects.filter(tenant=company, is_active=True).select_related(
        "current_branch", "confirmed_sale",
    )
    summary_vehicles = _queryset_for_scope(summary_vehicles, scope=scope, branch_id=branch_id)
    summary_vehicles = summary_vehicles.annotate(
        has_stock_purchase=Exists(purchases.filter(vehicle_id=OuterRef("pk"))),
        has_customer_job=Exists(customer_jobs.filter(vehicle_id=OuterRef("pk"))),
        has_open_stock_job=Exists(stock_jobs.filter(vehicle_id=OuterRef("pk"), status=GarageJob.Status.OPEN)),
        has_completed_stock_job=Exists(stock_jobs.filter(vehicle_id=OuterRef("pk"), status=GarageJob.Status.COMPLETED)),
        has_open_customer_job=Exists(customer_jobs.filter(vehicle_id=OuterRef("pk"), status=GarageJob.Status.OPEN)),
        effective_sale_price=Coalesce(
            Subquery(latest_sale_price_sq, output_field=money),
            F("confirmed_sale__sale_price"),
            zero,
            output_field=money,
        ),
        net_sale_received=ExpressionWrapper(
            Coalesce(Subquery(sale_received_sq, output_field=money), zero, output_field=money)
            - Coalesce(Subquery(sale_refunded_sq, output_field=money), zero, output_field=money),
            output_field=money,
        ),
    ).annotate(
        is_fully_paid_sold=Case(
            When(
                confirmed_sale__isnull=False,
                net_sale_received=F("effective_sale_price"),
                then=Value(True),
            ),
            default=Value(False),
            output_field=BooleanField(),
        ),
    )
    summary_rows = list(
        summary_vehicles.values(
            "id",
            "confirmed_sale__id",
            "has_stock_purchase",
            "has_customer_job",
            "has_open_stock_job",
            "has_completed_stock_job",
            "has_open_customer_job",
            "is_fully_paid_sold",
        )
    )
    summary_counts = {
        "total": len(summary_rows),
        "stock_count": sum(1 for r in summary_rows if r["has_stock_purchase"]),
        "customer_count": sum(1 for r in summary_rows if r["has_customer_job"]),
        "in_work": sum(1 for r in summary_rows if r["has_open_stock_job"] or r["has_open_customer_job"]),
        "sold": sum(1 for r in summary_rows if r["confirmed_sale__id"] is not None and r["is_fully_paid_sold"]),
        "advanced": sum(1 for r in summary_rows if r["confirmed_sale__id"] is not None and not r["is_fully_paid_sold"]),
        "purchased": sum(
            1
            for r in summary_rows
            if r["has_stock_purchase"]
            and r["confirmed_sale__id"] is None
            and not r["has_open_stock_job"]
            and not r["has_completed_stock_job"]
            and not r["has_customer_job"]
        ),
        "stock_in_work": sum(1 for r in summary_rows if r["has_stock_purchase"] and r["has_open_stock_job"]),
        "stock_purchased": sum(
            1
            for r in summary_rows
            if r["has_stock_purchase"]
            and r["confirmed_sale__id"] is None
            and not r["has_open_stock_job"]
            and not r["has_completed_stock_job"]
            and not r["has_customer_job"]
        ),
        "stock_sold": sum(
            1
            for r in summary_rows
            if r["has_stock_purchase"] and r["confirmed_sale__id"] is not None and r["is_fully_paid_sold"]
        ),
        "stock_advanced": sum(
            1
            for r in summary_rows
            if r["has_stock_purchase"] and r["confirmed_sale__id"] is not None and not r["is_fully_paid_sold"]
        ),
    }

    from apps.inventory.models import StockMovement
    current_purchase_cost = VehiclePurchaseCorrection.objects.filter(
        purchase_id=OuterRef("purchase__pk")
    ).order_by("-version", "-id").values("purchase_cost")[:1]
    expense_amount_correction = VehicleExpenseCorrection.objects.filter(
        expense_id=OuterRef("pk")
    ).order_by("-version", "-id").values("amount")[:1]
    returned_expense_qs = StockMovement.objects.filter(
        vehicle_expense_id=OuterRef("pk"),
        movement_type=StockMovement.MovementType.RETURN_IN,
    )
    expense_total = VehicleExpense.objects.filter(
        tenant=company, vehicle_id=OuterRef("pk"), reversal__isnull=True, is_post_settlement=False,
    ).filter(
        ~Exists(returned_expense_qs)
    ).annotate(
        current_amount=Coalesce(Subquery(expense_amount_correction, output_field=money), F("amount"), output_field=money)
    ).order_by().values("vehicle_id").annotate(
        amount_total=Sum("current_amount")
    ).values("amount_total")[:1]
    cost_vehicles = summary_vehicles.annotate(
        current_purchase_cost=Coalesce(
            Subquery(current_purchase_cost, output_field=money), F("purchase__purchase_cost"), zero, output_field=money,
        ),
        current_expense_total=Coalesce(Subquery(expense_total, output_field=money), zero, output_field=money),
    ).annotate(
        current_total_cost=ExpressionWrapper(F("current_purchase_cost") + F("current_expense_total"), output_field=money)
    ).filter(has_stock_purchase=True)

    all_summary_vehicle_ids = summary_vehicles.order_by().values_list("id", flat=True)
    if scope.is_company_reader:
        inaccessible_cost_vehicles = set()
        inaccessible_stock_cost_vehicles = set()
    else:
        inaccessible_cost_vehicles = set(VehiclePurchase.objects.filter(
            tenant=company, vehicle_id__in=all_summary_vehicle_ids, reversal__isnull=True,
        ).exclude(branch_id__in=scope.allowed_branch_ids).values_list("vehicle_id", flat=True))
        inaccessible_cost_vehicles.update(VehicleExpense.objects.filter(
            tenant=company, vehicle_id__in=all_summary_vehicle_ids, reversal__isnull=True,
        ).exclude(branch_id__in=scope.allowed_branch_ids).values_list("vehicle_id", flat=True))
        inaccessible_cost_vehicles.update(GarageJob.objects.filter(
            tenant=company, vehicle_id__in=all_summary_vehicle_ids,
        ).exclude(branch_id__in=scope.allowed_branch_ids).values_list("vehicle_id", flat=True))
        stock_summary_vehicle_ids = set(
            summary_vehicles.filter(purchase__isnull=False).order_by().values_list("id", flat=True)
        )
        inaccessible_stock_cost_vehicles = inaccessible_cost_vehicles & stock_summary_vehicle_ids
    stock_total_cost = (
        None
        if inaccessible_stock_cost_vehicles
        else sum(
            (val or Decimal("0.00") for val in cost_vehicles.values_list("current_total_cost", flat=True)),
            Decimal("0.00"),
        )
    )
    customer_job_counts = customer_jobs.aggregate(
        total=Count("id"),
        open=Count("id", filter=Q(status=GarageJob.Status.OPEN)),
        completed=Count("id", filter=Q(status=GarageJob.Status.COMPLETED)),
    )
    summary_counts.update({
        "customer_jobs": customer_job_counts["total"] or 0,
        "open_customer_jobs": customer_job_counts["open"] or 0,
        "completed_customer_jobs": customer_job_counts["completed"] or 0,
        "stock_total_cost": format(stock_total_cost or Decimal("0.00"), ".2f") if stock_total_cost is not None else None,
    })

    paginator = Paginator(vehicles.order_by("-created_at", "-id"), 20)
    try:
        page_obj = paginator.page(page)
    except EmptyPage as exc:
        raise NotFound("Vehicle page not found.") from exc
    rows = list(page_obj.object_list)
    vehicle_ids = [row.pk for row in rows]
    purchase_rows = VehiclePurchase.objects.filter(
        tenant=company, vehicle_id__in=vehicle_ids, reversal__isnull=True,
    ).select_related("investor", "branch").prefetch_related(
        "corrections", "corrections__investor", "corrections__investor_share_agreement"
    )
    job_rows = GarageJob.objects.filter(
        tenant=company, vehicle_id__in=vehicle_ids,
    ).select_related("branch").order_by("-created_at", "-id")
    expense_rows = VehicleExpense.objects.filter(
        tenant=company, vehicle_id__in=vehicle_ids, reversal__isnull=True, is_post_settlement=False,
    ).select_related("branch").prefetch_related("corrections", "stock_movements")
    if not scope.is_company_reader:
        purchase_rows = purchase_rows.filter(branch_id__in=scope.allowed_branch_ids)
        job_rows = job_rows.filter(branch_id__in=scope.allowed_branch_ids)
        expense_rows = expense_rows.filter(branch_id__in=scope.allowed_branch_ids)

    purchase_by_vehicle = {row.vehicle_id: row for row in purchase_rows}
    jobs_by_vehicle = {}
    for row in job_rows:
        jobs_by_vehicle.setdefault(row.vehicle_id, []).append(row)
    expenses_by_vehicle = {}
    for row in expense_rows:
        expenses_by_vehicle.setdefault(row.vehicle_id, []).append(row)

    # Customer Job money is derived only from the Branch-scoped Jobs already loaded
    # for this page, so an inaccessible Branch source never contributes a partial total.
    customer_job_ids = [
        row.pk for jobs in jobs_by_vehicle.values() for row in jobs
        if row.context == GarageJob.Context.EXTERNAL_CUSTOMER
    ]
    cost_by_job = {}
    charge_by_job = {}
    received_by_job = {}
    if customer_job_ids:
        from apps.inventory.models import StockMovement

        returned_cost_qs = StockMovement.objects.filter(
            garage_cost_id=OuterRef("pk"),
            movement_type=StockMovement.MovementType.RETURN_IN,
        )
        cost_rows = list(
            GarageCustomerCost.objects.filter(
                job_id__in=customer_job_ids,
                cancellation__isnull=True,
            )
            .filter(~Exists(returned_cost_qs))
            .order_by("created_at", "id")
            .values("id", "job_id", "amount")
        )
        current_cost_amount = {row["id"]: row["amount"] for row in cost_rows}
        cost_job_by_cost = {row["id"]: row["job_id"] for row in cost_rows}
        for correction in GarageCustomerCostCorrection.objects.filter(
            cost_id__in=list(current_cost_amount),
        ).order_by("version", "id").values("cost_id", "amount"):
            current_cost_amount[correction["cost_id"]] = correction["amount"]
        for cost_id, amount in current_cost_amount.items():
            job_id = cost_job_by_cost[cost_id]
            cost_by_job[job_id] = cost_by_job.get(job_id, Decimal("0.00")) + Decimal(amount)
        for charge in GarageCustomerCharge.objects.filter(
            job_id__in=customer_job_ids,
        ).order_by("version", "id").values("job_id", "amount"):
            charge_by_job[charge["job_id"]] = Decimal(charge["amount"])
        for receipt in GarageCustomerReceipt.objects.filter(
            job_id__in=customer_job_ids,
        ).values("job_id").annotate(total=Sum("event__amount")):
            received_by_job[receipt["job_id"]] = Decimal(receipt["total"] or Decimal("0.00"))
        for correction in GarageReceiptCorrection.objects.filter(
            receipt__job_id__in=customer_job_ids,
        ).values("receipt__job_id").annotate(
            previous=Sum("previous_event__amount"), replacement=Sum("replacement_event__amount"),
        ):
            job_id = correction["receipt__job_id"]
            received_by_job[job_id] = (
                received_by_job.get(job_id, Decimal("0.00"))
                - Decimal(correction["previous"] or Decimal("0.00"))
                + Decimal(correction["replacement"] or Decimal("0.00"))
            )

    # Batched worker summary for visible page vehicles (permission-gated)
    worker_summary_by_vehicle = None
    from django.core.exceptions import PermissionDenied as _DjangoPermissionDenied
    from django.db.models import Count as _Count
    from django.http import Http404 as _Http404
    from rest_framework.exceptions import PermissionDenied as _DRFPermissionDenied
    from apps.garage.models import VehicleWorkMember as _VehicleWorkMember
    try:
        require_action(actor, "labour.person.read", company=company)
        work_qs = _VehicleWorkMember.objects.filter(
            work_day__tenant=company,
            work_day__vehicle_id__in=vehicle_ids,
            is_active=True,
        )
        if not scope.is_company_reader:
            work_qs = work_qs.filter(
                work_day__branch_id__in=scope.allowed_branch_ids,
                person__branch_id__in=scope.allowed_branch_ids,
            )
        worker_summary_by_vehicle = {
            row["work_day__vehicle_id"]: {
                "worker_count": row["workers"],
                "work_days": row["days"],
                "worker_days": row["worker_days"],
            }
            for row in work_qs.values("work_day__vehicle_id").annotate(
                workers=_Count("person_id", distinct=True),
                days=_Count("work_day__work_date", distinct=True),
                worker_days=_Count("id"),
            )
        }
    except (_DjangoPermissionDenied, _DRFPermissionDenied, _Http404):
        worker_summary_by_vehicle = None

    projected_rows = []
    for vehicle in rows:
        purchase = purchase_by_vehicle.get(vehicle.pk)
        jobs_for_vehicle = jobs_by_vehicle.get(vehicle.pk, [])
        customer_jobs_for_vehicle = [row for row in jobs_for_vehicle if row.context == GarageJob.Context.EXTERNAL_CUSTOMER]
        stock_jobs_for_vehicle = [row for row in jobs_for_vehicle if row.context == GarageJob.Context.STOCK]
        contexts = []
        if purchase:
            contexts.append("STOCK")
        if customer_jobs_for_vehicle:
            contexts.append("EXTERNAL_CUSTOMER")

        customer_cost_value = Decimal("0.00")
        customer_charge_value = Decimal("0.00")
        customer_received_value = Decimal("0.00")
        customer_charged = False
        with localcontext() as customer_context:
            customer_context.prec = 80
            for customer_job in customer_jobs_for_vehicle:
                customer_cost_value += cost_by_job.get(customer_job.pk, Decimal("0.00"))
                customer_received_value += received_by_job.get(customer_job.pk, Decimal("0.00"))
                if customer_job.pk in charge_by_job:
                    customer_charge_value += charge_by_job[customer_job.pk]
                    customer_charged = True
        customer_phone = None
        if len(customer_jobs_for_vehicle) == 1:
            customer_phone = customer_jobs_for_vehicle[0].contact_phone or None

        if vehicle.pk in inaccessible_cost_vehicles:
            total_cost = None
            purchase_cost = None
            expenses_total = None
            purchase_cost_value = None
            expense_cost_value = None
        else:
            purchase_correction = max(purchase.corrections.all(), key=lambda row: (row.version, str(row.pk)), default=None) if purchase else None
            with localcontext() as context:
                context.prec = 80
                purchase_cost_value = Decimal(
                    purchase_correction.purchase_cost if purchase_correction
                    else purchase.purchase_cost if purchase else Decimal("0.00")
                )
                expense_cost_value = Decimal("0.00")
                for expense in expenses_by_vehicle.get(vehicle.pk, []):
                    if _is_expense_stock_returned(expense):
                        continue
                    correction = max(expense.corrections.all(), key=lambda row: (row.version, str(row.pk)), default=None)
                    expense_cost_value += Decimal(correction.amount if correction else expense.amount)
                purchase_cost = format(purchase_cost_value, ".2f") if purchase else None
                expenses_total = format(expense_cost_value, ".2f") if (purchase or expense_cost_value > 0) else None
                if purchase:
                    # A Stock Vehicle keeps its Purchase plus Vehicle Expense costing.
                    total_cost = format(purchase_cost_value + expense_cost_value, ".2f")
                else:
                    # A Customer Vehicle has no Purchase; approved Job costs are the
                    # money placed into the Vehicle, matching the Stock card meaning.
                    total_cost = format(expense_cost_value + customer_cost_value, ".2f")

        confirmed_sale = getattr(vehicle, "confirmed_sale", None)
        sale_pay_status = _sale_payment_status(confirmed_sale)
        if confirmed_sale is not None:
            row_status = "SOLD" if sale_pay_status == "PAID" else "ADVANCED"
        elif any(row.status == GarageJob.Status.OPEN for row in stock_jobs_for_vehicle):
            row_status = "IN_WORK"
        elif any(row.status == GarageJob.Status.OPEN for row in customer_jobs_for_vehicle):
            row_status = "IN_SERVICE"
        elif customer_jobs_for_vehicle or any(row.status == GarageJob.Status.COMPLETED for row in stock_jobs_for_vehicle):
            row_status = "COMPLETED"
        elif purchase:
            row_status = "PURCHASED"
        else:
            row_status = "REGISTERED"

        effective_purchase = _purchase_effective_state(purchase) if purchase else None
        sale_summary = _sale_position_summary(confirmed_sale) if confirmed_sale is not None else None
        sale_effective = _sale_effective_state(confirmed_sale) if confirmed_sale is not None else None
        handover_state = _sale_handover_state(confirmed_sale)
        days_to_handover = None
        if (
            effective_purchase is not None
            and handover_state["is_handed_over"]
            and handover_state["handover_at"] is not None
        ):
            purchased_local = timezone.localdate(effective_purchase["purchased_at"], VEHICLE_FINANCIAL_TIME_ZONE)
            handover_local = timezone.localdate(handover_state["handover_at"], VEHICLE_FINANCIAL_TIME_ZONE)
            days_to_handover = max(0, (handover_local - purchased_local).days)
        gross_profit_str = None
        net_profit_str = None
        if (
            sale_summary is not None
            and purchase is not None
            and vehicle.pk not in inaccessible_cost_vehicles
            and purchase_cost_value is not None
            and expense_cost_value is not None
        ):
            with localcontext() as context:
                context.prec = 80
                sp_val = Decimal(sale_summary["sale_price"])
                gross_profit_str = format(sp_val - purchase_cost_value, ".2f")
                net_profit_str = format(sp_val - purchase_cost_value - expense_cost_value, ".2f")
        if context == "customer":
            display_type = "Customer"
            person = "Multiple jobs" if len(customer_jobs_for_vehicle) > 1 else customer_jobs_for_vehicle[0].contact_name if customer_jobs_for_vehicle else "—"
            person_label = "Customer"
        elif context == "stock":
            display_type = "Stock / Investor"
            person = (
                effective_purchase["investor"].name
                if effective_purchase and effective_purchase["investor_id"]
                else effective_purchase["seller_name"] if effective_purchase else "—"
            )
            person_label = "Investor" if effective_purchase and effective_purchase["investor_id"] else "Seller"
        elif effective_purchase:
            display_type = "Stock / Investor"
            person = (
                effective_purchase["investor"].name
                if effective_purchase["investor_id"]
                else effective_purchase["seller_name"]
            )
            person_label = "Investor" if effective_purchase["investor_id"] else "Seller"
        elif customer_jobs_for_vehicle:
            display_type = "Customer"
            person = "Multiple jobs" if len(customer_jobs_for_vehicle) > 1 else customer_jobs_for_vehicle[0].contact_name
            person_label = "Customer"
        else:
            display_type = "Vehicle"
            person = "—"
            person_label = "Source"

        projected_rows.append({
            **_vehicle_data(vehicle),
            "contexts": contexts,
            "type": display_type,
            "person": person,
            "person_label": person_label,
            "status": row_status,
            "purchase_cost": purchase_cost,
            "acquisition_cost": purchase_cost,
            "expenses_total": expenses_total,
            "total_cost": total_cost,
            "sale_price": sale_summary["sale_price"] if sale_summary else None,
            "collected_amount": sale_summary["net_received"] if sale_summary else None,
            "pending_receivable": sale_summary["receivable"] if sale_summary else None,
            "gross_profit": gross_profit_str,
            "net_profit": net_profit_str,
            "purchased_at": effective_purchase["purchased_at"].isoformat() if effective_purchase else None,
            "sold_at": sale_effective["sold_at"].isoformat() if sale_effective and sale_effective["sold_at"] else None,
            "days_to_handover": days_to_handover,
            "financial_available": vehicle.pk not in inaccessible_cost_vehicles,
            "customer_job_count": len(customer_jobs_for_vehicle),
            "customer_contact": (
                "Multiple jobs" if len(customer_jobs_for_vehicle) > 1
                else customer_jobs_for_vehicle[0].contact_name if customer_jobs_for_vehicle else None
            ),
            "customer_phone": customer_phone,
            "customer_status": (
                "IN_SERVICE" if any(row.status == GarageJob.Status.OPEN for row in customer_jobs_for_vehicle)
                else "COMPLETED" if customer_jobs_for_vehicle else None
            ),
            "customer_cost_total": (
                format(customer_cost_value, ".2f") if customer_jobs_for_vehicle else None
            ),
            "customer_charge_total": format(customer_charge_value, ".2f") if customer_charged else None,
            "customer_received_total": (
                format(customer_received_value, ".2f") if customer_jobs_for_vehicle else None
            ),
            "customer_outstanding_total": (
                format(customer_charge_value - customer_received_value, ".2f") if customer_charged else None
            ),
            "worker_count": (
                worker_summary_by_vehicle.get(vehicle.pk, {}).get("worker_count", 0)
                if worker_summary_by_vehicle is not None
                else None
            ),
            "work_days": (
                worker_summary_by_vehicle.get(vehicle.pk, {}).get("work_days", 0)
                if worker_summary_by_vehicle is not None
                else None
            ),
            "worker_days": (
                worker_summary_by_vehicle.get(vehicle.pk, {}).get("worker_days", 0)
                if worker_summary_by_vehicle is not None
                else None
            ),
        })

    return summary_counts, projected_rows, {
        "count": paginator.count,
        "page": page_obj.number,
        "has_next": page_obj.has_next(),
        "has_previous": page_obj.has_previous(),
    }


def get_vehicle(*, actor, company_id, vehicle_id):
    company = Tenant.objects.filter(pk=company_id, is_active=True).first()
    if company is None:
        raise NotFound("Company not found.")
    vehicle = Vehicle.objects.filter(tenant=company, pk=vehicle_id, is_active=True).select_related(
        "current_branch", "confirmed_sale"
    ).first()
    if vehicle is None:
        raise NotFound("Vehicle not found.")
    require_action(
        actor,
        "vehicle.read",
        company=company,
        branch=vehicle.current_branch,
        resource=vehicle,
    )
    return _vehicle_data(vehicle)


def _sale_position_summary(sale):
    if sale is None:
        return None
    correction = max(sale.corrections.all(), key=lambda row: (row.version, str(row.pk)), default=None)
    with localcontext() as context:
        context.prec = 80
        price = Decimal(correction.sale_price if correction else sale.sale_price)
        received = sum((Decimal(row.amount) for row in sale.receipts.all()), Decimal("0.00"))
        refunded = sum((Decimal(row.amount) for row in sale.refunds.all()), Decimal("0.00"))
        net_received = received - refunded
        return {
            "sale_price": format(price, ".2f"),
            "net_received": format(net_received, ".2f"),
            "receivable": format(max(Decimal("0.00"), price - net_received), ".2f"),
            "refund_payable": format(max(Decimal("0.00"), net_received - price), ".2f"),
            "correction_version": correction.version if correction else 0,
        }


def _build_vehicle_financial_source_payload(*, company, vehicle, purchase, expenses, sale, sale_data=None):
    with localcontext() as context:
        context.prec = 80
        purchase_cost = Decimal("0.00")
        purchase_investor_fund = Decimal("0.00")
        purchase_running_capital = Decimal("0.00")
        investor_fund_cost = Decimal("0.00")
        running_capital_cost = Decimal("0.00")
        purchase_version = 0
        if purchase:
            correction = max(purchase.corrections.all(), key=lambda row: (row.version, str(row.pk)), default=None)
            purchase_cost = Decimal(correction.purchase_cost if correction else purchase.purchase_cost)
            purchase_investor_fund = Decimal(correction.investor_fund_amount if correction else purchase.investor_fund_amount)
            purchase_running_capital = Decimal(correction.running_capital_amount if correction else purchase.running_capital_amount)
            investor_fund_cost = purchase_investor_fund
            running_capital_cost = purchase_running_capital
            purchase_version = correction.version if correction else 0

        unfunded_purchase_cost = max(
            Decimal("0.00"),
            purchase_cost - purchase_investor_fund - purchase_running_capital,
        )

        expense_cost = Decimal("0.00")
        expense_versions = []
        for expense in sorted(expenses, key=lambda row: str(row.pk)):
            if (
                getattr(expense, "is_post_settlement", False)
                or _is_expense_stock_returned(expense)
                or _expense_reversal(expense) is not None
            ):
                continue
            correction = max(expense.corrections.all(), key=lambda row: (row.version, str(row.pk)), default=None)
            expense_cost += Decimal(correction.amount if correction else expense.amount)
            investor_fund_cost += Decimal(correction.investor_fund_amount if correction else expense.investor_fund_amount)
            running_capital_cost += Decimal(correction.running_capital_amount if correction else expense.running_capital_amount)
            expense_versions.append({"expense_id": str(expense.pk), "version": correction.version if correction else 0})

        total_cost = purchase_cost + expense_cost
        if sale_data is None and sale is not None:
            sale_data = _sale_position_summary(sale)
        result = Decimal(sale_data["sale_price"]) - total_cost if sale_data else None
    if purchase is None:
        status = "NOT_PURCHASED"
    elif sale_data is None:
        status = "NOT_SOLD"
    elif Decimal(sale_data["refund_payable"]) > 0:
        status = "REFUND_PENDING"
    elif Decimal(sale_data["receivable"]) > 0:
        status = "PROVISIONAL_COLLECTION"
    elif result < 0:
        status = "LOSS_REVIEW_REQUIRED"
    else:
        status = "READY_FOR_REVIEW"

    purchase_state = _purchase_effective_state(purchase) if purchase else None
    payload = {
        "vehicle_id": str(vehicle.pk),
        "company_id": str(company.pk),
        "branch_id": str(vehicle.current_branch_id),
        "purchase_id": str(purchase.pk) if purchase else None,
        "investor_id": str(purchase_state["investor_id"]) if purchase_state and purchase_state["investor_id"] else None,
        "investor_share_agreement_id": (
            str(purchase_state["investor_share_agreement_id"])
            if purchase_state and purchase_state["investor_share_agreement_id"] else None
        ),
        "investor_share_percentage_snapshot": (
            format(purchase_state["investor_share_percentage_snapshot"], ".4f")
            if purchase_state and purchase_state["investor_share_percentage_snapshot"] is not None else None
        ),
        "profit_share_status": (
            "AGREEMENT_SNAPSHOT_MISSING"
            if purchase_state and purchase_state["investor_id"] and purchase_state["investor_share_percentage_snapshot"] is None
            else "NOT_APPLICABLE" if purchase_state and not purchase_state["investor_id"]
            else "AVAILABLE" if purchase_state else "NOT_PURCHASED"
        ),
        "sale_id": str(sale.pk) if sale else None,
        "sale_effective_date": (
            timezone.localdate(_sale_effective_state(sale)["sold_at"], VEHICLE_FINANCIAL_TIME_ZONE).isoformat()
            if sale
            else None
        ),
        "purchase_cost": format(purchase_cost, ".2f"),
        "vehicle_expense_cost": format(expense_cost, ".2f"),
        "total_vehicle_cost": format(total_cost, ".2f"),
        "investor_fund_cost": format(investor_fund_cost, ".2f"),
        "running_capital_cost": format(running_capital_cost, ".2f"),
        "unfunded_purchase_cost": format(unfunded_purchase_cost, ".2f"),
        "sale_price": sale_data["sale_price"] if sale_data else None,
        "actual_net_collection": sale_data["net_received"] if sale_data else "0.00",
        "buyer_receivable": sale_data["receivable"] if sale_data else None,
        "buyer_refund_payable": sale_data["refund_payable"] if sale_data else None,
        "calculated_result": format(result, ".2f") if result is not None else None,
        "status": status,
        "settlement_eligible": False,
        "purchase_correction_version": purchase_version,
        "expense_correction_versions": expense_versions,
        "sale_correction_version": sale_data["correction_version"] if sale_data else 0,
    }
    payload["source_version"] = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return payload, investor_fund_cost, running_capital_cost, result


_SOURCE_FINGERPRINT_KEYS = (
    "vehicle_id",
    "company_id",
    "branch_id",
    "purchase_id",
    "investor_id",
    "investor_share_agreement_id",
    "investor_share_percentage_snapshot",
    "profit_share_status",
    "sale_id",
    "sale_effective_date",
    "purchase_cost",
    "vehicle_expense_cost",
    "total_vehicle_cost",
    "investor_fund_cost",
    "running_capital_cost",
    "unfunded_purchase_cost",
    "sale_price",
    "actual_net_collection",
    "buyer_receivable",
    "buyer_refund_payable",
    "calculated_result",
    "status",
    "settlement_eligible",
    "purchase_correction_version",
    "expense_correction_versions",
    "sale_correction_version",
)


def _hash_vehicle_financial_payload(payload):
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _is_financial_neutral_purchase_correction(corr):
    return bool(
        getattr(corr, "is_post_recovery_reconciled", False)
        and corr.purchase_cost == corr.previous_purchase_cost
        and corr.investor_fund_amount == corr.previous_investor_fund_amount
        and corr.running_capital_amount == corr.previous_running_capital_amount
        and not corr.has_investor_override
    )


def _is_financial_neutral_expense_correction(corr):
    return bool(
        getattr(corr, "is_post_recovery_reconciled", False)
        and corr.amount == corr.previous_amount
        and corr.investor_fund_amount == corr.previous_investor_fund_amount
        and corr.running_capital_amount == corr.previous_running_capital_amount
        and not corr.has_investor_override
    )


def _matches_payload_with_versions(*, stored_version, payload, active_expenses):
    base_payloads = [{k: payload[k] for k in _SOURCE_FINGERPRINT_KEYS}]
    if payload.get("unfunded_purchase_cost") == "0.00":
        legacy_base = {k: payload[k] for k in _SOURCE_FINGERPRINT_KEYS if k != "unfunded_purchase_cost"}
        if _hash_vehicle_financial_payload(legacy_base) == stored_version:
            return True
        base_payloads.append(legacy_base)
    current_versions = list(payload["expense_correction_versions"])
    if _hash_vehicle_financial_payload(base_payloads[0]) == stored_version:
        return True
    if len(current_versions) < 2:
        return False

    if len(current_versions) <= 6:
        for perm in itertools.permutations(current_versions):
            perm_list = list(perm)
            for base_payload in base_payloads:
                if perm_list == current_versions and "unfunded_purchase_cost" in base_payload:
                    continue
                candidate = dict(base_payload, expense_correction_versions=perm_list)
                if _hash_vehicle_financial_payload(candidate) == stored_version:
                    return True
        return False

    version_by_id = {entry["expense_id"]: entry for entry in current_versions}
    candidate_orders = (
        sorted(active_expenses, key=lambda row: (getattr(row, "created_at", 0) or 0, str(row.pk))),
        sorted(active_expenses, key=lambda row: (getattr(row, "created_at", 0) or 0, str(row.pk)), reverse=True),
        sorted(active_expenses, key=lambda row: (getattr(row, "effective_at", 0) or 0, str(row.pk))),
        sorted(active_expenses, key=lambda row: (getattr(row, "effective_at", 0) or 0, str(row.pk)), reverse=True),
    )
    for ordered_rows in candidate_orders:
        candidate_list = [version_by_id[str(row.pk)] for row in ordered_rows if str(row.pk) in version_by_id]
        for base_payload in base_payloads:
            if candidate_list == current_versions and "unfunded_purchase_cost" in base_payload:
                continue
            candidate = dict(base_payload, expense_correction_versions=candidate_list)
            if _hash_vehicle_financial_payload(candidate) == stored_version:
                return True
    return False


def _matches_vehicle_financial_source_version(*, stored_version, payload, expenses, purchase=None):
    """Compare stored source hashes without rewriting history or masking source edits.

    Records confirmed prior to deterministic expense sorting, ``unfunded_purchase_cost``,
    or pure metadata-only corrections carry equivalent payloads; accept only exact
    financial equivalents otherwise fail closed.
    """
    if not stored_version:
        return False
    if stored_version == payload["source_version"]:
        return True
    active_expenses = [
        exp for exp in expenses
        if not getattr(exp, "is_post_settlement", False)
        and not _is_expense_stock_returned(exp)
        and _expense_reversal(exp) is None
    ]
    if _matches_payload_with_versions(
        stored_version=stored_version, payload=payload, active_expenses=active_expenses,
    ):
        return True

    # Also allow stepping back over trailing pure-metadata corrections that skipped recovery churn.
    p_versions = [payload["purchase_correction_version"]]
    if purchase is not None:
        p_corrs = sorted(purchase.corrections.all(), key=lambda r: (r.version, str(r.pk)), reverse=True)
        for corr in p_corrs:
            if not _is_financial_neutral_purchase_correction(corr):
                break
            p_versions.append(max(0, corr.version - 1))

    exp_version_options = []
    for entry in payload["expense_correction_versions"]:
        exp_obj = next((e for e in active_expenses if str(e.pk) == entry["expense_id"]), None)
        opts = [entry["version"]]
        if exp_obj is not None:
            e_corrs = sorted(exp_obj.corrections.all(), key=lambda r: (r.version, str(r.pk)), reverse=True)
            for corr in e_corrs:
                if not _is_financial_neutral_expense_correction(corr):
                    break
                opts.append(max(0, corr.version - 1))
        exp_version_options.append([(entry["expense_id"], v) for v in opts])

    has_metadata_versions = len(p_versions) > 1 or any(len(opts) > 1 for opts in exp_version_options)
    if not has_metadata_versions:
        return False

    for pv in p_versions:
        exp_combos = itertools.product(*exp_version_options) if exp_version_options else [()]
        for combo in exp_combos:
            alt_payload = dict(
                payload,
                purchase_correction_version=pv,
                expense_correction_versions=[
                    {"expense_id": eid, "version": ver} for eid, ver in combo
                ],
            )
            if _matches_payload_with_versions(
                stored_version=stored_version, payload=alt_payload, active_expenses=active_expenses,
            ):
                return True
    return False


def get_vehicle_financial_position(
    *, actor, company_id, vehicle_id, authorized_investor_id=None, skip_branch_read_check=False,
):
    """Read current source amounts; this preview never confirms or posts Profit."""
    company = Tenant.objects.filter(pk=company_id, is_active=True).first()
    if company is None:
        raise NotFound("Company not found.")
    vehicle = Vehicle.objects.filter(tenant=company, pk=vehicle_id).select_related("current_branch").first()
    if vehicle is None:
        raise NotFound("Vehicle not found.")

    purchase = VehiclePurchase.objects.filter(tenant=company, vehicle=vehicle, reversal__isnull=True).select_related(
        "branch", "investor", "investor_share_agreement"
    ).prefetch_related("corrections", "corrections__investor", "corrections__investor_share_agreement").first()
    expenses = list(VehicleExpense.objects.filter(tenant=company, vehicle=vehicle).select_related(
        "branch", "reversal", "category", "investor",
    ).prefetch_related("corrections", "corrections__category", "corrections__investor", "stock_movements"))
    sale = VehicleSale.objects.filter(tenant=company, vehicle=vehicle, reversal__isnull=True).select_related(
        "branch", "vehicle"
    ).prefetch_related("corrections", "receipts", "refunds").first()

    if authorized_investor_id is None and not skip_branch_read_check:
        # A moved Vehicle can have financial sources owned by other Branches.
        # Authorize every source Branch before returning their combined figures.
        branches = {vehicle.current_branch_id: vehicle.current_branch}
        for source in ([purchase] if purchase else []) + expenses + ([sale] if sale else []):
            branches[source.branch_id] = source.branch
        for branch in branches.values():
            require_action(actor, "vehicle.read", company=company, branch=branch)
    purchase_state = _purchase_effective_state(purchase) if purchase else None
    effective_purchase_investor_id = purchase_state["investor_id"] if purchase_state else None
    effective_purchase_snapshot = purchase_state["investor_share_percentage_snapshot"] if purchase_state else None
    if authorized_investor_id is not None:
        from apps.investment.models import VehicleResultConfirmation as _VRC

        has_confirmed_result = _VRC.objects.filter(
            tenant=company, vehicle=vehicle, investor_id=authorized_investor_id,
        ).exists()
        if (
            (effective_purchase_investor_id is None or str(effective_purchase_investor_id) != str(authorized_investor_id))
            and not any(
                _expense_reversal(row) is None
                and str(_expense_effective_state(row)["investor_id"] or "") == str(authorized_investor_id)
                for row in expenses
            )
            and not has_confirmed_result
        ):
            # Investor self-service is authorized only by its server-resolved binding
            # and by the purchase's, expense's, or confirmed result's Investor ownership link.
            raise NotFound("Vehicle not found.")

    sale_data = _sale_data(sale) if sale else None
    payload, investor_fund_cost, running_capital_cost, result = _build_vehicle_financial_source_payload(
        company=company, vehicle=vehicle, purchase=purchase, expenses=expenses, sale=sale, sale_data=sale_data,
    )
    with localcontext() as context:
        context.prec = 80
        post_settlement_company_cost = sum(
            (
                Decimal(_expense_effective_state(row)["amount"])
                for row in expenses
                if getattr(row, "is_post_settlement", False)
                and _expense_reversal(row) is None
                and not _is_expense_stock_returned(row)
            ),
            Decimal("0.00"),
        )
    payload["post_settlement_company_cost"] = format(post_settlement_company_cost, ".2f")
    # Expense-only Investor funding has no Purchase agreement snapshot. Keep
    # this review flag outside the historical source fingerprint, but never
    # present an earlier Company-only confirmation as a current result.
    expense_investors = {
        _expense_effective_state(row)["investor_id"]
        for row in expenses
        if _expense_reversal(row) is None
        and not getattr(row, "is_post_settlement", False)
        and not _is_expense_stock_returned(row)
        and _expense_effective_state(row)["investor_id"]
    }
    unmatched_investor = bool(expense_investors and (
        purchase is None or effective_purchase_investor_id is None
        or expense_investors != {effective_purchase_investor_id}
    ))
    if unmatched_investor:
        payload["profit_share_status"] = "AGREEMENT_SNAPSHOT_MISSING"
    # A calculation for review is not a confirmation, cash movement or Fund
    # debit. Keep it outside the source fingerprint so this additive projection
    # does not invalidate already-confirmed immutable source versions.
    payload["suggested_loss_split"] = None
    if not unmatched_investor and result is not None and result < 0 and purchase is not None and (
        effective_purchase_investor_id is None or effective_purchase_snapshot is not None
    ):
        from apps.investment.finance import calculate_vehicle_shares

        suggested = calculate_vehicle_shares(
            result=result, investor_percentage=effective_purchase_snapshot,
        )
        payload["suggested_loss_split"] = {
            "investor_loss": format(suggested.investor_share.copy_abs(), ".2f"),
            "company_loss": format(suggested.company_share.copy_abs(), ".2f"),
        }
    from apps.investment.models import VehicleResultConfirmation
    latest_result = (
        VehicleResultConfirmation.objects.filter(
            tenant=company, sale=sale,
        ).order_by("-version", "-id").first()
        if sale is not None
        else None
    )
    payload["confirmed_result"] = None
    if latest_result is not None:
        paid_total = Decimal("0.00")
        loss_offset_total = Decimal("0.00")
        future_adjustment_total = Decimal("0.00")
        exit_profit_paid_total = Decimal("0.00")
        overdraft_refill_total = Decimal("0.00")
        if latest_result.investor_id is not None and latest_result.sale_id is not None and sale is not None:
            from apps.investment.services import _investor_sale_profit_remaining

            (
                effective_remaining,
                paid_total,
                loss_offset_total,
                future_adjustment_total,
                exit_profit_paid_total,
                overdraft_refill_total,
            ) = _investor_sale_profit_remaining(
                company=company,
                investor_id=latest_result.investor_id,
                result=latest_result,
                sale=sale,
            )
            with localcontext() as context:
                context.prec = 80
                remaining_share = max(Decimal("0.00"), Decimal(effective_remaining))
                overpaid_share = max(
                    Decimal("0.00"),
                    Decimal(paid_total)
                    + Decimal(loss_offset_total)
                    + Decimal(future_adjustment_total)
                    + Decimal(overdraft_refill_total)
                    + Decimal(exit_profit_paid_total)
                    - max(Decimal("0.00"), Decimal(latest_result.investor_share_amount)),
                )
        else:
            remaining_share = Decimal("0.00")
            overpaid_share = Decimal("0.00")
        payload["confirmed_result"] = {
            "id": str(latest_result.pk),
            "version": latest_result.version,
            "source_version": latest_result.source_version,
            "is_current": not unmatched_investor and _matches_vehicle_financial_source_version(
                stored_version=latest_result.source_version,
                payload=payload,
                expenses=expenses,
                purchase=purchase,
            ),
            "result_kind": latest_result.result_kind,
            "result_amount": format(latest_result.result_amount, ".2f"),
            "investor_share_amount": format(latest_result.investor_share_amount, ".2f"),
            "investor_profit_paid": format(paid_total, ".2f"),
            "investor_loss_offset_applied": format(loss_offset_total, ".2f"),
            "investor_future_adjustment_applied": format(future_adjustment_total, ".2f"),
            "investor_overdraft_refill_applied": format(overdraft_refill_total, ".2f"),
            "investor_profit_remaining": format(remaining_share, ".2f"),
            "investor_profit_overpaid": format(overpaid_share, ".2f"),
            "company_share_amount": format(latest_result.company_share_amount, ".2f"),
            "suggested_investor_loss": format(latest_result.suggested_investor_loss, ".2f") if latest_result.suggested_investor_loss is not None else None,
            "suggested_company_loss": format(latest_result.suggested_company_loss, ".2f") if latest_result.suggested_company_loss is not None else None,
            "confirmed_at": latest_result.confirmed_at.isoformat(),
            "reason": latest_result.reason,
        }
    from apps.investment.models import (
        VehicleCapitalRecovery,
        VehicleCompanyLossFundAllocation,
        VehiclePrincipalRefundDebit,
    )
    recovery_rows = VehicleCapitalRecovery.objects.filter(
        tenant_id=company_id, sale_id=payload["sale_id"], reversal__isnull=True,
    )
    recovered = recovery_rows.aggregate(principal=Sum("investor_principal"), capital=Sum("running_capital"))
    principal_refund_debited = (
        VehiclePrincipalRefundDebit.objects.filter(
            tenant_id=company_id, refund__sale_id=payload["sale_id"],
        ).aggregate(total=Sum("amount"))["total"]
        or Decimal("0.00")
    )
    gross_investor_principal = Decimal(recovered["principal"] or Decimal("0.00"))
    net_investor_principal = max(
        Decimal("0.00"),
        gross_investor_principal - Decimal(principal_refund_debited),
    )
    company_loss_principal = (
        VehicleCompanyLossFundAllocation.objects.filter(
            tenant_id=company_id,
            recovery__sale_id=payload["sale_id"],
            recovery__reversal__isnull=True,
            result_confirmation=latest_result,
        ).aggregate(total=Sum("amount"))["total"]
        or Decimal("0.00")
        if latest_result is not None
        else Decimal("0.00")
    )
    recovery_current = recovery_rows.filter(
        Q(source_version=payload["source_version"]) | Q(reviews__source_version=payload["source_version"]),
    ).exists()
    if not recovery_current:
        recovery_current = any(
            _matches_vehicle_financial_source_version(
                stored_version=rec.source_version,
                payload=payload,
                expenses=expenses,
                purchase=purchase,
            )
            or any(
                _matches_vehicle_financial_source_version(
                    stored_version=rev.source_version,
                    payload=payload,
                    expenses=expenses,
                    purchase=purchase,
                )
                for rev in rec.reviews.all()
            )
            for rec in recovery_rows.prefetch_related("reviews")
        )
    loss_fully_recovered = bool(
        latest_result is not None
        and latest_result.result_kind == "LOSS"
        and recovery_rows.exists()
        and recovery_current
        and (
            gross_investor_principal + Decimal(recovered["capital"] or Decimal("0"))
            == min(Decimal(payload["actual_net_collection"]), investor_fund_cost + running_capital_cost)
        )
    )
    payload["capital_recovery"] = {
        "investor_principal": format(net_investor_principal, ".2f"),
        "gross_investor_principal": format(gross_investor_principal, ".2f"),
        "principal_refund_debited": format(principal_refund_debited, ".2f"),
        "net_investor_principal": format(net_investor_principal, ".2f"),
        "company_loss_principal": format(company_loss_principal, ".2f"),
        "running_capital": format(recovered["capital"] or Decimal("0"), ".2f"),
        "is_current": recovery_current,
        "is_complete": (
            (
                recovery_current
                and net_investor_principal == investor_fund_cost
                and (recovered["capital"] or Decimal("0")) == running_capital_cost
            )
            or loss_fully_recovered
        ),
    }
    confirmed_result = payload["confirmed_result"]
    payload["settlement_eligible"] = bool(
        payload["status"] in ("READY_FOR_REVIEW", "LOSS_REVIEW_REQUIRED")
        and confirmed_result is not None
        and confirmed_result["is_current"]
        and (
            confirmed_result["result_kind"] == "LOSS"
            or investor_fund_cost == Decimal("0.00")
            or payload["capital_recovery"]["is_complete"]
        )
    )
    payload["investor_responsibility"] = _vehicle_investor_responsibility_data(
        company=company, vehicle=vehicle,
    )
    return payload


def _preview_scoped_scope(*, actor, company_id, action):
    company = Tenant.objects.filter(pk=company_id, is_active=True).first()
    if company is None:
        raise NotFound("Company not found.")
    current = require_action(actor, action, company=company)
    return company, business_scope(actor=current, company=company)


def _preview_scoped_vehicle(
    *, actor, company_id, vehicle_id, action, active_only=True, select_related=(),
):
    company, scope = _preview_scoped_scope(actor=actor, company_id=company_id, action=action)
    rows = Vehicle.objects.filter(tenant=company, pk=vehicle_id)
    if active_only:
        rows = rows.filter(is_active=True)
    if select_related:
        rows = rows.select_related(*select_related)
    if not scope.is_company_accountant:
        rows = rows.filter(current_branch_id__in=scope.allowed_branch_ids)
    vehicle = rows.first()
    if vehicle is None:
        raise NotFound("Vehicle not found.")
    return vehicle


def _preview_scoped_purchase(
    *, actor, company_id, purchase_id, action, select_related=("branch",), prefetch_related=(),
):
    company, scope = _preview_scoped_scope(actor=actor, company_id=company_id, action=action)
    rows = VehiclePurchase.objects.filter(tenant=company, pk=purchase_id)
    if select_related:
        rows = rows.select_related(*select_related)
    if prefetch_related:
        rows = rows.prefetch_related(*prefetch_related)
    if not scope.is_company_accountant:
        rows = rows.filter(branch_id__in=scope.allowed_branch_ids)
    purchase = rows.first()
    if purchase is None:
        raise NotFound("Vehicle Purchase not found.")
    return purchase


def _preview_scoped_expense(
    *, actor, company_id, expense_id, action, select_related=("branch",), prefetch_related=(),
):
    company, scope = _preview_scoped_scope(actor=actor, company_id=company_id, action=action)
    rows = VehicleExpense.objects.filter(tenant=company, pk=expense_id)
    if select_related:
        rows = rows.select_related(*select_related)
    if prefetch_related:
        rows = rows.prefetch_related(*prefetch_related)
    if not scope.is_company_accountant:
        rows = rows.filter(branch_id__in=scope.allowed_branch_ids)
    expense = rows.first()
    if expense is None:
        raise NotFound("Vehicle Expense not found.")
    return expense


def _preview_scoped_sale(
    *, actor, company_id, sale_id, action, select_related=("branch",),
):
    company, scope = _preview_scoped_scope(actor=actor, company_id=company_id, action=action)
    rows = VehicleSale.objects.filter(tenant=company, pk=sale_id)
    if select_related:
        rows = rows.select_related(*select_related)
    if not scope.is_company_accountant:
        rows = rows.filter(branch_id__in=scope.allowed_branch_ids)
    sale = rows.first()
    if sale is None:
        raise NotFound("Vehicle Sale not found.")
    return sale


def _image_idempotency_metadata(image):
    if image is None:
        return None
    pos = image.tell() if hasattr(image, "tell") else None
    if hasattr(image, "seek"):
        image.seek(0)
    digest = hashlib.sha256()
    size = 0
    chunks = image.chunks() if hasattr(image, "chunks") else [image.read()]
    for chunk in chunks:
        size += len(chunk)
        digest.update(chunk)
    if hasattr(image, "seek"):
        image.seek(pos if pos is not None else 0)
    return {"size": size, "sha256": digest.hexdigest()}


def _cleanup_uploaded_state(uploaded_state):
    vehicle = uploaded_state.get("vehicle")
    previous_name = uploaded_state.get("prev")
    if vehicle is None:
        return
    new_name = vehicle.image.name if vehicle.image else None
    if new_name and new_name != previous_name:
        try:
            vehicle.image.storage.delete(new_name)
        except Exception:
            pass


def _duplicate_vehicle_message(existing):
    from apps.garage.models import GarageJob

    if existing.confirmed_sale_id:
        kind = "Sold Stock Vehicle"
    elif VehiclePurchase.objects.filter(vehicle=existing, reversal__isnull=True).exists():
        kind = "Stock Vehicle"
    elif GarageJob.objects.filter(vehicle=existing).exists():
        kind = "Customer Vehicle"
    else:
        kind = "Registered Vehicle"
    branch_name = existing.current_branch.name if existing.current_branch_id else ""
    loc = f"{kind} · {branch_name}" if branch_name else kind
    return f"An active Vehicle with this registration already exists in this Company ({loc})."


def create_vehicle(*, actor, company_id, key, path, branch_id, registration, model, image=None):
    body = {
        "branch_id": str(branch_id),
        "registration": registration.strip(),
        "model": model.strip(),
        "image_digest": _image_idempotency_metadata(image),
    }

    uploaded_state = {}

    def operation(company, branch, revisions, locked_actor):
        if not body["registration"] or not normalize_registration(body["registration"]):
            raise ValidationError({"registration": "A registration number is required."})
        if not body["model"]:
            raise ValidationError({"model": "A vehicle model/description is required."})
        normalized = normalize_registration(body["registration"])
        existing = (
            Vehicle.objects.select_related("current_branch")
            .filter(tenant=company, normalized_registration=normalized, is_active=True)
            .first()
        )
        if existing is not None:
            raise DomainConflict(
                _duplicate_vehicle_message(existing),
                code="VEHICLE_REGISTRATION_DUPLICATE",
            )
        vehicle = Vehicle.objects.create(
            tenant=company,
            current_branch=branch,
            registration=body["registration"],
            model=body["model"],
            image=image,
            created_by=locked_actor,
            updated_by=locked_actor,
        )
        if image is not None:
            uploaded_state["vehicle"] = vehicle
        record_event(
            action="vehicle.create",
            actor=locked_actor,
            subject=locked_actor,
            company=company,
            branch=branch,
            resource=vehicle,
            metadata={
                "vehicle_id": str(vehicle.pk),
                "new_registration": vehicle.registration,
                "new_model": vehicle.model,
                "branch_id": str(branch.pk),
            },
        )
        return DomainMutationResult(201, _vehicle_data(vehicle))

    try:
        return execute_domain_mutation(
            actor=actor,
            company_id=company_id,
            method="POST",
            path=path,
            key=key,
            body=body,
            action="vehicle.create",
            module_codes=(CompanyModuleCode.VEHICLE_MANAGEMENT,),
            idempotency_model=VehicleIdempotencyRecord,
            operation=operation,
            branch_id=branch_id,
        )
    except IntegrityError as exc:
        _cleanup_uploaded_state(uploaded_state)
        constraint = getattr(
            getattr(getattr(exc, "__cause__", None), "diag", None),
            "constraint_name",
            None,
        )
        if constraint == "vehicle_active_registration_uq":
            raise DomainConflict(
                "An active Vehicle with this registration already exists in this Company.",
                code="VEHICLE_REGISTRATION_DUPLICATE",
            ) from exc
        raise
    except Exception:
        _cleanup_uploaded_state(uploaded_state)
        raise


def _vehicle_financial_review_flags(*, company, vehicle):
    from apps.investment.models import VehicleCapitalRecovery, VehicleResultConfirmation

    has_sale = VehicleSale.objects.filter(tenant=company, vehicle=vehicle, reversal__isnull=True).exists()
    has_confirmed_result = VehicleResultConfirmation.objects.filter(
        tenant=company, vehicle=vehicle, sale__reversal__isnull=True,
    ).exists()
    has_capital_recovery = VehicleCapitalRecovery.objects.filter(
        tenant=company, sale__vehicle=vehicle, reversal__isnull=True,
    ).exists()
    return {
        "is_sold": has_sale,
        "had_confirmed_result": has_confirmed_result,
        "had_capital_recovery": has_capital_recovery,
        "restatement_review_triggered": has_confirmed_result or has_capital_recovery,
    }


def update_vehicle(*, actor, company_id, vehicle_id, key, path, values):
    preview = _preview_scoped_vehicle(
        actor=actor,
        company_id=company_id,
        vehicle_id=vehicle_id,
        action="vehicle.edit",
        select_related=("current_branch",),
    )
    image = values.get("image")
    remove_image = bool(values.get("remove_image"))
    body = {}
    if "registration" in values:
        body["registration"] = values["registration"].strip()
    if "model" in values:
        body["model"] = values["model"].strip()
    if "expected_selling_price" in values:
        exp = values["expected_selling_price"]
        body["expected_selling_price"] = format(exp, ".2f") if exp is not None else None
    if image is not None:
        body["image_digest"] = _image_idempotency_metadata(image)
    if remove_image:
        body["remove_image"] = True

    uploaded_state = {}

    def operation(company, _branch, revisions, locked_actor):
        vehicle = Vehicle.objects.select_for_update().filter(
            tenant=company, pk=vehicle_id, is_active=True
        ).select_related("current_branch").first()
        if vehicle is None:
            raise NotFound("Vehicle not found.")
        require_action(
            locked_actor,
            "vehicle.edit",
            company=company,
            branch=vehicle.current_branch,
            resource=vehicle,
        )
        old_registration = vehicle.registration
        old_model = vehicle.model
        old_expected_selling_price = vehicle.expected_selling_price
        new_registration = body.get("registration", vehicle.registration)
        new_model = body.get("model", vehicle.model)
        if not new_registration or not normalize_registration(new_registration):
            raise ValidationError({"registration": "A registration number is required."})
        if not new_model:
            raise ValidationError({"model": "A vehicle model/description is required."})
        existing = (
            Vehicle.objects.select_related("current_branch")
            .filter(
                tenant=company,
                normalized_registration=normalize_registration(new_registration),
                is_active=True,
            )
            .exclude(pk=vehicle.pk)
            .first()
        )
        if existing is not None:
            raise DomainConflict(
                _duplicate_vehicle_message(existing),
                code="VEHICLE_REGISTRATION_DUPLICATE",
            )
        vehicle.registration = new_registration
        vehicle.model = new_model
        update_fields = ["registration", "normalized_registration", "model", "updated_by", "updated_at"]
        if "expected_selling_price" in values:
            new_expected_selling_price = values["expected_selling_price"]
            if new_expected_selling_price is not None and new_expected_selling_price <= 0:
                raise ValidationError({"expected_selling_price": "Expected selling price must be greater than zero."})
            vehicle.expected_selling_price = new_expected_selling_price
            update_fields.append("expected_selling_price")
        old_image_name = vehicle.image.name if vehicle.image else None
        if remove_image and not image:
            vehicle.image = None
            update_fields.append("image")
        elif image is not None:
            vehicle.image = image
            update_fields.append("image")
        vehicle.updated_by = locked_actor
        vehicle.save(update_fields=tuple(update_fields))
        if image is not None:
            uploaded_state["vehicle"] = vehicle
            uploaded_state["prev"] = old_image_name
        if (remove_image or image is not None) and old_image_name and old_image_name != (vehicle.image.name if vehicle.image else None):
            storage = vehicle.image.storage

            def _delete_old_vehicle_image(storage=storage, name=old_image_name):
                try:
                    storage.delete(name)
                except Exception:
                    pass

            transaction.on_commit(_delete_old_vehicle_image)
        record_event(
            action="vehicle.update",
            actor=locked_actor,
            subject=locked_actor,
            company=company,
            branch=vehicle.current_branch,
            resource=vehicle,
            metadata={
                "vehicle_id": str(vehicle.pk),
                "old_registration": old_registration,
                "new_registration": vehicle.registration,
                "old_model": old_model,
                "new_model": vehicle.model,
                **(
                    {
                        "old_expected_selling_price": (
                            format(old_expected_selling_price, ".2f")
                            if old_expected_selling_price is not None
                            else None
                        ),
                        "new_expected_selling_price": (
                            format(vehicle.expected_selling_price, ".2f")
                            if vehicle.expected_selling_price is not None
                            else None
                        ),
                    }
                    if "expected_selling_price" in values
                    else {}
                ),
                "branch_id": str(vehicle.current_branch_id),
            },
        )
        return DomainMutationResult(200, _vehicle_data(vehicle))

    try:
        return execute_domain_mutation(
            actor=actor,
            company_id=company_id,
            method="PATCH",
            path=path,
            key=key,
            body=body,
            action="vehicle.edit",
            module_codes=(CompanyModuleCode.VEHICLE_MANAGEMENT,),
            idempotency_model=VehicleIdempotencyRecord,
            operation=operation,
            branch_id=preview.current_branch_id,
        )
    except IntegrityError as exc:
        _cleanup_uploaded_state(uploaded_state)
        constraint = getattr(
            getattr(getattr(exc, "__cause__", None), "diag", None),
            "constraint_name",
            None,
        )
        if constraint == "vehicle_active_registration_uq":
            raise DomainConflict(
                "An active Vehicle with this registration already exists in this Company.",
                code="VEHICLE_REGISTRATION_DUPLICATE",
            ) from exc
        raise
    except Exception:
        _cleanup_uploaded_state(uploaded_state)
        raise


def move_vehicle(*, actor, company_id, vehicle_id, key, path, to_branch_id, reason):
    preview = _preview_scoped_vehicle(
        actor=actor,
        company_id=company_id,
        vehicle_id=vehicle_id,
        action="vehicle.branch.move",
        select_related=("current_branch",),
    )
    body = {"to_branch_id": str(to_branch_id), "reason": reason.strip()}

    uploaded_state = {}

    def operation(company, _branch, revisions, locked_actor):
        from apps.garage.models import GarageJob

        vehicle = Vehicle.objects.select_for_update().filter(
            tenant=company, pk=vehicle_id, is_active=True
        ).select_related("current_branch").first()
        if vehicle is None:
            raise NotFound("Vehicle not found.")
        to_branch = Branch.objects.filter(pk=to_branch_id, tenant=company).first()
        if to_branch is None:
            raise NotFound("Branch not found.")
        if not to_branch.is_active:
            raise DomainConflict(
                "Inactive Branch cannot receive Vehicles.",
                code="BRANCH_INACTIVE",
            )
        if vehicle.current_branch_id == to_branch.pk:
            raise ValidationError({"to_branch_id": "Vehicle is already assigned to this Branch."})
        active_sale = (
            VehicleSale.objects.filter(tenant=company, vehicle=vehicle, reversal__isnull=True)
            .select_related("handover_record")
            .prefetch_related("corrections", "receipts", "refunds")
            .first()
        )
        if active_sale is not None:
            handover = _sale_handover_state(active_sale)
            payment_status = _sale_payment_status(active_sale)
            if handover["is_handed_over"] and payment_status == "PAID":
                raise DomainConflict(
                    "A handed-over, fully paid Vehicle Sale cannot be moved between Branches.",
                    code="VEHICLE_SOLD_MOVE_BLOCKED",
                )
            require_action(locked_actor, "vehicle.branch.move", company=company)
        if GarageJob.objects.filter(
            tenant=company,
            vehicle=vehicle,
            context=GarageJob.Context.STOCK,
            status=GarageJob.Status.OPEN,
        ).exists():
            raise DomainConflict(
                "Complete or cancel open Stock Garage Jobs before moving this Vehicle to another Branch.",
                code="VEHICLE_OPEN_GARAGE_JOBS",
            )
        if not body["reason"]:
            raise ValidationError({"reason": "A reason is required."})
        movement = VehicleBranchMovement.objects.create(
            tenant=company,
            vehicle=vehicle,
            from_branch=vehicle.current_branch,
            to_branch=to_branch,
            actor=locked_actor,
            module_revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
            moved_at=timezone.now(),
            reason=body["reason"],
        )
        from_branch = vehicle.current_branch
        vehicle.current_branch = to_branch
        vehicle.updated_by = locked_actor
        vehicle.save(update_fields=("current_branch", "updated_by", "updated_at"))
        record_event(
            action="vehicle.branch.move",
            actor=locked_actor,
            subject=locked_actor,
            company=company,
            branch=to_branch,
            resource=vehicle,
            reason=body["reason"],
            metadata={
                "vehicle_id": str(vehicle.pk),
                "from_branch_id": str(from_branch.pk),
                "to_branch_id": str(to_branch.pk),
            },
        )
        return DomainMutationResult(
            201,
            {
                "id": str(movement.pk),
                "vehicle_id": str(vehicle.pk),
                "from_branch_id": str(from_branch.pk),
                "to_branch_id": str(to_branch.pk),
                "reason": movement.reason,
                "moved_at": movement.moved_at.isoformat(),
            },
        )

    return execute_domain_mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        action="vehicle.branch.move",
        module_codes=(CompanyModuleCode.VEHICLE_MANAGEMENT,),
        idempotency_model=VehicleIdempotencyRecord,
        operation=operation,
        branch_id=preview.current_branch_id,
    )


def deactivate_vehicle(*, actor, company_id, vehicle_id, key, path, reason=""):
    preview = _preview_scoped_vehicle(
        actor=actor,
        company_id=company_id,
        vehicle_id=vehicle_id,
        action="vehicle.deactivate",
        select_related=("current_branch",),
    )
    reason = (reason or "").strip()
    body = {"vehicle_id": str(vehicle_id), "reason": reason}

    uploaded_state = {}

    def operation(company, _branch, revisions, locked_actor):
        from apps.garage.models import GarageJob

        vehicle = (
            Vehicle.objects.select_for_update()
            .filter(tenant=company, pk=vehicle_id, is_active=True)
            .select_related("current_branch")
            .first()
        )
        if vehicle is None:
            raise NotFound("Vehicle not found.")
        require_action(
            locked_actor,
            "vehicle.deactivate",
            company=company,
            branch=vehicle.current_branch,
            resource=vehicle,
        )
        if GarageJob.objects.filter(
            tenant=company, vehicle=vehicle, status=GarageJob.Status.OPEN,
        ).exists():
            raise DomainConflict(
                "Complete or cancel open Garage Jobs before deactivating this Vehicle.",
                code="VEHICLE_OPEN_GARAGE_JOBS",
            )
        if _vehicle_has_active_investor_responsibility(company=company, vehicle=vehicle):
            raise DomainConflict(
                "End Investor responsibility before deactivating this Vehicle.",
                code="VEHICLE_INVESTOR_RESPONSIBILITY_ACTIVE",
            )
        purchase = (
            VehiclePurchase.objects.filter(tenant=company, vehicle=vehicle, reversal__isnull=True)
            .prefetch_related("corrections", "payments", "refunds")
            .first()
        )
        sale = (
            VehicleSale.objects.filter(tenant=company, vehicle=vehicle, reversal__isnull=True)
            .prefetch_related("corrections", "receipts", "refunds")
            .first()
        )
        active_expenses = [
            exp
            for exp in VehicleExpense.objects.filter(
                tenant=company, vehicle=vehicle, reversal__isnull=True,
            ).prefetch_related(
                "corrections", "payments", "refunds",
            )
            if not _is_expense_stock_returned(exp)
        ]
        if (purchase is not None or active_expenses) and sale is None:
            raise DomainConflict(
                "Complete Sale and settle Vehicle balances before deactivating a Stock Vehicle.",
                code="VEHICLE_UNSOLD_STOCK",
            )
        if purchase is not None:
            paid = purchase.payments.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
            refunded = purchase.refunds.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
            if _purchase_payable(purchase, paid=paid, refunded=refunded) > 0:
                raise DomainConflict(
                    "Settle Seller payable before deactivating this Vehicle.",
                    code="VEHICLE_PURCHASE_PAYABLE_PENDING",
                )
            current_cost = _purchase_source_values(purchase)[0]
            if _money_diff(paid, refunded) > Decimal(current_cost):
                raise DomainConflict(
                    "Settle Seller refund due before deactivating this Vehicle.",
                    code="VEHICLE_PURCHASE_REFUND_PENDING",
                )
        for exp in active_expenses:
            if _expense_totals(exp)[3] > 0:
                raise DomainConflict(
                    "Settle Expense payable before deactivating this Vehicle.",
                    code="VEHICLE_EXPENSE_PAYABLE_PENDING",
                )
        if sale is not None:
            sale_summary = _sale_position_summary(sale)
            if Decimal(sale_summary["receivable"]) > 0 or Decimal(sale_summary["refund_payable"]) > 0:
                raise DomainConflict(
                    "Settle Buyer receivable and refund balances before deactivating this Vehicle.",
                    code="VEHICLE_SALE_BALANCE_OPEN",
                )
        record_event(
            action="vehicle.deactivate",
            actor=locked_actor,
            subject=locked_actor,
            company=company,
            branch=vehicle.current_branch,
            resource=vehicle,
            reason=reason,
            metadata={
                "vehicle_id": str(vehicle.pk),
                "branch_id": str(vehicle.current_branch_id),
                "old_registration": vehicle.registration,
            },
        )
        vehicle.is_active = False
        vehicle.updated_by = locked_actor
        vehicle.save(update_fields=("is_active", "updated_by", "updated_at"))
        return DomainMutationResult(200, _vehicle_data(vehicle))

    return execute_domain_mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        action="vehicle.deactivate",
        module_codes=(CompanyModuleCode.VEHICLE_MANAGEMENT,),
        idempotency_model=VehicleIdempotencyRecord,
        operation=operation,
        branch_id=preview.current_branch_id,
    )


def list_purchases(*, actor, company_id, branch_id=None, vehicle_id=None, include_reversed=False):
    company, scope, branch = read_scope(
        actor=actor,
        company_id=company_id,
        action="vehicle.read",
        branch_id=branch_id,
    )
    queryset = VehiclePurchase.objects.filter(tenant=company).select_related(
        "vehicle", "branch", "investor", "reversal"
    )
    if not include_reversed:
        queryset = queryset.filter(reversal__isnull=True)
    if vehicle_id is not None:
        queryset = queryset.filter(vehicle_id=vehicle_id)
    if branch is not None:
        if not scope.is_company_reader and branch.pk not in scope.allowed_branch_ids:
            raise NotFound("Branch not found.")
        queryset = queryset.filter(branch=branch)
    elif not scope.is_company_reader:
        queryset = queryset.filter(branch_id__in=scope.allowed_branch_ids)
    return queryset.order_by("-purchased_at", "-id")


def get_purchase(*, actor, company_id, purchase_id):
    company = Tenant.objects.filter(pk=company_id, is_active=True).first()
    if company is None:
        raise NotFound("Company not found.")
    purchase = VehiclePurchase.objects.filter(
        tenant=company, pk=purchase_id
    ).select_related("vehicle", "branch", "investor").first()
    if purchase is None:
        raise NotFound("Vehicle Purchase not found.")
    require_action(
        actor,
        "vehicle.read",
        company=company,
        branch=purchase.branch,
        resource=purchase,
    )
    return _purchase_data(purchase)


def create_purchase(
    *, actor, company_id, key, path, vehicle_id, branch_id, purchase_cost,
    seller_name, seller_phone="", investor_id=None, investor_fund_amount="0.00",
    running_capital_amount="0.00", purchased_at=None, initial_payment_amount="0.00",
    initial_payment_account_id=None, initial_payment_effective_at=None,
    initial_payment_kind=None, image=None, allow_future_date=False,
    discount_amount="0.00", discount_reason="",
):
    purchase_cost = _money(purchase_cost)
    discount_amount = _money(discount_amount or "0.00")
    if discount_amount < 0:
        raise ValidationError({"discount_amount": "Discount cannot be negative."})
    discount_reason = (discount_reason or "").strip()
    investor_fund_amount = _money(investor_fund_amount)
    running_capital_amount = _money(running_capital_amount)
    initial_payment_amount = _money(initial_payment_amount)
    purchased_at_was_supplied = purchased_at is not None
    initial_payment_date_was_supplied = initial_payment_effective_at is not None
    purchased_at = purchased_at or timezone.now()
    initial_payment_effective_at = initial_payment_effective_at or timezone.now()
    if not allow_future_date and purchased_at > timezone.now():
        raise ValidationError({"purchased_at": "Purchase date cannot be in the future."})
    if initial_payment_amount < 0 or initial_payment_amount > purchase_cost:
        raise ValidationError({"initial_payment_amount": "Initial payment must be between zero and the purchase cost."})
    if purchase_cost <= 0:
        raise ValidationError({"purchase_cost": "Purchase cost must be greater than zero."})
    _validate_purchase_funding_limits(
        purchase_cost=purchase_cost,
        investor_fund_amount=investor_fund_amount,
        running_capital_amount=running_capital_amount,
        net_paid=initial_payment_amount,
    )
    if (investor_fund_amount > 0) != bool(investor_id):
        raise ValidationError({"investor_id": "Select one Investor exactly when Investor Fund is used."})
    if initial_payment_amount and not initial_payment_account_id:
        raise ValidationError({"initial_payment_account_id": "Choose the Cash/Bank account used for the actual payment."})
    if not initial_payment_amount and initial_payment_account_id:
        raise ValidationError({"initial_payment_account_id": "An account is only allowed when an initial payment is recorded."})

    modules = [CompanyModuleCode.VEHICLE_MANAGEMENT, CompanyModuleCode.ACCOUNTING]
    if investor_fund_amount > 0:
        modules.append(CompanyModuleCode.INVESTMENT)
    body = {
        "vehicle_id": str(vehicle_id),
        "branch_id": str(branch_id),
        "purchase_cost": format(purchase_cost, ".2f"),
        "discount_amount": format(discount_amount, ".2f"),
        "discount_reason": discount_reason,
        "seller_name": seller_name.strip(),
        "seller_phone": seller_phone.strip(),
        "investor_id": str(investor_id) if investor_id else None,
        "investor_fund_amount": format(investor_fund_amount, ".2f"),
        "running_capital_amount": format(running_capital_amount, ".2f"),
        "purchased_at": purchased_at.isoformat() if purchased_at_was_supplied else None,
        "initial_payment_amount": format(initial_payment_amount, ".2f"),
        "initial_payment_account_id": str(initial_payment_account_id) if initial_payment_account_id else None,
        "initial_payment_effective_at": (
            initial_payment_effective_at.isoformat()
            if initial_payment_date_was_supplied
            else None
        ),
    }
    if image is not None:
        body["image_digest"] = _image_idempotency_metadata(image)

    uploaded_state = {}

    def operation(company, branch, revisions, locked_actor):
        if not body["seller_name"]:
            raise ValidationError({"seller_name": "Seller name is required."})
        vehicle = Vehicle.objects.select_for_update().filter(
            tenant=company, pk=vehicle_id, current_branch=branch, is_active=True
        ).first()
        if vehicle is None:
            raise NotFound("Active Vehicle not found in this Branch.")
        if VehiclePurchase.objects.filter(tenant=company, vehicle=vehicle).exists():
            raise DomainConflict("This Vehicle already has a Purchase record.", code="VEHICLE_PURCHASE_EXISTS")
        old_image_name = vehicle.image.name if vehicle.image else None
        if image is not None:
            vehicle.image = image
            vehicle.updated_by = locked_actor
            vehicle.save(update_fields=("image", "updated_by", "updated_at"))
            uploaded_state["vehicle"] = vehicle
            uploaded_state["prev"] = old_image_name
            if old_image_name and old_image_name != (vehicle.image.name if vehicle.image else None):
                storage = vehicle.image.storage

                def _delete_old_purchase_vehicle_image(storage=storage, name=old_image_name):
                    try:
                        storage.delete(name)
                    except Exception:
                        pass

                transaction.on_commit(_delete_old_purchase_vehicle_image)

        existing_investors = _vehicle_investor_ids(company=company, vehicle=vehicle)
        investor = None
        if investor_fund_amount > 0:
            require_action(
                locked_actor,
                "investment.fund.use",
                company=company,
                branch=branch,
            )
            investor = Investor.objects.select_for_update().filter(
                tenant=company, pk=investor_id, is_active=True
            ).first()
            if investor is None:
                raise NotFound("Active Investor not found.")
            from apps.investment.services import assert_investor_accepts_new_funding

            assert_investor_accepts_new_funding(company=company, investor=investor)
            if existing_investors and existing_investors != {investor.pk}:
                raise DomainConflict(
                    "A Stock Vehicle may use Investor Fund from only one Investor.",
                    code="VEHICLE_INVESTOR_MISMATCH",
                )
        elif existing_investors:
            raise DomainConflict(
                "A Stock Vehicle may use Investor Fund from only one Investor.",
                code="VEHICLE_INVESTOR_MISMATCH",
            )

        share_agreement = None
        if investor is not None:
            share_agreement = InvestorProfitShareAgreement.objects.filter(
                tenant=company, investor=investor, effective_at__lte=purchased_at,
            ).order_by("-effective_at", "-id").first()

        purchase = VehiclePurchase.objects.create(
            tenant=company,
            vehicle=vehicle,
            branch=branch,
            purchase_cost=purchase_cost,
            discount_amount=discount_amount,
            discount_reason=discount_reason,
            seller_name=body["seller_name"],
            seller_phone=body["seller_phone"],
            investor=investor,
            investor_fund_amount=investor_fund_amount,
            running_capital_amount=running_capital_amount,
            investor_share_agreement=share_agreement,
            investor_share_percentage_snapshot=(
                share_agreement.share_percentage if share_agreement else None
            ),
            purchased_at=purchased_at,
            actor=locked_actor,
            vehicle_module_revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
            investment_module_revision=(
                revisions[CompanyModuleCode.INVESTMENT] if investor else None
            ),
        )
        if investor is not None:
            _allocate_fund_use(
                company=company,
                investor=investor,
                branch=branch,
                purchase=purchase,
                amount=investor_fund_amount,
                actor=locked_actor,
                revision=revisions[CompanyModuleCode.INVESTMENT],
                effective_at=purchased_at,
            )
            _ensure_vehicle_investor_responsibility(
                company=company,
                vehicle=vehicle,
                investor=investor,
                actor=locked_actor,
                revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
                started_at=purchased_at,
            )

        record_event(
            action="vehicle.purchase.create",
            actor=locked_actor,
            subject=locked_actor,
            company=company,
            branch=branch,
            resource=purchase,
            metadata={
                "purchase_id": str(purchase.pk),
                "vehicle_id": str(vehicle.pk),
                "purchase_cost": format(purchase_cost, ".2f"),
                "investor_id": str(investor.pk) if investor else None,
                "investor_fund_amount": format(investor_fund_amount, ".2f"),
                "running_capital_amount": format(running_capital_amount, ".2f"),
                "investor_share_agreement_id": str(share_agreement.pk) if share_agreement else None,
                "investor_share_percentage_snapshot": (
                    format(share_agreement.share_percentage, ".4f")
                    if share_agreement else None
                ),
            },
        )
        if initial_payment_amount:
            require_action(
                locked_actor,
                "accounting.payment.create",
                company=company,
                branch=branch,
            )
            _record_purchase_payment(
                company=company,
                branch=branch,
                purchase=purchase,
                actor=locked_actor,
                account_id=initial_payment_account_id,
                amount=initial_payment_amount,
                effective_at=initial_payment_effective_at,
                reference="",
                accounting_revision=revisions[CompanyModuleCode.ACCOUNTING],
                payment_kind=initial_payment_kind,
            )
        return DomainMutationResult(201, _purchase_data(purchase))

    try:
        return execute_domain_mutation(
            actor=actor,
            company_id=company_id,
            method="POST",
            path=path,
            key=key,
            body=body,
            action="vehicle.purchase.create",
            module_codes=tuple(modules),
            idempotency_model=VehicleIdempotencyRecord,
            operation=operation,
            branch_id=branch_id,
        )
    except Exception:
        _cleanup_uploaded_state(uploaded_state)
        raise


def create_stock_vehicle_with_purchase(
    *, actor, company_id, key, path, branch_id, registration, model,
    purchase_cost, seller_name, seller_phone="", investor_id=None,
    investor_fund_amount="0.00", running_capital_amount="0.00",
    purchased_at=None, initial_payment_amount="0.00",
    initial_payment_account_id=None, initial_payment_effective_at=None,
    initial_payment_kind=None, image=None, allow_future_date=False,
    discount_amount="0.00", discount_reason="",
):
    """Atomically register a Stock Vehicle and record its Purchase in one transaction."""
    registration = registration.strip()
    model = model.strip()
    purchase_cost = _money(purchase_cost)
    discount_amount = _money(discount_amount or "0.00")
    if discount_amount < 0:
        raise ValidationError({"discount_amount": "Discount cannot be negative."})
    discount_reason = (discount_reason or "").strip()
    investor_fund_amount = _money(investor_fund_amount)
    running_capital_amount = _money(running_capital_amount)
    initial_payment_amount = _money(initial_payment_amount)
    purchased_at_was_supplied = purchased_at is not None
    initial_payment_date_was_supplied = initial_payment_effective_at is not None
    purchased_at = purchased_at or timezone.now()
    initial_payment_effective_at = initial_payment_effective_at or timezone.now()

    if not registration or not normalize_registration(registration):
        raise ValidationError({"registration": "A registration number is required."})
    if not model:
        raise ValidationError({"model": "A vehicle model/description is required."})
    if not allow_future_date and purchased_at > timezone.now():
        raise ValidationError({"purchased_at": "Purchase date cannot be in the future."})
    if initial_payment_amount < 0 or initial_payment_amount > purchase_cost:
        raise ValidationError({"initial_payment_amount": "Initial payment must be between zero and the purchase cost."})
    if purchase_cost <= 0:
        raise ValidationError({"purchase_cost": "Purchase cost must be greater than zero."})
    _validate_purchase_funding_limits(
        purchase_cost=purchase_cost,
        investor_fund_amount=investor_fund_amount,
        running_capital_amount=running_capital_amount,
        net_paid=initial_payment_amount,
    )
    if (investor_fund_amount > 0) != bool(investor_id):
        raise ValidationError({"investor_id": "Select one Investor exactly when Investor Fund is used."})
    if initial_payment_amount and not initial_payment_account_id:
        raise ValidationError({"initial_payment_account_id": "Choose the Cash/Bank account used for the actual payment."})
    if not initial_payment_amount and initial_payment_account_id:
        raise ValidationError({"initial_payment_account_id": "An account is only allowed when an initial payment is recorded."})

    modules = [CompanyModuleCode.VEHICLE_MANAGEMENT, CompanyModuleCode.ACCOUNTING]
    if investor_fund_amount > 0:
        modules.append(CompanyModuleCode.INVESTMENT)
    body = {
        "branch_id": str(branch_id),
        "registration": registration,
        "model": model,
        "purchase_cost": format(purchase_cost, ".2f"),
        "discount_amount": format(discount_amount, ".2f"),
        "discount_reason": discount_reason,
        "seller_name": seller_name.strip(),
        "seller_phone": seller_phone.strip(),
        "investor_id": str(investor_id) if investor_id else None,
        "investor_fund_amount": format(investor_fund_amount, ".2f"),
        "running_capital_amount": format(running_capital_amount, ".2f"),
        "purchased_at": purchased_at.isoformat() if purchased_at_was_supplied else None,
        "initial_payment_amount": format(initial_payment_amount, ".2f"),
        "initial_payment_account_id": str(initial_payment_account_id) if initial_payment_account_id else None,
        "initial_payment_effective_at": (
            initial_payment_effective_at.isoformat()
            if initial_payment_date_was_supplied
            else None
        ),
        "image_digest": _image_idempotency_metadata(image),
    }

    uploaded_state = {}

    def operation(company, branch, revisions, locked_actor):
        require_action(
            locked_actor,
            "vehicle.create",
            company=company,
            branch=branch,
        )
        if not body["seller_name"]:
            raise ValidationError({"seller_name": "Seller name is required."})
        normalized = normalize_registration(registration)
        existing = (
            Vehicle.objects.select_related("current_branch")
            .filter(tenant=company, normalized_registration=normalized, is_active=True)
            .first()
        )
        if existing is not None:
            raise DomainConflict(
                _duplicate_vehicle_message(existing),
                code="VEHICLE_REGISTRATION_DUPLICATE",
            )
        vehicle = Vehicle.objects.create(
            tenant=company,
            current_branch=branch,
            registration=registration,
            model=model,
            image=image,
            created_by=locked_actor,
            updated_by=locked_actor,
        )
        if image is not None:
            uploaded_state["vehicle"] = vehicle
        record_event(
            action="vehicle.create",
            actor=locked_actor,
            subject=locked_actor,
            company=company,
            branch=branch,
            resource=vehicle,
            metadata={
                "vehicle_id": str(vehicle.pk),
                "new_registration": vehicle.registration,
                "new_model": vehicle.model,
                "branch_id": str(branch.pk),
            },
        )

        investor = None
        if investor_fund_amount > 0:
            require_action(
                locked_actor,
                "investment.fund.use",
                company=company,
                branch=branch,
            )
            investor = Investor.objects.select_for_update().filter(
                tenant=company, pk=investor_id, is_active=True
            ).first()
            if investor is None:
                raise NotFound("Active Investor not found.")
            from apps.investment.services import assert_investor_accepts_new_funding

            assert_investor_accepts_new_funding(company=company, investor=investor)

        share_agreement = None
        if investor is not None:
            share_agreement = InvestorProfitShareAgreement.objects.filter(
                tenant=company, investor=investor, effective_at__lte=purchased_at,
            ).order_by("-effective_at", "-id").first()

        purchase = VehiclePurchase.objects.create(
            tenant=company,
            vehicle=vehicle,
            branch=branch,
            purchase_cost=purchase_cost,
            discount_amount=discount_amount,
            discount_reason=discount_reason,
            seller_name=body["seller_name"],
            seller_phone=body["seller_phone"],
            investor=investor,
            investor_fund_amount=investor_fund_amount,
            running_capital_amount=running_capital_amount,
            investor_share_agreement=share_agreement,
            investor_share_percentage_snapshot=(
                share_agreement.share_percentage if share_agreement else None
            ),
            purchased_at=purchased_at,
            actor=locked_actor,
            vehicle_module_revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
            investment_module_revision=(
                revisions[CompanyModuleCode.INVESTMENT] if investor else None
            ),
        )
        if investor is not None:
            _allocate_fund_use(
                company=company,
                investor=investor,
                branch=branch,
                purchase=purchase,
                amount=investor_fund_amount,
                actor=locked_actor,
                revision=revisions[CompanyModuleCode.INVESTMENT],
                effective_at=purchased_at,
            )
            _ensure_vehicle_investor_responsibility(
                company=company,
                vehicle=vehicle,
                investor=investor,
                actor=locked_actor,
                revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
                started_at=purchased_at,
            )

        record_event(
            action="vehicle.purchase.create",
            actor=locked_actor,
            subject=locked_actor,
            company=company,
            branch=branch,
            resource=purchase,
            metadata={
                "purchase_id": str(purchase.pk),
                "vehicle_id": str(vehicle.pk),
                "purchase_cost": format(purchase_cost, ".2f"),
                "investor_id": str(investor.pk) if investor else None,
                "investor_fund_amount": format(investor_fund_amount, ".2f"),
                "running_capital_amount": format(running_capital_amount, ".2f"),
                "investor_share_agreement_id": str(share_agreement.pk) if share_agreement else None,
                "investor_share_percentage_snapshot": (
                    format(share_agreement.share_percentage, ".4f")
                    if share_agreement else None
                ),
            },
        )
        if initial_payment_amount:
            require_action(
                locked_actor,
                "accounting.payment.create",
                company=company,
                branch=branch,
            )
            _record_purchase_payment(
                company=company,
                branch=branch,
                purchase=purchase,
                actor=locked_actor,
                account_id=initial_payment_account_id,
                amount=initial_payment_amount,
                effective_at=initial_payment_effective_at,
                reference="",
                accounting_revision=revisions[CompanyModuleCode.ACCOUNTING],
                payment_kind=initial_payment_kind,
            )
        return DomainMutationResult(
            201,
            {
                "vehicle": _vehicle_data(vehicle),
                "purchase": _purchase_data(purchase),
            },
        )

    try:
        return execute_domain_mutation(
            actor=actor,
            company_id=company_id,
            method="POST",
            path=path,
            key=key,
            body=body,
            action="vehicle.purchase.create",
            module_codes=tuple(modules),
            idempotency_model=VehicleIdempotencyRecord,
            operation=operation,
            branch_id=branch_id,
        )
    except IntegrityError as exc:
        _cleanup_uploaded_state(uploaded_state)
        constraint = getattr(
            getattr(getattr(exc, "__cause__", None), "diag", None),
            "constraint_name",
            None,
        )
        if constraint == "vehicle_active_registration_uq":
            raise DomainConflict(
                "An active Vehicle with this registration already exists in this Company.",
                code="VEHICLE_REGISTRATION_DUPLICATE",
            ) from exc
        raise
    except Exception:
        _cleanup_uploaded_state(uploaded_state)
        raise


def create_purchase_installment(
    *, actor, company_id, purchase_id, key, path, account_id, amount,
    effective_at=None, reference="", payment_kind=None, investor_id=..., investor_fund_amount=None,
    running_capital_amount=None,
):
    from uuid import UUID

    amount = _money(amount)
    requested_added_fund = _money(investor_fund_amount) if investor_fund_amount is not None else None
    requested_added_running = _money(running_capital_amount) if running_capital_amount is not None else None
    if requested_added_fund is not None and requested_added_fund < 0:
        raise ValidationError({"investor_fund_amount": "Investor Fund allocation cannot be negative."})
    if requested_added_running is not None and requested_added_running < 0:
        raise ValidationError({"running_capital_amount": "Running Capital allocation cannot be negative."})
    explicit_funding = requested_added_fund is not None or requested_added_running is not None
    effective_at_was_supplied = effective_at is not None
    effective_at = effective_at or timezone.now()
    preview = _preview_scoped_purchase(
        actor=actor,
        company_id=company_id,
        purchase_id=purchase_id,
        action="vehicle.purchase.pay",
        select_related=("branch", "investor"),
        prefetch_related=("corrections", "corrections__investor", "corrections__investor_share_agreement"),
    )
    preview_effective = _purchase_effective_state(preview)
    preview_funded = _money_sum(
        preview_effective["investor_fund_amount"],
        preview_effective["running_capital_amount"],
    )
    preview_unfunded = max(Decimal("0.00"), _money_diff(preview_effective["purchase_cost"], preview_funded))
    preview_investor_involved = (
        preview_effective["investor_id"] is not None
        or preview_effective["investor_fund_amount"] > 0
        or (investor_id is not ... and investor_id is not None)
        or (requested_added_fund is not None and requested_added_fund > 0)
    )
    from apps.investment.models import VehicleCapitalRecovery, VehicleResultConfirmation

    preview_has_confirmation = VehicleResultConfirmation.objects.filter(
        tenant_id=company_id, vehicle_id=preview.vehicle_id, sale__reversal__isnull=True,
    ).exists()
    preview_has_recovery = VehicleCapitalRecovery.objects.filter(
        tenant_id=company_id, sale__vehicle_id=preview.vehicle_id, reversal__isnull=True,
    ).exists()
    preview_assign_investor = (
        preview_effective["investor_id"] is None
        and investor_id is not ...
        and investor_id is not None
    )
    modules = [CompanyModuleCode.ACCOUNTING]
    if explicit_funding or preview_unfunded > 0:
        modules.append(CompanyModuleCode.VEHICLE_MANAGEMENT)
        if preview_investor_involved or preview_has_confirmation or (preview_has_recovery and preview_assign_investor):
            modules.append(CompanyModuleCode.INVESTMENT)
    body = {
        "purchase_id": str(purchase_id),
        "account_id": str(account_id),
        "amount": format(amount, ".2f"),
        "effective_at": effective_at.isoformat() if effective_at_was_supplied else None,
        "reference": reference.strip(),
    }
    if investor_id is not ...:
        body["investor_id"] = str(investor_id) if investor_id else None
    if requested_added_fund is not None:
        body["investor_fund_amount"] = format(requested_added_fund, ".2f")
    if requested_added_running is not None:
        body["running_capital_amount"] = format(requested_added_running, ".2f")

    def operation(company, branch, revisions, locked_actor):
        purchase = (
            VehiclePurchase.objects.select_for_update(of=("self",))
            .filter(tenant=company, pk=purchase_id)
            .select_related("branch", "investor", "vehicle", "reversal")
            .prefetch_related("corrections", "corrections__investor", "corrections__investor_share_agreement")
            .first()
        )
        if purchase is None:
            raise NotFound("Vehicle Purchase not found.")
        if _purchase_reversal(purchase) is not None:
            raise DomainConflict("Cannot modify a reversed Vehicle Purchase.", code="PURCHASE_ALREADY_REVERSED")
        # Purchase Branch, not the Vehicle's current Branch, owns the payable.
        require_action(
            locked_actor,
            "accounting.payment.create",
            company=company,
            branch=purchase.branch,
            resource=purchase,
        )
        if not _pre_off_obligation_is_settleable(
            company=company, purchase=purchase
        ):
            raise DomainConflict(
                "A pre-existing payable can be paid only while Accounting is ON and any disabled source module was OFF after the Purchase was recorded.",
                code="PRE_OFF_OBLIGATION_NOT_ELIGIBLE",
            )
        paid = purchase.payments.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        refunded = purchase.refunds.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        payable = _purchase_payable(purchase, paid=paid, refunded=refunded)
        if amount <= 0 or amount > payable:
            raise DomainConflict(
                "Seller installment must be positive and no greater than the remaining payable.",
                code="PURCHASE_PAYABLE_EXCEEDED",
            )
        effective = _purchase_effective_state(purchase)
        prior = effective["correction"]
        old_cost = effective["purchase_cost"]
        old_fund = effective["investor_fund_amount"]
        old_running = effective["running_capital_amount"]
        already_funded = _money_sum(old_fund, old_running)
        net_paid_after = _money_sum(_money_diff(paid, refunded), amount)
        required_new_funding = max(Decimal("0.00"), _money_diff(net_paid_after, already_funded))
        remaining_unfunded = max(Decimal("0.00"), _money_diff(old_cost, already_funded))

        if required_new_funding > 0 and not explicit_funding:
            raise DomainConflict(
                "Specify Investor Fund and/or Company Running Capital to cover the unfunded part of this seller payment.",
                code="PURCHASE_FUNDING_REQUIRED",
            )
        if explicit_funding:
            added_fund = requested_added_fund if requested_added_fund is not None else Decimal("0.00")
            added_running = requested_added_running if requested_added_running is not None else Decimal("0.00")
            added_total = _money_sum(added_fund, added_running)
            if added_total < required_new_funding:
                raise ValidationError(
                    {"funding": "Allocated Investor Fund and Company Running Capital must at least cover the unfunded payment amount."}
                )
            if added_total > remaining_unfunded:
                raise ValidationError(
                    {"funding": "Additional Investor Fund and Company Running Capital cannot exceed the remaining unfunded purchase cost."}
                )
            if added_total > 0:
                if CompanyModuleCode.VEHICLE_MANAGEMENT not in revisions:
                    raise DomainConflict(
                        "Purchase funding changed; reload before applying this payment.",
                        code="PURCHASE_SOURCE_CHANGED",
                    )
                require_action(
                    locked_actor,
                    "vehicle.purchase.correct",
                    company=company,
                    branch=purchase.branch,
                    resource=purchase,
                )
                current_investor = effective["investor"]
                current_investor_id = effective["investor_id"]
                req_investor_id = (
                    UUID(str(investor_id))
                    if (investor_id is not ... and investor_id is not None)
                    else None
                )
                if added_fund > 0:
                    target_investor_id = req_investor_id or current_investor_id
                    if target_investor_id is None:
                        raise ValidationError({"investor_id": "Select one Investor when allocating Investor Fund."})
                    if current_investor_id is not None and target_investor_id != current_investor_id:
                        raise DomainConflict(
                            "A Stock Vehicle may use Investor Fund from only one Investor.",
                            code="VEHICLE_INVESTOR_MISMATCH",
                        )
                    if CompanyModuleCode.INVESTMENT not in revisions:
                        raise DomainConflict(
                            "Purchase funding changed; reload before applying this payment.",
                            code="PURCHASE_SOURCE_CHANGED",
                        )
                    require_action(
                        locked_actor,
                        "investment.fund.use",
                        company=company,
                        branch=purchase.branch,
                    )
                    target_investor = Investor.objects.select_for_update().filter(
                        tenant=company, pk=target_investor_id, is_active=True
                    ).first()
                    if target_investor is None:
                        raise NotFound("Active Investor not found.")
                    from apps.investment.services import assert_investor_accepts_new_funding

                    assert_investor_accepts_new_funding(company=company, investor=target_investor)
                    from apps.inventory.models import StockMovement

                    returned_expense_qs = StockMovement.objects.filter(
                        vehicle_expense_id=OuterRef("pk"),
                        movement_type=StockMovement.MovementType.RETURN_IN,
                    )
                    other_expense_investors = {
                        eff_id
                        for exp in VehicleExpense.objects.filter(
                            tenant=company, vehicle=purchase.vehicle, reversal__isnull=True,
                        ).filter(~Exists(returned_expense_qs)).prefetch_related("corrections", "corrections__investor")
                        if (eff_id := _expense_effective_state(exp)["investor_id"]) is not None
                    }
                    if other_expense_investors and other_expense_investors != {target_investor.pk}:
                        raise DomainConflict(
                            "A Stock Vehicle may use Investor Fund from only one Investor.",
                            code="VEHICLE_INVESTOR_MISMATCH",
                        )
                    existing_resp = (
                        VehicleInvestorResponsibility.objects.select_for_update()
                        .filter(tenant=company, vehicle=purchase.vehicle)
                        .exclude(status=VehicleInvestorResponsibility.Status.SUPERSEDED)
                        .first()
                    )
                    if existing_resp and existing_resp.status == VehicleInvestorResponsibility.Status.ENDED:
                        raise DomainConflict(
                            "Investor responsibility for this Vehicle has already ended.",
                            code="INVESTOR_RESPONSIBILITY_ENDED",
                        )
                    credits = list(with_fund_credit_available(with_effective_fund_credit_state(
                        exclude_reversed_fund_credits(
                            InvestorFundCredit.objects.select_for_update().filter(tenant=company)
                        )
                    )).filter(current_investor_id=target_investor.pk).order_by("effective_effective_at", "id"))
                    if not credits:
                        raise DomainConflict(
                            "The Investor must have at least one active Fund credit lot for the requested allocation.",
                            code="INSUFFICIENT_INVESTOR_FUND",
                        )
                    for row in credits:
                        _available_credit(row)
                else:
                    if req_investor_id is not None and req_investor_id != current_investor_id:
                        raise ValidationError({"investor_id": "Select Investor only when allocating Investor Fund."})
                    target_investor = current_investor
                    target_investor_id = current_investor_id

                investor_involved = (
                    current_investor_id is not None
                    or old_fund > 0
                    or target_investor_id is not None
                    or added_fund > 0
                )
                has_confirmation = VehicleResultConfirmation.objects.filter(
                    tenant=company, vehicle=purchase.vehicle, sale__reversal__isnull=True,
                ).exists()
                has_recovery = VehicleCapitalRecovery.objects.filter(
                    tenant=company, sale__vehicle=purchase.vehicle, reversal__isnull=True,
                ).exists()
                new_fund = _money_sum(old_fund, added_fund)
                new_running = _money_sum(old_running, added_running)
                assign_investor_override = current_investor_id is None and target_investor is not None
                needs_post_recovery_reconcile = has_confirmation or (has_recovery and assign_investor_override)
                if (investor_involved or needs_post_recovery_reconcile) and CompanyModuleCode.INVESTMENT not in revisions:
                    raise DomainConflict(
                        "Purchase funding changed; reload before applying this payment.",
                        code="PURCHASE_SOURCE_CHANGED",
                    )

                reconciliation = {"had_recovery": False, "had_confirmation": False, "sale": None, "reversed_recovery_ids": []}
                if needs_post_recovery_reconcile:
                    reconciliation = _prepare_post_recovery_expense_mutation(
                        company=company,
                        vehicle=purchase.vehicle,
                        revisions=revisions,
                        locked_actor=locked_actor,
                        reason="Allocated funding during seller installment payment",
                        involved_investor_ids=(current_investor_id, target_investor_id),
                    )
                agreement = None
                snapshot = None
                if assign_investor_override:
                    agreement = InvestorProfitShareAgreement.objects.filter(
                        tenant=company, investor=target_investor, effective_at__lte=effective["purchased_at"],
                    ).order_by("-effective_at", "-id").first()
                    snapshot = agreement.share_percentage if agreement else None

                investment_revision = revisions.get(CompanyModuleCode.INVESTMENT) if investor_involved else None
                correction = VehiclePurchaseCorrection.objects.create(
                    tenant=company,
                    purchase=purchase,
                    branch=purchase.branch,
                    version=(prior.version + 1 if prior else 1),
                    previous_purchase_cost=old_cost,
                    purchase_cost=old_cost,
                    previous_investor_fund_amount=old_fund,
                    investor_fund_amount=new_fund,
                    previous_running_capital_amount=old_running,
                    running_capital_amount=new_running,
                    investor=target_investor if assign_investor_override else None,
                    has_investor_override=assign_investor_override,
                    investor_share_agreement=agreement if assign_investor_override else None,
                    investor_share_percentage_snapshot=snapshot if assign_investor_override else None,
                    is_deferred_funding=True,
                    is_post_recovery_reconciled=needs_post_recovery_reconcile,
                    reason="Allocated funding during seller installment payment",
                    effective_at=effective["purchased_at"],
                    actor=locked_actor,
                    vehicle_module_revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
                    investment_module_revision=investment_revision,
                    accounting_module_revision=revisions[CompanyModuleCode.ACCOUNTING],
                )
                if added_fund > 0:
                    _apply_fund_use_correction(
                        company=company,
                        correction=correction,
                        purchase=purchase,
                        investor=target_investor,
                        old_amount=old_fund,
                        new_amount=new_fund,
                        actor=locked_actor,
                        investment_revision=investment_revision,
                        effective_at=effective["purchased_at"],
                    )
                    _ensure_vehicle_investor_responsibility(
                        company=company,
                        vehicle=purchase.vehicle,
                        investor=target_investor,
                        actor=locked_actor,
                        revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
                        started_at=effective["purchased_at"],
                    )
                if needs_post_recovery_reconcile:
                    _reconcile_post_recovery_vehicle_state(
                        company=company,
                        vehicle=purchase.vehicle,
                        reconciliation=reconciliation,
                        revisions=revisions,
                        locked_actor=locked_actor,
                        reason="Allocated funding during seller installment payment",
                        allow_open_seller_payable=has_confirmation,
                    )
                record_event(
                    action="vehicle.purchase.correct",
                    actor=locked_actor,
                    subject=locked_actor,
                    company=company,
                    branch=purchase.branch,
                    resource=purchase,
                    metadata={
                        "purchase_id": str(purchase.pk),
                        "correction_id": str(correction.pk),
                        "previous_cost": format(old_cost, ".2f"),
                        "purchase_cost": format(old_cost, ".2f"),
                        "investor_fund_amount": format(new_fund, ".2f"),
                        "running_capital_amount": format(new_running, ".2f"),
                    },
                )
                getattr(purchase, "_prefetched_objects_cache", {}).clear()

        payment, _event, _movement = _record_purchase_payment(
            company=company,
            branch=purchase.branch,
            purchase=purchase,
            actor=locked_actor,
            account_id=account_id,
            amount=amount,
            effective_at=effective_at,
            reference=reference,
            accounting_revision=revisions[CompanyModuleCode.ACCOUNTING],
            payment_kind=payment_kind,
        )
        response = _purchase_data(purchase)
        response.update(
            {
                "payment_id": str(payment.pk),
                "paid_now": format(amount, ".2f"),
            }
        )
        return DomainMutationResult(201, response)

    return execute_domain_mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        action="vehicle.purchase.pay",
        module_codes=tuple(modules),
        idempotency_model=VehicleIdempotencyRecord,
        operation=operation,
        branch_id=preview.branch_id,
    )


def _pre_off_obligation_is_settleable(*, company, purchase):
    from apps.tenants.models import CompanyModuleState

    tracked = [(CompanyModuleCode.VEHICLE_MANAGEMENT, purchase.vehicle_module_revision_id)]
    if _purchase_effective_state(purchase)["investor_fund_amount"] > 0:
        tracked.append((CompanyModuleCode.INVESTMENT, purchase.investment_module_revision_id))
    for module_code, source_revision_id in tracked:
        latest = CompanyModuleState.objects.filter(
            tenant=company, module_code=module_code
        ).order_by("-version", "-id").first()
        if latest is None or latest.state == CompanyModuleState.State.ENABLED:
            continue
        if source_revision_id is None or purchase.created_at >= latest.effective_from:
            return False
        source_revision = CompanyModuleState.objects.filter(
            pk=source_revision_id,
            tenant=company,
            module_code=module_code,
            state=CompanyModuleState.State.ENABLED,
            version__lt=latest.version,
        ).first()
        if source_revision is None:
            return False
    return True


def list_expenses(*, actor, company_id, vehicle_id, branch_id=None):
    company, scope, branch = read_scope(
        actor=actor, company_id=company_id, action="vehicle.read", branch_id=branch_id
    )
    vehicle = Vehicle.objects.filter(tenant=company, pk=vehicle_id, is_active=True).first()
    if vehicle is None:
        raise NotFound("Vehicle not found.")
    require_action(
        actor, "vehicle.read", company=company, branch=vehicle.current_branch, resource=vehicle
    )
    queryset = VehicleExpense.objects.filter(tenant=company, vehicle=vehicle).select_related(
        "branch", "investor", "category", "inventory_product", "garage_cost_link__job", "reversal",
    ).prefetch_related("payments", "refunds", "stock_movements", "corrections", "corrections__category", "corrections__investor")
    if branch is not None:
        if not scope.is_company_reader and branch.pk not in scope.allowed_branch_ids:
            raise NotFound("Branch not found.")
        queryset = queryset.filter(branch=branch)
    elif not scope.is_company_reader:
        queryset = queryset.filter(branch_id__in=scope.allowed_branch_ids)
    return queryset.order_by("-effective_at", "-id")


def get_expense(*, actor, company_id, expense_id):
    company = Tenant.objects.filter(pk=company_id, is_active=True).first()
    if company is None:
        raise NotFound("Company not found.")
    expense = VehicleExpense.objects.filter(tenant=company, pk=expense_id).select_related(
        "branch", "vehicle", "investor", "category", "inventory_product", "garage_cost_link__job", "reversal",
    ).prefetch_related("payments", "refunds", "stock_movements", "corrections", "corrections__category", "corrections__investor").first()
    if expense is None:
        raise NotFound("Vehicle Expense not found.")
    require_action(
        actor, "vehicle.read", company=company, branch=expense.branch, resource=expense
    )
    return _expense_data(expense)


def _vehicle_has_recovery_or_confirmation(*, company_id, vehicle_id):
    from apps.investment.models import VehicleCapitalRecovery, VehicleResultConfirmation

    return (
        VehicleCapitalRecovery.objects.filter(
            tenant_id=company_id, sale__vehicle_id=vehicle_id, reversal__isnull=True,
        ).exists()
        or VehicleResultConfirmation.objects.filter(
            tenant_id=company_id, vehicle_id=vehicle_id, sale__reversal__isnull=True,
        ).exists()
    )


def _normalize_expense_input(
    *,
    amount=None,
    description="",
    category_id=None,
    investor_id=None,
    investor_fund_amount=None,
    running_capital_amount=None,
    effective_at=None,
    inventory_product_id=None,
    inventory_quantity=None,
    inventory_price_type=None,
    fitting_charge=Decimal("0.00"),
    company_only=False,
    post_settlement=False,
    supplier_id=None,
    discount_amount=Decimal("0.00"),
    discount_reason="",
):
    has_inventory = inventory_product_id is not None
    clean_discount = _money(discount_amount or Decimal("0.00"))
    if clean_discount < 0:
        raise ValidationError({"discount_amount": "Discount cannot be negative."})
    clean_discount_reason = (discount_reason or "").strip()
    if has_inventory and supplier_id is not None:
        raise ValidationError(
            {"supplier_id": "Do not select a Credit Shop when attaching an Inventory Product; credit is tracked on Stock In."}
        )
    if not has_inventory:
        if amount is None:
            raise ValidationError({"amount": "Vehicle Expense must be positive."})
        normalized_amount = _money(amount)
    else:
        normalized_amount = _money(amount) if amount is not None else None
    inv_fitting_input = _money(fitting_charge) if fitting_charge is not None else Decimal("0.00")
    inv_qty_input = _money(inventory_quantity) if inventory_quantity is not None else None
    inv_price_type_input = (inventory_price_type or "PURCHASE") if has_inventory else None
    requested_fund = _money(investor_fund_amount) if investor_fund_amount is not None else None
    requested_running = _money(running_capital_amount) if running_capital_amount is not None else None
    is_post_settlement = bool(post_settlement)
    is_company_only = bool(company_only) or is_post_settlement
    if is_post_settlement:
        if investor_id is not None:
            raise ValidationError({"investor_id": "Do not select an Investor for a Post-Settlement Company-only expense."})
        if requested_fund not in (None, Decimal("0.00")):
            raise ValidationError({"investor_fund_amount": "Investor Fund allocation must be 0.00 for a Post-Settlement expense."})
    desc = (description or "").strip()
    body = {
        "amount": format(normalized_amount, ".2f") if normalized_amount is not None else None,
        "discount_amount": format(clean_discount, ".2f"),
        "discount_reason": clean_discount_reason,
        "description": desc,
        "category_id": str(category_id) if category_id else None,
        "inventory_product_id": str(inventory_product_id) if inventory_product_id else None,
        "inventory_quantity": format(inv_qty_input, ".2f") if inv_qty_input is not None else None,
        "inventory_price_type": inv_price_type_input,
        "fitting_charge": format(inv_fitting_input, ".2f"),
        "investor_id": str(investor_id) if investor_id else None,
        "investor_fund_amount": format(requested_fund, ".2f") if requested_fund is not None else None,
        "running_capital_amount": format(requested_running, ".2f") if requested_running is not None else None,
        "effective_at": effective_at.isoformat() if effective_at else None,
    }
    if is_company_only:
        body["company_only"] = True
    if is_post_settlement:
        body["post_settlement"] = True
    if supplier_id is not None:
        body["supplier_id"] = str(supplier_id)
    return {
        "has_inventory": has_inventory,
        "amount": normalized_amount,
        "discount_amount": clean_discount,
        "discount_reason": clean_discount_reason,
        "description": desc,
        "category_id": category_id,
        "inventory_product_id": inventory_product_id,
        "inventory_quantity": inv_qty_input,
        "inventory_price_type": inv_price_type_input,
        "fitting_charge": inv_fitting_input,
        "investor_id": investor_id,
        "supplier_id": supplier_id,
        "company_only": is_company_only,
        "post_settlement": is_post_settlement,
        "requested_fund": requested_fund,
        "requested_running": requested_running,
        "effective_at": effective_at,
        "body": body,
    }


def _record_single_vehicle_expense(
    *, company, branch, vehicle, revisions, locked_actor, item,
    is_post_recovery_reconciled=False,
):
    from apps.inventory.models import StockMovement
    from apps.inventory.services import consume_stock_for_expense, lock_and_quote_stock
    from apps.investment.services import assert_investor_accepts_new_funding, is_investor_in_exit

    inv_product = None
    inv_qty = None
    inv_price_type = None
    inv_unit_price = None
    inv_fitting = Decimal("0.00")
    if item["has_inventory"]:
        (
            inv_product,
            inv_qty,
            inv_price_type,
            inv_unit_price,
            inv_fitting,
            computed_amount,
        ) = lock_and_quote_stock(
            item["inventory_product_id"],
            company,
            branch,
            quantity=item["inventory_quantity"],
            price_type=item["inventory_price_type"],
            fitting_charge=item["fitting_charge"],
        )
        effective_amount = computed_amount
    else:
        effective_amount = item["amount"]
    if effective_amount is None or effective_amount <= 0:
        raise ValidationError({"amount": "Vehicle Expense must be positive."})
    expense_category = None
    if item["category_id"] is not None:
        expense_category = AccountingCategory.objects.filter(
            tenant=company,
            pk=item["category_id"],
            kind=AccountingCategory.Kind.VEHICLE_EXPENSE,
            is_active=True,
        ).first()
        if expense_category is None:
            raise ValidationError({"category_id": "Select an active Vehicle Expense category."})
    expense_description = (
        item["description"]
        or (expense_category.label if expense_category else "")
        or (inv_product.name if inv_product else "")
    )
    when = item["effective_at"] or timezone.now()
    if when > timezone.now():
        raise ValidationError({"effective_at": "An actual Vehicle Expense cannot be future-dated."})
    investor = None
    investment_revision = None
    investor_id = item["investor_id"]
    is_post_settlement = bool(item.get("post_settlement", False))
    is_company_only = item.get("company_only", False) or is_post_settlement
    if is_post_settlement:
        if getattr(vehicle, "confirmed_sale_id", None) is None:
            raise DomainConflict(
                "Post-settlement Company expenses require a Sold Vehicle.",
                code="POST_SETTLEMENT_REQUIRES_SOLD_VEHICLE",
            )
    if is_company_only:
        require_action(
            locked_actor, "vehicle.expense.fund", company=company,
            branch=branch, resource=vehicle,
        )
        if investor_id is not None or (item["requested_fund"] is not None and item["requested_fund"] > 0):
            raise ValidationError({"investor_id": "Do not select an Investor for a Company-only expense."})
        fund_amount = Decimal("0.00")
    else:
        existing_resp = (
            VehicleInvestorResponsibility.objects.select_for_update()
            .filter(tenant=company, vehicle=vehicle)
            .exclude(status=VehicleInvestorResponsibility.Status.SUPERSEDED)
            .first()
        )
        existing_investors = _vehicle_investor_ids(company=company, vehicle=vehicle)
        if existing_resp and existing_resp.status == VehicleInvestorResponsibility.Status.ENDED:
            if investor_id:
                raise DomainConflict(
                    "Investor responsibility for this Vehicle has already ended.",
                    code="INVESTOR_RESPONSIBILITY_ENDED",
                )
        elif existing_investors and not investor_id:
            raise DomainConflict("Select the Vehicle's Investor for Fund-first allocation.", code="VEHICLE_INVESTOR_REQUIRED")
        if investor_id:
            from apps.garage.models import GarageJob

            is_customer_vehicle = (
                not VehiclePurchase.objects.filter(tenant=company, vehicle=vehicle).exists()
                and GarageJob.objects.filter(
                    tenant=company,
                    vehicle=vehicle,
                    context=GarageJob.Context.EXTERNAL_CUSTOMER,
                ).exists()
            )
            if is_customer_vehicle:
                raise DomainConflict(
                    "Customer Vehicles belong to Garage/Company and cannot link to an Investor.",
                    code="CUSTOMER_VEHICLE_NO_INVESTOR",
                )
            require_action(
                locked_actor, "vehicle.expense.fund", company=company,
                branch=branch, resource=vehicle,
            )
            investor = Investor.objects.select_for_update().filter(
                tenant=company, pk=investor_id, is_active=True
            ).first()
            if investor is None:
                raise NotFound("Investor not found.")
            investment_revision = revisions[CompanyModuleCode.INVESTMENT]
            if existing_investors and existing_investors != {investor.pk}:
                raise DomainConflict(
                    "A Stock Vehicle may use Investor Fund from only one Investor.",
                    code="VEHICLE_INVESTOR_MISMATCH",
                )
            _ensure_vehicle_investor_responsibility(
                company=company,
                vehicle=vehicle,
                investor=investor,
                actor=locked_actor,
                revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
                started_at=when,
            )
            with localcontext() as context:
                context.prec = 80
                if is_investor_in_exit(company=company, investor=investor):
                    fund_amount = Decimal("0.00")
                else:
                    credits = list(with_fund_credit_available(with_effective_fund_credit_state(
                        exclude_reversed_fund_credits(
                            InvestorFundCredit.objects.select_for_update(of=("self",)).filter(tenant=company)
                        )
                    )).filter(current_investor_id=investor.pk).order_by("effective_effective_at", "id"))
                    for row in credits:
                        _available_credit(row)
                    fund_amount = Decimal(effective_amount) if credits else Decimal("0.00")
            if fund_amount > 0:
                assert_investor_accepts_new_funding(company=company, investor=investor)
        else:
            fund_amount = Decimal("0.00")
    with localcontext() as context:
        context.prec = 80
        running_amount = Decimal(effective_amount) - fund_amount
    requested_fund = item["requested_fund"]
    requested_running = item["requested_running"]
    if (requested_fund is not None and requested_fund != fund_amount) or (requested_running is not None and requested_running != running_amount):
        raise DomainConflict("The available Investor Fund changed. Reload and review the source allocation.", code="VEHICLE_EXPENSE_FUND_SPLIT_CHANGED")

    expense = VehicleExpense.objects.create(
        tenant=company,
        vehicle=vehicle,
        branch=branch,
        amount=effective_amount,
        discount_amount=item["discount_amount"],
        discount_reason=item["discount_reason"],
        description=expense_description,
        category=expense_category,
        inventory_product=inv_product,
        inventory_quantity=inv_qty,
        inventory_price_type=inv_price_type,
        inventory_unit_price=inv_unit_price,
        fitting_charge=inv_fitting,
        investor=investor,
        investor_fund_amount=fund_amount,
        running_capital_amount=running_amount,
        effective_at=when,
        actor=locked_actor,
        vehicle_module_revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
        investment_module_revision=investment_revision,
        is_post_recovery_reconciled=bool(is_post_recovery_reconciled and not is_post_settlement),
        is_post_settlement=is_post_settlement,
    )
    if item["has_inventory"]:
        consume_stock_for_expense(
            locked_actor,
            inv_product.pk,
            company,
            branch,
            quantity=inv_qty,
            price_type=inv_price_type,
            fitting_charge=inv_fitting,
            movement_type=StockMovement.MovementType.VEHICLE_OUT,
            reference=f"VEHICLE-EXPENSE:{expense.pk}",
            note=item["description"],
            vehicle_expense=expense,
        )
    elif item.get("supplier_id") is not None:
        from apps.inventory.models import SupplierLedgerEntry
        from apps.inventory.services import record_supplier_entry

        record_supplier_entry(
            locked_actor,
            item["supplier_id"],
            company,
            branch,
            entry_type=SupplierLedgerEntry.EntryType.PURCHASE,
            amount=effective_amount,
            reference=f"VEXP:{vehicle.registration}",
            description=expense_description or f"Vehicle Expense ({vehicle.registration})",
            effective_at=when,
            vehicle_expense=expense,
        )
    record_event(
        action="vehicle.expense.create",
        actor=locked_actor,
        subject=locked_actor,
        company=company,
        branch=branch,
        resource=expense,
        metadata={
            "expense_id": str(expense.pk),
            "vehicle_id": str(vehicle.pk),
            "amount": format(effective_amount, ".2f"),
            "investor_fund_amount": format(fund_amount, ".2f"),
            "running_capital_amount": format(running_amount, ".2f"),
            **({"company_only": True} if is_company_only else {}),
        },
    )
    if fund_amount > 0:
        _allocate_fund_use(
            company=company,
            investor=investor,
            branch=branch,
            expense=expense,
            amount=fund_amount,
            actor=locked_actor,
            revision=investment_revision,
            effective_at=when,
        )
    return _expense_data(expense)


def create_vehicle_expense(
    *, actor, company_id, vehicle_id, key, path, amount=None, description="",
    category_id=None, investor_id=None, investor_fund_amount=None,
    running_capital_amount=None, effective_at=None,
    inventory_product_id=None, inventory_quantity=None,
    inventory_price_type=None, fitting_charge=Decimal("0.00"),
    company_only=False, post_settlement=False, supplier_id=None,
    discount_amount=Decimal("0.00"), discount_reason="",
):
    item = _normalize_expense_input(
        amount=amount,
        discount_amount=discount_amount,
        discount_reason=discount_reason,
        description=description,
        category_id=category_id,
        investor_id=investor_id,
        investor_fund_amount=investor_fund_amount,
        running_capital_amount=running_capital_amount,
        effective_at=effective_at,
        inventory_product_id=inventory_product_id,
        inventory_quantity=inventory_quantity,
        inventory_price_type=inventory_price_type,
        fitting_charge=fitting_charge,
        company_only=company_only,
        post_settlement=post_settlement,
        supplier_id=supplier_id,
    )
    preview = _preview_scoped_vehicle(
        actor=actor,
        company_id=company_id,
        vehicle_id=vehicle_id,
        action="vehicle.expense.create",
        select_related=("current_branch",),
    )
    body = {"vehicle_id": str(vehicle_id), **item["body"]}
    modules = [CompanyModuleCode.VEHICLE_MANAGEMENT]
    has_recovery_or_conf = (
        not item["post_settlement"]
        and _vehicle_has_recovery_or_confirmation(company_id=company_id, vehicle_id=vehicle_id)
    )
    if investor_id or (item["requested_fund"] is not None and item["requested_fund"] > 0) or has_recovery_or_conf:
        modules.append(CompanyModuleCode.INVESTMENT)
    if has_recovery_or_conf:
        modules.append(CompanyModuleCode.ACCOUNTING)

    uploaded_state = {}

    def operation(company, _branch, revisions, locked_actor):
        vehicle = Vehicle.objects.select_for_update().filter(
            tenant=company, pk=vehicle_id, is_active=True
        ).select_related("current_branch").first()
        if vehicle is None:
            raise NotFound("Vehicle not found.")
        branch = vehicle.current_branch
        require_action(
            locked_actor, "vehicle.expense.create", company=company,
            branch=branch, resource=vehicle,
        )
        reconciliation = {"had_recovery": False, "had_confirmation": False, "sale": None, "reversed_recovery_ids": []}
        reconciled = {"recreated_recovery_id": None, "reconfirmed_result_id": None}
        is_post_recovery = False
        if not item["post_settlement"]:
            reconciliation = _prepare_post_recovery_expense_mutation(
                company=company,
                vehicle=vehicle,
                revisions=revisions,
                locked_actor=locked_actor,
                reason=item["description"] or "Vehicle Expense addition",
                involved_investor_ids=(item["investor_id"],),
            )
            is_post_recovery = bool(reconciliation["had_recovery"] or reconciliation["had_confirmation"])
        data = _record_single_vehicle_expense(
            company=company,
            branch=branch,
            vehicle=vehicle,
            revisions=revisions,
            locked_actor=locked_actor,
            item=item,
            is_post_recovery_reconciled=is_post_recovery,
        )
        if not item["post_settlement"]:
            reconciled = _reconcile_post_recovery_vehicle_state(
                company=company,
                vehicle=vehicle,
                reconciliation=reconciliation,
                revisions=revisions,
                locked_actor=locked_actor,
                reason=item["description"] or "Vehicle Expense addition",
            )
            data.update({
                "reversed_recovery_ids": reconciliation["reversed_recovery_ids"],
                **reconciled,
            })
        return DomainMutationResult(201, data)

    return execute_domain_mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        action="vehicle.expense.create",
        module_codes=tuple(modules),
        idempotency_model=VehicleIdempotencyRecord,
        operation=operation,
        branch_id=preview.current_branch_id,
    )


def create_vehicle_expenses_batch(*, actor, company_id, vehicle_id, key, path, items):
    if not items:
        raise ValidationError({"items": "Add at least one expense item."})
    normalized_items = [_normalize_expense_input(**raw) for raw in items]
    preview = _preview_scoped_vehicle(
        actor=actor,
        company_id=company_id,
        vehicle_id=vehicle_id,
        action="vehicle.expense.create",
        select_related=("current_branch",),
    )
    body = {
        "vehicle_id": str(vehicle_id),
        "items": [row["body"] for row in normalized_items],
    }
    has_non_post_settlement = any(not row["post_settlement"] for row in normalized_items)
    has_recovery_or_conf = (
        has_non_post_settlement
        and _vehicle_has_recovery_or_confirmation(company_id=company_id, vehicle_id=vehicle_id)
    )
    modules = [CompanyModuleCode.VEHICLE_MANAGEMENT]
    if has_recovery_or_conf or any(
        row["investor_id"] or (row["requested_fund"] is not None and row["requested_fund"] > 0)
        for row in normalized_items
    ):
        modules.append(CompanyModuleCode.INVESTMENT)
    if has_recovery_or_conf:
        modules.append(CompanyModuleCode.ACCOUNTING)

    uploaded_state = {}

    def operation(company, _branch, revisions, locked_actor):
        vehicle = Vehicle.objects.select_for_update().filter(
            tenant=company, pk=vehicle_id, is_active=True
        ).select_related("current_branch").first()
        if vehicle is None:
            raise NotFound("Vehicle not found.")
        branch = vehicle.current_branch
        require_action(
            locked_actor, "vehicle.expense.create", company=company,
            branch=branch, resource=vehicle,
        )
        reconciliation = {"had_recovery": False, "had_confirmation": False, "sale": None, "reversed_recovery_ids": []}
        reconciled = {"recreated_recovery_id": None, "reconfirmed_result_id": None}
        is_post_recovery = False
        if has_non_post_settlement:
            reconciliation = _prepare_post_recovery_expense_mutation(
                company=company,
                vehicle=vehicle,
                revisions=revisions,
                locked_actor=locked_actor,
                reason="Batch Vehicle Expense addition",
                involved_investor_ids=tuple(
                    row["investor_id"] for row in normalized_items if not row["post_settlement"]
                ),
            )
            is_post_recovery = bool(reconciliation["had_recovery"] or reconciliation["had_confirmation"])
        created = [
            _record_single_vehicle_expense(
                company=company,
                branch=branch,
                vehicle=vehicle,
                revisions=revisions,
                locked_actor=locked_actor,
                item=row,
                is_post_recovery_reconciled=(is_post_recovery and not row["post_settlement"]),
            )
            for row in normalized_items
        ]
        if has_non_post_settlement:
            reconciled = _reconcile_post_recovery_vehicle_state(
                company=company,
                vehicle=vehicle,
                reconciliation=reconciliation,
                revisions=revisions,
                locked_actor=locked_actor,
                reason="Batch Vehicle Expense addition",
            )
        return DomainMutationResult(
            201,
            {
                "vehicle_id": str(vehicle.pk),
                "count": len(created),
                "results": created,
                "reversed_recovery_ids": reconciliation["reversed_recovery_ids"],
                **reconciled,
            },
        )

    return execute_domain_mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        action="vehicle.expense.create",
        module_codes=tuple(modules),
        idempotency_model=VehicleIdempotencyRecord,
        operation=operation,
        branch_id=preview.current_branch_id,
    )


def create_expense_installment(
    *, actor, company_id, expense_id, key, path, account_id, amount,
    reference, effective_at=None,
):
    amount = _money(amount)
    reference = (reference or "").strip()
    effective_at_value = effective_at
    preview = _preview_scoped_expense(
        actor=actor,
        company_id=company_id,
        expense_id=expense_id,
        action="vehicle.expense.pay",
    )
    body = {
        "expense_id": str(expense_id),
        "account_id": str(account_id),
        "amount": format(amount, ".2f"),
        "reference": reference,
        "effective_at": effective_at_value.isoformat() if effective_at_value else None,
    }

    uploaded_state = {}

    def operation(company, _branch, revisions, locked_actor):
        expense = VehicleExpense.objects.select_for_update().filter(
            tenant=company, pk=expense_id
        ).select_related("branch").first()
        if expense is None:
            raise NotFound("Vehicle Expense not found.")
        require_action(
            locked_actor, "vehicle.expense.pay", company=company,
            branch=expense.branch, resource=expense,
        )
        require_action(
            locked_actor, "accounting.payment.create", company=company,
            branch=expense.branch, resource=expense,
        )
        _ensure_expense_inventory_not_returned(expense, action_label="pay")
        _ensure_expense_not_reversed(expense, action_label="paid")
        if not reference:
            raise ValidationError({"reference": "A bank transaction ID or cash voucher number is required."})
        when = effective_at_value or timezone.now()
        if when > timezone.now():
            raise ValidationError({"effective_at": "An actual payment cannot be future-dated."})
        _paid, _refunds, _net_paid, payable = _expense_totals(expense)
        if amount <= 0 or amount > payable:
            raise DomainConflict(
                "Payment must be positive and no greater than the remaining Vehicle Expense payable.",
                code="VEHICLE_EXPENSE_PAYABLE_EXCEEDED",
            )
        account = AccountingAccount.objects.select_for_update().filter(
            tenant=company, pk=account_id, is_active=True
        ).first()
        if account is None:
            raise NotFound("Cash/Bank account not found.")
        payment = VehicleExpensePayment.objects.create(
            tenant=company,
            expense=expense,
            branch=expense.branch,
            amount=amount,
            account=account,
            reference=reference,
            normalized_reference=reference.lower(),
            effective_at=when,
            actor=locked_actor,
            accounting_module_revision=revisions[CompanyModuleCode.ACCOUNTING],
            vehicle_module_revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
        )
        event = _event_row(
            tenant=company,
            branch=expense.branch,
            event_type=AccountingEvent.EventType.VEHICLE_PAYMENT,
            amount=amount,
            actor=locked_actor,
            revision=revisions[CompanyModuleCode.ACCOUNTING],
            description=f"Vehicle expense payment: {expense.description}",
            source_reference=reference,
            effective_at=when,
        )
        AccountMovement.objects.create(
            tenant=company, event=event, account=account, delta=Decimal(amount).copy_negate()
        )
        AccountingSourceLink.objects.create(
            tenant=company, event=event, vehicle_expense_payment=payment
        )
        _save_payment_account_preference(company=company, actor=locked_actor, account=account)
        record_event(
            action="vehicle.expense.payment",
            actor=locked_actor,
            subject=locked_actor,
            company=company,
            branch=expense.branch,
            resource=expense,
            metadata={
                "expense_id": str(expense.pk),
                "payment_id": str(payment.pk),
                "accounting_event_id": str(event.pk),
                "account_id": str(account.pk),
                "amount": format(amount, ".2f"),
            },
        )
        return DomainMutationResult(201, {
            **_expense_data(expense),
            "payment_id": str(payment.pk),
            "accounting_event_id": str(event.pk),
        })

    try:
        return execute_domain_mutation(
            actor=actor,
            company_id=company_id,
            method="POST",
            path=path,
            key=key,
            body=body,
            action="vehicle.expense.pay",
            module_codes=(CompanyModuleCode.VEHICLE_MANAGEMENT, CompanyModuleCode.ACCOUNTING),
            idempotency_model=VehicleIdempotencyRecord,
            operation=operation,
            branch_id=preview.branch_id,
        )
    except IntegrityError as exc:
        constraint = getattr(
            getattr(getattr(exc, "__cause__", None), "diag", None),
            "constraint_name",
            None,
        )
        if constraint == "vehicle_expense_payment_ref_uq":
            raise DomainConflict(
                "This Cash/Bank reference already exists for this Company account.",
                code="VEHICLE_EXPENSE_PAYMENT_REFERENCE_DUPLICATE",
            ) from exc
        raise


def create_expense_refund(
    *, actor, company_id, expense_id, key, path, account_id, amount,
    excess_income_category_id=None,
    excess_income_description="", effective_at=None,
):
    amount = _money(amount)
    description = (excess_income_description or "").strip()
    effective_at_value = effective_at
    preview = _preview_scoped_expense(
        actor=actor,
        company_id=company_id,
        expense_id=expense_id,
        action="vehicle.expense.refund",
        select_related=("branch", "reversal"),
        prefetch_related=("corrections", "corrections__investor"),
    )
    modules = [CompanyModuleCode.VEHICLE_MANAGEMENT, CompanyModuleCode.ACCOUNTING]
    if preview.inventory_product_id and _expense_preview_requires_investment_module(company_id=company_id, expense=preview):
        modules.append(CompanyModuleCode.INVESTMENT)
    body = {
        "expense_id": str(expense_id),
        "account_id": str(account_id),
        "amount": format(amount, ".2f"),
        "excess_income_category_id": str(excess_income_category_id) if excess_income_category_id else None,
        "excess_income_description": description,
        "effective_at": effective_at_value.isoformat() if effective_at_value else None,
    }

    uploaded_state = {}

    def operation(company, _branch, revisions, locked_actor):
        expense = VehicleExpense.objects.select_for_update(of=("self",)).filter(
            tenant=company, pk=expense_id
        ).select_related("branch", "reversal").prefetch_related("corrections", "corrections__investor").first()
        if expense is None:
            raise NotFound("Vehicle Expense not found.")
        require_action(
            locked_actor, "vehicle.expense.refund", company=company,
            branch=expense.branch, resource=expense,
        )
        require_action(
            locked_actor, "accounting.receipt.create", company=company,
            branch=expense.branch, resource=expense,
        )
        exp_state = _expense_effective_state(expense)
        has_investor = exp_state["investor_id"] is not None or exp_state["investor_fund_amount"] > 0
        if has_investor and expense.inventory_product_id and CompanyModuleCode.INVESTMENT not in revisions:
            raise DomainConflict(
                "Expense funding changed; reload before recording the refund.",
                code="VEHICLE_EXPENSE_SOURCE_CHANGED",
            )
        _ensure_expense_inventory_not_returned(expense, action_label="refund")
        _ensure_expense_not_reversed(expense, action_label="refunded")
        when = effective_at_value or timezone.now()
        if amount <= 0 or when > timezone.now():
            raise ValidationError({"amount": "Refund must be positive and cannot be future-dated."})
        paid = expense.payments.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        prior_applied = expense.refunds.aggregate(total=Sum("applied_amount"))["total"] or Decimal("0.00")
        net_paid = _money_diff(paid, prior_applied)
        if paid <= 0:
            raise DomainConflict(
                "Only an expense with net payments greater than zero can receive a refund.",
                code="VEHICLE_EXPENSE_NOT_PAID",
            )
        with localcontext() as context:
            context.prec = 80
            applied = min(Decimal(amount), max(Decimal("0.00"), Decimal(net_paid)))
            excess = Decimal(amount) - applied
            total_applied = Decimal(prior_applied) + Decimal(applied)
            new_net_paid = Decimal(paid) - total_applied
            required_full_refund = max(Decimal(expense.amount), Decimal(exp_state["amount"]))
        will_restore_stock = bool(
            expense.inventory_product_id
            and applied > 0
            and new_net_paid == Decimal("0.00")
            and total_applied >= required_full_refund
        )
        reconciliation = None
        if will_restore_stock and not expense.is_post_settlement:
            reconciliation = _prepare_post_recovery_expense_mutation(
                company=company,
                vehicle=expense.vehicle,
                revisions=revisions,
                locked_actor=locked_actor,
                reason=f"Full refund of vehicle expense {expense.pk}",
                involved_investor_ids=(exp_state["investor_id"],),
            )
        category = None
        income_event = None
        if excess > 0:
            if not excess_income_category_id or not description:
                raise ValidationError({
                    "excess_income_category_id": "The excess needs an Accountant-selected Company Income category and note.",
                    "excess_income_description": "Explain why the excess is Company Income.",
                })
            require_action(
                locked_actor, "accounting.income.create", company=company,
                branch=expense.branch, resource=expense,
            )
            category = AccountingCategory.objects.filter(
                tenant=company, pk=excess_income_category_id,
                kind=AccountingCategory.Kind.INCOME, is_active=True,
            ).first()
            if category is None:
                raise NotFound("Active Company Income category not found.")
        elif excess_income_category_id or description:
            raise ValidationError({
                "excess_income_category_id": "An excess Income category is only accepted when the refund exceeds the remaining paid amount."
            })
        account = AccountingAccount.objects.select_for_update().filter(
            tenant=company, pk=account_id, is_active=True
        ).first()
        if account is None:
            raise NotFound("Cash/Bank account not found.")

        from uuid import uuid4

        refund_id = uuid4()
        if excess > 0:
            income_event = _event_row(
                tenant=company,
                branch=expense.branch,
                event_type=AccountingEvent.EventType.INCOME,
                amount=excess,
                actor=locked_actor,
                revision=revisions[CompanyModuleCode.ACCOUNTING],
                category=category,
                description=description,
                source_reference=f"VEHICLE-EXPENSE-REFUND-EXCESS-{refund_id}",
                effective_at=when,
            )
        refund = VehicleExpenseRefund.objects.create(
            id=refund_id,
            tenant=company,
            expense=expense,
            branch=expense.branch,
            amount=amount,
            applied_amount=applied,
            excess_income_category=category,
            excess_income_description=description,
            excess_income_event=income_event,
            account=account,
            effective_at=when,
            actor=locked_actor,
            accounting_module_revision=revisions[CompanyModuleCode.ACCOUNTING],
            vehicle_module_revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
            investment_module_revision=(
                revisions.get(CompanyModuleCode.INVESTMENT)
                if (has_investor and CompanyModuleCode.INVESTMENT in revisions)
                else None
            ),
        )
        event = _event_row(
            tenant=company,
            branch=expense.branch,
            event_type=AccountingEvent.EventType.VEHICLE_REFUND_IN,
            amount=amount,
            actor=locked_actor,
            revision=revisions[CompanyModuleCode.ACCOUNTING],
            description=f"Vehicle expense refund: {expense.description}",
            source_reference=f"VEHICLE-EXPENSE-REFUND-{refund.pk}",
            effective_at=when,
        )
        AccountMovement.objects.create(
            tenant=company, event=event, account=account, delta=amount
        )
        AccountingSourceLink.objects.create(
            tenant=company, event=event, vehicle_expense_refund=refund
        )
        if income_event is not None:
            AccountingApplication.objects.create(
                tenant=company,
                source_event=event,
                target_event=income_event,
                amount=excess,
                actor=locked_actor,
                module_revision=revisions[CompanyModuleCode.ACCOUNTING],
            )
        reconciled = {"recreated_recovery_id": None, "reconfirmed_result_id": None}
        if will_restore_stock:
            from apps.inventory.services import restore_stock_for_reversal

            restore_stock_for_reversal(
                locked_actor,
                product_id=expense.inventory_product_id,
                quantity=expense.inventory_quantity,
                reference=f"VEHICLE-EXPENSE-REFUND-{refund.pk}",
                note=f"Full refund of vehicle expense {expense.pk}",
                vehicle_expense=expense,
            )
            eff_investor = exp_state["investor"]
            eff_investor_id = exp_state["investor_id"]
            rev_fund = Decimal(exp_state["investor_fund_amount"])
            if rev_fund > 0 and eff_investor is not None:
                credits = list(
                    with_fund_credit_available(with_effective_fund_credit_state(
                        exclude_reversed_fund_credits(
                            InvestorFundCredit.objects.select_for_update().filter(tenant=company)
                        )
                    ))
                    .filter(current_investor_id=eff_investor.pk)
                    .order_by("effective_effective_at", "id")
                )
                _release_source_fund_credits(
                    company=company,
                    credits=credits,
                    amount=rev_fund,
                    expense=expense,
                    expense_refund=refund,
                    actor=locked_actor,
                    investment_revision=revisions[CompanyModuleCode.INVESTMENT],
                    effective_at=when,
                    reason=f"Full refund of vehicle expense {expense.pk}",
                )
            if eff_investor_id is not None:
                existing_resp = (
                    VehicleInvestorResponsibility.objects.select_for_update()
                    .filter(tenant=company, vehicle=expense.vehicle)
                    .exclude(status=VehicleInvestorResponsibility.Status.SUPERSEDED)
                    .first()
                )
                _reconcile_expense_investor_responsibility(
                    company=company,
                    vehicle=expense.vehicle,
                    exclude_expense_id=expense.pk,
                    existing_resp=existing_resp,
                    target_investor=None,
                    actor=locked_actor,
                    vehicle_revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
                    started_at=when,
                    reason=f"Full refund of vehicle expense {expense.pk}",
                )
            if reconciliation is not None:
                reconciled = _reconcile_post_recovery_vehicle_state(
                    company=company,
                    vehicle=expense.vehicle,
                    reconciliation=reconciliation,
                    revisions=revisions,
                    locked_actor=locked_actor,
                    reason=f"Full refund of vehicle expense {expense.pk}",
                )
        record_event(
            action="vehicle.expense.refund",
            actor=locked_actor,
            subject=locked_actor,
            company=company,
            branch=expense.branch,
            resource=expense,
            metadata={
                "expense_id": str(expense.pk),
                "refund_id": str(refund.pk),
                "accounting_event_id": str(event.pk),
                "amount": format(amount, ".2f"),
                "applied_amount": format(applied, ".2f"),
                "excess_income_event_id": str(income_event.pk) if income_event else None,
                "recovery_id": reconciled["recreated_recovery_id"],
                "result_id": reconciled["reconfirmed_result_id"],
                "reconciled_from_expense_mutation": bool(
                    reconciled["recreated_recovery_id"] or reconciled["reconfirmed_result_id"]
                ),
            },
        )
        return DomainMutationResult(201, {
            **_expense_data(expense),
            "refund_id": str(refund.pk),
            "accounting_event_id": str(event.pk),
            "refunded_amount": format(amount, ".2f"),
            "applied_amount": format(applied, ".2f"),
            "excess_income_amount": format(excess, ".2f"),
            "excess_income_event_id": str(income_event.pk) if income_event else None,
        })

    return execute_domain_mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        action="vehicle.expense.refund",
        module_codes=tuple(modules),
        idempotency_model=VehicleIdempotencyRecord,
        operation=operation,
        branch_id=preview.branch_id,
    )


def _source_fund_usage(*, purchase=None, expense=None, credit=None):
    if (purchase is None) == (expense is None):
        raise ValueError("Exactly one Vehicle source is required.")
    allocations = InvestorFundUseAllocation.objects.filter(tenant_id=(purchase or expense).tenant_id)
    adjustments = InvestorFundUseAdjustment.objects.filter(tenant_id=(purchase or expense).tenant_id)
    if purchase is not None:
        allocations = allocations.filter(fund_use__purchase=purchase)
        adjustments = adjustments.filter(purchase_correction__purchase=purchase)
    else:
        allocations = allocations.filter(fund_use__expense=expense)
        adjustments = adjustments.filter(
            Q(expense_correction__expense=expense)
            | Q(expense_reversal__expense=expense)
            | Q(expense_refund__expense=expense)
        )
    if credit is not None:
        allocations = allocations.filter(credit=credit)
        adjustments = adjustments.filter(credit=credit)
    used = allocations.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    adjusted = adjustments.aggregate(total=Sum("amount_delta"))["total"] or Decimal("0.00")
    return _money_sum(used, adjusted)


def _release_source_fund_credits(
    *, company, credits, amount, purchase=None, expense=None,
    purchase_correction=None, expense_correction=None, expense_reversal=None,
    expense_refund=None, purchase_reversal=None, actor, investment_revision, effective_at, reason,
):
    with localcontext() as context:
        context.prec = 80
        remaining = Decimal(amount)
        current_by_credit = [
            (credit, _source_fund_usage(purchase=purchase, expense=expense, credit=credit))
            for credit in credits
        ]
        # Reverse the original FIFO consumption order when releasing source allocation.
        for credit, used in reversed(current_by_credit):
            releasable = max(Decimal("0.00"), Decimal(used))
            part = min(releasable, remaining)
            if part > 0:
                InvestorFundUseAdjustment.objects.create(
                    tenant=company,
                    credit=credit,
                    purchase_correction=purchase_correction,
                    expense_correction=expense_correction,
                    expense_reversal=expense_reversal,
                    expense_refund=expense_refund,
                    purchase_reversal=purchase_reversal,
                    amount_delta=-part,
                    actor=actor,
                    module_revision=investment_revision,
                    effective_at=effective_at,
                    reason=reason,
                )
                remaining -= part
            if remaining == 0:
                break
    if remaining > 0:
        raise DomainConflict(
            "The current Investor Fund-use ledger does not match the correction's previous allocation.",
            code="FUND_USE_LEDGER_MISMATCH",
        )


def _apply_fund_use_correction(
    *, company, correction, purchase=None, expense=None, investor, old_amount,
    new_amount, actor, investment_revision, effective_at,
):
    old_amount = _money(old_amount)
    new_amount = _money(new_amount)
    delta = _money_diff(new_amount, old_amount)
    if delta == 0:
        return
    source = purchase or expense
    if investor is None:
        if new_amount != 0:
            raise ValidationError({"investor_id": "A source without an Investor cannot receive Investor Fund allocation."})
        return
    credits = list(
        with_fund_credit_available(with_effective_fund_credit_state(
            exclude_reversed_fund_credits(
                InvestorFundCredit.objects.select_for_update().filter(tenant=company)
            )
        ))
        .filter(current_investor_id=investor.pk)
        .order_by("effective_effective_at", "id")
    )
    if delta > 0:
        if not credits:
            raise DomainConflict(
                "The Investor must have at least one active Fund credit lot for this Vehicle cost correction.",
                code="FUND_AVAILABLE_INSUFFICIENT",
            )
        with localcontext() as context:
            context.prec = 80
            remaining = Decimal(delta)
            allocations = {}
            for credit in credits:
                available = max(Decimal("0.00"), Decimal(_available_credit(credit)))
                part = min(available, remaining)
                if part > 0:
                    allocations[credit.pk] = part
                    remaining -= part
                if remaining == 0:
                    break
            if remaining > 0:
                latest_credit = credits[-1]
                allocations[latest_credit.pk] = allocations.get(latest_credit.pk, Decimal("0.00")) + remaining
                remaining = Decimal("0.00")
            for credit in credits:
                part = allocations.get(credit.pk, Decimal("0.00"))
                if part > 0:
                    InvestorFundUseAdjustment.objects.create(
                        tenant=company,
                        credit=credit,
                        purchase_correction=correction if purchase else None,
                        expense_correction=correction if expense else None,
                        amount_delta=part,
                        actor=actor,
                        module_revision=investment_revision,
                        effective_at=effective_at,
                        reason=correction.reason,
                    )
        return

    _release_source_fund_credits(
        company=company,
        credits=credits,
        amount=-delta,
        purchase=purchase,
        expense=expense,
        purchase_correction=correction if purchase else None,
        expense_correction=correction if expense else None,
        actor=actor,
        investment_revision=investment_revision,
        effective_at=effective_at,
        reason=correction.reason,
    )


def _save_payment_account_preference(*, company, actor, account):
    preference, _created = VehiclePaymentAccountPreference.objects.get_or_create(
        tenant=company, actor=actor, defaults={"account": account}
    )
    if preference.account_id != account.pk:
        preference.account = account
        preference.save(update_fields=("account", "updated_at"))


def get_payment_account_preference(*, actor, company_id):
    company, _scope, _branch = read_scope(
        actor=actor, company_id=company_id, action="vehicle.read"
    )
    preference = VehiclePaymentAccountPreference.objects.filter(
        tenant=company, actor=actor, account__is_active=True
    ).select_related("account").first()
    return {
        "company_id": str(company.pk),
        "account_id": str(preference.account_id) if preference else None,
        "account_label": preference.account.label if preference else None,
    }


def create_purchase_refund(
    *, actor, company_id, purchase_id, key, path, account_id, amount, effective_at=None,
):
    amount = _money(amount)
    effective_at_was_supplied = effective_at is not None
    effective_at = effective_at or timezone.now()
    preview = _preview_scoped_purchase(
        actor=actor,
        company_id=company_id,
        purchase_id=purchase_id,
        action="vehicle.purchase.refund",
    )
    body = {
        "purchase_id": str(purchase_id), "account_id": str(account_id),
        "amount": format(amount, ".2f"),
        "effective_at": effective_at.isoformat() if effective_at_was_supplied else None,
    }

    uploaded_state = {}

    def operation(company, _branch, revisions, locked_actor):
        purchase = VehiclePurchase.objects.select_for_update(of=("self",)).filter(
            tenant=company, pk=purchase_id
        ).select_related("branch", "reversal").first()
        if purchase is None:
            raise NotFound("Vehicle Purchase not found.")
        if _purchase_reversal(purchase) is not None:
            raise DomainConflict("Cannot modify a reversed Vehicle Purchase.", code="PURCHASE_ALREADY_REVERSED")
        require_action(
            locked_actor, "vehicle.purchase.refund", company=company,
            branch=purchase.branch, resource=purchase,
        )
        require_action(
            locked_actor, "accounting.receipt.create", company=company,
            branch=purchase.branch, resource=purchase,
        )
        if effective_at > timezone.now():
            raise ValidationError({"effective_at": "An actual Seller refund cannot be future-dated."})
        paid = purchase.payments.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        already_refunded = purchase.refunds.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        refundable = max(Decimal("0.00"), _money_diff(paid, already_refunded))
        if amount <= 0 or amount > refundable:
            raise DomainConflict(
                "Seller refund cannot exceed the Purchase's net actual payments.",
                code="PURCHASE_REFUND_EXCEEDS_NET_PAID",
            )
        account = AccountingAccount.objects.select_for_update().filter(
            tenant=company, pk=account_id, is_active=True
        ).first()
        if account is None:
            raise NotFound("Cash/Bank account not found.")
        refund = VehiclePurchaseRefund.objects.create(
            tenant=company, purchase=purchase, branch=purchase.branch,
            amount=amount, account=account, effective_at=effective_at,
            actor=locked_actor,
            accounting_module_revision=revisions[CompanyModuleCode.ACCOUNTING],
            vehicle_module_revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
        )
        event = _event_row(
            tenant=company, branch=purchase.branch,
            event_type=AccountingEvent.EventType.PURCHASE_REFUND_IN,
            amount=amount, actor=locked_actor,
            revision=revisions[CompanyModuleCode.ACCOUNTING],
            description=f"Seller refund: {purchase.seller_name}",
            source_reference=f"PURCHASE-REFUND-{refund.pk}", effective_at=effective_at,
        )
        AccountMovement.objects.create(tenant=company, event=event, account=account, delta=amount)
        AccountingSourceLink.objects.create(
            tenant=company, event=event, vehicle_purchase_refund=refund
        )
        record_event(
            action="vehicle.purchase.refund", actor=locked_actor, subject=locked_actor,
            company=company, branch=purchase.branch, resource=purchase,
            metadata={"purchase_id": str(purchase.pk), "refund_id": str(refund.pk),
                      "accounting_event_id": str(event.pk), "amount": format(amount, ".2f")},
        )
        return DomainMutationResult(201, {
            **_purchase_data(purchase), "refund_id": str(refund.pk),
            "accounting_event_id": str(event.pk), "refunded_now": format(amount, ".2f"),
        })

    return execute_domain_mutation(
        actor=actor, company_id=company_id, method="POST", path=path, key=key,
        body=body, action="vehicle.purchase.refund",
        module_codes=(CompanyModuleCode.VEHICLE_MANAGEMENT, CompanyModuleCode.ACCOUNTING),
        idempotency_model=VehicleIdempotencyRecord, operation=operation,
        branch_id=preview.branch_id,
    )


def correct_purchase(
    *,
    actor,
    company_id,
    purchase_id,
    key,
    path,
    purchase_cost,
    reason,
    investor_id=...,
    investor_fund_amount=None,
    running_capital_amount=None,
    seller_name=None,
    seller_phone=None,
    purchased_at=None,
    allow_future_date=False,
    discount_amount=_UNSET,
    discount_reason=_UNSET,
):
    from uuid import UUID

    purchase_cost = _money(purchase_cost)
    parsed_discount = _money(discount_amount) if discount_amount not in (_UNSET, None) else None
    if parsed_discount is not None and parsed_discount < 0:
        raise ValidationError({"discount_amount": "Discount cannot be negative."})
    parsed_discount_reason = (discount_reason or "").strip() if discount_reason not in (_UNSET, None) else None
    if investor_fund_amount is not None:
        investor_fund_amount = _money(investor_fund_amount)
    if running_capital_amount is not None:
        running_capital_amount = _money(running_capital_amount)
    reason = (reason or "").strip()
    preview = _preview_scoped_purchase(
        actor=actor,
        company_id=company_id,
        purchase_id=purchase_id,
        action="vehicle.purchase.correct",
        select_related=("branch", "investor"),
        prefetch_related=("corrections", "corrections__investor", "corrections__investor_share_agreement"),
    )
    preview_effective = _purchase_effective_state(preview)
    requested_investor = (
        (investor_id is not ... and investor_id is not None)
        or (investor_fund_amount is not None and investor_fund_amount > 0)
    )
    preview_has_investor = (
        preview_effective["investor_id"] is not None
        or preview_effective["investor_fund_amount"] > 0
        or requested_investor
        or _vehicle_has_recovery_or_confirmation(company_id=company_id, vehicle_id=preview.vehicle_id)
    )
    modules = [CompanyModuleCode.VEHICLE_MANAGEMENT, CompanyModuleCode.ACCOUNTING]
    if preview_has_investor:
        modules.append(CompanyModuleCode.INVESTMENT)
    body = {
        "purchase_id": str(purchase_id), "purchase_cost": format(purchase_cost, ".2f"),
        "reason": reason,
    }
    if investor_id is not ...:
        body["investor_id"] = str(investor_id) if investor_id else None
    if investor_fund_amount is not None:
        body["investor_fund_amount"] = format(investor_fund_amount, ".2f")
    if running_capital_amount is not None:
        body["running_capital_amount"] = format(running_capital_amount, ".2f")
    if seller_name is not None:
        body["seller_name"] = seller_name.strip()
    if seller_phone is not None:
        body["seller_phone"] = seller_phone.strip()
    if purchased_at is not None:
        body["purchased_at"] = purchased_at.isoformat()
    if parsed_discount is not None:
        body["discount_amount"] = format(parsed_discount, ".2f")
    if parsed_discount_reason is not None:
        body["discount_reason"] = parsed_discount_reason

    uploaded_state = {}

    def operation(company, _branch, revisions, locked_actor):
        purchase = (
            VehiclePurchase.objects.select_for_update(of=("self",))
            .filter(tenant=company, pk=purchase_id)
            .select_related("branch", "investor", "vehicle", "reversal")
            .prefetch_related("corrections", "corrections__investor", "corrections__investor_share_agreement")
            .first()
        )
        if purchase is None:
            raise NotFound("Vehicle Purchase not found.")
        if _purchase_reversal(purchase) is not None:
            raise DomainConflict("Cannot modify a reversed Vehicle Purchase.", code="PURCHASE_ALREADY_REVERSED")
        require_action(
            locked_actor, "vehicle.purchase.correct", company=company,
            branch=purchase.branch, resource=purchase,
        )
        if purchase_cost <= 0 or not reason:
            raise ValidationError({"purchase_cost": "A positive corrected Purchase cost and reason are required."})
        if not allow_future_date and purchased_at is not None and purchased_at > timezone.now():
            raise ValidationError({"purchased_at": "Purchase date cannot be in the future."})
        effective = _purchase_effective_state(purchase)
        prior = effective["correction"]
        old_cost = effective["purchase_cost"]
        old_fund = effective["investor_fund_amount"]
        old_running = effective["running_capital_amount"]
        current_investor = effective["investor"]
        current_investor_id = effective["investor_id"]

        explicit_funding = investor_fund_amount is not None
        explicit_running = running_capital_amount is not None
        if investor_id is ...:
            target_investor_id = current_investor_id
        elif investor_id is None:
            target_investor_id = None
        else:
            target_investor_id = UUID(str(investor_id))

        investor_involved = (
            current_investor_id is not None
            or old_fund > 0
            or target_investor_id is not None
            or (explicit_funding and investor_fund_amount > 0)
        )
        if investor_involved and CompanyModuleCode.INVESTMENT not in revisions:
            raise DomainConflict(
                "Purchase funding changed; reload before applying the Purchase correction.",
                code="PURCHASE_SOURCE_CHANGED",
            )
        if explicit_funding:
            if investor_fund_amount < 0:
                raise ValidationError({"investor_fund_amount": "Investor Fund allocation cannot be negative."})
            if investor_fund_amount > purchase_cost:
                raise ValidationError({"investor_fund_amount": "Investor Fund allocation cannot exceed the Purchase cost."})
            if (investor_fund_amount > 0) != bool(target_investor_id):
                raise ValidationError({"investor_id": "Select one Investor exactly when Investor Fund is used."})

        metadata_changed = (
            (seller_name is not None and seller_name.strip() != effective["seller_name"])
            or (seller_phone is not None and seller_phone.strip() != effective["seller_phone"])
            or (purchased_at is not None and purchased_at != effective["purchased_at"])
            or (target_investor_id != current_investor_id)
            or (explicit_funding and investor_fund_amount != old_fund)
            or (explicit_running and running_capital_amount != old_running)
        )
        if purchase_cost == old_cost and not metadata_changed:
            raise ValidationError({"purchase_cost": "The corrected Purchase cost must differ from the current cost."})
        paid = purchase.payments.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        refunded = purchase.refunds.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        net_paid = _money_diff(paid, refunded)
        if purchase_cost < net_paid:
            raise DomainConflict(
                "Record the actual Seller refund before correcting cost below the net amount paid.",
                code="PURCHASE_CORRECTION_REQUIRES_SELLER_REFUND",
            )

        investor_switched = target_investor_id != current_investor_id
        review_flags = _vehicle_financial_review_flags(company=company, vehicle=purchase.vehicle)
        if investor_switched and (review_flags["had_confirmed_result"] or review_flags["had_capital_recovery"]):
            raise DomainConflict(
                "Cannot switch or clear the Vehicle Purchase Investor after a result confirmation or capital recovery.",
                code="VEHICLE_INVESTOR_CHANGE_BLOCKED_AFTER_CONFIRMATION",
            )
        if investor_switched and target_investor_id is not None:
            from apps.garage.models import GarageJob

            if GarageJob.objects.filter(
                tenant=company,
                vehicle=purchase.vehicle,
                context=GarageJob.Context.EXTERNAL_CUSTOMER,
                status=GarageJob.Status.OPEN,
            ).exists():
                raise DomainConflict(
                    "Complete or cancel open external Garage Jobs before assigning an Investor to this Vehicle.",
                    code="GARAGE_EXTERNAL_JOB_OPEN",
                )

        existing_resp = (
            VehicleInvestorResponsibility.objects.select_for_update()
            .filter(tenant=company, vehicle=purchase.vehicle)
            .exclude(status=VehicleInvestorResponsibility.Status.SUPERSEDED)
            .first()
        )
        from apps.inventory.models import StockMovement

        returned_expense_qs = StockMovement.objects.filter(
            vehicle_expense_id=OuterRef("pk"),
            movement_type=StockMovement.MovementType.RETURN_IN,
        )
        other_expense_investors = {
            eff_id
            for exp in VehicleExpense.objects.filter(
                tenant=company, vehicle=purchase.vehicle, reversal__isnull=True,
            ).filter(~Exists(returned_expense_qs)).prefetch_related("corrections", "corrections__investor")
            if (eff_id := _expense_effective_state(exp)["investor_id"]) is not None
        }

        target_investor = current_investor
        if investor_switched:
            if target_investor_id is None:
                target_investor = None
            else:
                target_investor = Investor.objects.select_for_update().filter(
                    tenant=company, pk=target_investor_id, is_active=True
                ).first()
                if target_investor is None:
                    raise NotFound("Active Investor not found.")
                if other_expense_investors and other_expense_investors != {target_investor.pk}:
                    raise DomainConflict(
                        "A Stock Vehicle may use Investor Fund from only one Investor.",
                        code="VEHICLE_INVESTOR_MISMATCH",
                    )

        if explicit_funding:
            new_fund = investor_fund_amount
        elif target_investor_id is None:
            new_fund = Decimal("0.00")
        elif investor_switched or (old_fund > 0 and purchase_cost != old_cost):
            with localcontext() as context:
                context.prec = 80
                raw_fund = Decimal(purchase_cost) * Decimal(old_fund) / Decimal(old_cost)
                desired_fund = raw_fund.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                if not investor_switched and desired_fund <= old_fund:
                    new_fund = desired_fund
                else:
                    credits = list(with_fund_credit_available(with_effective_fund_credit_state(
                        exclude_reversed_fund_credits(
                            InvestorFundCredit.objects.select_for_update().filter(tenant=company)
                        )
                    )).filter(current_investor_id=target_investor_id).order_by("effective_effective_at", "id"))
                    for row in credits:
                        _available_credit(row)
                    new_fund = desired_fund if credits else (Decimal(old_fund) if not investor_switched else Decimal("0.00"))
        else:
            new_fund = old_fund

        if (new_fund > 0) != bool(target_investor_id):
            raise ValidationError({"investor_id": "Select one Investor exactly when Investor Fund is used."})

        funding_changed = investor_switched or new_fund != old_fund
        if explicit_running:
            new_running = running_capital_amount
        elif _money_sum(old_fund, old_running) == old_cost:
            with localcontext() as context:
                context.prec = 80
                if (
                    old_fund > 0
                    and old_running > 0
                    and not explicit_funding
                    and not investor_switched
                    and purchase_cost != old_cost
                ):
                    raw_fund = Decimal(purchase_cost) * Decimal(old_fund) / Decimal(old_cost)
                    raw_running = Decimal(purchase_cost) * Decimal(old_running) / Decimal(old_cost)
                    rounded_fund = raw_fund.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                    rounded_running = raw_running.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                    if new_fund == rounded_fund:
                        diff_paise = int(
                            ((Decimal(purchase_cost) - (rounded_fund + rounded_running)) * Decimal("100"))
                            .to_integral_value(rounding=ROUND_HALF_UP)
                        )
                        if diff_paise > 0:
                            for _ in range(diff_paise):
                                fund_under = raw_fund - rounded_fund
                                run_under = raw_running - rounded_running
                                if fund_under >= run_under:
                                    rounded_fund += Decimal("0.01")
                                else:
                                    rounded_running += Decimal("0.01")
                        elif diff_paise < 0:
                            for _ in range(-diff_paise):
                                fund_over = rounded_fund - raw_fund
                                run_over = rounded_running - raw_running
                                if run_over >= fund_over:
                                    rounded_running -= Decimal("0.01")
                                else:
                                    rounded_fund -= Decimal("0.01")
                        new_fund = rounded_fund
                        new_running = rounded_running
                    else:
                        new_running = Decimal(purchase_cost) - new_fund
                else:
                    new_running = Decimal(purchase_cost) - new_fund
        elif purchase_cost < old_cost:
            with localcontext() as context:
                context.prec = 80
                scaled_running = (Decimal(purchase_cost) * Decimal(old_running) / Decimal(old_cost)).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
                new_running = min(scaled_running, Decimal(purchase_cost) - new_fund)
        else:
            new_running = old_running
        funding_changed = investor_switched or new_fund != old_fund
        _validate_purchase_funding_limits(
            purchase_cost=purchase_cost,
            investor_fund_amount=new_fund,
            running_capital_amount=new_running,
            net_paid=net_paid,
        )

        if existing_resp and existing_resp.status == VehicleInvestorResponsibility.Status.ENDED and (
            purchase_cost != old_cost or funding_changed or new_running != old_running
        ):
            raise DomainConflict(
                "Investor responsibility for this Vehicle has already ended.",
                code="INVESTOR_RESPONSIBILITY_ENDED",
            )

        if target_investor is not None and (investor_switched or new_fund > old_fund):
            if not investor_switched:
                target_investor = Investor.objects.select_for_update().filter(
                    tenant=company, pk=target_investor.pk, is_active=True
                ).first()
                if target_investor is None:
                    raise NotFound("Active Investor not found.")
            from apps.investment.services import assert_investor_accepts_new_funding
            assert_investor_accepts_new_funding(company=company, investor=target_investor)

        if explicit_funding and new_fund > 0 and target_investor is not None:
            credits = list(with_fund_credit_available(with_effective_fund_credit_state(
                exclude_reversed_fund_credits(
                    InvestorFundCredit.objects.select_for_update().filter(tenant=company)
                )
            )).filter(current_investor_id=target_investor.pk).order_by("effective_effective_at", "id"))
            for row in credits:
                _available_credit(row)
            needed_extra = new_fund - (old_fund if target_investor.pk == current_investor_id else Decimal("0.00"))
            if needed_extra > 0 and not credits:
                raise DomainConflict(
                    "The Investor must have at least one active Fund credit lot for the requested allocation.",
                    code="INSUFFICIENT_INVESTOR_FUND",
                )

        effective_purchased_at = purchased_at if purchased_at is not None else effective["purchased_at"]
        if purchased_at is not None and purchased_at != effective["purchased_at"]:
            active_sale = (
                VehicleSale.objects.filter(
                    tenant=company, vehicle=purchase.vehicle, reversal__isnull=True,
                )
                .select_related("handover_record")
                .prefetch_related("corrections")
                .first()
            )
            if active_sale is not None:
                eff_sold_at = _sale_effective_state(active_sale)["sold_at"]
                if eff_sold_at and effective_purchased_at > eff_sold_at:
                    raise DomainConflict(
                        "Purchase date cannot be later than the active Sale date.",
                        code="PURCHASE_AFTER_SALE",
                    )
        recompute_snapshot = investor_switched or (
            target_investor is not None and effective_purchased_at != effective["purchased_at"]
        )
        agreement = None
        snapshot = None
        if target_investor is not None and recompute_snapshot:
            agreement = InvestorProfitShareAgreement.objects.filter(
                tenant=company, investor=target_investor, effective_at__lte=effective_purchased_at,
            ).order_by("-effective_at", "-id").first()
            snapshot = agreement.share_percentage if agreement else None

        snapshot_changed = bool(
            recompute_snapshot
            and (
                (agreement.pk if agreement else None) != effective["investor_share_agreement_id"]
                or snapshot != effective["investor_share_percentage_snapshot"]
            )
        )
        financial_or_investor_changed = (
            purchase_cost != old_cost
            or funding_changed
            or new_running != old_running
            or snapshot_changed
        )
        reconciliation = {"had_recovery": False, "had_confirmation": False, "sale": None, "reversed_recovery_ids": []}
        if financial_or_investor_changed:
            reconciliation = _prepare_post_recovery_expense_mutation(
                company=company,
                vehicle=purchase.vehicle,
                revisions=revisions,
                locked_actor=locked_actor,
                reason=reason,
                involved_investor_ids=(current_investor_id, target_investor_id),
            )
            is_post_recovery = bool(reconciliation["had_recovery"] or reconciliation["had_confirmation"])
        else:
            is_post_recovery = True

        investment_revision = revisions.get(CompanyModuleCode.INVESTMENT) if investor_involved else None
        correction = VehiclePurchaseCorrection.objects.create(
            tenant=company, purchase=purchase, branch=purchase.branch,
            version=(prior.version + 1 if prior else 1),
            previous_purchase_cost=old_cost, purchase_cost=purchase_cost,
            discount_amount=parsed_discount,
            discount_reason=parsed_discount_reason,
            previous_investor_fund_amount=old_fund, investor_fund_amount=new_fund,
            previous_running_capital_amount=old_running, running_capital_amount=new_running,
            investor=target_investor if recompute_snapshot else None,
            has_investor_override=recompute_snapshot,
            investor_share_agreement=agreement if recompute_snapshot else None,
            investor_share_percentage_snapshot=snapshot if recompute_snapshot else None,
            seller_name=(seller_name.strip() if seller_name is not None and seller_name.strip() != effective["seller_name"] else None),
            seller_phone=(seller_phone.strip() if seller_phone is not None and seller_phone.strip() != effective["seller_phone"] else None),
            purchased_at=(purchased_at if purchased_at is not None and purchased_at != effective["purchased_at"] else None),
            is_post_recovery_reconciled=is_post_recovery,
            reason=reason, effective_at=effective_purchased_at, actor=locked_actor,
            vehicle_module_revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
            investment_module_revision=investment_revision,
            accounting_module_revision=revisions[CompanyModuleCode.ACCOUNTING],
        )
        if investor_switched:
            if current_investor is not None and old_fund > 0:
                _apply_fund_use_correction(
                    company=company, correction=correction, purchase=purchase,
                    investor=current_investor, old_amount=old_fund, new_amount=Decimal("0.00"),
                    actor=locked_actor, investment_revision=investment_revision,
                    effective_at=effective_purchased_at,
                )
            if target_investor is not None and new_fund > 0:
                _apply_fund_use_correction(
                    company=company, correction=correction, purchase=purchase,
                    investor=target_investor, old_amount=Decimal("0.00"), new_amount=new_fund,
                    actor=locked_actor, investment_revision=investment_revision,
                    effective_at=effective_purchased_at,
                )
            if target_investor is None:
                if (
                    existing_resp is not None
                    and existing_resp.status == VehicleInvestorResponsibility.Status.ACTIVE
                    and not other_expense_investors
                ):
                    existing_resp.status = VehicleInvestorResponsibility.Status.SUPERSEDED
                    existing_resp.ended_at = timezone.now()
                    existing_resp.ended_by = locked_actor
                    existing_resp.end_reason = reason
                    existing_resp.end_module_revision = revisions[CompanyModuleCode.VEHICLE_MANAGEMENT]
                    existing_resp.save()
            else:
                if (
                    existing_resp is not None
                    and existing_resp.investor_id != target_investor.pk
                    and not other_expense_investors
                ):
                    if existing_resp.status == VehicleInvestorResponsibility.Status.ACTIVE:
                        existing_resp.status = VehicleInvestorResponsibility.Status.SUPERSEDED
                        existing_resp.ended_at = timezone.now()
                        existing_resp.ended_by = locked_actor
                        existing_resp.end_reason = reason
                        existing_resp.end_module_revision = revisions[CompanyModuleCode.VEHICLE_MANAGEMENT]
                        existing_resp.save()
                    _ensure_vehicle_investor_responsibility(
                        company=company,
                        vehicle=purchase.vehicle,
                        investor=target_investor,
                        actor=locked_actor,
                        revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
                        started_at=effective_purchased_at,
                    )
                elif existing_resp is None:
                    _ensure_vehicle_investor_responsibility(
                        company=company,
                        vehicle=purchase.vehicle,
                        investor=target_investor,
                        actor=locked_actor,
                        revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
                        started_at=effective_purchased_at,
                    )
        else:
            _apply_fund_use_correction(
                company=company, correction=correction, purchase=purchase,
                investor=target_investor, old_amount=old_fund, new_amount=new_fund,
                actor=locked_actor, investment_revision=investment_revision,
                effective_at=effective_purchased_at,
            )
            if target_investor is not None and new_fund > 0:
                _ensure_vehicle_investor_responsibility(
                    company=company,
                    vehicle=purchase.vehicle,
                    investor=target_investor,
                    actor=locked_actor,
                    revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
                    started_at=effective_purchased_at,
                )
        reconciled = (
            _reconcile_post_recovery_vehicle_state(
                company=company,
                vehicle=purchase.vehicle,
                reconciliation=reconciliation,
                revisions=revisions,
                locked_actor=locked_actor,
                reason=reason,
            )
            if financial_or_investor_changed
            else {"recreated_recovery_id": None, "reconfirmed_result_id": None}
        )
        record_event(
            action="vehicle.purchase.correct", actor=locked_actor, subject=locked_actor,
            company=company, branch=purchase.branch, resource=purchase,
            metadata={"purchase_id": str(purchase.pk), "correction_id": str(correction.pk),
                      "previous_cost": format(old_cost, ".2f"),
                      "purchase_cost": format(purchase_cost, ".2f"),
                      "investor_fund_amount": format(new_fund, ".2f"),
                      "running_capital_amount": format(new_running, ".2f")},
        )
        getattr(purchase, "_prefetched_objects_cache", {}).clear()
        return DomainMutationResult(201, {
            **_purchase_data(purchase), "correction_id": str(correction.pk),
            "correction_version": correction.version,
            "reversed_recovery_ids": reconciliation["reversed_recovery_ids"],
            **reconciled,
        })

    return execute_domain_mutation(
        actor=actor, company_id=company_id, method="POST", path=path, key=key,
        body=body, action="vehicle.purchase.correct",
        module_codes=tuple(modules),
        idempotency_model=VehicleIdempotencyRecord, operation=operation,
        branch_id=preview.branch_id,
    )


def _expense_preview_requires_investment_module(*, company_id, expense, extra_investor_id=None):
    from apps.investment.models import VehicleCapitalRecovery, VehicleResultConfirmation

    if getattr(expense, "is_post_settlement", False):
        return False
    state = _expense_effective_state(expense)
    if state["investor_id"] is not None or state["investor_fund_amount"] > 0 or extra_investor_id is not None:
        return True
    return (
        VehicleCapitalRecovery.objects.filter(
            tenant_id=company_id, sale__vehicle_id=expense.vehicle_id, reversal__isnull=True,
        ).exists()
        or VehicleResultConfirmation.objects.filter(
            tenant_id=company_id, vehicle_id=expense.vehicle_id, sale__reversal__isnull=True,
        ).exists()
    )


def _prepare_post_recovery_expense_mutation(
    *, company, vehicle, revisions, locked_actor, reason, involved_investor_ids=(),
):
    from apps.investment.models import (
        InvestorExitRequest,
        InvestorExitSettlementClosure,
        InvestorProfitLossOffset,
        InvestorVehicleProfitPayment,
        VehicleCapitalRecovery,
        VehicleCapitalRecoveryReview,
        VehicleCapitalRecoveryReversal,
        VehiclePrincipalRefundDebit,
        VehiclePrincipalRefundReview,
        VehicleResultConfirmation,
    )

    sale = (
        VehicleSale.objects.select_for_update(of=("self",))
        .filter(tenant=company, vehicle=vehicle, reversal__isnull=True)
        .select_related("branch")
        .prefetch_related("refunds")
        .first()
    )
    active_recoveries = (
        list(
            VehicleCapitalRecovery.objects.select_for_update(of=("self",))
            .filter(tenant=company, sale=sale, reversal__isnull=True)
            .order_by("created_at", "id")
        )
        if sale is not None
        else []
    )
    confirmed_result = (
        VehicleResultConfirmation.objects.select_for_update(of=("self",))
        .filter(tenant=company, vehicle=vehicle, sale__reversal__isnull=True)
        .order_by("-version", "-id")
        .first()
    )
    if not active_recoveries and confirmed_result is None:
        return {"had_recovery": False, "had_confirmation": False, "sale": sale, "reversed_recovery_ids": []}

    if (
        CompanyModuleCode.INVESTMENT not in revisions
        or CompanyModuleCode.VEHICLE_MANAGEMENT not in revisions
        or CompanyModuleCode.ACCOUNTING not in revisions
    ):
        raise DomainConflict(
            "Vehicle funding or confirmation state changed; reload before modifying this expense.",
            code="VEHICLE_EXPENSE_SOURCE_CHANGED",
        )
    if sale is not None:
        if InvestorVehicleProfitPayment.objects.filter(
            tenant=company, result_confirmation__sale=sale,
        ).exists():
            raise DomainConflict(
                "Cannot edit or reverse an expense after Investor Profit has been paid.",
                code="EXPENSE_MUTATION_BLOCKED_PROFIT_PAID",
            )
        if InvestorProfitLossOffset.objects.filter(
            Q(profit_result__sale=sale) | Q(loss_result__sale=sale),
            tenant=company,
            reversal__isnull=True,
        ).exists():
            raise DomainConflict(
                "Cannot edit or reverse an expense after a Profit/Loss offset has been recorded.",
                code="EXPENSE_MUTATION_BLOCKED_LOSS_OFFSET",
            )
        if VehiclePrincipalRefundDebit.objects.filter(
            Q(refund__sale=sale) | Q(recovery_allocation__recovery__sale=sale),
            tenant=company,
        ).exists():
            raise DomainConflict(
                "Cannot edit or reverse an expense after a Buyer principal refund debit.",
                code="EXPENSE_MUTATION_BLOCKED_PRINCIPAL_REFUND",
            )
        if VehicleCapitalRecoveryReview.objects.filter(
            tenant=company, recovery__sale=sale, recovery__reversal__isnull=True,
        ).exists() or VehiclePrincipalRefundReview.objects.filter(
            tenant=company, recovery__sale=sale, recovery__reversal__isnull=True,
        ).exists():
            raise DomainConflict(
                "Cannot automatically reconcile an expense after manual recovery reviews.",
                code="EXPENSE_MUTATION_BLOCKED_RECOVERY_REVIEW",
            )
    if confirmed_result is not None and confirmed_result.result_kind == VehicleResultConfirmation.ResultKind.LOSS:
        raise DomainConflict(
            "Vehicles with a confirmed Loss require manual result review before modifying expenses.",
            code="VEHICLE_LOSS_CONFIRMATION_REVIEW_REQUIRED",
        )

    check_investor_ids = {inv_id for inv_id in involved_investor_ids if inv_id is not None}
    for rec in active_recoveries:
        if rec.investor_id is not None:
            check_investor_ids.add(rec.investor_id)
    if confirmed_result is not None and confirmed_result.investor_id is not None:
        check_investor_ids.add(confirmed_result.investor_id)
    purchase = VehiclePurchase.objects.filter(tenant=company, vehicle=vehicle, reversal__isnull=True).prefetch_related("corrections").first()
    if purchase is not None:
        purch_inv = _purchase_effective_state(purchase)["investor_id"]
        if purch_inv is not None:
            check_investor_ids.add(purch_inv)
    if check_investor_ids:
        active_or_settled_exit = (
            InvestorExitRequest.objects.filter(
                tenant=company,
                investor_id__in=check_investor_ids,
                status__in=(
                    InvestorExitRequest.Status.REQUESTED,
                    InvestorExitRequest.Status.CANCELLATION_PENDING,
                    InvestorExitRequest.Status.SETTLED,
                ),
            ).exists()
            or InvestorExitSettlementClosure.objects.filter(
                tenant=company, exit_request__investor_id__in=check_investor_ids,
            ).exists()
        )
        if active_or_settled_exit:
            raise DomainConflict(
                "Cannot modify or reconcile an expense while an involved Investor has an open or settled Exit.",
                code="INVESTOR_EXIT_ACTIVE_OR_SETTLED",
            )

    reversed_recovery_ids = []
    for rec in active_recoveries:
        require_action(
            locked_actor, "investment.capital.recovery.reverse",
            company=company, branch=sale.branch if sale else vehicle.current_branch, resource=rec,
        )
        reversal = VehicleCapitalRecoveryReversal.objects.create(
            tenant=company,
            recovery=rec,
            sale=sale,
            reason=f"Auto-reversed for Vehicle Expense update: {reason}",
            actor=locked_actor,
            investment_revision=revisions[CompanyModuleCode.INVESTMENT],
            vehicle_revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
            accounting_revision=revisions[CompanyModuleCode.ACCOUNTING],
        )
        reversed_recovery_ids.append(str(reversal.pk))
        record_event(
            action="investment.capital.recovery.reverse",
            actor=locked_actor,
            subject=locked_actor,
            company=company,
            branch=sale.branch if sale else vehicle.current_branch,
            resource=rec,
            reason=reason,
            metadata={
                "sale_id": str(sale.pk) if sale else None,
                "recovery_id": str(rec.pk),
                "recovery_reversal_id": str(reversal.pk),
            },
        )
    return {
        "had_recovery": bool(active_recoveries),
        "had_confirmation": confirmed_result is not None,
        "sale": sale,
        "reversed_recovery_ids": reversed_recovery_ids,
    }


def _reconcile_post_recovery_vehicle_state(
    *, company, vehicle, reconciliation, revisions, locked_actor, reason,
    allow_open_seller_payable=False,
):
    if not reconciliation["had_recovery"] and not reconciliation["had_confirmation"]:
        return {"recreated_recovery_id": None, "reconfirmed_result_id": None}

    from apps.investment.services import (
        _allocate_and_create_capital_recovery,
        _build_recovery_funding_version,
        _confirm_vehicle_result_locked,
    )

    sale = reconciliation["sale"]
    purchase = (
        VehiclePurchase.objects.select_related("investor", "investor_share_agreement")
        .prefetch_related("corrections", "corrections__investor", "corrections__investor_share_agreement")
        .filter(tenant=company, vehicle=vehicle, reversal__isnull=True)
        .first()
    )
    purchase_state = _purchase_effective_state(purchase) if purchase else None
    effective_purchase_investor_id = purchase_state["investor_id"] if purchase_state else None

    position = get_vehicle_financial_position(
        actor=locked_actor, company_id=company.pk, vehicle_id=vehicle.pk,
    )
    recreated_recovery_id = None
    reconfirmed_result_id = None

    if reconciliation["had_recovery"]:
        require_action(
            locked_actor, "investment.capital.recovery.confirm",
            company=company, branch=sale.branch, resource=sale,
        )
        if purchase is None:
            raise DomainConflict("A Vehicle Purchase is required.", code="VEHICLE_RESULT_SOURCES_INCOMPLETE")
        if position["profit_share_status"] == "AGREEMENT_SNAPSHOT_MISSING":
            raise DomainConflict("Investor agreement requires review.", code="INVESTOR_AGREEMENT_SNAPSHOT_MISSING")
        if Decimal(position["buyer_refund_payable"] or "0") > 0 or sale.refunds.filter(principal_classification__isnull=True).exists():
            raise DomainConflict("Buyer refund reconciliation is required.", code="RECOVERY_REFUND_REVIEW_REQUIRED")
        investor_amount = Decimal(position["investor_fund_cost"] or "0")
        company_amount = Decimal(position["running_capital_cost"] or "0")
        collected = Decimal(position["actual_net_collection"] or "0")
        if Decimal(position["calculated_result"] or "0") < 0:
            raise DomainConflict(
                "This expense change causes a Vehicle Loss; manual Accountant review is required.",
                code="RECOVERY_LOSS_REVIEW_REQUIRED",
            )
        if collected > 0 and (investor_amount + company_amount) > 0:
            investor = None
            if investor_amount > 0:
                investor = Investor.objects.select_for_update().filter(
                    tenant=company, pk=effective_purchase_investor_id,
                ).first()
                if investor is None:
                    raise DomainConflict("Investor funding requires agreement review.", code="INVESTOR_AGREEMENT_SNAPSHOT_MISSING")
            funding_version = _build_recovery_funding_version(position)
            recovery = _allocate_and_create_capital_recovery(
                company=company,
                sale=sale,
                position=position,
                expected_source_version=position["source_version"],
                investor=investor,
                investor_amount=investor_amount,
                company_amount=company_amount,
                funding_version=funding_version,
                reason=f"Auto-reconciled after Vehicle Expense update: {reason}",
                revisions=revisions,
                locked_actor=locked_actor,
                extra_metadata={"reconciled_from_expense_mutation": True},
            )
            recreated_recovery_id = str(recovery.pk)
            position = get_vehicle_financial_position(
                actor=locked_actor, company_id=company.pk, vehicle_id=vehicle.pk,
            )

    if reconciliation["had_confirmation"]:
        require_action(
            locked_actor, "investment.vehicle_result.confirm",
            company=company, branch=sale.branch if sale else vehicle.current_branch, resource=vehicle,
        )
        if purchase is None or sale is None:
            raise DomainConflict(
                "A completed Vehicle Purchase and Sale are required before result confirmation.",
                code="VEHICLE_RESULT_SOURCES_INCOMPLETE",
            )
        if position["status"] not in ("READY_FOR_REVIEW", "LOSS_REVIEW_REQUIRED"):
            raise DomainConflict(
                "Vehicle result is not ready: collection, refund, or source checks remain open.",
                code="VEHICLE_RESULT_NOT_READY",
            )
        if Decimal(position.get("unfunded_purchase_cost") or "0.00") > 0 and not allow_open_seller_payable:
            raise DomainConflict(
                "Purchase has an unfunded seller payable balance. Fund and settle the Purchase allocation before confirming the final Vehicle result.",
                code="PURCHASE_FUNDING_INCOMPLETE",
            )
        if position["profit_share_status"] == "AGREEMENT_SNAPSHOT_MISSING":
            raise DomainConflict(
                "This Investor-funded Vehicle has no allocation-time agreement snapshot; manual review is required.",
                code="INVESTOR_AGREEMENT_SNAPSHOT_MISSING",
            )
        if Decimal(position["calculated_result"] or "0") < 0:
            raise DomainConflict(
                "This expense change causes a Vehicle Loss; manual result confirmation review is required.",
                code="VEHICLE_LOSS_CONFIRMATION_REVIEW_REQUIRED",
            )
        vehicle_investors = _vehicle_investor_ids(company=company, vehicle=vehicle)
        if vehicle_investors and (effective_purchase_investor_id is None or vehicle_investors != {effective_purchase_investor_id}):
            raise DomainConflict(
                "Vehicle Investor funding has no matching purchase agreement snapshot; manual review is required.",
                code="INVESTOR_AGREEMENT_SNAPSHOT_MISSING",
            )
        confirmed = _confirm_vehicle_result_locked(
            company=company,
            vehicle=vehicle,
            purchase_row=purchase,
            sale_row=sale,
            purchase_state=purchase_state,
            position=position,
            expected_source_version=position["source_version"],
            reason=f"Auto-reconfirmed after Vehicle Expense update: {reason}",
            revisions=revisions,
            locked_actor=locked_actor,
            extra_metadata={"reconciled_from_expense_mutation": True},
        )
        reconfirmed_result_id = str(confirmed.pk)

    return {
        "recreated_recovery_id": recreated_recovery_id,
        "reconfirmed_result_id": reconfirmed_result_id,
    }


def _reconcile_expense_investor_responsibility(
    *, company, vehicle, exclude_expense_id, existing_resp, target_investor,
    actor, vehicle_revision, started_at, reason,
):
    from apps.inventory.models import StockMovement

    returned_expense_qs = StockMovement.objects.filter(
        vehicle_expense_id=OuterRef("pk"),
        movement_type=StockMovement.MovementType.RETURN_IN,
    )
    remaining_investors = {
        eff_id
        for exp in VehicleExpense.objects.filter(
            tenant=company, vehicle=vehicle, reversal__isnull=True,
        ).exclude(pk=exclude_expense_id).filter(~Exists(returned_expense_qs)).prefetch_related("corrections", "corrections__investor")
        if (eff_id := _expense_effective_state(exp)["investor_id"]) is not None
    }
    purchase = VehiclePurchase.objects.filter(tenant=company, vehicle=vehicle, reversal__isnull=True).prefetch_related("corrections").first()
    if purchase is not None:
        purchase_inv_id = _purchase_effective_state(purchase)["investor_id"]
        if purchase_inv_id is not None:
            remaining_investors.add(purchase_inv_id)

    if target_investor is None:
        if (
            existing_resp is not None
            and existing_resp.status == VehicleInvestorResponsibility.Status.ACTIVE
            and not remaining_investors
        ):
            existing_resp.status = VehicleInvestorResponsibility.Status.SUPERSEDED
            existing_resp.ended_at = timezone.now()
            existing_resp.ended_by = actor
            existing_resp.end_reason = reason
            existing_resp.end_module_revision = vehicle_revision
            existing_resp.save()
        return

    if (
        existing_resp is not None
        and existing_resp.investor_id != target_investor.pk
        and not remaining_investors
    ):
        if existing_resp.status == VehicleInvestorResponsibility.Status.ACTIVE:
            existing_resp.status = VehicleInvestorResponsibility.Status.SUPERSEDED
            existing_resp.ended_at = timezone.now()
            existing_resp.ended_by = actor
            existing_resp.end_reason = reason
            existing_resp.end_module_revision = vehicle_revision
            existing_resp.save()
        _ensure_vehicle_investor_responsibility(
            company=company,
            vehicle=vehicle,
            investor=target_investor,
            actor=actor,
            revision=vehicle_revision,
            started_at=started_at,
        )
    elif existing_resp is None:
        _ensure_vehicle_investor_responsibility(
            company=company,
            vehicle=vehicle,
            investor=target_investor,
            actor=actor,
            revision=vehicle_revision,
            started_at=started_at,
        )


def _ensure_expense_single_investor_compatible(*, company, expense, target_investor_id):
    if target_investor_id is None:
        return
    purchase = VehiclePurchase.objects.filter(tenant=company, vehicle=expense.vehicle, reversal__isnull=True).prefetch_related("corrections").first()
    if purchase is not None:
        purchase_inv_id = _purchase_effective_state(purchase)["investor_id"]
        if purchase_inv_id is not None and purchase_inv_id != target_investor_id:
            raise DomainConflict(
                "A Stock Vehicle may use Investor Fund from only one Investor.",
                code="VEHICLE_INVESTOR_MISMATCH",
            )
    from apps.inventory.models import StockMovement

    returned_expense_qs = StockMovement.objects.filter(
        vehicle_expense_id=OuterRef("pk"),
        movement_type=StockMovement.MovementType.RETURN_IN,
    )
    other_investors = {
        eff_id
        for exp in VehicleExpense.objects.filter(
            tenant=company, vehicle=expense.vehicle, reversal__isnull=True,
        ).exclude(pk=expense.pk).filter(~Exists(returned_expense_qs)).prefetch_related("corrections", "corrections__investor")
        if (eff_id := _expense_effective_state(exp)["investor_id"]) is not None
    }
    if other_investors and other_investors != {target_investor_id}:
        raise DomainConflict(
            "A Stock Vehicle may use Investor Fund from only one Investor.",
            code="VEHICLE_INVESTOR_MISMATCH",
        )


def correct_vehicle_expense(
    *, actor, company_id, expense_id, key, path, reason,
    amount=_UNSET, category_id=_UNSET, description=_UNSET,
    effective_at=_UNSET, investor_id=_UNSET, company_only=_UNSET,
    supplier_id=_UNSET,
    allow_completed_garage_override=False,
    discount_amount=_UNSET, discount_reason=_UNSET,
):
    reason = (reason or "").strip()
    parsed_discount = _money(discount_amount) if discount_amount not in (_UNSET, None) else None
    if parsed_discount is not None and parsed_discount < 0:
        raise ValidationError({"discount_amount": "Discount cannot be negative."})
    parsed_discount_reason = (discount_reason or "").strip() if discount_reason not in (_UNSET, None) else None
    if company_only is True and investor_id not in (_UNSET, None):
        raise ValidationError({"investor_id": "Company-only expense cannot also select an Investor."})
    preview = _preview_scoped_expense(
        actor=actor,
        company_id=company_id,
        expense_id=expense_id,
        action="vehicle.expense.correct",
        select_related=("branch", "reversal", "category", "investor"),
        prefetch_related=("corrections", "corrections__category", "corrections__investor"),
    )
    target_preview_inv = None if company_only is True else (None if investor_id is _UNSET else investor_id)
    modules = [CompanyModuleCode.VEHICLE_MANAGEMENT, CompanyModuleCode.ACCOUNTING]
    if _expense_preview_requires_investment_module(
        company_id=company_id, expense=preview, extra_investor_id=target_preview_inv,
    ):
        modules.append(CompanyModuleCode.INVESTMENT)
    body = {"expense_id": str(expense_id), "reason": reason}
    if allow_completed_garage_override:
        body["allow_completed_garage_override"] = True
    if amount is not _UNSET:
        body["amount"] = format(_money(amount), ".2f") if amount is not None else None
    if category_id is not _UNSET:
        body["category_id"] = str(category_id) if category_id else None
    if description is not _UNSET:
        body["description"] = (description or "").strip()
    if effective_at is not _UNSET:
        parsed_dt = _as_aware_datetime(effective_at)
        body["effective_at"] = parsed_dt.isoformat() if parsed_dt else None
    if investor_id is not _UNSET:
        body["investor_id"] = str(investor_id) if investor_id else None
    if company_only is not _UNSET:
        body["company_only"] = bool(company_only)
    if supplier_id is not _UNSET:
        body["supplier_id"] = str(supplier_id) if supplier_id else None
    if parsed_discount is not None:
        body["discount_amount"] = format(parsed_discount, ".2f")
    if parsed_discount_reason is not None:
        body["discount_reason"] = parsed_discount_reason

    uploaded_state = {}

    def operation(company, _branch, revisions, locked_actor):
        expense = (
            VehicleExpense.objects.select_for_update(of=("self",))
            .filter(tenant=company, pk=expense_id)
            .select_related("branch", "investor", "vehicle", "category", "reversal")
            .prefetch_related("corrections", "corrections__category", "corrections__investor")
            .first()
        )
        if expense is None:
            raise NotFound("Vehicle Expense not found.")
        require_action(
            locked_actor, "vehicle.expense.correct", company=company,
            branch=expense.branch, resource=expense,
        )
        overridden_garage_job = _ensure_expense_garage_job_open(
            expense,
            allow_completed_override=allow_completed_garage_override,
            locked_actor=locked_actor,
            company=company,
        )
        _ensure_expense_inventory_not_returned(expense, action_label="correct")
        _ensure_expense_not_reversed(expense, action_label="corrected")
        if not reason:
            raise ValidationError({"reason": "A correction reason is required."})

        state = _expense_effective_state(expense)
        prior = state["correction"]
        old_amount = Decimal(state["amount"])
        old_fund = Decimal(state["investor_fund_amount"])
        old_running = Decimal(state["running_capital_amount"])
        old_cat_id = state["category_id"]
        old_desc = state["description"]
        old_effective_at = state["effective_at"]
        old_investor = state["investor"]
        old_investor_id = state["investor_id"]

        target_amount = _money(amount) if amount is not _UNSET and amount is not None else old_amount
        if target_amount <= 0:
            raise ValidationError({"amount": "Vehicle Expense amount must be positive."})
        if expense.inventory_product_id:
            from apps.inventory.models import StockMovement
            from apps.inventory.services import resolve_inventory_floor_total

            quoted_total = resolve_inventory_floor_total(
                expense, movement_type=StockMovement.MovementType.VEHICLE_OUT
            )
            if Decimal(target_amount) < quoted_total:
                raise DomainConflict(
                    "Inventory-backed Vehicle Expense cannot be reduced below its quoted inventory total.",
                    code="VEHICLE_INVENTORY_EXPENSE_REDUCTION_FORBIDDEN",
                )
        _paid, _refunds, net_paid, _payable = _expense_totals(expense)
        if target_amount < net_paid:
            raise DomainConflict(
                "Record the actual Vendor refund before correcting cost below the net amount paid.",
                code="VEHICLE_EXPENSE_CORRECTION_REQUIRES_REFUND",
            )

        has_category_override = False
        override_category = None
        if category_id is not _UNSET and str(category_id or "") != str(old_cat_id or ""):
            has_category_override = True
            if category_id is not None:
                override_category = AccountingCategory.objects.filter(
                    tenant=company, pk=category_id, kind=AccountingCategory.Kind.VEHICLE_EXPENSE, is_active=True,
                ).first()
                if override_category is None:
                    raise NotFound("Active Vehicle Expense category not found.")

        has_description_override = False
        override_description = None
        if description is not _UNSET:
            cleaned_desc = (description or "").strip()
            if not cleaned_desc:
                raise ValidationError({"description": "Description cannot be blank."})
            if cleaned_desc != old_desc:
                has_description_override = True
                override_description = cleaned_desc

        new_effective_at = None
        if effective_at is not _UNSET and effective_at is not None:
            parsed_when = _as_aware_datetime(effective_at)
            if parsed_when > timezone.now():
                raise ValidationError({"effective_at": "Expense date cannot be future-dated."})
            if parsed_when != old_effective_at:
                new_effective_at = parsed_when

        if company_only is True:
            target_investor_id = None
        elif investor_id is not _UNSET:
            target_investor_id = investor_id
        else:
            target_investor_id = old_investor_id

        if expense.is_post_settlement and (target_investor_id is not None or company_only is False):
            raise ValidationError(
                {"investor_id": "Post-settlement expenses must remain Company-only."}
            )

        investor_switched = str(target_investor_id or "") != str(old_investor_id or "")
        target_investor = None
        if target_investor_id is not None:
            _ensure_expense_single_investor_compatible(
                company=company, expense=expense, target_investor_id=target_investor_id,
            )
            target_investor = Investor.objects.select_for_update().filter(
                tenant=company, pk=target_investor_id,
            ).first()
            if target_investor is None:
                raise NotFound("Investor not found.")

        has_investor = old_investor_id is not None or target_investor_id is not None or old_fund > 0
        if has_investor and CompanyModuleCode.INVESTMENT not in revisions:
            raise DomainConflict(
                "Expense funding changed; reload before correcting the Vehicle Expense.",
                code="VEHICLE_EXPENSE_SOURCE_CHANGED",
            )

        financial_or_investor_changed = (
            target_amount != old_amount
            or investor_switched
            or (target_investor_id is None and old_fund != Decimal("0.00"))
        )
        reconciliation = {"had_recovery": False, "had_confirmation": False, "sale": None, "reversed_recovery_ids": []}
        if financial_or_investor_changed and not expense.is_post_settlement:
            reconciliation = _prepare_post_recovery_expense_mutation(
                company=company,
                vehicle=expense.vehicle,
                revisions=revisions,
                locked_actor=locked_actor,
                reason=reason,
                involved_investor_ids=(old_investor_id, target_investor_id),
            )
            is_post_recovery = bool(reconciliation["had_recovery"] or reconciliation["had_confirmation"])
        elif expense.is_post_settlement:
            is_post_recovery = False
        else:
            # Metadata-only edits (description, category_id, effective_at) skip recovery churn
            # and are marked reconciled so SQL freshness checks stay current.
            is_post_recovery = True

        if target_investor_id is None:
            new_fund = Decimal("0.00")
        elif target_amount == old_amount and not investor_switched:
            new_fund = old_fund
        else:
            from apps.investment.services import is_investor_in_exit

            with localcontext() as context:
                context.prec = 80
                if target_investor is not None and is_investor_in_exit(company=company, investor=target_investor):
                    if investor_switched:
                        new_fund = Decimal("0.00")
                    elif target_amount < old_fund:
                        raise DomainConflict(
                            "Cannot reduce pre-exit Investor Fund allocation while the Investor is in Exit.",
                            code="INVESTOR_EXIT_ACTIVE_OR_SETTLED",
                        )
                    else:
                        new_fund = old_fund
                else:
                    credits = list(with_fund_credit_available(with_effective_fund_credit_state(
                        exclude_reversed_fund_credits(
                            InvestorFundCredit.objects.select_for_update().filter(tenant=company)
                        )
                    )).filter(current_investor_id=target_investor_id).order_by("effective_effective_at", "id"))
                    for row in credits:
                        _available_credit(row)
                    if investor_switched:
                        new_fund = Decimal(target_amount) if credits else Decimal("0.00")
                    elif target_amount != old_amount:
                        new_fund = Decimal(target_amount) if credits else Decimal(old_fund)
                    else:
                        new_fund = old_fund

        if (
            target_amount == old_amount
            and not has_category_override
            and not has_description_override
            and new_effective_at is None
            and not investor_switched
            and new_fund == old_fund
        ):
            raise ValidationError({"reason": "No changes were detected on this Vehicle Expense."})

        existing_resp = (
            VehicleInvestorResponsibility.objects.select_for_update()
            .filter(tenant=company, vehicle=expense.vehicle)
            .exclude(status=VehicleInvestorResponsibility.Status.SUPERSEDED)
            .first()
        )
        if existing_resp and existing_resp.status == VehicleInvestorResponsibility.Status.ENDED and (new_fund != old_fund or investor_switched):
            raise DomainConflict(
                "Investor responsibility for this Vehicle has already ended.",
                code="INVESTOR_RESPONSIBILITY_ENDED",
            )

        gained_investor_funding = (not investor_switched and new_fund > old_fund) or (investor_switched and new_fund > 0)
        if gained_investor_funding and target_investor is not None:
            require_action(
                locked_actor, "vehicle.expense.fund", company=company,
                branch=expense.branch, resource=expense,
            )
            if not target_investor.is_active:
                raise NotFound("Active Investor not found.")
            from apps.investment.services import assert_investor_accepts_new_funding
            assert_investor_accepts_new_funding(company=company, investor=target_investor)
        if investor_switched or (gained_investor_funding and target_investor is not None):
            _reconcile_expense_investor_responsibility(
                company=company,
                vehicle=expense.vehicle,
                exclude_expense_id=expense.pk,
                existing_resp=existing_resp,
                target_investor=target_investor,
                actor=locked_actor,
                vehicle_revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
                started_at=new_effective_at or old_effective_at,
                reason=reason,
            )

        with localcontext() as context:
            context.prec = 80
            new_running = Decimal(target_amount) - new_fund
        investment_revision = revisions.get(CompanyModuleCode.INVESTMENT) if has_investor else None
        correction_effective_at = new_effective_at or old_effective_at
        correction = VehicleExpenseCorrection.objects.create(
            tenant=company, expense=expense, branch=expense.branch,
            version=(prior.version + 1 if prior else 1),
            previous_amount=old_amount, amount=target_amount,
            discount_amount=parsed_discount,
            discount_reason=parsed_discount_reason,
            previous_investor_fund_amount=old_fund, investor_fund_amount=new_fund,
            previous_running_capital_amount=old_running, running_capital_amount=new_running,
            category=override_category if has_category_override else None,
            has_category_override=has_category_override,
            description=override_description if has_description_override else None,
            has_description_override=has_description_override,
            new_effective_at=new_effective_at,
            investor=target_investor if investor_switched else None,
            has_investor_override=investor_switched,
            is_post_recovery_reconciled=is_post_recovery,
            reason=reason, effective_at=correction_effective_at, actor=locked_actor,
            vehicle_module_revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
            investment_module_revision=investment_revision,
            accounting_module_revision=revisions[CompanyModuleCode.ACCOUNTING],
        )
        if investor_switched:
            if old_investor is not None and old_fund > 0:
                _apply_fund_use_correction(
                    company=company, correction=correction, expense=expense,
                    investor=old_investor, old_amount=old_fund, new_amount=Decimal("0.00"),
                    actor=locked_actor, investment_revision=investment_revision,
                    effective_at=correction_effective_at,
                )
            if target_investor is not None and new_fund > 0:
                _apply_fund_use_correction(
                    company=company, correction=correction, expense=expense,
                    investor=target_investor, old_amount=Decimal("0.00"), new_amount=new_fund,
                    actor=locked_actor, investment_revision=investment_revision,
                    effective_at=correction_effective_at,
                )
        else:
            _apply_fund_use_correction(
                company=company, correction=correction, expense=expense,
                investor=target_investor, old_amount=old_fund, new_amount=new_fund,
                actor=locked_actor, investment_revision=investment_revision,
                effective_at=correction_effective_at,
            )

        reconciled = (
            _reconcile_post_recovery_vehicle_state(
                company=company,
                vehicle=expense.vehicle,
                reconciliation=reconciliation,
                revisions=revisions,
                locked_actor=locked_actor,
                reason=reason,
            )
            if financial_or_investor_changed and not expense.is_post_settlement
            else {"recreated_recovery_id": None, "reconfirmed_result_id": None}
        )
        record_event(
            action="vehicle.expense.correct", actor=locked_actor, subject=locked_actor,
            company=company, branch=expense.branch, resource=expense,
            metadata={"expense_id": str(expense.pk), "correction_id": str(correction.pk),
                      "previous_amount": format(old_amount, ".2f"),
                      "amount": format(target_amount, ".2f"),
                      "investor_id": str(target_investor_id) if target_investor_id else None,
                      "investor_fund_amount": format(new_fund, ".2f"),
                      "running_capital_amount": format(new_running, ".2f"),
                      "effective_at": correction_effective_at.isoformat()},
        )
        if overridden_garage_job is not None:
            record_event(
                action="garage.job.post_completion_correction",
                actor=locked_actor,
                subject=locked_actor,
                company=company,
                branch=expense.branch,
                resource=overridden_garage_job,
                reason=reason,
                metadata={
                    "job_id": str(overridden_garage_job.pk),
                    "expense_id": str(expense.pk),
                    "correction_id": str(correction.pk),
                    "operation": "correct",
                },
            )
        if not expense.inventory_product_id and (supplier_id is not _UNSET or target_amount != old_amount):
            from apps.inventory.services import supplier_link_summary, sync_linked_supplier_for_source

            if supplier_id is _UNSET:
                sup_info = supplier_link_summary(company=company, vehicle_expense=expense)
                next_sup_id = sup_info["supplier_id"]
            else:
                next_sup_id = supplier_id
            sync_linked_supplier_for_source(
                locked_actor,
                company,
                expense.branch,
                vehicle_expense=expense,
                target_supplier_id=next_sup_id,
                target_amount=target_amount,
                reference=f"VEXP:{expense.vehicle.registration}",
                description=override_description if has_description_override else old_desc,
                effective_at=correction_effective_at,
                reason=reason,
            )
        elif expense.inventory_product_id and supplier_id not in (_UNSET, None):
            raise ValidationError(
                {"supplier_id": "Do not select a Credit Shop on an inventory-backed Vehicle Expense."}
            )
        refreshed = VehicleExpense.objects.filter(tenant=company, pk=expense.pk).select_related(
            "branch", "vehicle", "investor", "category", "inventory_product", "garage_cost_link__job", "reversal",
        ).prefetch_related("payments", "refunds", "stock_movements", "corrections", "corrections__category", "corrections__investor").first()
        return DomainMutationResult(201, {
            **_expense_data(refreshed), "correction_id": str(correction.pk),
            "correction_version": correction.version,
            "reversed_recovery_ids": reconciliation["reversed_recovery_ids"],
            **reconciled,
        })

    return execute_domain_mutation(
        actor=actor, company_id=company_id, method="POST", path=path, key=key,
        body=body, action="vehicle.expense.correct",
        module_codes=tuple(modules),
        idempotency_model=VehicleIdempotencyRecord, operation=operation,
        branch_id=preview.branch_id,
    )


def reverse_vehicle_expense(*, actor, company_id, expense_id, reason, effective_at=None, allow_completed_garage_override=False, key, path):
    reason = (reason or "").strip()
    preview = _preview_scoped_expense(
        actor=actor,
        company_id=company_id,
        expense_id=expense_id,
        action="vehicle.expense.reverse",
        select_related=("branch", "reversal", "investor"),
        prefetch_related=("corrections", "corrections__investor"),
    )
    modules = [CompanyModuleCode.VEHICLE_MANAGEMENT, CompanyModuleCode.ACCOUNTING]
    if _expense_preview_requires_investment_module(company_id=company_id, expense=preview):
        modules.append(CompanyModuleCode.INVESTMENT)
    parsed_when = _as_aware_datetime(effective_at)
    body = {
        "expense_id": str(expense_id),
        "reason": reason,
        "effective_at": parsed_when.isoformat() if parsed_when else None,
    }
    if allow_completed_garage_override:
        body["allow_completed_garage_override"] = True

    uploaded_state = {}

    def operation(company, _branch, revisions, locked_actor):
        expense = (
            VehicleExpense.objects.select_for_update(of=("self",))
            .filter(tenant=company, pk=expense_id)
            .select_related("branch", "investor", "vehicle", "reversal")
            .prefetch_related("corrections", "corrections__investor", "refunds", "stock_movements")
            .first()
        )
        if expense is None:
            raise NotFound("Vehicle Expense not found.")
        require_action(
            locked_actor, "vehicle.expense.reverse", company=company,
            branch=expense.branch, resource=expense,
        )
        _ensure_expense_not_reversed(expense, action_label="reversed again")
        overridden_garage_job = _ensure_expense_garage_job_open(
            expense,
            allow_completed_override=allow_completed_garage_override,
            locked_actor=locked_actor,
            company=company,
        )
        _ensure_expense_inventory_not_returned(expense, action_label="reverse")
        if expense.inventory_product_id:
            raise DomainConflict(
                "Inventory-backed Vehicle Expenses must be reversed via Inventory Stock Return.",
                code="VEHICLE_EXPENSE_INVENTORY_RETURN_REQUIRED",
            )
        _paid, _applied_refunds, net_paid, _payable = _expense_totals(expense)
        has_refunds = expense.refunds.exists()
        if has_refunds and net_paid != Decimal("0.00"):
            raise DomainConflict(
                "Cannot reverse a Vehicle Expense that already has Vendor refunds recorded with unreturned payments.",
                code="VEHICLE_EXPENSE_HAS_REFUNDS",
            )
        if len(reason) < 3:
            raise ValidationError({"reason": "A reversal reason of at least 3 characters is required."})
        when = parsed_when or timezone.now()
        if when > timezone.now():
            raise ValidationError({"effective_at": "Reversal date cannot be future-dated."})

        state = _expense_effective_state(expense)
        rev_amount = Decimal(state["amount"])
        rev_fund = Decimal(state["investor_fund_amount"])
        rev_running = Decimal(state["running_capital_amount"])
        eff_investor = state["investor"]
        eff_investor_id = state["investor_id"]
        has_investor = eff_investor_id is not None or rev_fund > 0
        if has_investor and CompanyModuleCode.INVESTMENT not in revisions:
            raise DomainConflict(
                "Expense funding changed; reload before reversing the Vehicle Expense.",
                code="VEHICLE_EXPENSE_SOURCE_CHANGED",
            )

        reconciliation = {"had_recovery": False, "had_confirmation": False, "sale": None, "reversed_recovery_ids": []}
        if not expense.is_post_settlement:
            reconciliation = _prepare_post_recovery_expense_mutation(
                company=company,
                vehicle=expense.vehicle,
                revisions=revisions,
                locked_actor=locked_actor,
                reason=reason,
                involved_investor_ids=(eff_investor_id,),
            )
        payments = (
            []
            if has_refunds
            else list(expense.payments.select_for_update().select_related("account").order_by("effective_at", "id"))
        )
        if payments:
            require_action(
                locked_actor, "accounting.receipt.create", company=company,
                branch=expense.branch, resource=expense,
            )

        investment_revision = revisions.get(CompanyModuleCode.INVESTMENT) if has_investor else None
        reversal = VehicleExpenseReversal.objects.create(
            tenant=company,
            expense=expense,
            branch=expense.branch,
            reversed_amount=rev_amount,
            reversed_investor_fund_amount=rev_fund,
            reversed_running_capital_amount=rev_running,
            reason=reason,
            effective_at=when,
            actor=locked_actor,
            vehicle_module_revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
            investment_module_revision=investment_revision,
            accounting_module_revision=revisions[CompanyModuleCode.ACCOUNTING],
        )
        if rev_fund > 0 and eff_investor is not None:
            credits = list(
                with_fund_credit_available(with_effective_fund_credit_state(
                    exclude_reversed_fund_credits(
                        InvestorFundCredit.objects.select_for_update().filter(tenant=company)
                    )
                ))
                .filter(current_investor_id=eff_investor.pk)
                .order_by("effective_effective_at", "id")
            )
            _release_source_fund_credits(
                company=company,
                credits=credits,
                amount=rev_fund,
                expense=expense,
                expense_reversal=reversal,
                actor=locked_actor,
                investment_revision=investment_revision,
                effective_at=when,
                reason=reason,
            )
        if eff_investor_id is not None:
            existing_resp = (
                VehicleInvestorResponsibility.objects.select_for_update()
                .filter(tenant=company, vehicle=expense.vehicle)
                .exclude(status=VehicleInvestorResponsibility.Status.SUPERSEDED)
                .first()
            )
            _reconcile_expense_investor_responsibility(
                company=company,
                vehicle=expense.vehicle,
                exclude_expense_id=expense.pk,
                existing_resp=existing_resp,
                target_investor=None,
                actor=locked_actor,
                vehicle_revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
                started_at=when,
                reason=reason,
            )
        payment_reversal_events = record_vehicle_expense_payment_reversal(
            tenant=company,
            reversal=reversal,
            expense=expense,
            payments=payments,
            actor=locked_actor,
            accounting_revision=revisions[CompanyModuleCode.ACCOUNTING],
        )
        if not expense.inventory_product_id:
            from apps.inventory.services import reverse_linked_supplier_entries_for_source

            reverse_linked_supplier_entries_for_source(
                locked_actor,
                company,
                vehicle_expense=expense,
                reason=f"Expense reversed: {reason}",
            )
        reconciled = (
            _reconcile_post_recovery_vehicle_state(
                company=company,
                vehicle=expense.vehicle,
                reconciliation=reconciliation,
                revisions=revisions,
                locked_actor=locked_actor,
                reason=reason,
            )
            if not expense.is_post_settlement
            else {"recreated_recovery_id": None, "reconfirmed_result_id": None}
        )
        record_event(
            action="vehicle.expense.reverse",
            actor=locked_actor,
            subject=locked_actor,
            company=company,
            branch=expense.branch,
            resource=reversal,
            reason=reason,
            metadata={
                "expense_id": str(expense.pk),
                "reversal_id": str(reversal.pk),
                "investor_id": str(eff_investor_id) if eff_investor_id else None,
                "reversed_amount": format(rev_amount, ".2f"),
                "reversed_investor_fund_amount": format(rev_fund, ".2f"),
                "reversed_running_capital_amount": format(rev_running, ".2f"),
                "effective_at": when.isoformat(),
                "payment_reversal_event_count": len(payment_reversal_events),
            },
        )
        if overridden_garage_job is not None:
            record_event(
                action="garage.job.post_completion_correction",
                actor=locked_actor,
                subject=locked_actor,
                company=company,
                branch=expense.branch,
                resource=overridden_garage_job,
                reason=reason,
                metadata={
                    "job_id": str(overridden_garage_job.pk),
                    "expense_id": str(expense.pk),
                    "reversal_id": str(reversal.pk),
                    "operation": "reverse",
                },
            )
        refreshed = VehicleExpense.objects.filter(tenant=company, pk=expense.pk).select_related(
            "branch", "vehicle", "investor", "category", "inventory_product", "garage_cost_link__job", "reversal",
        ).prefetch_related("payments", "refunds", "stock_movements", "corrections", "corrections__category", "corrections__investor").first()
        return DomainMutationResult(201, {
            **_expense_data(refreshed),
            "reversal_id": str(reversal.pk),
            "payment_reversal_event_ids": [str(ev.pk) for ev in payment_reversal_events],
            "reversed_recovery_ids": reconciliation["reversed_recovery_ids"],
            **reconciled,
        })

    return execute_domain_mutation(
        actor=actor, company_id=company_id, method="POST", path=path, key=key,
        body=body, action="vehicle.expense.reverse",
        module_codes=tuple(modules),
        idempotency_model=VehicleIdempotencyRecord, operation=operation,
        branch_id=preview.branch_id,
    )


def supplier_return_vehicle_expense(
    *, actor, company_id, expense_id, key, path, amount, reason,
    reference="", effective_at=None,
):
    from apps.inventory.services import record_linked_supplier_return, supplier_data, supplier_entry_data

    reason = (reason or "").strip()
    if len(reason) < 3:
        raise ValidationError({"reason": "A return reason of at least 3 characters is required."})
    q_amount = _money(amount)
    if q_amount <= 0:
        raise ValidationError({"amount": "Return amount must be greater than zero."})
    parsed_when = _as_aware_datetime(effective_at)
    preview = _preview_scoped_expense(
        actor=actor,
        company_id=company_id,
        expense_id=expense_id,
        action="vehicle.expense.correct",
        select_related=("branch", "reversal", "category", "investor"),
        prefetch_related=("corrections", "corrections__category", "corrections__investor"),
    )
    modules = [CompanyModuleCode.VEHICLE_MANAGEMENT, CompanyModuleCode.ACCOUNTING]
    if _expense_preview_requires_investment_module(company_id=company_id, expense=preview):
        modules.append(CompanyModuleCode.INVESTMENT)
    body = {
        "expense_id": str(expense_id),
        "amount": format(q_amount, ".2f"),
        "reason": reason,
        "reference": (reference or "").strip(),
        "effective_at": parsed_when.isoformat() if parsed_when else None,
    }

    def operation(company, _branch, revisions, locked_actor):
        expense = (
            VehicleExpense.objects.select_for_update(of=("self",))
            .filter(tenant=company, pk=expense_id)
            .select_related("branch", "investor", "vehicle", "category", "reversal")
            .prefetch_related("corrections", "corrections__category", "corrections__investor", "refunds", "payments")
            .first()
        )
        if expense is None:
            raise NotFound("Vehicle Expense not found.")
        require_action(
            locked_actor, "vehicle.expense.correct", company=company,
            branch=expense.branch, resource=expense,
        )
        _ensure_expense_not_reversed(expense, action_label="returned")
        _ensure_expense_inventory_not_returned(expense, action_label="return")
        if expense.inventory_product_id:
            raise DomainConflict(
                "Inventory-backed Vehicle Expenses must be returned via Inventory Stock Return.",
                code="VEHICLE_EXPENSE_INVENTORY_RETURN_REQUIRED",
            )
        state = _expense_effective_state(expense)
        old_amount = Decimal(state["amount"])
        old_fund = Decimal(state["investor_fund_amount"])
        eff_investor = state["investor"]
        eff_investor_id = state["investor_id"]
        if q_amount > old_amount:
            raise DomainConflict(
                f"Return amount exceeds the current expense amount (₹{format(old_amount, '.2f')}).",
                code="SUPPLIER_RETURN_EXCEEDS_CREDIT",
            )
        _paid, _applied_refunds, net_paid, _payable = _expense_totals(expense)
        next_amount = (old_amount - q_amount).quantize(Decimal("0.01"))
        has_refunds = expense.refunds.exists()
        if next_amount == Decimal("0.00"):
            if net_paid != Decimal("0.00") or has_refunds:
                raise DomainConflict(
                    "Record Vendor refund or reverse payments before a full supplier return.",
                    code="VEHICLE_EXPENSE_RETURN_REQUIRES_REFUND",
                )
        elif next_amount < net_paid:
            raise DomainConflict(
                "Record the actual Vendor refund before reducing cost below net amount paid.",
                code="VEHICLE_EXPENSE_CORRECTION_REQUIRES_REFUND",
            )
        when = parsed_when or timezone.now()
        if when > timezone.now():
            raise ValidationError({"effective_at": "Return date cannot be future-dated."})

        supplier, ret_entry, sup_totals, remaining_net = record_linked_supplier_return(
            locked_actor,
            company,
            expense.branch,
            vehicle_expense=expense,
            amount=q_amount,
            reason=reason,
            reference=reference,
            effective_at=when,
        )

        has_investor = eff_investor_id is not None or old_fund > 0
        investment_revision = revisions.get(CompanyModuleCode.INVESTMENT) if has_investor else None
        reconciliation = {"had_recovery": False, "had_confirmation": False, "sale": None, "reversed_recovery_ids": []}
        if not expense.is_post_settlement:
            reconciliation = _prepare_post_recovery_expense_mutation(
                company=company,
                vehicle=expense.vehicle,
                revisions=revisions,
                locked_actor=locked_actor,
                reason=f"Supplier return: {reason}",
                involved_investor_ids=(eff_investor_id,),
            )

        if next_amount == Decimal("0.00"):
            payments = list(expense.payments.select_for_update().select_related("account").order_by("effective_at", "id"))
            reversal = VehicleExpenseReversal.objects.create(
                tenant=company,
                expense=expense,
                branch=expense.branch,
                reversed_amount=old_amount,
                reversed_investor_fund_amount=old_fund,
                reversed_running_capital_amount=Decimal(state["running_capital_amount"]),
                reason=f"Full supplier return: {reason}",
                effective_at=when,
                actor=locked_actor,
                vehicle_module_revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
                investment_module_revision=investment_revision,
                accounting_module_revision=revisions[CompanyModuleCode.ACCOUNTING],
            )
            if old_fund > 0 and eff_investor is not None:
                credits = list(
                    with_fund_credit_available(with_effective_fund_credit_state(
                        exclude_reversed_fund_credits(
                            InvestorFundCredit.objects.select_for_update().filter(tenant=company)
                        )
                    ))
                    .filter(current_investor_id=eff_investor.pk)
                    .order_by("effective_effective_at", "id")
                )
                _release_source_fund_credits(
                    company=company,
                    credits=credits,
                    amount=old_fund,
                    expense=expense,
                    expense_reversal=reversal,
                    actor=locked_actor,
                    investment_revision=investment_revision,
                    effective_at=when,
                    reason=f"Full supplier return: {reason}",
                )
            if payments:
                record_vehicle_expense_payment_reversal(
                    tenant=company,
                    reversal=reversal,
                    expense=expense,
                    payments=payments,
                    actor=locked_actor,
                    accounting_revision=revisions[CompanyModuleCode.ACCOUNTING],
                )
        else:
            prior = state["correction"]
            new_fund = min(old_fund, next_amount) if eff_investor is not None else Decimal("0.00")
            new_running = (next_amount - new_fund).quantize(Decimal("0.01"))
            correction = VehicleExpenseCorrection.objects.create(
                tenant=company,
                expense=expense,
                branch=expense.branch,
                version=(prior.version + 1) if prior else 1,
                amount=next_amount,
                previous_amount=old_amount,
                investor=eff_investor,
                investor_fund_amount=new_fund,
                running_capital_amount=new_running,
                previous_investor_fund_amount=old_fund,
                previous_running_capital_amount=Decimal(state["running_capital_amount"]),
                reason=f"Supplier return: {reason}",
                effective_at=state["effective_at"],
                actor=locked_actor,
                vehicle_module_revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
                investment_module_revision=investment_revision,
                accounting_module_revision=revisions[CompanyModuleCode.ACCOUNTING],
                is_post_recovery_reconciled=bool((reconciliation["had_recovery"] or reconciliation["had_confirmation"]) and not expense.is_post_settlement),
            )
            if new_fund != old_fund and eff_investor is not None:
                _apply_fund_use_correction(
                    company=company,
                    correction=correction,
                    expense=expense,
                    investor=eff_investor,
                    old_amount=old_fund,
                    new_amount=new_fund,
                    actor=locked_actor,
                    investment_revision=investment_revision,
                    effective_at=state["effective_at"],
                )

        if not expense.is_post_settlement:
            _reconcile_post_recovery_vehicle_state(
                company=company,
                vehicle=expense.vehicle,
                reconciliation=reconciliation,
                revisions=revisions,
                locked_actor=locked_actor,
                reason=f"Supplier return: {reason}",
            )

        refreshed = VehicleExpense.objects.filter(tenant=company, pk=expense.pk).select_related(
            "branch", "vehicle", "investor", "category", "inventory_product", "garage_cost_link__job", "reversal",
        ).prefetch_related("payments", "refunds", "stock_movements", "corrections", "corrections__category", "corrections__investor").first()
        return DomainMutationResult(201, {
            **_expense_data(refreshed),
            "supplier": supplier_data(supplier, sup_totals),
            "supplier_return_entry": supplier_entry_data(ret_entry),
            "remaining_net_credit": format(remaining_net, ".2f"),
        })

    return execute_domain_mutation(
        actor=actor, company_id=company_id, method="POST", path=path, key=key,
        body=body, action="vehicle.expense.correct",
        module_codes=tuple(modules),
        idempotency_model=VehicleIdempotencyRecord, operation=operation,
        branch_id=preview.branch_id,
    )


def list_sales(*, actor, company_id, branch_id=None, investor_id=None, search="", include_reversed=False):
    company, scope, branch = read_scope(
        actor=actor, company_id=company_id, action="vehicle.read", branch_id=branch_id
    )
    queryset = VehicleSale.objects.filter(tenant=company)
    if not include_reversed:
        queryset = queryset.filter(reversal__isnull=True)
    queryset = queryset.select_related(
        "vehicle", "branch", "vehicle__purchase", "handover_record", "reversal",
    ).prefetch_related(
        "receipts", "refunds", "corrections", "result_confirmations",
    )
    if branch is not None:
        if not scope.is_company_reader and branch.pk not in scope.allowed_branch_ids:
            raise NotFound("Branch not found.")
        queryset = queryset.filter(branch=branch)
    elif not scope.is_company_reader:
        queryset = queryset.filter(branch_id__in=scope.allowed_branch_ids)
    if investor_id is not None:
        queryset = queryset.filter(
            Q(vehicle__purchase__pk__in=_effective_purchase_investor_ids_qs(investor_id))
            | Q(vehicle__direct_expenses__pk__in=_effective_expense_investor_ids_qs(investor_id))
        ).distinct()
    if search:
        cleaned = search.strip()
        queryset = queryset.filter(
            Q(vehicle__normalized_registration__icontains=normalize_registration(cleaned))
            | Q(vehicle__model__icontains=cleaned)
            | Q(buyer_name__icontains=cleaned)
            | Q(buyer_phone__icontains=cleaned)
        )
    return queryset.order_by("-sold_at", "-id")


def operational_summary(*, actor, company_id, branch_id=None):
    """Return bounded, scoped Vehicle and Sale totals for Main-System KPIs."""
    company, scope, _ = read_scope(
        actor=actor, company_id=company_id, action="vehicle.read", branch_id=branch_id,
    )
    vehicles = Vehicle.objects.filter(tenant=company, is_active=True).select_related(
        "current_branch", "confirmed_sale",
    ).prefetch_related(
        "confirmed_sale__receipts", "confirmed_sale__refunds", "confirmed_sale__corrections",
    )
    vehicles = _queryset_for_scope(vehicles, scope=scope, branch_id=branch_id)
    vehicle_counts = vehicles.aggregate(
        total=Count("id"),
        sold=Count("id", filter=Q(confirmed_sale__isnull=False)),
    )

    sales = list_sales(actor=actor, company_id=company_id, branch_id=branch_id).filter(vehicle__is_active=True)
    money = DecimalField(max_digits=38, decimal_places=2)
    zero = Value(Decimal("0.00"), output_field=money)
    latest_price = VehicleSaleCorrection.objects.filter(
        sale_id=OuterRef("pk")
    ).order_by("-version", "-id").values("sale_price")[:1]
    receipts = VehicleSaleReceipt.objects.filter(sale_id=OuterRef("pk"))
    refunds = VehicleSaleRefund.objects.filter(sale_id=OuterRef("pk"))
    sales = sales.annotate(
        current_sale_price=Coalesce(
            Subquery(latest_price, output_field=money), F("sale_price"), output_field=money
        ),
        actual_receipts=Coalesce(
            Subquery(receipts.order_by().values("sale_id").annotate(total=Sum("amount")).values("total")[:1], output_field=money),
            zero,
            output_field=money,
        ),
        actual_refunds=Coalesce(
            Subquery(refunds.order_by().values("sale_id").annotate(total=Sum("amount")).values("total")[:1], output_field=money),
            zero,
            output_field=money,
        ),
    ).annotate(
        buyer_due=Greatest(
            ExpressionWrapper(
                F("current_sale_price") - F("actual_receipts") + F("actual_refunds"),
                output_field=money,
            ),
            zero,
            output_field=money,
        ),
        refund_obligation=Greatest(
            ExpressionWrapper(
                F("actual_receipts") - F("actual_refunds") - F("current_sale_price"),
                output_field=money,
            ),
            zero,
            output_field=money,
        ),
    )
    sale_totals = sales.aggregate(
        sales=Count("id"),
        current_sale_price_sum=Sum("current_sale_price"),
        buyer_receivable=Sum("buyer_due"),
        refund_obligation_sum=Sum("refund_obligation"),
    )
    sale_ids = sales.order_by().values("id")
    corrections = VehicleSaleCorrection.objects.filter(sale_id__in=Subquery(sale_ids))
    correction_count = corrections.count()
    corrected_sale_count = corrections.values("sale_id").distinct().count()
    receipt_totals = VehicleSaleReceipt.objects.filter(sale_id__in=Subquery(sale_ids)).aggregate(
        count=Count("id"), amount=Sum("amount")
    )
    refund_totals = VehicleSaleRefund.objects.filter(sale_id__in=Subquery(sale_ids)).aggregate(
        count=Count("id"), amount=Sum("amount")
    )
    receipt_amount = receipt_totals["amount"] or Decimal("0.00")
    refund_amount = refund_totals["amount"] or Decimal("0.00")
    with localcontext() as context:
        context.prec = 80
        net_receipts = receipt_amount - refund_amount
    stock_vehicle_ids = vehicles.filter(purchase__isnull=False).order_by().values("id")
    purchases = VehiclePurchase.objects.filter(tenant=company, vehicle_id__in=Subquery(stock_vehicle_ids), reversal__isnull=True)
    expenses = VehicleExpense.objects.filter(
        tenant=company, vehicle_id__in=Subquery(stock_vehicle_ids), reversal__isnull=True,
        is_post_settlement=False,
    )
    capital_recoveries = None
    inaccessible_capital_sources = False
    if not scope.is_company_reader:
        allowed = scope.allowed_branch_ids
        inaccessible_capital_sources = (
            purchases.exclude(branch_id__in=allowed).exists()
            or expenses.exclude(branch_id__in=allowed).exists()
            or VehiclePurchaseCorrection.objects.filter(
                purchase_id__in=purchases.values("id"),
            ).exclude(branch_id__in=allowed).exists()
            or VehicleExpenseCorrection.objects.filter(
                expense_id__in=expenses.values("id"),
            ).exclude(branch_id__in=allowed).exists()
        )
    if not inaccessible_capital_sources:
        latest_purchase_capital = VehiclePurchaseCorrection.objects.filter(
            purchase_id=OuterRef("pk")
        ).order_by("-version", "-id").values("running_capital_amount")[:1]
        latest_expense_capital = VehicleExpenseCorrection.objects.filter(
            expense_id=OuterRef("pk")
        ).order_by("-version", "-id").values("running_capital_amount")[:1]
        from apps.inventory.models import StockMovement

        returned_expense_qs = StockMovement.objects.filter(
            vehicle_expense_id=OuterRef("pk"),
            movement_type=StockMovement.MovementType.RETURN_IN,
        )
        purchase_capital = purchases.annotate(
            current_capital=Coalesce(Subquery(latest_purchase_capital, output_field=money), F("running_capital_amount"), output_field=money)
        ).aggregate(total=Sum("current_capital"))["total"] or Decimal("0.00")
        expense_capital = expenses.filter(~Exists(returned_expense_qs)).annotate(
            current_capital=Coalesce(Subquery(latest_expense_capital, output_field=money), F("running_capital_amount"), output_field=money)
        ).aggregate(total=Sum("current_capital"))["total"] or Decimal("0.00")
        with localcontext() as context:
            context.prec = 80
            contributed = Decimal(purchase_capital) + Decimal(expense_capital)
        from apps.investment.models import VehicleCapitalRecovery
        capital_recoveries = VehicleCapitalRecovery.objects.filter(
            tenant=company,
            sale__vehicle_id__in=Subquery(stock_vehicle_ids),
            reversal__isnull=True,
        )
        if not scope.is_company_reader and capital_recoveries.exclude(sale__branch_id__in=allowed).exists():
            inaccessible_capital_sources = True
        recovered = capital_recoveries.aggregate(total=Sum("running_capital"))["total"] or Decimal("0.00")
        recovery_stale = False
        if not inaccessible_capital_sources and recovered > Decimal("0.00"):
            recovered_vehicle_ids = list(
                capital_recoveries.filter(running_capital__gt=Decimal("0.00"))
                .values_list("sale__vehicle_id", flat=True)
                .distinct()
            )
            recovered_vehicles = list(
                Vehicle.objects.filter(tenant=company, pk__in=recovered_vehicle_ids)
                .select_related(
                    "current_branch",
                    "purchase",
                    "purchase__reversal",
                    "purchase__branch",
                    "purchase__investor",
                    "purchase__investor_share_agreement",
                    "confirmed_sale",
                    "confirmed_sale__handover_record",
                    "confirmed_sale__branch",
                    "confirmed_sale__vehicle",
                )
                .prefetch_related(
                    "purchase__corrections",
                    "purchase__corrections__investor",
                    "purchase__corrections__investor_share_agreement",
                    "direct_expenses__branch",
                    "direct_expenses__corrections",
                    "direct_expenses__reversal",
                    "confirmed_sale__corrections",
                    "confirmed_sale__receipts",
                    "confirmed_sale__refunds",
                )
            )
            recovered_sale_ids = [
                rec_sale.pk
                for v in recovered_vehicles
                if (rec_sale := getattr(v, "confirmed_sale", None)) is not None
            ]
            recoveries_by_sale = {}
            for recovery_row in VehicleCapitalRecovery.objects.filter(
                tenant=company, sale_id__in=recovered_sale_ids, reversal__isnull=True,
            ).prefetch_related("reviews"):
                recoveries_by_sale.setdefault(recovery_row.sale_id, []).append(recovery_row)
            for recovered_vehicle in recovered_vehicles:
                rec_purchase = getattr(recovered_vehicle, "purchase", None)
                rec_expenses = list(recovered_vehicle.direct_expenses.all())
                rec_sale = getattr(recovered_vehicle, "confirmed_sale", None)
                payload, _, _, _ = _build_vehicle_financial_source_payload(
                    company=company,
                    vehicle=recovered_vehicle,
                    purchase=rec_purchase,
                    expenses=rec_expenses,
                    sale=rec_sale,
                )
                sale_recoveries = recoveries_by_sale.get(rec_sale.pk, []) if rec_sale else []
                rec_current = any(
                    _matches_vehicle_financial_source_version(
                        stored_version=rec.source_version,
                        payload=payload,
                        expenses=rec_expenses,
                        purchase=rec_purchase,
                    )
                    or any(
                        _matches_vehicle_financial_source_version(
                            stored_version=rev.source_version,
                            payload=payload,
                            expenses=rec_expenses,
                            purchase=rec_purchase,
                        )
                        for rev in rec.reviews.all()
                    )
                    for rec in sale_recoveries
                )
                with localcontext() as context:
                    context.prec = 80
                    inv_recovered = sum((Decimal(rec.investor_principal) for rec in sale_recoveries), Decimal("0.00"))
                    rc_recovered = sum((Decimal(rec.running_capital) for rec in sale_recoveries), Decimal("0.00"))
                    if (
                        not rec_current
                        or Decimal(payload["buyer_refund_payable"] or "0.00") > Decimal("0.00")
                        or Decimal(payload["actual_net_collection"]) < (inv_recovered + rc_recovered)
                        or rc_recovered > Decimal(payload["running_capital_cost"])
                    ):
                        recovery_stale = True
                        break
        if recovery_stale:
            recovered = None
    else:
        contributed = recovered = None
    with localcontext() as context:
        context.prec = 80
        outstanding = (
            Decimal(contributed) - Decimal(recovered)
            if contributed is not None and recovered is not None and Decimal(recovered) <= Decimal(contributed)
            else None
        )
    return {
        "company_id": str(company_id),
        "branch_id": str(branch_id) if branch_id else None,
        "vehicle_count": vehicle_counts["total"] or 0,
        "unsold_vehicle_count": (vehicle_counts["total"] or 0) - (vehicle_counts["sold"] or 0),
        "sold_vehicle_count": vehicle_counts["sold"] or 0,
        "sale_count": sale_totals["sales"] or 0,
        "current_sale_price_total": format(sale_totals["current_sale_price_sum"] or Decimal("0.00"), ".2f"),
        "corrected_sale_count": corrected_sale_count,
        "sale_correction_count": correction_count,
        "buyer_receipt_count": receipt_totals["count"] or 0,
        "buyer_receipts_received": format(receipt_amount, ".2f"),
        "buyer_refunds_paid": format(refund_amount, ".2f"),
        "buyer_net_receipts": format(net_receipts, ".2f"),
        "buyer_receivable": format(sale_totals["buyer_receivable"] or Decimal("0.00"), ".2f"),
        "refund_obligation": format(sale_totals["refund_obligation_sum"] or Decimal("0.00"), ".2f"),
        "running_capital_contributed": format(contributed, ".2f") if not inaccessible_capital_sources and contributed is not None else None,
        "running_capital_recovered": format(recovered, ".2f") if not inaccessible_capital_sources and recovered is not None else None,
        "running_capital_outstanding": format(outstanding, ".2f") if not inaccessible_capital_sources and outstanding is not None else None,
    }


def get_sale(*, actor, company_id, sale_id):
    company = Tenant.objects.filter(pk=company_id, is_active=True).first()
    if company is None:
        raise NotFound("Company not found.")
    sale = VehicleSale.objects.filter(tenant=company, pk=sale_id).select_related(
        "vehicle", "branch", "vehicle__purchase", "vehicle__purchase__investor", "handover_record"
    ).prefetch_related("receipts", "refunds", "corrections").first()
    if sale is None:
        raise NotFound("Vehicle Sale not found.")
    require_action(actor, "vehicle.read", company=company, branch=sale.branch, resource=sale)
    return _sale_data(sale)


def create_sale(*, actor, company_id, key, path, vehicle_id, branch_id, sale_price,
                buyer_name, buyer_phone, sold_at=None,
                is_handed_over=True, handover_at=None,
                initial_receipt_amount=Decimal("0.00"), initial_receipt_account_id=None,
                initial_receipt_reference="",
                discount_amount=Decimal("0.00"), discount_reason=""):
    sale_price = _money(sale_price)
    discount_amount = _money(discount_amount or Decimal("0.00"))
    if discount_amount < 0:
        raise ValidationError({"discount_amount": "Discount cannot be negative."})
    discount_reason = (discount_reason or "").strip()
    initial_receipt_amount = _money(initial_receipt_amount or Decimal("0.00"))
    initial_receipt_reference = (initial_receipt_reference or "").strip()
    buyer_name = (buyer_name or "").strip()
    buyer_phone = (buyer_phone or "").strip()
    sold_at_was_supplied = sold_at is not None
    sold_at = sold_at or timezone.now()
    is_handed_over = bool(is_handed_over)
    effective_handover_at = (handover_at or sold_at) if is_handed_over else None
    body = {
        "vehicle_id": str(vehicle_id), "branch_id": str(branch_id),
        "sale_price": format(sale_price, ".2f"),
        "discount_amount": format(discount_amount, ".2f"),
        "discount_reason": discount_reason,
        "buyer_name": buyer_name,
        "buyer_phone": buyer_phone,
        "sold_at": sold_at.isoformat() if sold_at_was_supplied else None,
        "is_handed_over": is_handed_over,
        "handover_at": handover_at.isoformat() if handover_at is not None else None,
        "initial_receipt_amount": format(initial_receipt_amount, ".2f"),
        "initial_receipt_account_id": str(initial_receipt_account_id) if initial_receipt_account_id else None,
        "initial_receipt_reference": initial_receipt_reference,
    }
    modules = [CompanyModuleCode.VEHICLE_MANAGEMENT]
    preview_investor_funded = False
    if initial_receipt_amount > 0:
        modules.append(CompanyModuleCode.ACCOUNTING)
        preview_vehicle = Vehicle.objects.filter(tenant_id=company_id, pk=vehicle_id).select_related("purchase").first()
        if preview_vehicle is not None and _vehicle_uses_investor_fund(preview_vehicle):
            preview_investor_funded = True
            modules.append(CompanyModuleCode.INVESTMENT)

    def operation(company, branch, revisions, locked_actor):
        vehicle = Vehicle.objects.select_for_update().filter(
            tenant=company, pk=vehicle_id, current_branch=branch, is_active=True
        ).first()
        if vehicle is None:
            raise NotFound("Active Vehicle not found in this Branch.")
        active_purchase = (
            VehiclePurchase.objects.filter(
                tenant=company, vehicle=vehicle, reversal__isnull=True,
            )
            .prefetch_related("corrections")
            .first()
        )
        if active_purchase is None:
            raise DomainConflict("Only a recorded Stock Vehicle Purchase can be sold.", code="VEHICLE_PURCHASE_REQUIRED")
        if vehicle.confirmed_sale_id is not None or VehicleSale.objects.filter(tenant=company, vehicle=vehicle, reversal__isnull=True).exists():
            raise DomainConflict("This Vehicle already has a confirmed Sale.", code="VEHICLE_SALE_EXISTS")
        require_action(locked_actor, "vehicle.sale.create", company=company, branch=branch, resource=vehicle)
        if sale_price <= 0 or not buyer_name or not buyer_phone:
            raise ValidationError({"sale": "A positive Sale price, Buyer name and Buyer phone are required."})
        if sold_at > timezone.now():
            raise ValidationError({"sold_at": "Sale date cannot be in the future."})
        eff_purchased_at = _purchase_effective_state(active_purchase)["purchased_at"]
        if eff_purchased_at and sold_at < eff_purchased_at:
            raise DomainConflict(
                "Sale date cannot be earlier than the effective Purchase date.",
                code="SALE_SOLD_BEFORE_PURCHASE",
            )
        if effective_handover_at is not None and effective_handover_at > timezone.now():
            raise ValidationError({"handover_at": "Handover date cannot be in the future."})
        if effective_handover_at is not None and effective_handover_at < sold_at:
            raise ValidationError({"handover_at": "Handover date cannot be earlier than Sale date."})
        if initial_receipt_amount < 0:
            raise ValidationError({"initial_receipt_amount": "Initial receipt amount cannot be negative."})
        if initial_receipt_amount > 0:
            if initial_receipt_amount > sale_price:
                raise DomainConflict("Buyer Receipt must not exceed the current Sale receivable.", code="SALE_RECEIVABLE_EXCEEDED")
            if not initial_receipt_account_id or not initial_receipt_reference:
                raise ValidationError({"initial_receipt_reference": "Cash/Bank account and external reference are required for an initial receipt."})
            require_action(locked_actor, "vehicle.sale.receipt", company=company, branch=branch, resource=vehicle)
            require_action(locked_actor, "accounting.receipt.create", company=company, branch=branch, resource=vehicle)
            current_investor_funded = _vehicle_uses_investor_fund(vehicle)
            if current_investor_funded != preview_investor_funded:
                raise DomainConflict("Sale funding changed; reload before recording the Buyer Receipt.", code="SALE_SOURCE_CHANGED")
        sale = VehicleSale.objects.create(
            tenant=company, vehicle=vehicle, branch=branch, sale_price=sale_price,
            discount_amount=discount_amount, discount_reason=discount_reason,
            buyer_name=buyer_name, buyer_phone=buyer_phone, sold_at=sold_at,
            is_handed_over=is_handed_over, handover_at=effective_handover_at,
            actor=locked_actor,
            vehicle_module_revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
        )
        vehicle.confirmed_sale = sale
        vehicle.updated_by = locked_actor
        vehicle.save(update_fields=("confirmed_sale", "updated_by", "updated_at"))
        record_event(
            action="vehicle.sale.create", actor=locked_actor, subject=locked_actor,
            company=company, branch=branch, resource=sale,
            metadata={"sale_id": str(sale.pk), "vehicle_id": str(vehicle.pk),
                      "sale_price": format(sale_price, ".2f"),
                      "is_handed_over": is_handed_over,
                      "handover_at": effective_handover_at.isoformat() if effective_handover_at else None},
        )
        if initial_receipt_amount > 0:
            account = AccountingAccount.objects.select_for_update().filter(
                tenant=company, pk=initial_receipt_account_id, is_active=True
            ).first()
            if account is None:
                raise NotFound("Cash/Bank account not found.")
            receipt = VehicleSaleReceipt.objects.create(
                tenant=company, sale=sale, branch=branch, amount=initial_receipt_amount, account=account,
                reference=initial_receipt_reference, effective_at=sold_at, actor=locked_actor,
                vehicle_module_revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
                accounting_module_revision=revisions[CompanyModuleCode.ACCOUNTING],
                investment_module_revision=(
                    revisions[CompanyModuleCode.INVESTMENT] if preview_investor_funded else None
                ),
            )
            event = _save_sale_cash_event(
                company=company, branch=branch, actor=locked_actor, account=account,
                amount=initial_receipt_amount, effective_at=sold_at,
                accounting_revision=revisions[CompanyModuleCode.ACCOUNTING],
                event_type=AccountingEvent.EventType.VEHICLE_SALE_RECEIPT,
                description=f"Vehicle Sale receipt: {sale.buyer_name}",
                source_reference=initial_receipt_reference,
                source_field="vehicle_sale_receipt", source=receipt,
            )
            record_event(
                action="vehicle.sale.receipt", actor=locked_actor, subject=locked_actor,
                company=company, branch=branch, resource=sale,
                metadata={
                    "sale_id": str(sale.pk), "receipt_id": str(receipt.pk),
                    "accounting_event_id": str(event.pk), "amount": format(initial_receipt_amount, ".2f"),
                },
            )
            auto_recovery = None
            if preview_investor_funded:
                from apps.investment.services import auto_post_capital_recovery_for_receipt

                auto_recovery = auto_post_capital_recovery_for_receipt(
                    company=company,
                    sale=sale,
                    receipt=receipt,
                    revisions=revisions,
                    locked_actor=locked_actor,
                )
            from apps.investment.services import auto_confirm_positive_vehicle_result_for_receipt

            auto_result = auto_confirm_positive_vehicle_result_for_receipt(
                company=company,
                sale=sale,
                receipt=receipt,
                revisions=revisions,
                locked_actor=locked_actor,
            )
            payload = _sale_data(sale)
            if auto_recovery is not None:
                payload["auto_capital_recovery"] = {
                    "id": str(auto_recovery.pk),
                    "investor_principal": format(auto_recovery.investor_principal, ".2f"),
                    "running_capital": format(auto_recovery.running_capital, ".2f"),
                }
            if auto_result is not None:
                payload["auto_result_confirmation"] = {
                    "id": str(auto_result.pk),
                    "version": auto_result.version,
                    "result_kind": auto_result.result_kind,
                    "result_amount": format(auto_result.result_amount, ".2f"),
                    "investor_share_amount": format(auto_result.investor_share_amount, ".2f"),
                    "company_share_amount": format(auto_result.company_share_amount, ".2f"),
                }
            return DomainMutationResult(201, payload)
        return DomainMutationResult(201, _sale_data(sale))

    try:
        return execute_domain_mutation(
            actor=actor, company_id=company_id, method="POST", path=path, key=key,
            body=body, action="vehicle.sale.create",
            module_codes=tuple(modules),
            idempotency_model=VehicleIdempotencyRecord, operation=operation,
            branch_id=branch_id,
        )
    except IntegrityError as exc:
        constraint = getattr(getattr(getattr(exc, "__cause__", None), "diag", None), "constraint_name", None)
        if constraint == "vehicle_sale_receipt_ref_uq":
            raise DomainConflict(
                "This Buyer Receipt reference already exists for this Company account.",
                code="VEHICLE_SALE_RECEIPT_REFERENCE_DUPLICATE",
            ) from exc
        raise


def _save_sale_cash_event(*, company, branch, actor, account, amount, effective_at,
                          accounting_revision, event_type, description, source_reference, source_field, source):
    event = _event_row(
        tenant=company, branch=branch, event_type=event_type, amount=amount, actor=actor,
        revision=accounting_revision, description=description,
        source_reference=source_reference, effective_at=effective_at,
    )
    delta = amount if event_type != AccountingEvent.EventType.VEHICLE_SALE_REFUND else -amount
    AccountMovement.objects.create(tenant=company, event=event, account=account, delta=delta)
    AccountingSourceLink.objects.create(
        tenant=company, event=event, **{source_field: source}
    )
    return event


def create_sale_receipt(*, actor, company_id, sale_id, key, path, account_id, amount,
                        reference, effective_at=None):
    amount = _money(amount)
    reference = (reference or "").strip()
    effective_at_was_supplied = effective_at is not None
    effective_at = effective_at or timezone.now()
    preview = _preview_scoped_sale(
        actor=actor,
        company_id=company_id,
        sale_id=sale_id,
        action="vehicle.sale.receipt",
        select_related=("branch", "vehicle__purchase"),
    )
    preview_investor_funded = _vehicle_uses_investor_fund(preview.vehicle)
    body = {"sale_id": str(sale_id), "account_id": str(account_id), "amount": format(amount, ".2f"),
            "reference": reference,
            "effective_at": effective_at.isoformat() if effective_at_was_supplied else None}
    modules = [CompanyModuleCode.VEHICLE_MANAGEMENT, CompanyModuleCode.ACCOUNTING]
    if preview_investor_funded:
        modules.append(CompanyModuleCode.INVESTMENT)

    uploaded_state = {}

    def operation(company, _branch, revisions, locked_actor):
        sale = VehicleSale.objects.select_for_update(of=("self",)).filter(tenant=company, pk=sale_id).select_related(
            "branch", "vehicle__purchase", "reversal"
        ).first()
        if sale is None:
            raise NotFound("Vehicle Sale not found.")
        if getattr(sale, "reversal", None) is not None:
            raise DomainConflict("Cannot modify a reversed Vehicle Sale.", code="SALE_ALREADY_REVERSED")
        current_investor_funded = _vehicle_uses_investor_fund(sale.vehicle)
        if current_investor_funded != preview_investor_funded:
            raise DomainConflict("Sale funding changed; reload before recording the Buyer Receipt.", code="SALE_SOURCE_CHANGED")
        require_action(locked_actor, "vehicle.sale.receipt", company=company,
                       branch=sale.branch, resource=sale)
        require_action(locked_actor, "accounting.receipt.create", company=company,
                       branch=sale.branch, resource=sale)
        if not reference or effective_at > timezone.now():
            raise ValidationError({"reference": "A required reference and actual past/equal receipt date are needed."})
        current_price = sale.corrections.order_by("-version", "-id").values_list("sale_price", flat=True).first() or sale.sale_price
        received = sale.receipts.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        refunded = sale.refunds.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        with localcontext() as context:
            context.prec = 80
            outstanding = Decimal(current_price) - Decimal(received) + Decimal(refunded)
        if amount <= 0 or amount > outstanding:
            raise DomainConflict("Buyer Receipt must not exceed the current Sale receivable.", code="SALE_RECEIVABLE_EXCEEDED")
        account = AccountingAccount.objects.select_for_update().filter(tenant=company, pk=account_id, is_active=True).first()
        if account is None:
            raise NotFound("Cash/Bank account not found.")
        receipt = VehicleSaleReceipt.objects.create(
            tenant=company, sale=sale, branch=sale.branch, amount=amount, account=account,
            reference=reference, effective_at=effective_at, actor=locked_actor,
            vehicle_module_revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
            accounting_module_revision=revisions[CompanyModuleCode.ACCOUNTING],
            investment_module_revision=(
                revisions[CompanyModuleCode.INVESTMENT] if current_investor_funded else None
            ),
        )
        event = _save_sale_cash_event(
            company=company, branch=sale.branch, actor=locked_actor, account=account,
            amount=amount, effective_at=effective_at,
            accounting_revision=revisions[CompanyModuleCode.ACCOUNTING],
            event_type=AccountingEvent.EventType.VEHICLE_SALE_RECEIPT,
            description=f"Vehicle Sale receipt: {sale.buyer_name}", source_reference=reference,
            source_field="vehicle_sale_receipt", source=receipt,
        )
        record_event(action="vehicle.sale.receipt", actor=locked_actor, subject=locked_actor,
                     company=company, branch=sale.branch, resource=sale,
                     metadata={"sale_id": str(sale.pk), "receipt_id": str(receipt.pk),
                               "accounting_event_id": str(event.pk), "amount": format(amount, ".2f")})
        auto_recovery = None
        if current_investor_funded:
            from apps.investment.services import auto_post_capital_recovery_for_receipt

            auto_recovery = auto_post_capital_recovery_for_receipt(
                company=company,
                sale=sale,
                receipt=receipt,
                revisions=revisions,
                locked_actor=locked_actor,
            )
        from apps.investment.services import auto_confirm_positive_vehicle_result_for_receipt

        auto_result = auto_confirm_positive_vehicle_result_for_receipt(
            company=company,
            sale=sale,
            receipt=receipt,
            revisions=revisions,
            locked_actor=locked_actor,
        )
        return DomainMutationResult(201, {**_sale_data(sale), "receipt_id": str(receipt.pk),
                                          "accounting_event_id": str(event.pk),
                                          "received_now": format(amount, ".2f"),
                                          "auto_capital_recovery": (
                                              {
                                                  "id": str(auto_recovery.pk),
                                                  "investor_principal": format(auto_recovery.investor_principal, ".2f"),
                                                  "running_capital": format(auto_recovery.running_capital, ".2f"),
                                              }
                                              if auto_recovery is not None
                                              else None
                                          ),
                                          "auto_result_confirmation": (
                                              {
                                                  "id": str(auto_result.pk),
                                                  "version": auto_result.version,
                                                  "result_kind": auto_result.result_kind,
                                                  "result_amount": format(auto_result.result_amount, ".2f"),
                                                  "investor_share_amount": format(auto_result.investor_share_amount, ".2f"),
                                                  "company_share_amount": format(auto_result.company_share_amount, ".2f"),
                                              }
                                              if auto_result is not None
                                              else None
                                          )})

    try:
        return execute_domain_mutation(
            actor=actor, company_id=company_id, method="POST", path=path, key=key, body=body,
            action="vehicle.sale.receipt", module_codes=tuple(modules),
            idempotency_model=VehicleIdempotencyRecord, operation=operation,
            branch_id=preview.branch_id,
        )
    except IntegrityError as exc:
        constraint = getattr(getattr(getattr(exc, "__cause__", None), "diag", None), "constraint_name", None)
        if constraint == "vehicle_sale_receipt_ref_uq":
            raise DomainConflict("This Buyer Receipt reference already exists for this Company account.",
                                 code="VEHICLE_SALE_RECEIPT_REFERENCE_DUPLICATE") from exc
        raise


def create_sale_refund(*, actor, company_id, sale_id, key, path, account_id, amount, effective_at=None,
                       investor_principal_amount=None):
    from apps.investment.models import VehicleCapitalRecovery

    amount = _money(amount)
    effective_at_was_supplied = effective_at is not None
    effective_at = effective_at or timezone.now()
    preview = _preview_scoped_sale(
        actor=actor,
        company_id=company_id,
        sale_id=sale_id,
        action="vehicle.sale.refund",
        select_related=("branch", "vehicle__purchase", "reversal"),
    )
    preview_has_recovery = VehicleCapitalRecovery.objects.filter(
        tenant_id=company_id, sale_id=sale_id, investor_principal__gt=0, reversal__isnull=True,
    ).exists()
    modules = [CompanyModuleCode.VEHICLE_MANAGEMENT, CompanyModuleCode.ACCOUNTING]
    if preview_has_recovery:
        modules.append(CompanyModuleCode.INVESTMENT)
    body = {"sale_id": str(sale_id), "account_id": str(account_id), "amount": format(amount, ".2f"),
            "effective_at": effective_at.isoformat() if effective_at_was_supplied else None}
    if investor_principal_amount is not None:
        investor_principal_amount = _money(investor_principal_amount)
        body["investor_principal_amount"] = format(investor_principal_amount, ".2f")

    uploaded_state = {}

    def operation(company, _branch, revisions, locked_actor):
        sale = VehicleSale.objects.select_for_update(of=("self",)).filter(tenant=company, pk=sale_id).select_related("branch", "vehicle", "reversal").first()
        if sale is None:
            raise NotFound("Vehicle Sale not found.")
        if getattr(sale, "reversal", None) is not None:
            raise DomainConflict("Cannot modify a reversed Vehicle Sale.", code="SALE_ALREADY_REVERSED")
        has_recovery = VehicleCapitalRecovery.objects.filter(
            tenant=company, sale=sale, investor_principal__gt=0, reversal__isnull=True,
        ).exists()
        if has_recovery and CompanyModuleCode.INVESTMENT not in revisions:
            raise DomainConflict("Sale funding state changed; reload before recording the refund.", code="SALE_SOURCE_CHANGED")
        require_action(locked_actor, "vehicle.sale.refund", company=company, branch=sale.branch, resource=sale)
        require_action(locked_actor, "accounting.payment.create", company=company, branch=sale.branch, resource=sale)
        if effective_at > timezone.now():
            raise ValidationError({"effective_at": "An actual Buyer refund cannot be future-dated."})
        received = sale.receipts.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        refunded = sale.refunds.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        current_price = sale.corrections.order_by("-version", "-id").values_list(
            "sale_price", flat=True
        ).first() or sale.sale_price
        with localcontext() as context:
            context.prec = 80
            refund_payable = max(Decimal("0.00"), Decimal(received) - Decimal(refunded) - Decimal(current_price))
        if amount <= 0 or amount > refund_payable:
            raise DomainConflict(
                "Buyer refund cannot exceed the current Sale refund payable.",
                code="SALE_REFUND_EXCEEDS_NET_RECEIVED",
            )
        from apps.investment.fund_position import prepare_principal_refund, record_principal_refund
        principal_plan = prepare_principal_refund(
            company=company, sale=sale, actor=locked_actor,
            refund_amount=amount, principal_amount=investor_principal_amount,
        )
        account = AccountingAccount.objects.select_for_update().filter(tenant=company, pk=account_id, is_active=True).first()
        if account is None:
            raise NotFound("Cash/Bank account not found.")
        refund = VehicleSaleRefund.objects.create(
            tenant=company, sale=sale, branch=sale.branch, amount=amount, account=account,
            effective_at=effective_at, actor=locked_actor,
            vehicle_module_revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
            accounting_module_revision=revisions[CompanyModuleCode.ACCOUNTING],
        )
        record_principal_refund(company=company, refund=refund, actor=locked_actor, plan=principal_plan)
        event = _save_sale_cash_event(
            company=company, branch=sale.branch, actor=locked_actor, account=account,
            amount=amount, effective_at=effective_at,
            accounting_revision=revisions[CompanyModuleCode.ACCOUNTING],
            event_type=AccountingEvent.EventType.VEHICLE_SALE_REFUND,
            description=f"Vehicle Sale refund: {sale.buyer_name}",
            source_reference=f"SALE-REFUND-{refund.pk}",
            source_field="vehicle_sale_refund", source=refund,
        )
        record_event(action="vehicle.sale.refund", actor=locked_actor, subject=locked_actor,
                     company=company, branch=sale.branch, resource=sale,
                     metadata={"sale_id": str(sale.pk), "refund_id": str(refund.pk),
                               "accounting_event_id": str(event.pk), "amount": format(amount, ".2f")})
        return DomainMutationResult(201, {**_sale_data(sale), "refund_id": str(refund.pk),
                                          "accounting_event_id": str(event.pk),
                                          "refunded_now": format(amount, ".2f")})

    return execute_domain_mutation(
        actor=actor, company_id=company_id, method="POST", path=path, key=key, body=body,
        action="vehicle.sale.refund",
        module_codes=tuple(modules),
        idempotency_model=VehicleIdempotencyRecord, operation=operation,
        branch_id=preview.branch_id,
    )


def correct_sale(
    *, actor, company_id, sale_id, key, path, reason,
    sale_price=None, buyer_name=None, buyer_phone=None,
    sold_at=None, is_handed_over=None, handover_at=None,
    discount_amount=None, discount_reason=None,
):
    from apps.investment.models import (
        InvestorExitRequest,
        InvestorExitSettlementClosure,
        VehicleCapitalRecovery,
        VehicleResultConfirmation,
    )

    parsed_price = _money(sale_price) if sale_price is not None else None
    parsed_discount = _money(discount_amount) if discount_amount is not None else None
    if parsed_discount is not None and parsed_discount < 0:
        raise ValidationError({"discount_amount": "Discount cannot be negative."})
    cleaned_discount_reason = discount_reason.strip() if discount_reason is not None else None
    cleaned_buyer_name = buyer_name.strip() if buyer_name is not None else None
    cleaned_buyer_phone = buyer_phone.strip() if buyer_phone is not None else None
    parsed_sold_at = _as_aware_datetime(sold_at) if sold_at is not None else None
    parsed_handover_at = _as_aware_datetime(handover_at) if handover_at is not None else None
    reason = (reason or "").strip()
    preview = _preview_scoped_sale(
        actor=actor,
        company_id=company_id,
        sale_id=sale_id,
        action="vehicle.sale.correct",
        select_related=("branch", "vehicle__purchase", "reversal", "handover_record"),
    )
    modules = [CompanyModuleCode.VEHICLE_MANAGEMENT, CompanyModuleCode.ACCOUNTING]
    if _vehicle_uses_investor_fund(preview.vehicle):
        modules.append(CompanyModuleCode.INVESTMENT)
    body = {"sale_id": str(sale_id), "reason": reason}
    if parsed_price is not None:
        body["sale_price"] = format(parsed_price, ".2f")
    if parsed_discount is not None:
        body["discount_amount"] = format(parsed_discount, ".2f")
    if cleaned_discount_reason is not None:
        body["discount_reason"] = cleaned_discount_reason
    if cleaned_buyer_name is not None:
        body["buyer_name"] = cleaned_buyer_name
    if cleaned_buyer_phone is not None:
        body["buyer_phone"] = cleaned_buyer_phone
    if parsed_sold_at is not None:
        body["sold_at"] = parsed_sold_at.isoformat()
    if is_handed_over is not None:
        body["is_handed_over"] = bool(is_handed_over)
    if parsed_handover_at is not None:
        body["handover_at"] = parsed_handover_at.isoformat()

    uploaded_state = {}

    def operation(company, _branch, revisions, locked_actor):
        sale = (
            VehicleSale.objects.select_for_update(of=("self",))
            .filter(tenant=company, pk=sale_id)
            .select_related("branch", "vehicle", "reversal", "handover_record")
            .prefetch_related("corrections")
            .first()
        )
        if sale is None:
            raise NotFound("Vehicle Sale not found.")
        if getattr(sale, "reversal", None) is not None:
            raise DomainConflict("Cannot modify a reversed Vehicle Sale.", code="SALE_ALREADY_REVERSED")
        vehicle_investor_ids = _vehicle_investor_ids(company=company, vehicle=sale.vehicle)
        recovery_investor_ids = set(
            VehicleCapitalRecovery.objects.filter(
                tenant=company, sale=sale, reversal__isnull=True, investor_id__isnull=False,
            ).values_list("investor_id", flat=True)
        )
        result_investor_ids = set(
            VehicleResultConfirmation.objects.filter(
                tenant=company, sale=sale, investor_id__isnull=False,
            ).values_list("investor_id", flat=True)
        )
        if VehicleInvestorResponsibility.objects.select_for_update().filter(
            tenant=company, vehicle=sale.vehicle, status=VehicleInvestorResponsibility.Status.ENDED,
        ).exists():
            raise DomainConflict(
                "Cannot correct a Sale after Investor responsibility for this Vehicle has ended.",
                code="INVESTOR_RESPONSIBILITY_ENDED",
            )
        check_investor_ids = vehicle_investor_ids | recovery_investor_ids | result_investor_ids
        if check_investor_ids and (
            InvestorExitRequest.objects.filter(
                tenant=company,
                investor_id__in=check_investor_ids,
                status=InvestorExitRequest.Status.SETTLED,
            ).exists()
            or InvestorExitSettlementClosure.objects.filter(
                tenant=company,
                exit_request__investor_id__in=check_investor_ids,
            ).exists()
        ):
            raise DomainConflict(
                "Cannot correct a Sale after an involved Investor has settled Exit.",
                code="INVESTOR_EXIT_SETTLED",
            )
        require_action(locked_actor, "vehicle.sale.correct", company=company, branch=sale.branch, resource=sale)
        if not reason:
            raise ValidationError({"reason": "A Sale correction reason is required."})
        effective = _sale_effective_state(sale)
        prior = effective["correction"]
        old_price = effective["sale_price"]
        target_price = parsed_price if parsed_price is not None else old_price
        if target_price <= 0:
            raise ValidationError({"sale_price": "Sale price must be greater than zero."})
        price_changed = target_price != old_price
        discount_changed = (
            (parsed_discount is not None and parsed_discount != effective["discount_amount"])
            or (cleaned_discount_reason is not None and cleaned_discount_reason != effective["discount_reason"])
        )

        final_buyer_name = cleaned_buyer_name if cleaned_buyer_name is not None else effective["buyer_name"]
        final_buyer_phone = cleaned_buyer_phone if cleaned_buyer_phone is not None else effective["buyer_phone"]
        buyer_changed = (
            final_buyer_name != effective["buyer_name"]
            or final_buyer_phone != effective["buyer_phone"]
        )
        if buyer_changed and (not final_buyer_name or not final_buyer_phone):
            raise ValidationError({"buyer_name": "Buyer name and phone cannot be blank."})

        final_sold_at = parsed_sold_at if parsed_sold_at is not None else effective["sold_at"]
        sold_at_changed = final_sold_at != effective["sold_at"]
        if sold_at_changed:
            if final_sold_at > timezone.now():
                raise ValidationError({"sold_at": "Sale date cannot be in the future."})
            active_purchase = VehiclePurchase.objects.filter(
                tenant=company, vehicle=sale.vehicle, reversal__isnull=True,
            ).prefetch_related("corrections").first()
            if active_purchase is not None:
                eff_purchased_at = _purchase_effective_state(active_purchase)["purchased_at"]
                if eff_purchased_at and final_sold_at < eff_purchased_at:
                    raise DomainConflict(
                        "Sale date cannot be earlier than the effective Purchase date.",
                        code="SALE_SOLD_BEFORE_PURCHASE",
                    )

        has_handover_override = False
        final_handover_bool = None
        final_handover_at = None
        if is_handed_over is not None:
            target_handover = bool(is_handed_over)
            target_handover_dt = (parsed_handover_at or effective["handover_at"] or timezone.now()) if target_handover else None
            if target_handover and target_handover_dt > timezone.now():
                raise ValidationError({"handover_at": "Handover date cannot be in the future."})
            if target_handover and target_handover_dt < final_sold_at:
                raise ValidationError({"handover_at": "Handover date cannot be earlier than Sale date."})
            if target_handover != effective["is_handed_over"] or (
                target_handover and target_handover_dt != effective["handover_at"]
            ):
                has_handover_override = True
                final_handover_bool = target_handover
                final_handover_at = target_handover_dt
        elif parsed_handover_at is not None:
            if not effective["is_handed_over"]:
                raise ValidationError({"handover_at": "Set is_handed_over=true before specifying handover_at."})
            if parsed_handover_at > timezone.now() or parsed_handover_at < final_sold_at:
                raise ValidationError({"handover_at": "Handover date must be on or after Sale date and not in the future."})
            if parsed_handover_at != effective["handover_at"]:
                has_handover_override = True
                final_handover_bool = True
                final_handover_at = parsed_handover_at

        if not (price_changed or discount_changed or buyer_changed or sold_at_changed or has_handover_override):
            raise ValidationError({"sale_price": "Change the Sale price or Sale details before saving."})

        correction = VehicleSaleCorrection.objects.create(
            tenant=company, sale=sale, branch=sale.branch,
            version=(prior.version + 1 if prior else 1), previous_sale_price=old_price,
            sale_price=target_price,
            discount_amount=parsed_discount,
            discount_reason=cleaned_discount_reason,
            has_buyer_override=buyer_changed,
            buyer_name=final_buyer_name if buyer_changed else "",
            buyer_phone=final_buyer_phone if buyer_changed else "",
            has_sold_at_override=sold_at_changed,
            new_sold_at=final_sold_at if sold_at_changed else None,
            has_handover_override=has_handover_override,
            new_is_handed_over=final_handover_bool if has_handover_override else None,
            new_handover_at=final_handover_at if has_handover_override else None,
            reason=reason, effective_at=final_sold_at,
            actor=locked_actor,
            vehicle_module_revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
            accounting_module_revision=revisions[CompanyModuleCode.ACCOUNTING],
        )
        record_event(action="vehicle.sale.correct", actor=locked_actor, subject=locked_actor,
                     company=company, branch=sale.branch, resource=sale,
                     metadata={"sale_id": str(sale.pk), "correction_id": str(correction.pk),
                               "previous_price": format(old_price, ".2f"),
                               "sale_price": format(target_price, ".2f"),
                               "buyer_updated": bool(buyer_changed),
                               "sold_at_updated": bool(sold_at_changed),
                               "handover_updated": bool(has_handover_override)})
        from apps.investment.services import auto_reconfirm_unpaid_positive_result_for_sale_correction

        auto_result = auto_reconfirm_unpaid_positive_result_for_sale_correction(
            company=company,
            sale=sale,
            correction=correction,
            revisions=revisions,
            locked_actor=locked_actor,
        )
        refreshed = VehicleSale.objects.filter(tenant=company, pk=sale.pk).select_related(
            "branch", "vehicle", "reversal", "handover_record",
        ).prefetch_related("corrections", "receipts", "refunds").first()
        response_payload = {
            **_sale_data(refreshed),
            "correction_id": str(correction.pk),
            "correction_version": correction.version,
        }
        if auto_result is not None:
            response_payload["auto_result_confirmation"] = {
                "id": str(auto_result.pk),
                "version": auto_result.version,
                "result_kind": auto_result.result_kind,
                "result_amount": format(auto_result.result_amount, ".2f"),
                "investor_share_amount": format(auto_result.investor_share_amount, ".2f"),
                "company_share_amount": format(auto_result.company_share_amount, ".2f"),
            }
        return DomainMutationResult(201, response_payload)

    return execute_domain_mutation(
        actor=actor, company_id=company_id, method="POST", path=path, key=key, body=body,
        action="vehicle.sale.correct",
        module_codes=tuple(modules),
        idempotency_model=VehicleIdempotencyRecord, operation=operation,
        branch_id=preview.branch_id,
    )


def record_sale_handover(*, actor, company_id, sale_id, key, path, handover_at=None, note=""):
    note = (note or "").strip()
    handover_was_supplied = handover_at is not None
    handover_at = handover_at or timezone.now()
    preview = _preview_scoped_sale(
        actor=actor,
        company_id=company_id,
        sale_id=sale_id,
        action="vehicle.sale.create",
    )
    body = {
        "sale_id": str(sale_id),
        "handover_at": handover_at.isoformat() if handover_was_supplied else None,
        "note": note,
    }

    uploaded_state = {}

    def operation(company, _branch, revisions, locked_actor):
        sale = VehicleSale.objects.select_for_update(of=("self",)).filter(
            tenant=company, pk=sale_id,
        ).select_related(
            "branch", "vehicle", "handover_record", "reversal"
        ).prefetch_related("corrections").first()
        if sale is None:
            raise NotFound("Vehicle Sale not found.")
        if getattr(sale, "reversal", None) is not None:
            raise DomainConflict("Cannot modify a reversed Vehicle Sale.", code="SALE_ALREADY_REVERSED")
        require_action(locked_actor, "vehicle.sale.create", company=company, branch=sale.branch, resource=sale)
        effective = _sale_effective_state(sale)
        if effective["is_handed_over"]:
            raise DomainConflict("This Vehicle Sale is already marked handed over.", code="SALE_ALREADY_HANDED_OVER")
        if handover_at > timezone.now():
            raise ValidationError({"handover_at": "Handover date cannot be in the future."})
        if effective["sold_at"] and handover_at < effective["sold_at"]:
            raise ValidationError({"handover_at": "Handover date cannot be earlier than Sale date."})
        handover = VehicleSaleHandover.objects.create(
            tenant=company,
            sale=sale,
            branch=sale.branch,
            handover_at=handover_at,
            note=note,
            actor=locked_actor,
            vehicle_module_revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
        )
        record_event(
            action="vehicle.sale.handover",
            actor=locked_actor,
            subject=locked_actor,
            company=company,
            branch=sale.branch,
            resource=sale,
            reason=note,
            metadata={
                "sale_id": str(sale.pk),
                "handover_id": str(handover.pk),
                "handover_at": handover_at.isoformat(),
            },
        )
        return DomainMutationResult(201, _sale_data(sale))

    return execute_domain_mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        action="vehicle.sale.create",
        module_codes=(CompanyModuleCode.VEHICLE_MANAGEMENT,),
        idempotency_model=VehicleIdempotencyRecord,
        operation=operation,
        branch_id=preview.branch_id,
    )


def reverse_vehicle_sale(
    *, actor, company_id, sale_id, reason, account_id=None, effective_at=None,
    cancellation_fee=Decimal("0.00"), cancellation_income_category_id=None,
    key, path,
):
    from apps.accounting.services import _event_row
    from apps.investment.fund_position import FundPositionReviewRequired, investor_fund_position
    from apps.investment.models import (
        InvestorExitLossApplication,
        InvestorExitRequest,
        InvestorExitSettlementClosure,
        InvestorProfitFutureAdjustment,
        InvestorProfitLossOffset,
        InvestorProfitOverdraftRefill,
        InvestorVehicleProfitPayment,
        VehicleCapitalRecovery,
        VehicleCapitalRecoveryCreditAllocation,
        VehicleCapitalRecoveryReversal,
        VehicleCapitalRecoveryReview,
        VehiclePrincipalRefundDebit,
        VehicleResultConfirmation,
    )

    reason = (reason or "").strip()
    if len(reason) < 3:
        raise ValidationError({"reason": "A reversal reason of at least 3 characters is required."})
    cancellation_fee = _money(cancellation_fee or Decimal("0.00"))
    if cancellation_fee < 0:
        raise ValidationError({"cancellation_fee": "Cancellation fee cannot be negative."})
    when_supplied = effective_at is not None
    when = effective_at or timezone.now()
    if when > timezone.now():
        raise ValidationError({"effective_at": "Reversal date cannot be future-dated."})

    preview = _preview_scoped_sale(
        actor=actor,
        company_id=company_id,
        sale_id=sale_id,
        action="vehicle.sale.reverse",
        select_related=("branch", "vehicle__purchase", "reversal"),
    )
    preview_received = preview.receipts.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    preview_refunded = preview.refunds.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    preview_net_received = _money(preview_received - preview_refunded)
    preview_has_recovery = VehicleCapitalRecovery.objects.filter(
        tenant_id=company_id, sale_id=sale_id, reversal__isnull=True,
    ).exists()
    preview_has_result = VehicleResultConfirmation.objects.filter(
        tenant_id=company_id, sale_id=sale_id,
    ).exists()
    preview_investor_funded = _vehicle_uses_investor_fund(preview.vehicle)

    modules = [CompanyModuleCode.VEHICLE_MANAGEMENT]
    if preview_net_received > 0 or preview_has_recovery or preview_has_result or cancellation_fee > 0:
        modules.append(CompanyModuleCode.ACCOUNTING)
    if preview_has_recovery or preview_investor_funded or preview_has_result:
        modules.append(CompanyModuleCode.INVESTMENT)

    body = {
        "sale_id": str(sale_id),
        "reason": reason,
        "account_id": str(account_id) if account_id else None,
        "effective_at": when.isoformat() if when_supplied else None,
        "cancellation_fee": format(cancellation_fee, ".2f"),
        "cancellation_income_category_id": (
            str(cancellation_income_category_id) if cancellation_income_category_id else None
        ),
    }

    uploaded_state = {}

    def operation(company, _branch, revisions, locked_actor):
        from uuid import uuid4

        sale = (
            VehicleSale.objects.select_for_update(of=("self",))
            .filter(tenant=company, pk=sale_id)
            .select_related("branch", "vehicle", "reversal")
            .prefetch_related("corrections", "receipts", "refunds")
            .first()
        )
        if sale is None:
            raise NotFound("Vehicle Sale not found.")
        vehicle = Vehicle.objects.select_for_update().filter(tenant=company, pk=sale.vehicle_id).first()
        if getattr(sale, "reversal", None) is not None or vehicle is None or vehicle.confirmed_sale_id != sale.pk:
            raise DomainConflict("This Vehicle Sale has already been reversed.", code="SALE_ALREADY_REVERSED")
        require_action(locked_actor, "vehicle.sale.reverse", company=company, branch=sale.branch, resource=sale)

        sale_state = _sale_effective_state(sale)
        current_price = _money(sale_state["sale_price"])
        received = sale.receipts.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        refunded = sale.refunds.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        net_received = _money(received - refunded)
        if when < sale_state["sold_at"]:
            raise ValidationError({"effective_at": "Reversal date cannot precede the Sale date."})
        if net_received > 0:
            latest_receipt = sale.receipts.order_by("-effective_at", "-id").first()
            if latest_receipt is not None and when < latest_receipt.effective_at:
                raise ValidationError({"effective_at": "Reversal date cannot precede the latest Buyer Receipt."})

        if cancellation_fee > net_received:
            raise ValidationError({
                "cancellation_fee": "Cancellation / forfeiture fee cannot exceed net collected Buyer receipts."
            })
        if cancellation_fee > 0 and not cancellation_income_category_id:
            raise ValidationError({
                "cancellation_income_category_id": "Select a Company Income category for the cancellation fee."
            })
        if cancellation_fee == 0 and cancellation_income_category_id:
            raise ValidationError({
                "cancellation_income_category_id": "An Income category applies only when cancellation fee is positive."
            })
        refund_amount = _money_diff(net_received, cancellation_fee)

        active_recoveries = list(
            VehicleCapitalRecovery.objects.select_for_update(of=("self",))
            .filter(tenant=company, sale=sale, reversal__isnull=True)
            .select_related("investor")
            .order_by("created_at", "id")
        )
        has_recovery = bool(active_recoveries)
        has_result = VehicleResultConfirmation.objects.select_for_update().filter(
            tenant=company, sale=sale,
        ).exists()
        investor_funded = _vehicle_uses_investor_fund(vehicle)
        if (
            (net_received > 0 or has_recovery or has_result or cancellation_fee > 0)
            and CompanyModuleCode.ACCOUNTING not in revisions
        ) or (
            (has_recovery or investor_funded or has_result)
            and CompanyModuleCode.INVESTMENT not in revisions
        ):
            raise DomainConflict("Sale funding or payment state changed; reload before reversing the Sale.", code="SALE_SOURCE_CHANGED")

        if InvestorVehicleProfitPayment.objects.filter(tenant=company, result_confirmation__sale=sale).exists():
            raise DomainConflict(
                "Cannot reverse a Sale after Investor Profit has been paid.",
                code="SALE_REVERSAL_BLOCKED_PROFIT_PAID",
            )
        if InvestorProfitOverdraftRefill.objects.filter(tenant=company, sale=sale).exists():
            raise DomainConflict(
                "Cannot reverse a Sale after Investor Profit has refilled Fund overdraft.",
                code="SALE_REVERSAL_BLOCKED_PROFIT_PAID",
            )
        if InvestorProfitFutureAdjustment.objects.filter(tenant=company, profit_result__sale=sale).exists():
            raise DomainConflict(
                "Cannot reverse a Sale after a future Profit adjustment has been applied.",
                code="SALE_REVERSAL_BLOCKED_PROFIT_PAID",
            )
        if InvestorProfitLossOffset.objects.filter(
            Q(profit_result__sale=sale) | Q(loss_result__sale=sale),
            tenant=company,
            reversal__isnull=True,
        ).exists() or InvestorExitLossApplication.objects.filter(
            tenant=company, loss_result__sale=sale,
        ).exists():
            raise DomainConflict(
                "Cannot reverse a Sale after an active Profit/Loss offset or Exit Loss application has been recorded.",
                code="SALE_REVERSAL_BLOCKED_LOSS_OFFSET",
            )
        if VehiclePrincipalRefundDebit.objects.filter(
            Q(refund__sale=sale) | Q(recovery_allocation__recovery__sale=sale),
            tenant=company,
        ).exists():
            raise DomainConflict(
                "Cannot reverse a Sale after a Buyer principal refund debit.",
                code="SALE_REVERSAL_BLOCKED_PRINCIPAL_REFUND",
            )
        if VehicleCapitalRecoveryReview.objects.filter(
            tenant=company, recovery__sale=sale, recovery__reversal__isnull=True,
        ).exists():
            raise DomainConflict(
                "Cannot reverse a Sale with active manual Capital Recovery reviews.",
                code="SALE_REVERSAL_BLOCKED_RECOVERY_REVIEW",
            )

        check_investor_ids = set()
        purchase = VehiclePurchase.objects.filter(tenant=company, vehicle=vehicle, reversal__isnull=True).prefetch_related("corrections").first()
        if purchase is not None:
            purch_inv = _purchase_effective_state(purchase)["investor_id"]
            if purch_inv is not None:
                check_investor_ids.add(purch_inv)
        for exp in VehicleExpense.objects.filter(tenant=company, vehicle=vehicle, reversal__isnull=True).prefetch_related("corrections"):
            exp_inv = _expense_effective_state(exp)["investor_id"]
            if exp_inv is not None:
                check_investor_ids.add(exp_inv)
        for rec in active_recoveries:
            if rec.investor_id is not None:
                check_investor_ids.add(rec.investor_id)

        if check_investor_ids:
            active_or_settled_exit = (
                InvestorExitRequest.objects.filter(
                    tenant=company,
                    investor_id__in=check_investor_ids,
                    status__in=(
                        InvestorExitRequest.Status.REQUESTED,
                        InvestorExitRequest.Status.CANCELLATION_PENDING,
                        InvestorExitRequest.Status.SETTLED,
                    ),
                ).exists()
                or InvestorExitSettlementClosure.objects.filter(
                    tenant=company, exit_request__investor_id__in=check_investor_ids,
                ).exists()
            )
            if active_or_settled_exit:
                raise DomainConflict(
                    "Cannot reverse a Sale while an involved Investor has an open or settled Exit.",
                    code="INVESTOR_EXIT_ACTIVE_OR_SETTLED",
                )

        reversed_company_share_event_ids = []
        if has_result:
            open_share_events = list(
                AccountingEvent.objects.filter(
                    tenant=company,
                    event_type__in=(
                        AccountingEvent.EventType.VEHICLE_COMPANY_SHARE,
                        AccountingEvent.EventType.VEHICLE_COMPANY_LOSS,
                    ),
                    effect_sign=1,
                    reversal_of__isnull=True,
                    source_link__vehicle_result_confirmation__sale=sale,
                )
                .annotate(_has_reversal=Exists(AccountingEvent.objects.filter(reversal_of_id=OuterRef("pk"))))
                .filter(_has_reversal=False)
                .select_related("branch")
                .order_by("effective_at", "id")
            )
            for prior in open_share_events:
                rev_ev = _event_row(
                    tenant=company,
                    branch=prior.branch,
                    event_type=prior.event_type,
                    amount=prior.amount,
                    actor=locked_actor,
                    revision=revisions[CompanyModuleCode.ACCOUNTING],
                    description=prior.description,
                    source_reference=prior.source_reference,
                    effective_at=prior.effective_at,
                    effect_sign=-1,
                    reversal_of=prior,
                    correction_reason=f"Auto-reversed for Vehicle Sale reversal: {reason}",
                )
                reversed_company_share_event_ids.append(str(rev_ev.pk))

        reversed_recovery_ids = []
        if active_recoveries:
            require_action(
                locked_actor, "investment.capital.recovery.reverse",
                company=company, branch=sale.branch, resource=sale,
            )
            allocs = list(
                VehicleCapitalRecoveryCreditAllocation.objects.select_for_update(of=("self",))
                .filter(tenant=company, recovery__in=active_recoveries)
                .select_related("recovery")
            )
            involved_inv_ids = {alloc.recovery.investor_id for alloc in allocs if alloc.recovery.investor_id is not None}
            for inv_id in involved_inv_ids:
                inv = Investor.objects.select_for_update().get(tenant=company, pk=inv_id)
                try:
                    investor_fund_position(
                        company=company, investor=inv, exclude_sale_ids=(sale.pk,),
                    )
                except FundPositionReviewRequired as exc:
                    raise DomainConflict(str(exc), code="RECOVERY_REFUND_REVIEW_REQUIRED") from exc

            for rec in active_recoveries:
                cap_reversal = VehicleCapitalRecoveryReversal.objects.create(
                    tenant=company,
                    recovery=rec,
                    sale=sale,
                    reason=f"Auto-reversed for Vehicle Sale reversal: {reason}",
                    actor=locked_actor,
                    investment_revision=revisions[CompanyModuleCode.INVESTMENT],
                    vehicle_revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
                    accounting_revision=revisions[CompanyModuleCode.ACCOUNTING],
                )
                reversed_recovery_ids.append(str(cap_reversal.pk))
                record_event(
                    action="investment.capital.recovery.reverse",
                    actor=locked_actor,
                    subject=locked_actor,
                    company=company,
                    branch=sale.branch,
                    resource=rec,
                    reason=reason,
                    metadata={
                        "sale_id": str(sale.pk),
                        "recovery_id": str(rec.pk),
                        "recovery_reversal_id": str(cap_reversal.pk),
                    },
                )

        forfeiture_category = None
        forfeiture_income_event = None
        sale_reversal_id = uuid4()
        if cancellation_fee > 0:
            require_action(
                locked_actor, "accounting.income.create",
                company=company, branch=sale.branch, resource=sale,
            )
            forfeiture_category = AccountingCategory.objects.filter(
                tenant=company, pk=cancellation_income_category_id,
                kind=AccountingCategory.Kind.INCOME, is_active=True,
            ).first()
            if forfeiture_category is None:
                raise NotFound("Active Company Income category not found.")
            forfeiture_income_event = _event_row(
                tenant=company,
                branch=sale.branch,
                event_type=AccountingEvent.EventType.INCOME,
                amount=cancellation_fee,
                actor=locked_actor,
                revision=revisions[CompanyModuleCode.ACCOUNTING],
                category=forfeiture_category,
                description=f"Sale cancellation / forfeiture fee: {sale_state['buyer_name']} ({reason})",
                source_reference=f"SALE-FORFEIT-{sale_reversal_id}",
                effective_at=when,
            )

        refund_row = None
        refund_event = None
        account = None
        if refund_amount > 0:
            require_action(locked_actor, "vehicle.sale.refund", company=company, branch=sale.branch, resource=sale)
            require_action(locked_actor, "accounting.payment.create", company=company, branch=sale.branch, resource=sale)
            if not account_id:
                raise ValidationError({"account_id": "Select a Cash/Bank account to refund Buyer payments."})
            account = AccountingAccount.objects.select_for_update().filter(
                tenant=company, pk=account_id, is_active=True
            ).first()
            if account is None:
                raise NotFound("Cash/Bank account not found.")

        sale_reversal = VehicleSaleReversal.objects.create(
            id=sale_reversal_id,
            tenant=company,
            sale=sale,
            branch=sale.branch,
            reversed_sale_price=current_price,
            reversed_received_amount=net_received,
            cancellation_fee=cancellation_fee,
            cancellation_income_category=forfeiture_category,
            cancellation_income_event=forfeiture_income_event,
            reason=reason,
            effective_at=when,
            actor=locked_actor,
            vehicle_module_revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
            accounting_module_revision=revisions.get(CompanyModuleCode.ACCOUNTING),
            investment_module_revision=revisions.get(CompanyModuleCode.INVESTMENT),
        )

        if refund_amount > 0:
            refund_row = VehicleSaleRefund.objects.create(
                tenant=company,
                sale=sale,
                sale_reversal=sale_reversal,
                branch=sale.branch,
                amount=refund_amount,
                account=account,
                effective_at=when,
                actor=locked_actor,
                vehicle_module_revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
                accounting_module_revision=revisions[CompanyModuleCode.ACCOUNTING],
            )
            refund_event = _save_sale_cash_event(
                company=company,
                branch=sale.branch,
                actor=locked_actor,
                account=account,
                amount=refund_amount,
                effective_at=when,
                accounting_revision=revisions[CompanyModuleCode.ACCOUNTING],
                event_type=AccountingEvent.EventType.VEHICLE_SALE_REFUND,
                description=f"Vehicle Sale reversal refund: {sale_state['buyer_name']}",
                source_reference=f"SALE-REV-{refund_row.pk}",
                source_field="vehicle_sale_refund",
                source=refund_row,
            )
            record_event(
                action="vehicle.sale.refund",
                actor=locked_actor,
                subject=locked_actor,
                company=company,
                branch=sale.branch,
                resource=sale,
                reason=reason,
                metadata={
                    "sale_id": str(sale.pk),
                    "refund_id": str(refund_row.pk),
                    "accounting_event_id": str(refund_event.pk),
                    "amount": format(refund_amount, ".2f"),
                    "sale_reversal_id": str(sale_reversal.pk),
                },
            )

        vehicle.confirmed_sale = None
        vehicle.updated_by = locked_actor
        vehicle.save(update_fields=("confirmed_sale", "updated_by", "updated_at"))

        ended_resp = (
            VehicleInvestorResponsibility.objects.select_for_update()
            .filter(tenant=company, vehicle=vehicle, status=VehicleInvestorResponsibility.Status.ENDED)
            .first()
        )
        if ended_resp is not None and _vehicle_investor_ids(company=company, vehicle=vehicle):
            ended_resp._allow_supersede_from_ended = True
            ended_resp.status = VehicleInvestorResponsibility.Status.SUPERSEDED
            ended_resp.save(update_fields=("status", "updated_at"))
            _ensure_vehicle_investor_responsibility(
                company=company,
                vehicle=vehicle,
                investor=ended_resp.investor,
                actor=locked_actor,
                revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
                started_at=when,
            )

        record_event(
            action="vehicle.sale.reverse",
            actor=locked_actor,
            subject=locked_actor,
            company=company,
            branch=sale.branch,
            resource=sale,
            reason=reason,
            metadata={
                "sale_id": str(sale.pk),
                "vehicle_id": str(vehicle.pk),
                "sale_reversal_id": str(sale_reversal.pk),
                "reversed_sale_price": format(current_price, ".2f"),
                "reversed_received_amount": format(net_received, ".2f"),
                "cancellation_fee": format(cancellation_fee, ".2f"),
                "refund_amount": format(refund_amount, ".2f"),
                "cancellation_income_event_id": (
                    str(forfeiture_income_event.pk) if forfeiture_income_event else None
                ),
                "refund_id": str(refund_row.pk) if refund_row else None,
                "accounting_event_id": str(refund_event.pk) if refund_event else None,
            },
        )
        return DomainMutationResult(
            201,
            {
                **_vehicle_data(vehicle),
                "reversed_sale_id": str(sale.pk),
                "sale_reversal_id": str(sale_reversal.pk),
                "reversed_sale_price": format(current_price, ".2f"),
                "reversed_received_amount": format(net_received, ".2f"),
                "cancellation_fee": format(cancellation_fee, ".2f"),
                "refund_amount": format(refund_amount, ".2f"),
                "cancellation_income_event_id": (
                    str(forfeiture_income_event.pk) if forfeiture_income_event else None
                ),
                "refund_id": str(refund_row.pk) if refund_row else None,
                "accounting_event_id": str(refund_event.pk) if refund_event else None,
                "reversed_recovery_ids": reversed_recovery_ids,
                "reversed_company_share_accounting_event_ids": reversed_company_share_event_ids,
            },
        )

    return execute_domain_mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        action="vehicle.sale.reverse",
        module_codes=tuple(modules),
        idempotency_model=VehicleIdempotencyRecord,
        operation=operation,
        branch_id=preview.branch_id,
    )


def end_vehicle_investor_responsibility(*, actor, company_id, vehicle_id, reason, key, path):
    """Explicitly transition Vehicle Investor responsibility from ACTIVE to ENDED."""
    from apps.garage.models import GarageJob

    reason = (reason or "").strip()
    if len(reason) < 3:
        raise ValidationError({"reason": "A reason of at least 3 characters is required."})
    preview = _preview_scoped_vehicle(
        actor=actor,
        company_id=company_id,
        vehicle_id=vehicle_id,
        action="investment.vehicle_result.confirm",
    )
    body = {"vehicle_id": str(vehicle_id), "reason": reason}

    uploaded_state = {}

    def operation(company, _branch, revisions, locked_actor):
        vehicle = Vehicle.objects.select_for_update().filter(
            tenant=company, pk=vehicle_id, is_active=True,
        ).select_related("current_branch").first()
        if vehicle is None:
            raise NotFound("Vehicle not found.")
        require_action(
            locked_actor,
            "investment.vehicle_result.confirm",
            company=company,
            branch=vehicle.current_branch,
            resource=vehicle,
        )
        existing_investors = _vehicle_investor_ids(company=company, vehicle=vehicle)
        if not existing_investors:
            raise DomainConflict(
                "This Vehicle has no Investor responsibility to end.",
                code="INVESTOR_RESPONSIBILITY_NOT_FOUND",
            )
        resp = (
            VehicleInvestorResponsibility.objects.select_for_update()
            .filter(tenant=company, vehicle=vehicle)
            .exclude(status=VehicleInvestorResponsibility.Status.SUPERSEDED)
            .first()
        )
        if resp is not None and resp.status == VehicleInvestorResponsibility.Status.ENDED:
            raise DomainConflict(
                "Investor responsibility for this Vehicle has already ended.",
                code="INVESTOR_RESPONSIBILITY_ALREADY_ENDED",
            )
        if GarageJob.objects.filter(
            tenant=company,
            vehicle=vehicle,
            context=GarageJob.Context.STOCK,
            status=GarageJob.Status.OPEN,
        ).exists():
            raise DomainConflict(
                "Complete open Stock Garage Jobs before ending Investor responsibility.",
                code="GARAGE_STOCK_JOB_OPEN",
            )
        position = get_vehicle_financial_position(
            actor=locked_actor, company_id=company.pk, vehicle_id=vehicle.pk,
        )
        confirmed = position.get("confirmed_result")
        buyer_receivable = Decimal(position.get("buyer_receivable") or "0.00")
        buyer_refund = Decimal(position.get("buyer_refund_payable") or "0.00")
        investor_fund_cost = Decimal(position.get("investor_fund_cost") or "0.00")
        recovery_complete = bool((position.get("capital_recovery") or {}).get("is_complete"))
        if (
            not position.get("sale_id")
            or buyer_receivable != Decimal("0.00")
            or buyer_refund != Decimal("0.00")
            or not confirmed
            or not confirmed.get("is_current")
            or (
                confirmed.get("result_kind") != "LOSS"
                and investor_fund_cost > Decimal("0.00")
                and not recovery_complete
            )
        ):
            raise DomainConflict(
                "Settle Sale, Buyer balances, Vehicle confirmation, and capital recovery before ending Investor responsibility.",
                code="INVESTOR_RESPONSIBILITY_NOT_SETTLED",
            )
        now = timezone.now()
        if resp is None:
            investor = Investor.objects.filter(tenant=company, pk=next(iter(existing_investors))).first()
            purchase = VehiclePurchase.objects.filter(tenant=company, vehicle=vehicle, reversal__isnull=True).first()
            resp = VehicleInvestorResponsibility.objects.create(
                tenant=company,
                vehicle=vehicle,
                investor=investor,
                status=VehicleInvestorResponsibility.Status.ENDED,
                started_at=purchase.purchased_at if purchase else vehicle.created_at,
                started_by=purchase.actor if purchase else vehicle.created_by,
                ended_at=now,
                ended_by=locked_actor,
                end_reason=reason,
                vehicle_module_revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
                end_module_revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
            )
        else:
            resp.status = VehicleInvestorResponsibility.Status.ENDED
            resp.ended_at = now
            resp.ended_by = locked_actor
            resp.end_reason = reason
            resp.end_module_revision = revisions[CompanyModuleCode.VEHICLE_MANAGEMENT]
            resp.save()
        record_event(
            action="vehicle.investor_responsibility.end",
            actor=locked_actor,
            subject=locked_actor,
            company=company,
            branch=vehicle.current_branch,
            resource=vehicle,
            reason=reason,
            metadata={
                "vehicle_id": str(vehicle.pk),
                "investor_id": str(resp.investor_id),
                "responsibility_id": str(resp.pk),
                "ended_at": now.isoformat(),
            },
        )
        return DomainMutationResult(
            200,
            _vehicle_investor_responsibility_data(company=company, vehicle=vehicle),
        )

    return execute_domain_mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        action="investment.vehicle_result.confirm",
        module_codes=(CompanyModuleCode.VEHICLE_MANAGEMENT,),
        idempotency_model=VehicleIdempotencyRecord,
        operation=operation,
        branch_id=preview.current_branch_id,
    )


def reverse_vehicle_purchase(
    *, actor, company_id, purchase_id, reason, key, path,
    account_id=None, effective_at=None, deactivate_vehicle=True,
):
    """Reverse an unsold, expense-free mistaken Vehicle Purchase and optionally deactivate the Vehicle."""
    from apps.garage.models import GarageJob
    from apps.investment.models import InvestorExitRequest, InvestorExitSettlementClosure

    reason = (reason or "").strip()
    if len(reason) < 3:
        raise ValidationError({"reason": "A reversal reason of at least 3 characters is required."})
    parsed_when = _as_aware_datetime(effective_at)
    preview = _preview_scoped_purchase(
        actor=actor,
        company_id=company_id,
        purchase_id=purchase_id,
        action="vehicle.purchase.reverse",
        select_related=("branch", "investor", "reversal"),
        prefetch_related=("corrections",),
    )
    eff_preview = _purchase_effective_state(preview)
    has_inv_preview = eff_preview["investor_id"] is not None or eff_preview["investor_fund_amount"] > 0
    modules = [CompanyModuleCode.VEHICLE_MANAGEMENT, CompanyModuleCode.ACCOUNTING]
    if has_inv_preview:
        modules.append(CompanyModuleCode.INVESTMENT)
    body = {
        "purchase_id": str(purchase_id),
        "reason": reason,
        "account_id": str(account_id) if account_id else None,
        "effective_at": parsed_when.isoformat() if parsed_when else None,
        "deactivate_vehicle": bool(deactivate_vehicle),
    }

    uploaded_state = {}

    def operation(company, _branch, revisions, locked_actor):
        purchase = (
            VehiclePurchase.objects.select_for_update(of=("self",))
            .filter(tenant=company, pk=purchase_id)
            .select_related("branch", "vehicle", "investor", "reversal")
            .prefetch_related("corrections", "corrections__investor")
            .first()
        )
        if purchase is None:
            raise NotFound("Vehicle Purchase not found.")
        if _purchase_reversal(purchase) is not None:
            raise DomainConflict("This Vehicle Purchase has already been reversed.", code="PURCHASE_ALREADY_REVERSED")
        require_action(
            locked_actor, "vehicle.purchase.reverse", company=company,
            branch=purchase.branch, resource=purchase,
        )
        vehicle = Vehicle.objects.select_for_update().filter(tenant=company, pk=purchase.vehicle_id).first()
        if VehicleSale.objects.filter(tenant=company, vehicle=vehicle, reversal__isnull=True).exists():
            raise DomainConflict("Reverse the active Vehicle Sale before reversing its Purchase.", code="PURCHASE_HAS_ACTIVE_SALE")
        if VehicleExpense.objects.filter(tenant=company, vehicle=vehicle, reversal__isnull=True).exists():
            raise DomainConflict("Reverse or return active Vehicle Expenses before reversing the Purchase.", code="PURCHASE_HAS_ACTIVE_EXPENSES")
        if GarageJob.objects.filter(tenant=company, vehicle=vehicle, status=GarageJob.Status.OPEN).exists():
            raise DomainConflict("Complete or cancel open Garage Jobs before reversing the Purchase.", code="VEHICLE_OPEN_GARAGE_JOBS")

        state = _purchase_effective_state(purchase)
        rev_cost = Decimal(state["purchase_cost"])
        rev_fund = Decimal(state["investor_fund_amount"])
        eff_investor = state["investor"]
        eff_investor_id = state["investor_id"]
        has_investor = eff_investor_id is not None or rev_fund > 0
        if has_investor and CompanyModuleCode.INVESTMENT not in revisions:
            raise DomainConflict("Purchase funding changed; reload before reversing.", code="PURCHASE_SOURCE_CHANGED")
        if eff_investor_id is not None and (
            InvestorExitRequest.objects.filter(
                tenant=company,
                investor_id=eff_investor_id,
                status__in=(InvestorExitRequest.Status.REQUESTED, InvestorExitRequest.Status.CANCELLATION_PENDING, InvestorExitRequest.Status.SETTLED),
            ).exists()
            or InvestorExitSettlementClosure.objects.filter(
                tenant=company, exit_request__investor_id=eff_investor_id,
            ).exists()
        ):
            raise DomainConflict(
                "Purchase reversal is blocked while the involved Investor has an active or settled Exit.",
                code="INVESTOR_EXIT_OPEN",
            )

        paid = purchase.payments.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        refunded = purchase.refunds.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        net_paid = _money_diff(paid, refunded)
        when = parsed_when or timezone.now()
        if when > timezone.now() or when < state["purchased_at"]:
            raise ValidationError({"effective_at": "Purchase reversal timestamp must be between purchase date and now."})

        account = None
        if net_paid > 0:
            if not account_id:
                raise ValidationError({"account_id": "Select the Cash/Bank account receiving the Seller refund."})
            require_action(
                locked_actor, "accounting.receipt.create", company=company,
                branch=purchase.branch, resource=purchase,
            )
            account = AccountingAccount.objects.select_for_update().filter(
                tenant=company, pk=account_id, is_active=True,
            ).first()
            if account is None:
                raise NotFound("Cash/Bank account not found.")

        investment_revision = revisions.get(CompanyModuleCode.INVESTMENT) if has_investor else None
        reversal = VehiclePurchaseReversal.objects.create(
            tenant=company,
            purchase=purchase,
            vehicle=vehicle,
            branch=purchase.branch,
            reversed_purchase_cost=rev_cost,
            reversed_paid_amount=net_paid,
            reason=reason,
            effective_at=when,
            actor=locked_actor,
            vehicle_module_revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
            accounting_module_revision=revisions[CompanyModuleCode.ACCOUNTING],
            investment_module_revision=investment_revision,
        )
        if rev_fund > 0 and eff_investor is not None:
            credits = list(
                with_fund_credit_available(with_effective_fund_credit_state(
                    exclude_reversed_fund_credits(
                        InvestorFundCredit.objects.select_for_update().filter(tenant=company)
                    )
                ))
                .filter(current_investor_id=eff_investor.pk)
                .order_by("effective_effective_at", "id")
            )
            _release_source_fund_credits(
                company=company,
                credits=credits,
                amount=rev_fund,
                purchase=purchase,
                purchase_reversal=reversal,
                actor=locked_actor,
                investment_revision=investment_revision,
                effective_at=when,
                reason=reason,
            )
        existing_resp = (
            VehicleInvestorResponsibility.objects.select_for_update()
            .filter(tenant=company, vehicle=vehicle)
            .exclude(status=VehicleInvestorResponsibility.Status.SUPERSEDED)
            .first()
        )
        if existing_resp is not None and existing_resp.status == VehicleInvestorResponsibility.Status.ACTIVE:
            existing_resp.status = VehicleInvestorResponsibility.Status.SUPERSEDED
            existing_resp.ended_at = when
            existing_resp.ended_by = locked_actor
            existing_resp.end_reason = reason
            existing_resp.end_module_revision = revisions[CompanyModuleCode.VEHICLE_MANAGEMENT]
            existing_resp.save()

        refund_row = None
        refund_event = None
        if net_paid > 0:
            refund_row = VehiclePurchaseRefund.objects.create(
                tenant=company,
                purchase=purchase,
                purchase_reversal=reversal,
                branch=purchase.branch,
                amount=net_paid,
                account=account,
                effective_at=when,
                actor=locked_actor,
                accounting_module_revision=revisions[CompanyModuleCode.ACCOUNTING],
                vehicle_module_revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
            )
            refund_event = _event_row(
                tenant=company,
                branch=purchase.branch,
                event_type=AccountingEvent.EventType.PURCHASE_REFUND_IN,
                amount=net_paid,
                actor=locked_actor,
                revision=revisions[CompanyModuleCode.ACCOUNTING],
                description=f"Vehicle Purchase reversal refund: {state['seller_name']}",
                source_reference=f"PURCHASE-REV-{refund_row.pk}",
                effective_at=when,
            )
            AccountMovement.objects.create(
                tenant=company, event=refund_event, account=account, delta=net_paid,
            )
            AccountingSourceLink.objects.create(
                tenant=company, event=refund_event, vehicle_purchase_refund=refund_row,
            )

        deactivated = False
        if deactivate_vehicle and vehicle.is_active:
            vehicle.is_active = False
            vehicle.updated_by = locked_actor
            vehicle.save(update_fields=("is_active", "updated_by", "updated_at"))
            deactivated = True

        record_event(
            action="vehicle.purchase.reverse",
            actor=locked_actor,
            subject=locked_actor,
            company=company,
            branch=purchase.branch,
            resource=reversal,
            reason=reason,
            metadata={
                "purchase_id": str(purchase.pk),
                "vehicle_id": str(vehicle.pk),
                "reversal_id": str(reversal.pk),
                "reversed_purchase_cost": format(rev_cost, ".2f"),
                "reversed_paid_amount": format(net_paid, ".2f"),
                "deactivated_vehicle": deactivated,
                "accounting_event_id": str(refund_event.pk) if refund_event else None,
            },
        )
        return DomainMutationResult(
            201,
            {
                **_purchase_data(purchase),
                "reversal_id": str(reversal.pk),
                "vehicle_deactivated": deactivated,
                "accounting_event_id": str(refund_event.pk) if refund_event else None,
            },
        )

    return execute_domain_mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        action="vehicle.purchase.reverse",
        module_codes=tuple(modules),
        idempotency_model=VehicleIdempotencyRecord,
        operation=operation,
        branch_id=preview.branch_id,
    )


def attach_purchase_share_agreement(
    *, actor, company_id, purchase_id, agreement_id, reason, key, path,
):
    """Attach an active InvestorProfitShareAgreement snapshot to a Purchase missing a snapshot."""
    reason = (reason or "").strip()
    if len(reason) < 3:
        raise ValidationError({"reason": "A reason of at least 3 characters is required."})
    preview = _preview_scoped_purchase(
        actor=actor,
        company_id=company_id,
        purchase_id=purchase_id,
        action="vehicle.purchase.agreement.attach",
        select_related=("branch", "investor", "reversal"),
        prefetch_related=("corrections",),
    )
    body = {
        "purchase_id": str(purchase_id),
        "agreement_id": str(agreement_id),
        "reason": reason,
    }

    uploaded_state = {}

    def operation(company, _branch, revisions, locked_actor):
        purchase = (
            VehiclePurchase.objects.select_for_update(of=("self",))
            .filter(tenant=company, pk=purchase_id)
            .select_related("branch", "vehicle", "investor", "reversal")
            .prefetch_related("corrections", "corrections__investor", "corrections__investor_share_agreement")
            .first()
        )
        if purchase is None:
            raise NotFound("Vehicle Purchase not found.")
        if _purchase_reversal(purchase) is not None:
            raise DomainConflict("Cannot modify a reversed Vehicle Purchase.", code="PURCHASE_ALREADY_REVERSED")
        require_action(locked_actor, "vehicle.purchase.agreement.attach", company=company)
        effective = _purchase_effective_state(purchase)
        eff_investor = effective["investor"]
        if eff_investor is None:
            raise DomainConflict("Assign an Investor to this Purchase before attaching a share agreement.", code="INVESTOR_NOT_ASSIGNED")
        agreement = InvestorProfitShareAgreement.objects.filter(
            tenant=company, pk=agreement_id, investor=eff_investor,
        ).first()
        if agreement is None:
            raise NotFound("Investor Profit Share Agreement not found for this Investor.")
        if effective["investor_share_agreement_id"] == agreement.pk:
            return DomainMutationResult(200, _purchase_data(purchase))

        reconciliation = _prepare_post_recovery_expense_mutation(
            company=company,
            vehicle=purchase.vehicle,
            revisions=revisions,
            locked_actor=locked_actor,
            reason=reason,
            involved_investor_ids=(eff_investor.pk,),
        )
        is_post_recovery = bool(reconciliation["had_recovery"] or reconciliation["had_confirmation"]) or True
        prior = effective["correction"]
        correction = VehiclePurchaseCorrection.objects.create(
            tenant=company,
            purchase=purchase,
            branch=purchase.branch,
            version=(prior.version + 1 if prior else 1),
            previous_purchase_cost=effective["purchase_cost"],
            purchase_cost=effective["purchase_cost"],
            previous_investor_fund_amount=effective["investor_fund_amount"],
            investor_fund_amount=effective["investor_fund_amount"],
            previous_running_capital_amount=effective["running_capital_amount"],
            running_capital_amount=effective["running_capital_amount"],
            investor=eff_investor,
            has_investor_override=True,
            investor_share_agreement=agreement,
            investor_share_percentage_snapshot=agreement.share_percentage,
            is_post_recovery_reconciled=is_post_recovery,
            reason=reason,
            effective_at=effective["purchased_at"],
            actor=locked_actor,
            vehicle_module_revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
            investment_module_revision=revisions[CompanyModuleCode.INVESTMENT],
            accounting_module_revision=revisions[CompanyModuleCode.ACCOUNTING],
        )
        _ensure_vehicle_investor_responsibility(
            company=company,
            vehicle=purchase.vehicle,
            investor=eff_investor,
            actor=locked_actor,
            revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
            started_at=effective["purchased_at"],
        )
        _reconcile_post_recovery_vehicle_state(
            company=company,
            vehicle=purchase.vehicle,
            reconciliation=reconciliation,
            revisions=revisions,
            locked_actor=locked_actor,
            reason=reason,
        )
        record_event(
            action="vehicle.purchase.agreement.attach",
            actor=locked_actor,
            subject=locked_actor,
            company=company,
            branch=purchase.branch,
            resource=purchase,
            reason=reason,
            metadata={
                "purchase_id": str(purchase.pk),
                "correction_id": str(correction.pk),
                "investor_id": str(eff_investor.pk),
                "agreement_id": str(agreement.pk),
                "share_percentage": format(agreement.share_percentage, ".4f"),
            },
        )
        refreshed = (
            VehiclePurchase.objects.filter(tenant=company, pk=purchase.pk)
            .select_related("branch", "vehicle", "investor", "reversal")
            .prefetch_related("corrections", "corrections__investor", "corrections__investor_share_agreement")
            .first()
        )
        return DomainMutationResult(201, _purchase_data(refreshed))

    return execute_domain_mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        action="vehicle.purchase.agreement.attach",
        module_codes=(
            CompanyModuleCode.VEHICLE_MANAGEMENT,
            CompanyModuleCode.INVESTMENT,
            CompanyModuleCode.ACCOUNTING,
        ),
        idempotency_model=VehicleIdempotencyRecord,
        operation=operation,
        branch_id=preview.branch_id,
    )


def reassign_vehicle_investor(
    *, actor, company_id, vehicle_id, target_investor_id=None, reason, key, path,
):
    """Atomically switch Purchase + active Expenses + InvestorResponsibility together to a new Investor or Company-only."""
    from apps.garage.models import GarageJob
    from apps.investment.models import (
        InvestorExitRequest,
        InvestorExitSettlementClosure,
        VehicleCapitalRecovery,
        VehicleResultConfirmation,
    )
    from apps.investment.services import assert_investor_accepts_new_funding

    reason = (reason or "").strip()
    if len(reason) < 3:
        raise ValidationError({"reason": "A reason of at least 3 characters is required."})
    preview = _preview_scoped_vehicle(
        actor=actor,
        company_id=company_id,
        vehicle_id=vehicle_id,
        action="vehicle.investor.reassign",
        select_related=("current_branch",),
    )
    body = {
        "vehicle_id": str(vehicle_id),
        "target_investor_id": str(target_investor_id) if target_investor_id else None,
        "reason": reason,
    }

    uploaded_state = {}

    def operation(company, _branch, revisions, locked_actor):
        vehicle = Vehicle.objects.select_for_update().filter(
            tenant=company, pk=vehicle_id, is_active=True,
        ).select_related("current_branch").first()
        if vehicle is None:
            raise NotFound("Vehicle not found.")
        require_action(locked_actor, "vehicle.investor.reassign", company=company)
        purchase = (
            VehiclePurchase.objects.select_for_update(of=("self",))
            .filter(tenant=company, vehicle=vehicle, reversal__isnull=True)
            .select_related("branch", "investor", "investor_share_agreement")
            .prefetch_related("corrections", "corrections__investor", "corrections__investor_share_agreement")
            .first()
        )
        if purchase is None:
            raise DomainConflict("An active Vehicle Purchase is required.", code="VEHICLE_PURCHASE_REQUIRED")
        if (
            VehicleCapitalRecovery.objects.filter(
                tenant=company, sale__vehicle=vehicle, reversal__isnull=True,
            ).exists()
            or VehicleResultConfirmation.objects.filter(
                tenant=company, vehicle=vehicle, sale__reversal__isnull=True,
            ).exists()
        ):
            raise DomainConflict(
                "Reverse capital recovery or result confirmation before reassigning the Vehicle Investor.",
                code="VEHICLE_INVESTOR_CHANGE_BLOCKED_AFTER_CONFIRMATION",
            )
        existing_resp = (
            VehicleInvestorResponsibility.objects.select_for_update()
            .filter(tenant=company, vehicle=vehicle)
            .exclude(status=VehicleInvestorResponsibility.Status.SUPERSEDED)
            .first()
        )
        if existing_resp is not None and existing_resp.status == VehicleInvestorResponsibility.Status.ENDED:
            raise DomainConflict(
                "Investor responsibility for this Vehicle has already ended.",
                code="INVESTOR_RESPONSIBILITY_ENDED",
            )

        target_investor = None
        if target_investor_id is not None:
            target_investor = Investor.objects.select_for_update().filter(
                tenant=company, pk=target_investor_id, is_active=True,
            ).first()
            if target_investor is None:
                raise NotFound("Active Investor not found.")
            assert_investor_accepts_new_funding(company=company, investor=target_investor)
            if GarageJob.objects.filter(
                tenant=company,
                vehicle=vehicle,
                context=GarageJob.Context.EXTERNAL_CUSTOMER,
                status=GarageJob.Status.OPEN,
            ).exists():
                raise DomainConflict(
                    "Complete or cancel open external Garage Jobs before assigning an Investor to this Vehicle.",
                    code="GARAGE_EXTERNAL_JOB_OPEN",
                )

        old_investor_ids = _vehicle_investor_ids(company=company, vehicle=vehicle)
        if old_investor_ids and (
            InvestorExitRequest.objects.filter(
                tenant=company,
                investor_id__in=old_investor_ids,
                status=InvestorExitRequest.Status.SETTLED,
            ).exists()
            or InvestorExitSettlementClosure.objects.filter(
                tenant=company, exit_request__investor_id__in=old_investor_ids,
            ).exists()
        ):
            raise DomainConflict(
                "Cannot reassign an Investor whose Exit is settled.",
                code="INVESTOR_EXIT_SETTLED",
            )

        purchase_eff = _purchase_effective_state(purchase)
        purchase_inv = purchase_eff["investor"]
        old_p_fund = Decimal(purchase_eff["investor_fund_amount"])
        old_p_running = Decimal(purchase_eff["running_capital_amount"])
        p_cost = Decimal(purchase_eff["purchase_cost"])
        if target_investor is not None:
            new_p_fund = old_p_fund
            new_p_running = old_p_running
            agreement = InvestorProfitShareAgreement.objects.filter(
                tenant=company, investor=target_investor, effective_at__lte=purchase_eff["purchased_at"],
            ).order_by("-effective_at", "-id").first()
            snapshot = agreement.share_percentage if agreement else None
        else:
            new_p_fund = Decimal("0.00")
            new_p_running = old_p_running + old_p_fund
            agreement = None
            snapshot = None

        purchase_changed = (
            purchase_eff["investor_id"] != (target_investor.pk if target_investor else None)
            or new_p_fund != old_p_fund
        )
        if purchase_changed:
            prior_p = purchase_eff["correction"]
            p_corr = VehiclePurchaseCorrection.objects.create(
                tenant=company,
                purchase=purchase,
                branch=purchase.branch,
                version=(prior_p.version + 1 if prior_p else 1),
                previous_purchase_cost=p_cost,
                purchase_cost=p_cost,
                previous_investor_fund_amount=old_p_fund,
                investor_fund_amount=new_p_fund,
                previous_running_capital_amount=old_p_running,
                running_capital_amount=new_p_running,
                investor=target_investor,
                has_investor_override=True,
                investor_share_agreement=agreement,
                investor_share_percentage_snapshot=snapshot,
                is_post_recovery_reconciled=True,
                reason=reason,
                effective_at=purchase_eff["purchased_at"],
                actor=locked_actor,
                vehicle_module_revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
                investment_module_revision=revisions[CompanyModuleCode.INVESTMENT],
                accounting_module_revision=revisions[CompanyModuleCode.ACCOUNTING],
            )
            if purchase_inv is not None and old_p_fund > 0:
                _apply_fund_use_correction(
                    company=company, correction=p_corr, purchase=purchase,
                    investor=purchase_inv, old_amount=old_p_fund, new_amount=Decimal("0.00"),
                    actor=locked_actor, investment_revision=revisions[CompanyModuleCode.INVESTMENT],
                    effective_at=purchase_eff["purchased_at"],
                )
            if target_investor is not None and new_p_fund > 0:
                _apply_fund_use_correction(
                    company=company, correction=p_corr, purchase=purchase,
                    investor=target_investor, old_amount=Decimal("0.00"), new_amount=new_p_fund,
                    actor=locked_actor, investment_revision=revisions[CompanyModuleCode.INVESTMENT],
                    effective_at=purchase_eff["purchased_at"],
                )
            record_event(
                action="vehicle.purchase.correct",
                actor=locked_actor,
                subject=locked_actor,
                company=company,
                branch=purchase.branch,
                resource=purchase,
                reason=reason,
                metadata={
                    "purchase_id": str(purchase.pk),
                    "correction_id": str(p_corr.pk),
                    "investor_id": str(target_investor.pk) if target_investor else None,
                    "investor_fund_amount": format(new_p_fund, ".2f"),
                    "running_capital_amount": format(new_p_running, ".2f"),
                },
            )

        from apps.inventory.models import StockMovement

        returned_qs = StockMovement.objects.filter(
            vehicle_expense_id=OuterRef("pk"),
            movement_type=StockMovement.MovementType.RETURN_IN,
        )
        expenses = list(
            VehicleExpense.objects.select_for_update(of=("self",))
            .filter(tenant=company, vehicle=vehicle, reversal__isnull=True, is_post_settlement=False)
            .filter(~Exists(returned_qs))
            .select_related("branch", "investor")
            .prefetch_related("corrections", "corrections__investor")
            .order_by("effective_at", "id")
        )
        updated_expense_count = 0
        for exp in expenses:
            e_state = _expense_effective_state(exp)
            old_e_inv = e_state["investor"]
            old_e_inv_id = e_state["investor_id"]
            old_e_fund = Decimal(e_state["investor_fund_amount"])
            old_e_running = Decimal(e_state["running_capital_amount"])
            e_amt = Decimal(e_state["amount"])
            if old_e_inv_id is None and old_e_fund == 0:
                continue
            if old_e_inv_id == (target_investor.pk if target_investor else None):
                continue
            new_e_fund = old_e_fund if target_investor is not None else Decimal("0.00")
            new_e_running = old_e_running if target_investor is not None else e_amt
            prior_e = e_state["correction"]
            e_corr = VehicleExpenseCorrection.objects.create(
                tenant=company,
                expense=exp,
                branch=exp.branch,
                version=(prior_e.version + 1 if prior_e else 1),
                previous_amount=e_amt,
                amount=e_amt,
                previous_investor_fund_amount=old_e_fund,
                investor_fund_amount=new_e_fund,
                previous_running_capital_amount=old_e_running,
                running_capital_amount=new_e_running,
                investor=target_investor,
                has_investor_override=True,
                is_post_recovery_reconciled=True,
                reason=reason,
                effective_at=e_state["effective_at"],
                actor=locked_actor,
                vehicle_module_revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
                investment_module_revision=revisions[CompanyModuleCode.INVESTMENT],
                accounting_module_revision=revisions[CompanyModuleCode.ACCOUNTING],
            )
            if old_e_inv is not None and old_e_fund > 0:
                _apply_fund_use_correction(
                    company=company, correction=e_corr, expense=exp,
                    investor=old_e_inv, old_amount=old_e_fund, new_amount=Decimal("0.00"),
                    actor=locked_actor, investment_revision=revisions[CompanyModuleCode.INVESTMENT],
                    effective_at=e_state["effective_at"],
                )
            if target_investor is not None and new_e_fund > 0:
                _apply_fund_use_correction(
                    company=company, correction=e_corr, expense=exp,
                    investor=target_investor, old_amount=Decimal("0.00"), new_amount=new_e_fund,
                    actor=locked_actor, investment_revision=revisions[CompanyModuleCode.INVESTMENT],
                    effective_at=e_state["effective_at"],
                )
            record_event(
                action="vehicle.expense.correct",
                actor=locked_actor,
                subject=locked_actor,
                company=company,
                branch=exp.branch,
                resource=exp,
                reason=reason,
                metadata={
                    "expense_id": str(exp.pk),
                    "correction_id": str(e_corr.pk),
                    "investor_id": str(target_investor.pk) if target_investor else None,
                    "investor_fund_amount": format(new_e_fund, ".2f"),
                    "running_capital_amount": format(new_e_running, ".2f"),
                },
            )
            updated_expense_count += 1

        final_investors = _vehicle_investor_ids(company=company, vehicle=vehicle)
        if existing_resp is not None and (
            existing_resp.investor_id not in final_investors
            or target_investor is None
        ):
            existing_resp.status = VehicleInvestorResponsibility.Status.SUPERSEDED
            existing_resp.ended_at = timezone.now()
            existing_resp.ended_by = locked_actor
            existing_resp.end_reason = reason
            existing_resp.end_module_revision = revisions[CompanyModuleCode.VEHICLE_MANAGEMENT]
            existing_resp.save()
        if target_investor is not None and target_investor.pk in final_investors:
            _ensure_vehicle_investor_responsibility(
                company=company,
                vehicle=vehicle,
                investor=target_investor,
                actor=locked_actor,
                revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
                started_at=purchase_eff["purchased_at"],
            )

        record_event(
            action="vehicle.investor.reassign",
            actor=locked_actor,
            subject=locked_actor,
            company=company,
            branch=vehicle.current_branch,
            resource=vehicle,
            reason=reason,
            metadata={
                "vehicle_id": str(vehicle.pk),
                "purchase_id": str(purchase.pk),
                "target_investor_id": str(target_investor.pk) if target_investor else None,
                "updated_expense_count": updated_expense_count,
            },
        )
        return DomainMutationResult(
            200,
            get_vehicle_financial_position(
                actor=locked_actor, company_id=company.pk, vehicle_id=vehicle.pk,
            ),
        )

    return execute_domain_mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        action="vehicle.investor.reassign",
        module_codes=(
            CompanyModuleCode.VEHICLE_MANAGEMENT,
            CompanyModuleCode.INVESTMENT,
            CompanyModuleCode.ACCOUNTING,
        ),
        idempotency_model=VehicleIdempotencyRecord,
        operation=operation,
        branch_id=preview.current_branch_id,
    )
