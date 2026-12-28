import calendar
import hashlib
import json
from decimal import Decimal, localcontext
from datetime import date
from zoneinfo import ZoneInfo

from apps.investment.finance import exact_money_difference, exact_money_sum

from django.core.exceptions import ObjectDoesNotExist
from django.db import transaction
from django.db.models import Count, DecimalField, Exists, F, Func, Max, OuterRef, Prefetch, Q, Sum
from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError

INVESTOR_PROFIT_TIME_ZONE = ZoneInfo("Asia/Kolkata")

from apps.accounts.audit import record_event
from apps.accounts.policy import require_action
from apps.accounting.models import AccountMovement, AccountingAccount, AccountingEvent, AccountingSourceLink
from apps.accounting.services import (
    record_capital_movement,
    record_investor_fund_credit_amendment,
    record_investor_fund_credit_reversal,
    record_investor_interim_payment,
    record_investor_interim_payment_reversal,
    record_investor_vehicle_profit_payment,
    record_vehicle_company_share_recognition,
)
from apps.common.business_scope import business_scope
from apps.common.domain_mutations import (
    DomainConflict,
    DomainMutationResult,
    execute_domain_mutation,
)
from apps.investment.models import (
    InvestmentIdempotencyRecord,
    Investor,
    InvestorExitLossAllocation,
    InvestorExitLossApplication,
    InvestorExitProfitPayment,
    InvestorExitRequest,
    InvestorExitSettlementClosure,
    InvestorFundCredit,
    InvestorFundCreditAmendment,
    InvestorFundCreditCorrection,
    InvestorFundCreditCorrectionReconciliation,
    InvestorFundCreditReversal,
    InvestorFundUseAllocation,
    InvestorFundUseAdjustment,
    InvestorInterimConfiguration,
    InvestorInterimPayment,
    InvestorInterimPaymentReversal,
    InvestorInterimScheduleAction,
    InvestorProfitCalendarConfiguration,
    InvestorProfitFutureAdjustment,
    InvestorProfitLossOffset,
    InvestorProfitLossOffsetReversal,
    InvestorProfitOverdraftRefill,
    InvestorProfitPeriodReconciliation,
    InvestorProfitRecoveryReceipt,
    InvestorProfitShareAgreement,
    InvestorPrincipalReturn,
    InvestorPrincipalReturnAllocation,
    InvestorVehicleProfitPayment,
    VehicleCapitalRecovery,
    VehicleCapitalRecoveryCreditAllocation,
    VehicleCapitalRecoveryReceiptAllocation,
    VehicleCapitalRecoveryReview,
    VehicleCompanyLossFundAllocation,
    VehiclePrincipalRefundDebit,
    VehiclePrincipalRefundReview,
    VehicleResultConfirmation,
)
from apps.investment.selectors import (
    exclude_reversed_fund_credits,
    with_current_fund_credit_owner,
    with_effective_fund_credit_state,
    with_fund_credit_available,
)
from apps.tenants.models import Branch, CompanyModuleCode, Tenant


def _vehicle_result_data(row):
    return {
        "id": str(row.pk), "tenant_id": str(row.tenant_id),
        "vehicle_id": str(row.vehicle_id), "purchase_id": str(row.purchase_id),
        "sale_id": str(row.sale_id),
        "investor_id": str(row.investor_id) if row.investor_id else None,
        "version": row.version, "source_version": row.source_version,
        "result_kind": row.result_kind,
        "purchase_cost": format(Decimal(row.purchase_cost), ".2f"),
        "expense_cost": format(Decimal(row.expense_cost), ".2f"),
        "sale_price": format(Decimal(row.sale_price), ".2f"),
        "investor_share_percentage": (
            format(Decimal(row.investor_share_percentage), ".4f")
            if row.investor_share_percentage is not None else None
        ),
        "result_amount": format(Decimal(row.result_amount), ".2f"),
        "investor_share_amount": format(Decimal(row.investor_share_amount), ".2f"),
        "company_share_amount": format(Decimal(row.company_share_amount), ".2f"),
        "suggested_investor_loss": format(row.suggested_investor_loss, ".2f") if row.suggested_investor_loss is not None else None,
        "suggested_company_loss": format(row.suggested_company_loss, ".2f") if row.suggested_company_loss is not None else None,
        "reason": row.reason, "confirmed_at": row.confirmed_at.isoformat(),
        "confirmed_by_id": str(row.confirmed_by_id),
    }


def confirm_vehicle_result(
    *, actor, company_id, vehicle_id, expected_source_version, reason, key, path,
    investor_loss_amount=None, company_loss_amount=None,
    use_suggested_split=False, allow_open_seller_payable=False,
):
    from apps.investment.finance import VehicleShareAmounts, calculate_vehicle_shares
    from apps.vehicles.models import VehiclePurchase
    from apps.vehicles.services import _purchase_effective_state, get_vehicle_financial_position

    for field, value in (("investor_loss_amount", investor_loss_amount), ("company_loss_amount", company_loss_amount)):
        if value is not None and (not isinstance(value, Decimal) or not value.is_finite() or value < 0):
            raise ValidationError({field: "A finite nonnegative amount is required."})

    purchase = VehiclePurchase.objects.filter(
        tenant_id=company_id, vehicle_id=vehicle_id
    ).prefetch_related("corrections").first()
    effective_purchase = _purchase_effective_state(purchase) if purchase else None
    module_codes = [CompanyModuleCode.VEHICLE_MANAGEMENT]
    # Result confirmation and its Company Share recognition must commit as one
    # accounting-backed operation. Investor-funded Vehicles additionally need
    # the Investment module for the approved agreement snapshot.
    module_codes.append(CompanyModuleCode.ACCOUNTING)
    if effective_purchase and effective_purchase["investor_id"]:
        module_codes.append(CompanyModuleCode.INVESTMENT)
    body = {
        "vehicle_id": str(vehicle_id),
        "expected_source_version": expected_source_version,
        "reason": reason.strip(),
    }
    # Preserve the idempotency hash for previously submitted positive results.
    if investor_loss_amount is not None:
        body["investor_loss_amount"] = format(investor_loss_amount, ".2f")
    if company_loss_amount is not None:
        body["company_loss_amount"] = format(company_loss_amount, ".2f")
    if use_suggested_split:
        body["use_suggested_split"] = True
    if allow_open_seller_payable:
        body["allow_open_seller_payable"] = True

    def operation(company, _branch, revisions, locked_actor):
        position = get_vehicle_financial_position(
            actor=locked_actor, company_id=company.pk, vehicle_id=vehicle_id
        )
        if position["purchase_id"] is None or position["sale_id"] is None:
            raise DomainConflict(
                "A completed Vehicle Purchase and Sale are required before result confirmation.",
                code="VEHICLE_RESULT_SOURCES_INCOMPLETE",
            )
        if position["source_version"] != expected_source_version:
            raise DomainConflict(
                "Vehicle sources changed. Reload the current financial position before confirming.",
                code="VEHICLE_RESULT_STALE",
            )
        if position["status"] not in ("READY_FOR_REVIEW", "LOSS_REVIEW_REQUIRED"):
            raise DomainConflict(
                "Vehicle result is not ready: collection, refund, or source checks remain open.",
                code="VEHICLE_RESULT_NOT_READY",
            )
        unfunded = Decimal(position.get("unfunded_purchase_cost") or "0.00")
        if unfunded > 0 and not allow_open_seller_payable:
            raise DomainConflict(
                "Purchase has an unfunded seller payable balance. Fund and settle the Purchase allocation before confirming the final Vehicle result.",
                code="PURCHASE_FUNDING_INCOMPLETE",
            )
        if position["profit_share_status"] == "AGREEMENT_SNAPSHOT_MISSING":
            raise DomainConflict(
                "This Investor-funded Vehicle has no allocation-time agreement snapshot; manual review is required.",
                code="INVESTOR_AGREEMENT_SNAPSHOT_MISSING",
            )
        latest_result = VehicleResultConfirmation.objects.filter(
            tenant=company, vehicle_id=vehicle_id,
        ).order_by("-version", "-id").first()
        if (
            (position.get("confirmed_result") or {}).get("is_current")
            or (latest_result is not None and latest_result.source_version == expected_source_version)
        ):
            raise DomainConflict(
                "This exact source version was already confirmed.",
                code="VEHICLE_RESULT_ALREADY_CONFIRMED",
            )

        from apps.vehicles.models import Vehicle, VehicleSale
        vehicle = Vehicle.objects.select_for_update().get(pk=vehicle_id, tenant=company)
        purchase_row = VehiclePurchase.objects.select_related("investor").prefetch_related(
            "corrections", "corrections__investor", "corrections__investor_share_agreement",
        ).get(
            pk=position["purchase_id"], tenant=company, vehicle=vehicle
        )
        purchase_state = _purchase_effective_state(purchase_row)
        effective_investor = purchase_state["investor"]
        effective_investor_id = purchase_state["investor_id"]
        # An Investor can fund a later Vehicle expense even when the purchase
        # was Company-funded. That path has no purchase-time agreement
        # snapshot, so treating the Vehicle as Company-only would recognize
        # the Investor's share as Company income.
        from apps.vehicles.services import _vehicle_investor_ids
        vehicle_investors = _vehicle_investor_ids(company=company, vehicle=vehicle)
        if vehicle_investors and (
            effective_investor_id is None
            or vehicle_investors != {effective_investor_id}
        ):
            raise DomainConflict(
                "Vehicle Investor funding has no matching purchase agreement snapshot; manual review is required.",
                code="INVESTOR_AGREEMENT_SNAPSHOT_MISSING",
            )
        sale_row = VehicleSale.objects.get(
            pk=position["sale_id"], tenant=company, vehicle=vehicle
        )
        row = _confirm_vehicle_result_locked(
            company=company,
            vehicle=vehicle,
            purchase_row=purchase_row,
            sale_row=sale_row,
            purchase_state=purchase_state,
            position=position,
            expected_source_version=expected_source_version,
            reason=reason,
            revisions=revisions,
            locked_actor=locked_actor,
            investor_loss_amount=investor_loss_amount,
            company_loss_amount=company_loss_amount,
            use_suggested_split=use_suggested_split,
            extra_metadata={
                "allow_open_seller_payable": bool(allow_open_seller_payable),
                "unfunded_purchase_cost": position.get("unfunded_purchase_cost"),
            } if allow_open_seller_payable and Decimal(position.get("unfunded_purchase_cost") or "0.00") > 0 else None,
        )
        return DomainMutationResult(201, _vehicle_result_data(row))

    return execute_domain_mutation(
        actor=actor, company_id=company_id, method="POST", path=path, key=key,
        body=body, action="investment.vehicle_result.confirm",
        module_codes=tuple(module_codes), idempotency_model=InvestmentIdempotencyRecord,
        operation=operation,
    )


def _vehicle_investor_fund_cost_and_usage(*, company, vehicle_id):
    usage_rows = (
        InvestorFundUseAllocation.objects.filter(
            Q(fund_use__purchase__vehicle_id=vehicle_id) | Q(fund_use__expense__vehicle_id=vehicle_id),
            tenant=company,
        )
        .values("credit_id")
        .annotate(total=Sum("amount"))
    )
    usage = {row["credit_id"]: Decimal(row["total"] or Decimal("0.00")) for row in usage_rows}
    adj_rows = (
        InvestorFundUseAdjustment.objects.filter(
            Q(purchase_correction__purchase__vehicle_id=vehicle_id)
            | Q(expense_correction__expense__vehicle_id=vehicle_id)
            | Q(expense_reversal__expense__vehicle_id=vehicle_id)
            | Q(expense_refund__expense__vehicle_id=vehicle_id)
            | Q(purchase_reversal__purchase__vehicle_id=vehicle_id),
            tenant=company,
        )
        .values("credit_id")
        .annotate(total=Sum("amount_delta"))
    )
    for row in adj_rows:
        credit_id = row["credit_id"]
        usage[credit_id] = usage.get(credit_id, Decimal("0.00")) + Decimal(row["total"] or Decimal("0.00"))
    with localcontext() as context:
        context.prec = 80
        total_cost = sum(usage.values(), Decimal("0.00"))
    return total_cost, usage


def _effective_offsetable_investor_loss(*, company, loss_result):
    """Return (offsetable_loss, principal_loss_in_fund) without double-deducting Fund loss."""
    raw_investor_loss = abs(Decimal(loss_result.investor_share_amount))
    recoveries = VehicleCapitalRecovery.objects.filter(
        tenant=company, sale_id=loss_result.sale_id, reversal__isnull=True,
    )
    if not recoveries.exists():
        return raw_investor_loss, Decimal("0.00")
    investor_fund_cost, _ = _vehicle_investor_fund_cost_and_usage(
        company=company, vehicle_id=loss_result.vehicle_id,
    )
    recovered_investor = recoveries.aggregate(total=Sum("investor_principal"))["total"] or Decimal("0.00")
    refund_debited = (
        VehiclePrincipalRefundDebit.objects.filter(
            tenant=company,
            refund__sale_id=loss_result.sale_id,
            recovery_allocation__recovery__reversal__isnull=True,
        ).aggregate(total=Sum("amount"))["total"]
        or Decimal("0.00")
    )
    company_loss_restored = (
        VehicleCompanyLossFundAllocation.objects.filter(
            tenant=company,
            recovery__sale_id=loss_result.sale_id,
            recovery__reversal__isnull=True,
            result_confirmation=loss_result,
        ).aggregate(total=Sum("amount"))["total"]
        or Decimal("0.00")
    )
    with localcontext() as context:
        context.prec = 80
        net_fund_recovered = recovered_investor - refund_debited + company_loss_restored
        principal_loss_in_fund = max(Decimal("0.00"), investor_fund_cost - net_fund_recovered)
        offsetable = max(Decimal("0.00"), raw_investor_loss - principal_loss_in_fund)
    return offsetable, principal_loss_in_fund


def _reconcile_company_loss_fund_restoration(*, company, sale, result_confirmation, actor):
    """Restore Company Loss share absorbed by unrecovered Investor Fund lots (non-cash)."""
    if (
        result_confirmation is None
        or result_confirmation.result_kind != VehicleResultConfirmation.ResultKind.LOSS
        or result_confirmation.investor_id is None
        or abs(Decimal(result_confirmation.company_share_amount)) <= 0
    ):
        return []
    recoveries = list(
        VehicleCapitalRecovery.objects.filter(
            tenant=company, sale=sale, reversal__isnull=True,
        ).order_by("-created_at", "-id")
    )
    if not recoveries:
        return []
    investor_fund_cost, usage_by_credit = _vehicle_investor_fund_cost_and_usage(
        company=company, vehicle_id=sale.vehicle_id,
    )
    recovered_investor = sum((Decimal(r.investor_principal) for r in recoveries), Decimal("0.00"))
    refund_debited = (
        VehiclePrincipalRefundDebit.objects.filter(
            tenant=company,
            refund__sale=sale,
            recovery_allocation__recovery__reversal__isnull=True,
        ).aggregate(total=Sum("amount"))["total"]
        or Decimal("0.00")
    )
    already_restored_by_credit = {
        row["credit_id"]: Decimal(row["total"] or Decimal("0.00"))
        for row in VehicleCompanyLossFundAllocation.objects.filter(
            tenant=company,
            recovery__sale=sale,
            recovery__reversal__isnull=True,
            result_confirmation=result_confirmation,
        ).values("credit_id").annotate(total=Sum("amount"))
    }
    with localcontext() as context:
        context.prec = 80
        already_restored = sum(already_restored_by_credit.values(), Decimal("0.00"))
        principal_shortfall = max(
            Decimal("0.00"), investor_fund_cost - (recovered_investor - refund_debited),
        )
        investor_loss = abs(Decimal(result_confirmation.investor_share_amount))
        company_loss = abs(Decimal(result_confirmation.company_share_amount))
        target_restoration = min(
            company_loss, max(Decimal("0.00"), principal_shortfall - investor_loss),
        )
        remaining = target_restoration - already_restored
    if remaining <= 0:
        return []

    recovered_by_credit = {
        row["credit_id"]: Decimal(row["total"] or Decimal("0.00"))
        for row in VehicleCapitalRecoveryCreditAllocation.objects.filter(
            tenant=company, recovery__sale=sale, recovery__reversal__isnull=True,
        ).values("credit_id").annotate(total=Sum("amount"))
    }
    debited_by_credit = {
        row["fund_credit_id"]: Decimal(row["total"] or Decimal("0.00"))
        for row in VehiclePrincipalRefundDebit.objects.filter(
            tenant=company,
            refund__sale=sale,
            recovery_allocation__recovery__reversal__isnull=True,
        ).values("fund_credit_id").annotate(total=Sum("amount"))
    }
    used_credit_ids = [cid for cid, amt in usage_by_credit.items() if amt > 0]
    credits = list(
        with_effective_fund_credit_state(
            exclude_reversed_fund_credits(
                InvestorFundCredit.objects.select_for_update().filter(
                    tenant=company, pk__in=used_credit_ids,
                )
            )
        ).order_by("effective_effective_at", "id")
    )
    created_rows = []
    existing_pairs = set(
        VehicleCompanyLossFundAllocation.objects.filter(
            tenant=company, recovery__in=recoveries, result_confirmation=result_confirmation,
        ).values_list("recovery_id", "credit_id")
    )
    with localcontext() as context:
        context.prec = 80
        for credit in credits:
            if remaining <= 0:
                break
            lot_usage = usage_by_credit.get(credit.pk, Decimal("0.00"))
            lot_net_rec = (
                recovered_by_credit.get(credit.pk, Decimal("0.00"))
                - debited_by_credit.get(credit.pk, Decimal("0.00"))
                + already_restored_by_credit.get(credit.pk, Decimal("0.00"))
            )
            lot_shortfall = max(Decimal("0.00"), lot_usage - lot_net_rec)
            part = min(lot_shortfall, remaining)
            if part <= 0:
                continue
            target_recovery = next(
                (rec for rec in recoveries if (rec.pk, credit.pk) not in existing_pairs),
                None,
            )
            if target_recovery is None:
                continue
            created_rows.append(
                VehicleCompanyLossFundAllocation.objects.create(
                    tenant=company,
                    recovery=target_recovery,
                    result_confirmation=result_confirmation,
                    credit=credit,
                    amount=part,
                    actor=actor,
                )
            )
            existing_pairs.add((target_recovery.pk, credit.pk))
            remaining -= part
    return created_rows


def _confirm_vehicle_result_locked(
    *, company, vehicle, purchase_row, sale_row, purchase_state, position,
    expected_source_version, reason, revisions, locked_actor,
    investor_loss_amount=None, company_loss_amount=None,
    use_suggested_split=False, extra_metadata=None,
):
    from apps.investment.finance import VehicleShareAmounts, calculate_vehicle_shares

    effective_investor = purchase_state["investor"]
    effective_investor_id = purchase_state["investor_id"]
    result = Decimal(position["calculated_result"])
    percentage = purchase_state["investor_share_percentage_snapshot"]
    suggested = calculate_vehicle_shares(result=result, investor_percentage=percentage) if result < 0 else None
    if result < 0:
        if use_suggested_split and investor_loss_amount is None and company_loss_amount is None and suggested is not None:
            investor_loss_amount = suggested.investor_share.copy_abs()
            company_loss_amount = suggested.company_share.copy_abs()
        if investor_loss_amount is None or company_loss_amount is None:
            raise ValidationError({"loss_allocation": "Explicit Investor and Company Loss amounts are required."})
        with localcontext() as context:
            context.prec = 80
            if investor_loss_amount + company_loss_amount != result.copy_abs():
                raise ValidationError({"loss_allocation": "Investor and Company Loss amounts must equal the Vehicle Loss."})
            if effective_investor_id is None and investor_loss_amount != 0:
                raise ValidationError({"investor_loss_amount": "This Vehicle has no Investor."})
            amounts = VehicleShareAmounts(-investor_loss_amount, -company_loss_amount)
    else:
        if investor_loss_amount is not None or company_loss_amount is not None:
            raise ValidationError({"loss_allocation": "Loss amounts apply only to a Vehicle Loss."})
        amounts = calculate_vehicle_shares(result=result, investor_percentage=percentage)
    kind = (
        VehicleResultConfirmation.ResultKind.PROFIT if result > 0
        else VehicleResultConfirmation.ResultKind.LOSS if result < 0
        else VehicleResultConfirmation.ResultKind.BREAK_EVEN
    )
    latest_version = VehicleResultConfirmation.objects.filter(
        tenant=company, vehicle=vehicle
    ).aggregate(max_version=Max("version"))["max_version"] or 0
    row = VehicleResultConfirmation.objects.create(
        tenant=company, vehicle=vehicle, purchase=purchase_row, sale=sale_row,
        investor=effective_investor, version=latest_version + 1,
        source_version=expected_source_version, result_kind=kind,
        purchase_cost=position["purchase_cost"],
        expense_cost=position["vehicle_expense_cost"], sale_price=position["sale_price"],
        investor_share_percentage=percentage, result_amount=result,
        investor_share_amount=amounts.investor_share,
        company_share_amount=amounts.company_share, reason=reason.strip(),
        suggested_investor_loss=suggested.investor_share.copy_abs() if suggested else None,
        suggested_company_loss=suggested.company_share.copy_abs() if suggested else None,
        confirmed_by=locked_actor,
        vehicle_module_revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
        investment_module_revision=(
            revisions.get(CompanyModuleCode.INVESTMENT) if effective_investor_id else None
        ),
        accounting_module_revision=revisions[CompanyModuleCode.ACCOUNTING],
    )
    company_share_event, reversed_company_share_event_ids = (
        record_vehicle_company_share_recognition(
            tenant=company,
            result_confirmation=row,
            actor=locked_actor,
            accounting_revision=revisions[CompanyModuleCode.ACCOUNTING],
        )
    )
    loss_restorations = _reconcile_company_loss_fund_restoration(
        company=company, sale=sale_row, result_confirmation=row, actor=locked_actor,
    )
    metadata = {
        "vehicle_id": str(vehicle.pk), "result_id": str(row.pk),
        "result_kind": kind, "result_amount": format(result, ".2f"),
        "investor_share_amount": format(amounts.investor_share, ".2f"),
        "company_share_amount": format(amounts.company_share, ".2f"),
        "suggested_investor_loss": format(row.suggested_investor_loss, ".2f") if suggested else None,
        "suggested_company_loss": format(row.suggested_company_loss, ".2f") if suggested else None,
        "source_version": expected_source_version,
        "company_share_accounting_event_id": (
            str(company_share_event.pk) if company_share_event else None
        ),
        "reversed_company_share_accounting_event_id": (
            reversed_company_share_event_ids[0]
            if reversed_company_share_event_ids else None
        ),
        "company_loss_fund_restored": format(
            sum((Decimal(item.amount) for item in loss_restorations), Decimal("0.00")), ".2f"
        ) if loss_restorations else "0.00",
    }
    if extra_metadata:
        metadata.update(extra_metadata)
    record_event(
        action="investment.vehicle_result.confirm", actor=locked_actor,
        subject=locked_actor, company=company, resource=row, reason=reason.strip(),
        metadata=metadata,
    )
    return row


def create_vehicle_capital_recovery(*, actor, company_id, sale_id, expected_source_version, reason, key, path):
    """Classify collected capital without creating another Accounting movement.

    The surrounding transaction serializes Company writers, checks module
    revisions and persists the idempotent response. Corrected funding and
    unresolved refunds remain subject to explicit review.
    """
    from apps.vehicles.models import Vehicle, VehicleExpense, VehiclePurchase, VehicleSale
    from apps.vehicles.services import _purchase_effective_state, get_vehicle_financial_position

    reason = (reason or "").strip()
    body = {"sale_id": str(sale_id), "expected_source_version": expected_source_version, "reason": reason}

    def operation(company, _branch, revisions, locked_actor):
        sale = VehicleSale.objects.select_for_update(of=("self",)).filter(
            tenant=company, pk=sale_id, reversal__isnull=True,
        ).select_related("branch").first()
        if sale is None:
            raise NotFound("Vehicle Sale not found.")
        Vehicle.objects.select_for_update().get(tenant=company, pk=sale.vehicle_id)
        position = get_vehicle_financial_position(
            actor=locked_actor, company_id=company.pk, vehicle_id=sale.vehicle_id,
        )
        if len(reason) < 3:
            raise ValidationError({"reason": "A recovery confirmation reason is required."})
        if position["source_version"] != expected_source_version:
            raise DomainConflict("Vehicle sources changed; reload before confirming recovery.", code="VEHICLE_RESULT_STALE")
        if position["profit_share_status"] == "AGREEMENT_SNAPSHOT_MISSING":
            raise DomainConflict("Investor agreement requires review.", code="INVESTOR_AGREEMENT_SNAPSHOT_MISSING")
        if Decimal(position["buyer_refund_payable"] or "0") > 0 or sale.refunds.filter(principal_classification__isnull=True).exists():
            raise DomainConflict("Buyer refund reconciliation is required.", code="RECOVERY_REFUND_REVIEW_REQUIRED")
        purchase = VehiclePurchase.objects.prefetch_related("corrections").filter(
            tenant=company, vehicle_id=sale.vehicle_id,
        ).first()
        if purchase is None:
            raise DomainConflict("A Vehicle Purchase is required.", code="VEHICLE_RESULT_SOURCES_INCOMPLETE")
        effective_purchase_investor_id = _purchase_effective_state(purchase)["investor_id"]
        investor_amount = Decimal(position["investor_fund_cost"])
        company_amount = Decimal(position["running_capital_cost"])
        confirmed_dict = position.get("confirmed_result") or {}
        if Decimal(position["calculated_result"] or "0") < 0:
            if not (
                confirmed_dict.get("is_current")
                and confirmed_dict.get("result_kind") == VehicleResultConfirmation.ResultKind.LOSS
                and Decimal(position["buyer_receivable"] or "0") == 0
                and Decimal(position["buyer_refund_payable"] or "0") == 0
            ):
                raise DomainConflict("A Vehicle Loss requires Accountant review.", code="RECOVERY_LOSS_REVIEW_REQUIRED")
        investor = None
        if investor_amount:
            investor = Investor.objects.select_for_update().filter(
                tenant=company, pk=effective_purchase_investor_id,
            ).first()
            if investor is None:
                raise DomainConflict("Investor funding requires agreement review.", code="INVESTOR_AGREEMENT_SNAPSHOT_MISSING")
        funding_version = _build_recovery_funding_version(position)
        prior = VehicleCapitalRecovery.objects.filter(tenant=company, sale=sale, reversal__isnull=True)
        if prior.exclude(funding_version=funding_version).exists():
            from apps.investment.models import VehicleCapitalRecoveryReview
            first = prior.order_by("created_at", "id").first()
            totals = prior.aggregate(investor=Sum("investor_principal"), running=Sum("running_capital"))
            confirmed = position.get("confirmed_result") or {}
            from apps.inventory.models import StockMovement
            returned_expense_qs = StockMovement.objects.filter(
                vehicle_expense_id=OuterRef("pk"),
                movement_type=StockMovement.MovementType.RETURN_IN,
            )
            expenses = VehicleExpense.objects.filter(
                tenant=company, vehicle_id=sale.vehicle_id, reversal__isnull=True, is_post_settlement=False,
            ).filter(~Exists(returned_expense_qs))
            non_deferred_purchase_changed = purchase.corrections.filter(
                created_at__gt=first.created_at, is_deferred_funding=False, is_post_recovery_reconciled=False,
            ).exists()
            deferred_purchase_changed = purchase.corrections.filter(
                created_at__gt=first.created_at, is_deferred_funding=True,
            ).exists()
            expenses_changed = expenses.filter(
                Q(created_at__gt=first.created_at, is_post_recovery_reconciled=False)
                | Q(corrections__created_at__gt=first.created_at, corrections__is_post_recovery_reconciled=False)
            ).exists()
            has_post_recovery_sale_correction = sale.corrections.filter(
                created_at__gt=first.created_at,
            ).exists()
            buyer_refund_payable = Decimal(position["buyer_refund_payable"] or "0")
            refund_creating_sale_change = has_post_recovery_sale_correction and buyer_refund_payable > 0
            no_refund_sale_change = has_post_recovery_sale_correction and buyer_refund_payable == 0
            has_unrecovered_capital = (
                (totals["investor"] or Decimal("0")) < investor_amount
                or (totals["running"] or Decimal("0")) < company_amount
            )
            prior_investor_conflict = prior.filter(investor__isnull=False).exclude(
                investor_id=effective_purchase_investor_id,
            ).exists()
            safe_incremental_progression = (
                (deferred_purchase_changed or (no_refund_sale_change and has_unrecovered_capital))
                and not non_deferred_purchase_changed
                and not expenses_changed
                and not refund_creating_sale_change
                and not prior_investor_conflict
            )
            if not safe_incremental_progression:
                funding_changed = non_deferred_purchase_changed or expenses_changed
                if (
                    funding_changed or not confirmed.get("is_current")
                    or confirmed.get("result_kind") not in ("PROFIT", "BREAK_EVEN", "LOSS")
                    or Decimal(position["buyer_receivable"] or "0") != 0
                    or (totals["investor"] or Decimal("0")) != investor_amount
                    or (totals["running"] or Decimal("0")) != company_amount
                ):
                    raise DomainConflict("Corrected capital sources require reconciliation.", code="RECOVERY_CORRECTION_REVIEW_REQUIRED")
                review, created = VehicleCapitalRecoveryReview.objects.get_or_create(
                    tenant=company, recovery=first, source_version=expected_source_version,
                    defaults={"result_confirmation_id": confirmed["id"],
                              "sale_correction_version": position["sale_correction_version"],
                              "reason": reason, "actor": locked_actor},
                )
                if created:
                    record_event(action="investment.capital.recovery.confirm", actor=locked_actor, subject=locked_actor,
                                 company=company, branch=sale.branch, resource=review, reason=reason,
                                 metadata={"sale_id": str(sale.pk), "recovery_id": str(first.pk),
                                           "source_version": expected_source_version, "cash_movement_created": False})
                return DomainMutationResult(201 if created else 200, {
                    "id": str(review.pk), "review_only": True,
                    "investor_principal": format(totals["investor"] or Decimal("0"), ".2f"),
                    "running_capital": format(totals["running"] or Decimal("0"), ".2f"),
                })
        recovery = _allocate_and_create_capital_recovery(
            company=company,
            sale=sale,
            position=position,
            expected_source_version=expected_source_version,
            investor=investor,
            investor_amount=investor_amount,
            company_amount=company_amount,
            funding_version=funding_version,
            reason=reason,
            revisions=revisions,
            locked_actor=locked_actor,
            prior=prior,
        )
        confirmed_obj = (
            VehicleResultConfirmation.objects.filter(
                tenant=company, pk=confirmed_dict["id"],
            ).first()
            if confirmed_dict.get("id") and confirmed_dict.get("is_current")
            else None
        )
        if confirmed_obj and confirmed_obj.result_kind == VehicleResultConfirmation.ResultKind.LOSS:
            _reconcile_company_loss_fund_restoration(
                company=company, sale=sale, result_confirmation=confirmed_obj, actor=locked_actor,
            )
            offsetable_after, _ = _effective_offsetable_investor_loss(
                company=company, loss_result=confirmed_obj,
            )
            existing_settled_loss = (
                InvestorProfitLossOffset.objects.filter(
                    tenant=company, loss_result__sale=sale, reversal__isnull=True,
                ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
            ) + (
                InvestorExitLossApplication.objects.filter(
                    tenant=company, loss_result__sale=sale,
                ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
            )
            if existing_settled_loss > offsetable_after:
                raise DomainConflict(
                    "Existing Investor Loss settlements exceed remaining offsetable Loss after Capital Recovery and must be reversed first.",
                    code="RECOVERY_LOSS_OFFSET_MUST_BE_REVERSED",
                )
        return DomainMutationResult(201, {"id": str(recovery.pk), "investor_principal": format(recovery.investor_principal, ".2f"),
                                          "running_capital": format(recovery.running_capital, ".2f")})

    return execute_domain_mutation(
        actor=actor, company_id=company_id, method="POST", path=path, key=key, body=body,
        action="investment.capital.recovery.confirm",
        module_codes=(CompanyModuleCode.INVESTMENT, CompanyModuleCode.VEHICLE_MANAGEMENT, CompanyModuleCode.ACCOUNTING),
        idempotency_model=InvestmentIdempotencyRecord, operation=operation,
    )


def _build_recovery_funding_version(position):
    funding_snapshot = {
        "purchase_id": position["purchase_id"], "investor_id": position["investor_id"],
        "investor_fund_cost": position["investor_fund_cost"], "running_capital_cost": position["running_capital_cost"],
        "purchase_version": position["purchase_correction_version"],
        "expense_versions": sorted(position["expense_correction_versions"], key=lambda row: row["expense_id"]),
        "sale_version": position["sale_correction_version"], "sale_price": position["sale_price"],
    }
    return hashlib.sha256(json.dumps(funding_snapshot, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _allocate_and_create_capital_recovery(
    *, company, sale, position, expected_source_version, investor, investor_amount,
    company_amount, funding_version, reason, revisions, locked_actor, prior=None,
    extra_metadata=None,
):
    if prior is None:
        prior = VehicleCapitalRecovery.objects.filter(tenant=company, sale=sale, reversal__isnull=True)
    totals = prior.aggregate(investor=Sum("investor_principal"), running=Sum("running_capital"))
    with localcontext() as context:
        context.prec = 80
        collected = Decimal(position["actual_net_collection"])
        prior_investor = totals["investor"] or Decimal("0.00")
        prior_company = totals["running"] or Decimal("0.00")
        if prior_investor > investor_amount or prior_company > company_amount or prior_investor + prior_company > collected:
            raise DomainConflict("Existing recoveries exceed current sources.", code="RECOVERY_CORRECTION_REVIEW_REQUIRED")
        available_collection = collected - prior_investor - prior_company
        investor_recovery = min(available_collection, investor_amount - prior_investor)
        company_recovery = min(available_collection - investor_recovery, company_amount - prior_company)
    if investor_recovery + company_recovery <= 0:
        raise DomainConflict("No collected capital is available to recover.", code="RECOVERY_NOT_AVAILABLE")

    receipt_totals = {
        row["receipt_id"]: row for row in VehicleCapitalRecoveryReceiptAllocation.objects.filter(
            tenant=company, receipt__sale=sale, recovery__reversal__isnull=True,
        ).values("receipt_id").annotate(investor=Sum("investor_principal"), running=Sum("running_capital"))
    }
    receipt_parts = []
    credit_parts = []
    with localcontext() as context:
        context.prec = 80
        investor_left, company_left = investor_recovery, company_recovery
        receipts = sale.receipts.select_for_update().order_by("effective_at", "id")
        for receipt in receipts:
            already = receipt_totals.get(receipt.pk, {})
            available = receipt.amount - (already.get("investor") or Decimal("0")) - (already.get("running") or Decimal("0"))
            if available < 0:
                raise DomainConflict("Receipt allocations exceed the source.", code="RECOVERY_SOURCE_CHANGED")
            investor_part = min(available, investor_left)
            available -= investor_part
            company_part = min(available, company_left)
            investor_left -= investor_part
            company_left -= company_part
            if investor_part or company_part:
                receipt_parts.append((receipt, investor_part, company_part))
        if investor_left or company_left:
            raise DomainConflict("Receipt allocations changed; reload.", code="RECOVERY_SOURCE_CHANGED")

        remaining = investor_recovery
        if investor is not None:
            vehicle_source = Q(fund_use__purchase__vehicle_id=sale.vehicle_id) | Q(fund_use__expense__vehicle_id=sale.vehicle_id)
            usage = {row["credit_id"]: row["total"] for row in InvestorFundUseAllocation.objects.filter(
                vehicle_source, tenant=company,
            ).values("credit_id").annotate(total=Sum("amount"))}
            adjustment_source = (
                Q(purchase_correction__purchase__vehicle_id=sale.vehicle_id)
                | Q(expense_correction__expense__vehicle_id=sale.vehicle_id)
                | Q(expense_reversal__expense__vehicle_id=sale.vehicle_id)
                | Q(expense_refund__expense__vehicle_id=sale.vehicle_id)
                | Q(purchase_reversal__purchase__vehicle_id=sale.vehicle_id)
            )
            adjustments = {row["credit_id"]: row["total"] for row in InvestorFundUseAdjustment.objects.filter(
                adjustment_source, tenant=company,
            ).values("credit_id").annotate(total=Sum("amount_delta"))}
            recovered_by_credit = {row["credit_id"]: row["total"] for row in VehicleCapitalRecoveryCreditAllocation.objects.filter(
                tenant=company, recovery__sale=sale, recovery__reversal__isnull=True,
            ).values("credit_id").annotate(total=Sum("amount"))}
            credits = list(
                with_fund_credit_available(with_effective_fund_credit_state(
                    exclude_reversed_fund_credits(
                        InvestorFundCredit.objects.select_for_update().filter(tenant=company)
                    )
                )).filter(current_investor_id=investor.pk).order_by("effective_effective_at", "id")
            )
            credits.sort(
                key=lambda c: 0 if (c.fund_available is not None and Decimal(c.fund_available) < 0) else 1
            )
            for credit in credits:
                source_usage = (usage.get(credit.pk) or Decimal("0")) + (adjustments.get(credit.pk) or Decimal("0"))
                recovered = recovered_by_credit.get(credit.pk) or Decimal("0")
                part = min(max(Decimal("0.00"), source_usage - recovered), remaining)
                if part:
                    credit_parts.append((credit, part))
                    remaining -= part
                if remaining == 0:
                    break
        if remaining:
            raise DomainConflict("Fund lot provenance requires review.", code="RECOVERY_FUND_LOT_REVIEW_REQUIRED")
    recovery = VehicleCapitalRecovery.objects.create(
        tenant=company, sale=sale, investor=investor, investor_principal=investor_recovery,
        running_capital=company_recovery, source_version=expected_source_version, funding_version=funding_version,
        reason=reason, actor=locked_actor, investment_revision=revisions[CompanyModuleCode.INVESTMENT],
        vehicle_revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
        accounting_revision=revisions[CompanyModuleCode.ACCOUNTING],
    )
    for receipt, investor_part, company_part in receipt_parts:
        VehicleCapitalRecoveryReceiptAllocation.objects.create(
            tenant=company, recovery=recovery, receipt=receipt,
            investor_principal=investor_part, running_capital=company_part,
        )
    for credit, amount in credit_parts:
        VehicleCapitalRecoveryCreditAllocation.objects.create(tenant=company, recovery=recovery, credit=credit, amount=amount)
    metadata = {"sale_id": str(sale.pk), "investor_principal": format(investor_recovery, ".2f"),
                "running_capital": format(company_recovery, ".2f")}
    if extra_metadata:
        metadata.update(extra_metadata)
    record_event(action="investment.capital.recovery.confirm", actor=locked_actor, subject=locked_actor,
                 company=company, branch=sale.branch, resource=recovery, reason=reason,
                 metadata=metadata)
    return recovery


def auto_post_capital_recovery_for_receipt(*, company, sale, receipt, revisions, locked_actor):
    """Automatically post Capital Recovery inside the caller's locked receipt transaction.

    Recovers Investor Principal first, then Company Running Capital, strictly bounded
    by remaining unrecovered capital. Returns None cleanly (without failing the receipt)
    when the sale is ineligible or requires manual reconciliation/loss review.
    """
    from apps.inventory.models import StockMovement
    from apps.vehicles.models import Vehicle, VehicleExpense, VehiclePurchase
    from apps.vehicles.services import _purchase_effective_state, get_vehicle_financial_position

    if CompanyModuleCode.INVESTMENT not in revisions:
        return None
    Vehicle.objects.select_for_update().get(tenant=company, pk=sale.vehicle_id)
    purchase = VehiclePurchase.objects.prefetch_related("corrections").filter(
        tenant=company, vehicle_id=sale.vehicle_id, reversal__isnull=True,
    ).first()
    if purchase is None:
        return None
    effective_purchase_investor_id = _purchase_effective_state(purchase)["investor_id"]
    if effective_purchase_investor_id is None:
        return None

    position = get_vehicle_financial_position(
        actor=locked_actor,
        company_id=company.pk,
        vehicle_id=sale.vehicle_id,
        skip_branch_read_check=True,
    )
    investor_amount = Decimal(position["investor_fund_cost"] or "0")
    company_amount = Decimal(position["running_capital_cost"] or "0")
    if investor_amount <= 0:
        return None
    if position["profit_share_status"] == "AGREEMENT_SNAPSHOT_MISSING":
        return None
    if Decimal(position["buyer_refund_payable"] or "0") > 0 or sale.refunds.filter(
        principal_classification__isnull=True
    ).exists():
        return None

    confirmed_dict = position.get("confirmed_result") or {}
    if Decimal(position["calculated_result"] or "0") < 0:
        if not (
            confirmed_dict.get("is_current")
            and confirmed_dict.get("result_kind") == VehicleResultConfirmation.ResultKind.LOSS
            and Decimal(position["buyer_receivable"] or "0") == 0
            and Decimal(position["buyer_refund_payable"] or "0") == 0
        ):
            return None

    investor = Investor.objects.select_for_update().filter(
        tenant=company, pk=effective_purchase_investor_id,
    ).first()
    if investor is None:
        return None

    funding_version = _build_recovery_funding_version(position)
    prior = VehicleCapitalRecovery.objects.filter(tenant=company, sale=sale, reversal__isnull=True)
    if prior.exclude(funding_version=funding_version).exists():
        first = prior.order_by("created_at", "id").first()
        returned_expense_qs = StockMovement.objects.filter(
            vehicle_expense_id=OuterRef("pk"),
            movement_type=StockMovement.MovementType.RETURN_IN,
        )
        expenses = VehicleExpense.objects.filter(
            tenant=company, vehicle_id=sale.vehicle_id, reversal__isnull=True, is_post_settlement=False,
        ).filter(~Exists(returned_expense_qs))
        non_deferred_purchase_changed = purchase.corrections.filter(
            created_at__gt=first.created_at, is_deferred_funding=False, is_post_recovery_reconciled=False,
        ).exists()
        deferred_purchase_changed = purchase.corrections.filter(
            created_at__gt=first.created_at, is_deferred_funding=True,
        ).exists()
        expenses_changed = expenses.filter(
            Q(created_at__gt=first.created_at, is_post_recovery_reconciled=False)
            | Q(corrections__created_at__gt=first.created_at, corrections__is_post_recovery_reconciled=False)
        ).exists()
        has_post_recovery_sale_correction = sale.corrections.filter(
            created_at__gt=first.created_at,
        ).exists()
        buyer_refund_payable = Decimal(position["buyer_refund_payable"] or "0")
        refund_creating_sale_change = has_post_recovery_sale_correction and buyer_refund_payable > 0
        no_refund_sale_change = has_post_recovery_sale_correction and buyer_refund_payable == 0
        prior_investor_conflict = prior.filter(investor__isnull=False).exclude(
            investor_id=effective_purchase_investor_id,
        ).exists()
        safe_incremental_progression = (
            (deferred_purchase_changed or no_refund_sale_change)
            and not non_deferred_purchase_changed
            and not expenses_changed
            and not refund_creating_sale_change
            and not prior_investor_conflict
        )
        if not safe_incremental_progression:
            return None

    totals = prior.aggregate(investor=Sum("investor_principal"), running=Sum("running_capital"))
    with localcontext() as context:
        context.prec = 80
        prior_investor = totals["investor"] or Decimal("0.00")
        prior_company = totals["running"] or Decimal("0.00")
        collected = Decimal(position["actual_net_collection"] or "0.00")
        if prior_investor > investor_amount or prior_company > company_amount or prior_investor + prior_company >= collected:
            return None
        available_collection = collected - prior_investor - prior_company
        investor_recovery = min(available_collection, investor_amount - prior_investor)
        company_recovery = min(available_collection - investor_recovery, company_amount - prior_company)
        if investor_recovery + company_recovery <= 0:
            return None

    return _allocate_and_create_capital_recovery(
        company=company,
        sale=sale,
        position=position,
        expected_source_version=position["source_version"],
        investor=investor,
        investor_amount=investor_amount,
        company_amount=company_amount,
        funding_version=funding_version,
        reason=f"Auto capital recovery for Buyer receipt {receipt.reference}",
        revisions=revisions,
        locked_actor=locked_actor,
        prior=prior,
        extra_metadata={"receipt_id": str(receipt.pk)},
    )


def _auto_confirm_positive_vehicle_result_locked(
    *, company, sale, revisions, locked_actor, reason, extra_metadata=None,
):
    """Automatically confirm a non-negative Vehicle result inside a locked mutation.

    Never confirms a Loss (< 0), never pays out Investor Profit, and returns None
    cleanly whenever collection, recovery, funding, or agreement checks are not
    fully satisfied.
    """
    from apps.vehicles.models import Vehicle, VehiclePurchase
    from apps.vehicles.services import (
        _purchase_effective_state,
        _vehicle_investor_ids,
        get_vehicle_financial_position,
    )

    if (
        CompanyModuleCode.VEHICLE_MANAGEMENT not in revisions
        or CompanyModuleCode.ACCOUNTING not in revisions
    ):
        return None
    vehicle = Vehicle.objects.select_for_update().get(tenant=company, pk=sale.vehicle_id)
    purchase_row = (
        VehiclePurchase.objects.select_related("investor")
        .prefetch_related("corrections", "corrections__investor", "corrections__investor_share_agreement")
        .filter(tenant=company, vehicle=vehicle, reversal__isnull=True)
        .first()
    )
    if purchase_row is None:
        return None

    position = get_vehicle_financial_position(
        actor=locked_actor,
        company_id=company.pk,
        vehicle_id=vehicle.pk,
        skip_branch_read_check=True,
    )
    if position["purchase_id"] is None or position["sale_id"] is None:
        return None
    if position["status"] != "READY_FOR_REVIEW":
        return None
    if Decimal(position.get("unfunded_purchase_cost") or "0.00") > 0:
        return None
    if position["profit_share_status"] == "AGREEMENT_SNAPSHOT_MISSING":
        return None
    if Decimal(position.get("calculated_result") or "0.00") < 0:
        return None

    purchase_state = _purchase_effective_state(purchase_row)
    effective_investor_id = purchase_state["investor_id"]
    vehicle_investors = _vehicle_investor_ids(company=company, vehicle=vehicle)
    if vehicle_investors and (
        effective_investor_id is None or vehicle_investors != {effective_investor_id}
    ):
        return None
    if effective_investor_id is not None and CompanyModuleCode.INVESTMENT not in revisions:
        return None
    investor_fund_cost = Decimal(position.get("investor_fund_cost") or "0.00")
    running_capital_cost = Decimal(position.get("running_capital_cost") or "0.00")
    recovery_info = position.get("capital_recovery") or {}
    if investor_fund_cost > 0:
        net_inv_rec = Decimal(recovery_info.get("net_investor_principal") or "0.00")
        run_rec = Decimal(recovery_info.get("running_capital") or "0.00")
        if net_inv_rec != investor_fund_cost or run_rec != running_capital_cost:
            return None

    latest_result = (
        VehicleResultConfirmation.objects.filter(tenant=company, vehicle=vehicle)
        .order_by("-version", "-id")
        .first()
    )
    if (
        (position.get("confirmed_result") or {}).get("is_current")
        or (latest_result is not None and latest_result.source_version == position["source_version"])
    ):
        return None

    confirmed = _confirm_vehicle_result_locked(
        company=company,
        vehicle=vehicle,
        purchase_row=purchase_row,
        sale_row=sale,
        purchase_state=purchase_state,
        position=position,
        expected_source_version=position["source_version"],
        reason=reason,
        revisions=revisions,
        locked_actor=locked_actor,
        extra_metadata=extra_metadata,
    )
    if (
        investor_fund_cost > 0
        and not recovery_info.get("is_current")
        and (position.get("sale_correction_version") or 0) > 0
    ):
        first_recovery = (
            VehicleCapitalRecovery.objects.filter(
                tenant=company, sale=sale, reversal__isnull=True,
            )
            .order_by("created_at", "id")
            .first()
        )
        if first_recovery is not None:
            review, created = VehicleCapitalRecoveryReview.objects.get_or_create(
                tenant=company,
                recovery=first_recovery,
                source_version=position["source_version"],
                defaults={
                    "result_confirmation": confirmed,
                    "sale_correction_version": position["sale_correction_version"],
                    "reason": reason,
                    "actor": locked_actor,
                },
            )
            if created:
                record_event(
                    action="investment.capital.recovery.confirm",
                    actor=locked_actor,
                    subject=locked_actor,
                    company=company,
                    branch=sale.branch,
                    resource=review,
                    reason=reason,
                    metadata={
                        "sale_id": str(sale.pk),
                        "recovery_id": str(first_recovery.pk),
                        "source_version": position["source_version"],
                        "cash_movement_created": False,
                    },
                )
    return confirmed


def auto_confirm_positive_vehicle_result_for_receipt(*, company, sale, receipt, revisions, locked_actor):
    """Auto-confirm a non-negative Vehicle result once Buyer collection & recovery complete."""
    return _auto_confirm_positive_vehicle_result_locked(
        company=company,
        sale=sale,
        revisions=revisions,
        locked_actor=locked_actor,
        reason=f"Auto-confirmed positive Vehicle result after Buyer receipt {receipt.reference}",
        extra_metadata={"auto_confirmed": True, "receipt_id": str(receipt.pk)},
    )


def auto_reconfirm_unpaid_positive_result_for_sale_correction(
    *, company, sale, correction, revisions, locked_actor,
):
    """Auto-reconfirm an unpaid positive Vehicle result after a clean Sale correction.

    Skipped whenever any Investor Profit payment, overdraft refill, active loss
    offset, active Exit request, open receivable/refund, or Loss is present.
    """
    latest_result = (
        VehicleResultConfirmation.objects.filter(tenant=company, vehicle_id=sale.vehicle_id)
        .order_by("-version", "-id")
        .first()
    )
    if (
        latest_result is None
        or latest_result.sale_id != sale.pk
        or latest_result.result_kind == VehicleResultConfirmation.ResultKind.LOSS
    ):
        return None
    if InvestorVehicleProfitPayment.objects.filter(
        tenant=company,
        result_confirmation__vehicle_id=sale.vehicle_id,
        result_confirmation__sale_id=sale.pk,
    ).exists():
        return None
    if InvestorProfitOverdraftRefill.objects.filter(
        tenant=company,
        result_confirmation__vehicle_id=sale.vehicle_id,
        result_confirmation__sale_id=sale.pk,
    ).exists():
        return None
    if InvestorProfitLossOffset.objects.filter(
        tenant=company,
        profit_result__vehicle_id=sale.vehicle_id,
        profit_result__sale_id=sale.pk,
        reversal__isnull=True,
    ).exists():
        return None
    if latest_result.investor_id and InvestorExitRequest.objects.filter(
        tenant=company,
        investor_id=latest_result.investor_id,
        status__in=(
            InvestorExitRequest.Status.REQUESTED,
            InvestorExitRequest.Status.CANCELLATION_PENDING,
        ),
    ).exists():
        return None
    return _auto_confirm_positive_vehicle_result_locked(
        company=company,
        sale=sale,
        revisions=revisions,
        locked_actor=locked_actor,
        reason=f"Auto-reconfirmed after Sale correction: {correction.reason}",
        extra_metadata={
            "auto_reconfirmed_from_sale_correction": True,
            "correction_id": str(correction.pk),
        },
    )


def _assert_no_company_capital_overdraft(*, company, investor):
    total_available = (
        with_fund_credit_available(with_effective_fund_credit_state(
            exclude_reversed_fund_credits(
                InvestorFundCredit.objects.filter(tenant=company)
            )
        ))
        .filter(current_investor_id=investor.pk)
        .aggregate(total=Sum("fund_available"))["total"]
        or Decimal("0.00")
    )
    if Decimal(total_available) < 0:
        raise DomainConflict(
            "Company Capital overdraft (negative Investor Available Fund) must be refilled before paying out Investor Profit.",
            code="COMPANY_CAPITAL_OVERDRAFT_UNSETTLED",
        )


def _investor_exit_block_state(*, company, investor):
    if InvestorExitRequest.objects.filter(
        tenant=company, investor=investor,
        status=InvestorExitRequest.Status.SETTLED,
    ).exists() or InvestorExitSettlementClosure.objects.filter(
        tenant=company, exit_request__investor=investor,
    ).exists():
        return "SETTLED"
    if InvestorExitRequest.objects.filter(
        tenant=company, investor=investor,
        status__in=(InvestorExitRequest.Status.REQUESTED, InvestorExitRequest.Status.CANCELLATION_PENDING),
    ).exists():
        return "OPEN"
    return None


def is_investor_in_exit(*, company, investor):
    return _investor_exit_block_state(company=company, investor=investor) is not None


def _assert_investor_not_in_exit(*, company, investor, message_open, message_settled):
    state = _investor_exit_block_state(company=company, investor=investor)
    if state == "OPEN":
        raise DomainConflict(message_open, code="INVESTOR_EXIT_OPEN")
    if state == "SETTLED":
        raise DomainConflict(message_settled, code="INVESTOR_EXIT_SETTLED")


def _investor_has_stale_vehicle_result(*, actor, company, investor):
    from apps.vehicles.models import VehiclePurchase
    from apps.vehicles.services import (
        _effective_expense_investor_ids_qs,
        _purchase_effective_state,
        get_vehicle_financial_position,
    )

    vehicle_ids = set(
        VehicleResultConfirmation.objects.filter(
            tenant=company, investor=investor,
        ).values_list("vehicle_id", flat=True)
    )
    purchases = VehiclePurchase.objects.filter(tenant=company).filter(
        Q(investor=investor)
        | Q(corrections__has_investor_override=True, corrections__investor=investor)
        | Q(vehicle__direct_expenses__pk__in=_effective_expense_investor_ids_qs(investor.pk)),
    ).distinct().prefetch_related("corrections")
    for purchase in purchases:
        if _purchase_effective_state(purchase)["investor_id"] == investor.pk:
            vehicle_ids.add(purchase.vehicle_id)
    for vid in vehicle_ids:
        try:
            position = get_vehicle_financial_position(
                actor=actor, company_id=company.pk, vehicle_id=vid, authorized_investor_id=investor.pk,
            )
        except NotFound:
            continue
        confirmed = position.get("confirmed_result")
        if confirmed and not confirmed.get("is_current"):
            return True
    return False


def _exit_profit_paid_for_sale(*, company, investor_id, sale):
    if investor_id is None or sale is None:
        return Decimal("0.00")
    sale_date = timezone.localdate(sale.sold_at, INVESTOR_PROFIT_TIME_ZONE)
    return InvestorExitProfitPayment.objects.filter(
        tenant=company,
        exit_request__investor_id=investor_id,
        position__reconciliation__period_start__lte=sale_date,
        position__reconciliation__period_end__gte=sale_date,
    ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")


def _investor_profit_period_for_sale(*, company, investor_id, sale):
    """Resolve the Investor profit calendar period containing sale.sold_at (IST)."""
    from apps.investment.finance import investor_profit_period_for_date

    if investor_id is None or sale is None:
        return None
    configured = list(
        InvestorProfitCalendarConfiguration.objects.filter(
            tenant=company, investor_id=investor_id,
        ).order_by("effective_start", "version", "id")
    )
    if configured:
        calendar_versions = [
            {
                "effective_start": row.effective_start.isoformat(),
                "duration_months": row.duration_months,
                "version": row.version,
            }
            for row in configured
        ]
    else:
        first_credit_at = (
            with_effective_fund_credit_state(
                InvestorFundCredit.objects.filter(tenant=company, reversal__isnull=True)
            )
            .filter(current_investor_id=investor_id)
            .order_by("effective_effective_at", "id")
            .values_list("effective_effective_at", flat=True)
            .first()
        )
        if not first_credit_at:
            return None
        first_credit_date = timezone.localdate(first_credit_at, INVESTOR_PROFIT_TIME_ZONE)
        calendar_versions = [{
            "effective_start": first_credit_date.isoformat(),
            "duration_months": 6,
            "version": 1,
        }]
    sale_date = timezone.localdate(sale.sold_at, INVESTOR_PROFIT_TIME_ZONE)
    return investor_profit_period_for_date(sale_date, calendar_versions)


def _investor_sale_profit_remaining(*, company, investor_id, result, sale):
    """Return (effective_remaining, paid_total, offset_total, future_adjusted, exit_profit_paid, overdraft_refill_total).

    Effective remaining is capped by both the individual Sale share and the
    enclosing profit period's remaining payable pool after confirmed Interim advances.
    """
    from datetime import date, datetime, time, timedelta
    from apps.investment.finance import exact_money_difference
    from apps.investment.period_positions import compute_exit_overpayment_settled_by_period

    paid_total = InvestorVehicleProfitPayment.objects.filter(
        tenant=company,
        investor_id=investor_id,
        result_confirmation__sale_id=sale.pk,
    ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    offset_total = InvestorProfitLossOffset.objects.filter(
        tenant=company,
        investor_id=investor_id,
        profit_result__sale_id=sale.pk,
        reversal__isnull=True,
    ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    future_adjusted = InvestorProfitFutureAdjustment.objects.filter(
        tenant=company, profit_result__sale_id=sale.pk,
    ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    overdraft_refill_total = InvestorProfitOverdraftRefill.objects.filter(
        tenant=company,
        investor_id=investor_id,
        sale_id=sale.pk,
    ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    exit_profit_paid = _exit_profit_paid_for_sale(
        company=company, investor_id=investor_id, sale=sale,
    )
    deal_remaining = exact_money_difference(
        result.investor_share_amount, paid_total, offset_total, future_adjusted, overdraft_refill_total,
    )
    period = _investor_profit_period_for_sale(company=company, investor_id=investor_id, sale=sale)
    if period is not None:
        period_start = date.fromisoformat(period.start)
        period_end = date.fromisoformat(period.end)
        start_dt = datetime.combine(period_start, time.min, tzinfo=INVESTOR_PROFIT_TIME_ZONE)
        end_dt = datetime.combine(period_end + timedelta(days=1), time.min, tzinfo=INVESTOR_PROFIT_TIME_ZONE)
        latest_by_sale = {}
        for row in (
            VehicleResultConfirmation.objects.filter(
                tenant=company,
                investor_id=investor_id,
                sale__reversal__isnull=True,
                sale__sold_at__gte=start_dt,
                sale__sold_at__lt=end_dt,
            )
            .order_by("sale_id", "-version", "-id")
        ):
            if row.sale_id not in latest_by_sale:
                latest_by_sale[row.sale_id] = row
        profit_rows = [
            row for row in latest_by_sale.values()
            if row.result_kind == VehicleResultConfirmation.ResultKind.PROFIT
        ]
        all_sale_ids = list(latest_by_sale.keys())
        with localcontext() as context:
            context.prec = 80
            period_gross_profit = sum(
                (Decimal(row.investor_share_amount) for row in profit_rows),
                Decimal("0.00"),
            )
        if all_sale_ids:
            period_deal_paid = InvestorVehicleProfitPayment.objects.filter(
                tenant=company, investor_id=investor_id, result_confirmation__sale_id__in=all_sale_ids,
            ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
            period_offsets = InvestorProfitLossOffset.objects.filter(
                tenant=company, investor_id=investor_id, profit_result__sale_id__in=all_sale_ids, reversal__isnull=True,
            ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        else:
            period_deal_paid = Decimal("0.00")
            period_offsets = Decimal("0.00")
        period_interim_paid = InvestorInterimPayment.objects.filter(
            tenant=company,
            investor_id=investor_id,
            reversal__isnull=True,
            effective_at__gte=start_dt,
            effective_at__lt=end_dt,
        ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        period_future_applied = InvestorProfitFutureAdjustment.objects.filter(
            tenant=company,
            profit_position__reconciliation__investor_id=investor_id,
            profit_position__reconciliation__period_start=period_start,
            profit_position__reconciliation__period_end=period_end,
        ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        period_recovery_received = InvestorProfitRecoveryReceipt.objects.filter(
            tenant=company,
            position__reconciliation__investor_id=investor_id,
            position__reconciliation__period_start=period_start,
            position__reconciliation__period_end=period_end,
        ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        period_future_recovered = InvestorProfitFutureAdjustment.objects.filter(
            tenant=company,
            recoverable_position__reconciliation__investor_id=investor_id,
            recoverable_position__reconciliation__period_start=period_start,
            recoverable_position__reconciliation__period_end=period_end,
        ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        period_exit_paid = InvestorExitProfitPayment.objects.filter(
            tenant=company,
            exit_request__investor_id=investor_id,
            position__reconciliation__period_start=period_start,
            position__reconciliation__period_end=period_end,
        ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        period_overdraft_refills = InvestorProfitOverdraftRefill.objects.filter(
            tenant=company,
            investor_id=investor_id,
            sale__reversal__isnull=True,
            sale__sold_at__gte=start_dt,
            sale__sold_at__lt=end_dt,
        ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        period_overpayment_settled = compute_exit_overpayment_settled_by_period(
            tenant_id=company.pk, investor_id=investor_id,
        ).get((period.start, period.end), Decimal("0.00"))
        with localcontext() as context:
            context.prec = 80
            period_credits = (
                Decimal(period_gross_profit)
                + Decimal(period_recovery_received)
                + Decimal(period_future_recovered)
                + Decimal(period_overpayment_settled)
            )
        period_remaining = exact_money_difference(
            period_credits,
            period_deal_paid,
            period_offsets,
            period_interim_paid,
            period_future_applied,
            period_exit_paid,
            period_overdraft_refills,
        )
        effective_remaining = (
            min(deal_remaining, max(Decimal("0.00"), period_remaining))
            if deal_remaining >= 0
            else deal_remaining
        )
    else:
        effective_remaining = deal_remaining
    return (
        effective_remaining, paid_total, offset_total,
        future_adjusted, exit_profit_paid, overdraft_refill_total,
    )


def _has_credit_attribution_review(*, company, investor_id=None, branch_id=None, allowed_branch_ids=None):
    qs = InvestorFundCreditCorrection.objects.filter(
        tenant=company, reconciliation__isnull=True,
    ).filter(
        Q(credit__use_allocations__isnull=False)
        | Q(credit__return_allocations__isnull=False)
        | Q(credit__capital_recovery_allocations__isnull=False)
    )
    if investor_id is not None:
        qs = qs.filter(Q(from_investor_id=investor_id) | Q(to_investor_id=investor_id))
    if branch_id is not None:
        qs = qs.filter(credit__branch_id=branch_id)
    elif allowed_branch_ids is not None:
        qs = qs.filter(credit__branch_id__in=allowed_branch_ids)
    return qs.exists()


def _assert_vehicle_profit_payment_lots_and_refunds_clear(*, company, investor, result, position):
    """Verify credit lots and buyer refunds affecting this Vehicle Sale only."""
    from apps.investment.finance import calculate_investor_only_refund_reserve
    from apps.vehicles.models import VehicleExpense, VehiclePurchase, VehicleSale, VehicleSaleReceipt, VehicleSaleRefund
    from apps.vehicles.services import _purchase_effective_state

    vehicle_source = Q(fund_use__purchase__vehicle_id=result.vehicle_id) | Q(fund_use__expense__vehicle_id=result.vehicle_id)
    adjustment_source = (
        Q(purchase_correction__purchase__vehicle_id=result.vehicle_id)
        | Q(expense_correction__expense__vehicle_id=result.vehicle_id)
        | Q(expense_reversal__expense__vehicle_id=result.vehicle_id)
        | Q(purchase_reversal__purchase__vehicle_id=result.vehicle_id)
    )
    affected_credit_ids = (
        set(InvestorFundUseAllocation.objects.filter(vehicle_source, tenant=company).values_list("credit_id", flat=True))
        | set(InvestorFundUseAdjustment.objects.filter(adjustment_source, tenant=company).values_list("credit_id", flat=True))
        | set(VehicleCapitalRecoveryCreditAllocation.objects.filter(
            tenant=company, recovery__sale_id=result.sale_id, recovery__reversal__isnull=True,
        ).values_list("credit_id", flat=True))
    )
    if affected_credit_ids and InvestorFundCreditCorrection.objects.filter(
        tenant=company, credit_id__in=affected_credit_ids, reconciliation__isnull=True,
    ).filter(
        Q(credit__use_allocations__isnull=False)
        | Q(credit__return_allocations__isnull=False)
        | Q(credit__capital_recovery_allocations__isnull=False)
    ).exists():
        raise DomainConflict(
            "Fund attribution with historical allocations requires review.",
            code="RECOVERY_REFUND_REVIEW_REQUIRED",
        )
    if affected_credit_ids:
        unreconciled_corrected_credits = set(
            InvestorFundCreditCorrection.objects.filter(
                tenant=company, credit_id__in=affected_credit_ids, reconciliation__isnull=True,
            ).values_list("credit_id", flat=True)
        )
        reconciled_corrected_credits = (
            set(
                InvestorFundCreditCorrection.objects.filter(
                    tenant=company, credit_id__in=affected_credit_ids, reconciliation__isnull=False,
                ).values_list("credit_id", flat=True)
            )
            - unreconciled_corrected_credits
        )
        owned_ids = set(
            with_current_fund_credit_owner(
                InvestorFundCredit.objects.filter(tenant=company, pk__in=affected_credit_ids)
            ).filter(current_investor_id=investor.pk).values_list("pk", flat=True)
        )
        if VehicleCapitalRecoveryCreditAllocation.objects.filter(
            tenant=company, recovery__sale_id=result.sale_id, recovery__reversal__isnull=True,
        ).exclude(credit_id__in=owned_ids).exclude(credit_id__in=reconciled_corrected_credits).exists():
            raise DomainConflict(
                "Recovered credit attribution requires review.",
                code="RECOVERY_REFUND_REVIEW_REQUIRED",
            )

    sale = VehicleSale.objects.filter(tenant=company, pk=result.sale_id).prefetch_related("corrections").first()
    recoveries = list(VehicleCapitalRecovery.objects.filter(
        tenant=company, investor=investor, sale_id=result.sale_id, reversal__isnull=True,
    ).order_by("created_at", "id"))
    if not recoveries:
        return
    if VehicleSaleRefund.objects.filter(
        tenant=company, sale_id=result.sale_id, principal_classification__isnull=True,
    ).exists():
        raise DomainConflict(
            "Actual Buyer refund allocation requires review.",
            code="RECOVERY_REFUND_REVIEW_REQUIRED",
        )
    purchase = VehiclePurchase.objects.filter(tenant=company, vehicle_id=result.vehicle_id).prefetch_related("corrections").first()
    effective_investor_id = _purchase_effective_state(purchase)["investor_id"] if purchase else None
    if purchase is None or effective_investor_id != investor.pk:
        raise DomainConflict("Vehicle funding ownership requires review.", code="RECOVERY_REFUND_REVIEW_REQUIRED")
    first_recovery = recoveries[0].created_at
    from apps.inventory.models import StockMovement
    returned_expense_qs = StockMovement.objects.filter(
        vehicle_expense_id=OuterRef("pk"),
        movement_type=StockMovement.MovementType.RETURN_IN,
    )
    expenses = list(
        VehicleExpense.objects.filter(
            tenant=company, vehicle_id=result.vehicle_id, reversal__isnull=True, is_post_settlement=False,
        ).filter(~Exists(returned_expense_qs)).prefetch_related("corrections")
    )
    if purchase.corrections.filter(
        created_at__gt=first_recovery, is_deferred_funding=False, is_post_recovery_reconciled=False,
    ).exists() or any(
        (exp.created_at > first_recovery and not exp.is_post_recovery_reconciled)
        or any(
            row.created_at > first_recovery and not row.is_post_recovery_reconciled
            for row in exp.corrections.all()
        )
        for exp in expenses
    ):
        raise DomainConflict("Vehicle funding changed after recovery.", code="RECOVERY_REFUND_REVIEW_REQUIRED")
    running = Decimal(position.get("running_capital_cost") or "0.00")
    sale_corrections = list(sale.corrections.all()) if sale else []
    current_sale = max(sale_corrections, key=lambda row: (row.version, str(row.pk)), default=None)
    price = current_sale.sale_price if current_sale else sale.sale_price
    received = VehicleSaleReceipt.objects.filter(tenant=company, sale_id=result.sale_id).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    refunded = VehicleSaleRefund.objects.filter(tenant=company, sale_id=result.sale_id).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    if refunded > received:
        raise DomainConflict("Buyer refunds exceed received money.", code="RECOVERY_REFUND_REVIEW_REQUIRED")
    refund_due = max(Decimal("0.00"), received - refunded - price)
    reviewed = current_sale and VehicleCapitalRecoveryReview.objects.filter(
        tenant=company, recovery__sale_id=result.sale_id, recovery__reversal__isnull=True,
        sale_correction_version=current_sale.version,
    ).exists()
    principal_review = VehiclePrincipalRefundReview.objects.filter(
        tenant=company, recovery__sale_id=result.sale_id, recovery__reversal__isnull=True,
        sale_correction=current_sale,
    ).first() if current_sale else None
    refund_debits = VehiclePrincipalRefundDebit.objects.filter(
        tenant=company, refund__sale_id=result.sale_id,
    ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    if running > 0 and principal_review:
        since_review = refund_debits - principal_review.principal_debited_before
        due = principal_review.principal_amount - since_review
        if due < 0 or due > refund_due:
            raise DomainConflict("Principal refund review no longer reconciles.", code="RECOVERY_REFUND_REVIEW_REQUIRED")
    elif running > 0 and refund_due > 0:
        raise DomainConflict("Mixed-funded Sale correction requires review.", code="RECOVERY_REFUND_REVIEW_REQUIRED")
    elif running == 0 and refund_due > 0:
        credit_rows = with_current_fund_credit_owner(
            InvestorFundCredit.objects.filter(tenant=company, reversal__isnull=True)
        ).filter(current_investor_id=investor.pk)
        # Keep reserve reconciliation intact for single-lot or multi-lot sales
        reserve_calc = calculate_investor_only_refund_reserve(
            recovered_principal=sum((row.investor_principal for row in recoveries), Decimal("0.00")),
            principal_refunded=refund_debits,
            sale_applied=min(received - refunded, price),
            refund_payable=refund_due,
            fund_balance=Decimal("999999999999.99") if not credit_rows.exists() else Decimal("0.00"),
        )
        if reserve_calc.principal_refund_due > 0:
            raise DomainConflict("Principal refund due must be resolved before Profit payment.", code="RECOVERY_REFUND_REVIEW_REQUIRED")


def create_vehicle_profit_payment(
    *, actor, company_id, result_confirmation_id, account_id, amount,
    effective_at=None, description="", key, path,
):
    from apps.vehicles.models import Vehicle
    from apps.vehicles.services import get_vehicle_financial_position
    from apps.accounting.services import AccountingConflict
    from django.utils import timezone

    preview = VehicleResultConfirmation.objects.select_related(
        "sale", "investor"
    ).filter(tenant_id=company_id, pk=result_confirmation_id).first()
    if preview is None or preview.investor_id is None:
        raise NotFound("Investor Vehicle result not found.")
    requested_amount = Decimal(amount)
    when = effective_at or timezone.now()
    if when > timezone.now():
        raise ValidationError({"effective_at": "An actual Investor Profit payment cannot be future-dated."})
    note = (description or "").strip() or f"Investor Vehicle Profit payment for Vehicle {preview.vehicle_id}"
    body = {
        "result_confirmation_id": str(result_confirmation_id),
        "account_id": str(account_id),
        "amount": format(requested_amount, ".2f"),
        "effective_at": effective_at.isoformat() if effective_at else None,
        "description": note,
    }

    def operation(company, _branch, revisions, locked_actor):
        investor = Investor.objects.select_for_update().filter(
            tenant=company, pk=preview.investor_id, is_active=True,
        ).first()
        if investor is None:
            raise NotFound("Investor not found.")
        if _investor_exit_block_state(company=company, investor=investor) == "SETTLED":
            raise DomainConflict(
                "Deal-level Profit payments are unavailable after Investor Exit settlement.",
                code="INVESTOR_EXIT_SETTLED",
            )
        if InvestorExitProfitPayment.objects.filter(
            tenant=company, exit_request__investor=investor,
        ).exists():
            raise DomainConflict(
                "Deal-level Profit payments are blocked once an Exit Profit payment exists.",
                code="INVESTOR_EXIT_PROFIT_EXISTS",
            )
        _assert_investor_offsets_current(
            actor=locked_actor, company=company, investor=investor,
        )
        _assert_no_company_capital_overdraft(company=company, investor=investor)
        vehicle = Vehicle.objects.select_for_update().filter(
            tenant=company, pk=preview.vehicle_id,
        ).first()
        if vehicle is None:
            raise NotFound("Vehicle not found.")
        result = VehicleResultConfirmation.objects.select_for_update(
            of=("self",)
        ).filter(tenant=company, pk=result_confirmation_id, vehicle=vehicle).first()
        latest = VehicleResultConfirmation.objects.filter(
            tenant=company, vehicle=vehicle,
        ).order_by("-version", "-id").first()
        if result is None or latest is None or latest.pk != result.pk:
            raise DomainConflict(
                "A newer Vehicle result exists; reload before recording a payment.",
                code="VEHICLE_RESULT_STALE",
            )
        position = get_vehicle_financial_position(
            actor=locked_actor, company_id=company.pk, vehicle_id=vehicle.pk,
        )
        current_result = position.get("confirmed_result") or {}
        if (
            result.result_kind != VehicleResultConfirmation.ResultKind.PROFIT
            or result.investor_id is None
            or str(current_result.get("id")) != str(result.pk)
            or not current_result.get("is_current")
        ):
            raise DomainConflict(
                "Only the current verified positive Investor result can be paid.",
                code="VEHICLE_RESULT_NOT_CURRENT_PROFIT",
            )

        remaining, paid_total, offset_total, _, _, _ = _investor_sale_profit_remaining(
            company=company, investor_id=investor.pk, result=result, sale=result.sale,
        )
        if requested_amount <= 0:
            raise ValidationError({"amount": "Payment amount must be greater than zero."})
        if requested_amount > remaining:
            raise AccountingConflict(
                "Payment exceeds the unpaid Investor share for this Vehicle Sale.",
                code="INVESTOR_PROFIT_PAYMENT_EXCEEDS_BALANCE",
            )
        recovery = position.get("capital_recovery") or {}
        if (
            Decimal(position["buyer_receivable"] or "0") != 0
            or Decimal(position["buyer_refund_payable"] or "0") != 0
            or not recovery.get("is_complete")
        ):
            raise DomainConflict(
                "Confirm the current source-linked Investor principal and Company Running Capital recovery, "
                "then resolve Buyer balances before Profit payment.",
                code="VEHICLE_CAPITAL_RECOVERY_REQUIRED",
            )
        _assert_vehicle_profit_payment_lots_and_refunds_clear(
            company=company, investor=investor, result=result, position=position,
        )
        branch = result.sale.branch
        account = AccountingAccount.objects.filter(
            tenant=company, pk=account_id, is_active=True,
        ).first()
        if account is None:
            raise NotFound("Cash/Bank account not found.")
        payment = InvestorVehicleProfitPayment(
            tenant=company,
            result_confirmation=result,
            investor=result.investor,
            branch=branch,
            account=account,
            amount=requested_amount,
            effective_at=when,
            actor=locked_actor,
            vehicle_module_revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
            investment_module_revision=revisions[CompanyModuleCode.INVESTMENT],
            description=note,
            source_reference="",
        )
        payment.source_reference = f"INVESTOR-PROFIT-PAYMENT-{payment.pk}"
        payment.save()
        event, movement, accounting_data = record_investor_vehicle_profit_payment(
            tenant=company,
            payment=payment,
            actor=locked_actor,
            accounting_revision=revisions[CompanyModuleCode.ACCOUNTING],
        )
        record_event(
            action="investment.profit.payment.create",
            actor=locked_actor,
            subject=locked_actor,
            company=company,
            resource=payment,
            reason=note,
            metadata={
                "payment_id": str(payment.pk),
                "result_id": str(result.pk),
                "investor_id": str(result.investor_id),
                "vehicle_id": str(vehicle.pk),
                "sale_id": str(result.sale_id),
                "account_id": str(account.pk),
                "branch_id": str(branch.pk),
                "amount": format(requested_amount, ".2f"),
                "accounting_event_id": str(event.pk),
            },
        )
        return DomainMutationResult(201, {
            "payment_id": str(payment.pk),
            "result_confirmation_id": str(result.pk),
            "investor_id": str(result.investor_id),
            "vehicle_id": str(vehicle.pk),
            "sale_id": str(result.sale_id),
            "branch_id": str(branch.pk),
            "account_id": str(account.pk),
            "amount": format(requested_amount, ".2f"),
            "paid_total": format(exact_money_sum(paid_total, requested_amount), ".2f"),
            "loss_offset_total": format(offset_total, ".2f"),
            "remaining_share": format(exact_money_difference(remaining, requested_amount), ".2f"),
            "effective_at": payment.effective_at.isoformat(),
            "accounting_event_id": str(event.pk),
            "movement_id": str(movement.pk),
            "accounting_event": accounting_data,
        })

    return execute_domain_mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        action="investment.profit.payment.create",
        module_codes=(
            CompanyModuleCode.VEHICLE_MANAGEMENT,
            CompanyModuleCode.INVESTMENT,
            CompanyModuleCode.ACCOUNTING,
        ),
        idempotency_model=InvestmentIdempotencyRecord,
        branch_id=preview.sale.branch_id,
        operation=operation,
    )


def create_investor_profit_overdraft_refill(
    *, actor, company_id, result_confirmation_id, reason, key, path,
    amount=None, credit_id=None, effective_at=None,
):
    """Non-cash: apply earned Investor Profit to refill negative Investor Fund lot(s)."""
    from apps.vehicles.models import Vehicle
    from apps.vehicles.services import get_vehicle_financial_position

    preview = VehicleResultConfirmation.objects.select_related(
        "sale", "investor"
    ).filter(tenant_id=company_id, pk=result_confirmation_id).first()
    if preview is None or preview.investor_id is None:
        raise NotFound("Investor Vehicle result not found.")
    note = (reason or "").strip()
    if len(note) < 3:
        raise ValidationError({"reason": "A reason of at least 3 characters is required."})
    requested_amount = Decimal(amount) if amount is not None else None
    if requested_amount is not None and requested_amount <= 0:
        raise ValidationError({"amount": "Refill amount must be greater than zero."})
    when = effective_at or timezone.now()
    if when > timezone.now():
        raise ValidationError({"effective_at": "An overdraft refill cannot be future-dated."})
    if when < preview.sale.sold_at:
        raise ValidationError({"effective_at": "An overdraft refill cannot precede the Vehicle Sale date."})
    body = {
        "result_confirmation_id": str(result_confirmation_id),
        "credit_id": str(credit_id) if credit_id else None,
        "amount": format(requested_amount, ".2f") if requested_amount is not None else None,
        "effective_at": effective_at.isoformat() if effective_at else None,
        "reason": note,
    }

    def operation(company, _branch, revisions, locked_actor):
        investor = Investor.objects.select_for_update().filter(
            tenant=company, pk=preview.investor_id, is_active=True,
        ).first()
        if investor is None:
            raise NotFound("Investor not found.")
        if _investor_exit_block_state(company=company, investor=investor) == "SETTLED":
            raise DomainConflict(
                "Overdraft refills are unavailable after Investor Exit settlement.",
                code="INVESTOR_EXIT_SETTLED",
            )
        _assert_investor_offsets_current(
            actor=locked_actor, company=company, investor=investor,
        )
        vehicle = Vehicle.objects.select_for_update().filter(
            tenant=company, pk=preview.vehicle_id,
        ).first()
        if vehicle is None:
            raise NotFound("Vehicle not found.")
        result = VehicleResultConfirmation.objects.select_for_update(
            of=("self",),
        ).filter(tenant=company, pk=result_confirmation_id, vehicle=vehicle).first()
        latest = VehicleResultConfirmation.objects.filter(
            tenant=company, vehicle=vehicle,
        ).order_by("-version", "-id").first()
        if result is None or latest is None or latest.pk != result.pk:
            raise DomainConflict(
                "A newer Vehicle result exists; reload before applying an overdraft refill.",
                code="VEHICLE_RESULT_STALE",
            )
        position = get_vehicle_financial_position(
            actor=locked_actor, company_id=company.pk, vehicle_id=vehicle.pk,
            authorized_investor_id=investor.pk,
        )
        current_result = position.get("confirmed_result") or {}
        if (
            result.result_kind != VehicleResultConfirmation.ResultKind.PROFIT
            or result.investor_id is None
            or str(current_result.get("id")) != str(result.pk)
            or not current_result.get("is_current")
        ):
            raise DomainConflict(
                "Only the current verified positive Investor result can refill an overdraft.",
                code="VEHICLE_RESULT_NOT_CURRENT_PROFIT",
            )
        recovery = position.get("capital_recovery") or {}
        if (
            Decimal(position["buyer_receivable"] or "0") != 0
            or Decimal(position["buyer_refund_payable"] or "0") != 0
            or not recovery.get("is_complete")
        ):
            raise DomainConflict(
                "Confirm current Capital Recovery and resolve Buyer balances before refilling overdraft.",
                code="VEHICLE_CAPITAL_RECOVERY_REQUIRED",
            )
        _assert_vehicle_profit_payment_lots_and_refunds_clear(
            company=company, investor=investor, result=result, position=position,
        )
        remaining, _, _, _, _, _ = _investor_sale_profit_remaining(
            company=company, investor_id=investor.pk, result=result, sale=result.sale,
        )
        if remaining <= 0:
            raise DomainConflict(
                "No remaining Investor Profit is available to refill overdraft.",
                code="INVESTOR_PROFIT_REFILL_EXCEEDS_PROFIT",
            )
        credits_qs = with_fund_credit_available(
            with_effective_fund_credit_state(
                exclude_reversed_fund_credits(
                    InvestorFundCredit.objects.filter(tenant=company)
                )
            )
        ).filter(current_investor_id=investor.pk)
        credit_rows = list(credits_qs.order_by("effective_effective_at", "created_at", "id"))
        if any(row.fund_available is None for row in credit_rows):
            raise DomainConflict(
                "Fund recovery sources require review.",
                code="FUND_RECOVERY_REVIEW_REQUIRED",
            )
        list(InvestorFundCredit.objects.select_for_update().filter(
            tenant=company, pk__in=[row.pk for row in credit_rows],
        ))
        if credit_id is not None:
            target = next((row for row in credit_rows if str(row.pk) == str(credit_id)), None)
            if target is None:
                raise NotFound("Investor Fund credit lot not found.")
            if Decimal(target.fund_available) >= 0:
                raise DomainConflict(
                    "Selected Fund credit lot is not in overdraft.",
                    code="INVESTOR_CREDIT_NOT_IN_OVERDRAFT",
                )
            target_lots = [target]
        else:
            target_lots = [row for row in credit_rows if Decimal(row.fund_available) < 0]
            if not target_lots:
                raise DomainConflict(
                    "No Company Capital overdraft exists on this Investor's Fund.",
                    code="INVESTOR_NO_OVERDRAFT",
                )
        with localcontext() as context:
            context.prec = 80
            max_overdraft = sum((-Decimal(row.fund_available) for row in target_lots), Decimal("0.00"))
        if requested_amount is None:
            apply_total = min(max_overdraft, remaining)
        else:
            if requested_amount > remaining:
                raise DomainConflict(
                    "Refill exceeds remaining unpaid Investor Profit.",
                    code="INVESTOR_PROFIT_REFILL_EXCEEDS_PROFIT",
                )
            if requested_amount > max_overdraft:
                raise DomainConflict(
                    "Refill exceeds the negative balance on the target Fund credit lot(s).",
                    code="INVESTOR_PROFIT_REFILL_EXCEEDS_OVERDRAFT",
                )
            apply_total = requested_amount
        pending = apply_total
        created_rows = []
        for lot in target_lots:
            if pending <= 0:
                break
            lot_deficit = -Decimal(lot.fund_available)
            portion = min(lot_deficit, pending)
            if portion <= 0:
                continue
            refill = InvestorProfitOverdraftRefill.objects.create(
                tenant=company,
                investor=investor,
                result_confirmation=result,
                sale=result.sale,
                credit=lot,
                amount=portion,
                reason=note,
                effective_at=when,
                actor=locked_actor,
                investment_revision=revisions[CompanyModuleCode.INVESTMENT],
                vehicle_revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
            )
            record_event(
                action="investment.profit.overdraft_refill",
                actor=locked_actor,
                subject=locked_actor,
                company=company,
                branch=result.sale.branch,
                resource=refill,
                reason=note,
                metadata={
                    "refill_id": str(refill.pk),
                    "result_id": str(result.pk),
                    "investor_id": str(investor.pk),
                    "vehicle_id": str(vehicle.pk),
                    "sale_id": str(result.sale_id),
                    "credit_id": str(lot.pk),
                    "amount": format(portion, ".2f"),
                    "cash_movement_created": False,
                },
            )
            created_rows.append(refill)
            pending -= portion
        updated_credits = list(
            with_fund_credit_available(
                with_effective_fund_credit_state(
                    exclude_reversed_fund_credits(InvestorFundCredit.objects.filter(tenant=company))
                )
            ).filter(current_investor_id=investor.pk)
        )
        overdraft_remaining = sum(
            (-Decimal(row.fund_available) for row in updated_credits if Decimal(row.fund_available) < 0),
            Decimal("0.00"),
        )
        new_remaining_profit, _, _, _, _, total_refilled = _investor_sale_profit_remaining(
            company=company, investor_id=investor.pk, result=result, sale=result.sale,
        )
        return DomainMutationResult(201, {
            "result_confirmation_id": str(result.pk),
            "investor_id": str(investor.pk),
            "vehicle_id": str(vehicle.pk),
            "sale_id": str(result.sale_id),
            "applied_amount": format(apply_total, ".2f"),
            "total_refill_on_sale": format(total_refilled, ".2f"),
            "remaining_profit": format(new_remaining_profit, ".2f"),
            "overdraft_remaining": format(overdraft_remaining, ".2f"),
            "refills": [
                {
                    "id": str(row.pk),
                    "credit_id": str(row.credit_id),
                    "amount": format(row.amount, ".2f"),
                    "effective_at": row.effective_at.isoformat(),
                }
                for row in created_rows
            ],
        })

    return execute_domain_mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        action="investment.profit.overdraft_refill",
        module_codes=(
            CompanyModuleCode.VEHICLE_MANAGEMENT,
            CompanyModuleCode.INVESTMENT,
        ),
        idempotency_model=InvestmentIdempotencyRecord,
        branch_id=preview.sale.branch_id,
        operation=operation,
    )


def _assert_investor_offsets_current(*, actor, company, investor):
    """Block new offsets/payouts while an affected confirmed result is stale."""
    from apps.vehicles.services import get_vehicle_financial_position

    offsets = list(
        InvestorProfitLossOffset.objects.filter(
            tenant=company, investor=investor, reversal__isnull=True,
        ).select_related("loss_result", "profit_result")
    )
    from apps.investment.models import InvestorExitLossApplication
    exit_loss_results = list(
        VehicleResultConfirmation.objects.filter(
            tenant=company,
            pk__in=InvestorExitLossApplication.objects.filter(
                tenant=company, exit_request__investor=investor,
            ).values("loss_result_id"),
        ).select_related("sale")
    )
    result_by_id = {}
    for offset in offsets:
        result_by_id[offset.loss_result_id] = offset.loss_result
        result_by_id[offset.profit_result_id] = offset.profit_result
    for result in exit_loss_results:
        result_by_id[result.pk] = result

    current_by_vehicle = {}
    for result in result_by_id.values():
        if result.vehicle_id not in current_by_vehicle:
            try:
                current_by_vehicle[result.vehicle_id] = get_vehicle_financial_position(
                    actor=actor,
                    company_id=company.pk,
                    vehicle_id=result.vehicle_id,
                    authorized_investor_id=investor.pk,
                ).get("confirmed_result")
            except NotFound:
                current_by_vehicle[result.vehicle_id] = None
        current = current_by_vehicle[result.vehicle_id]
        if not current or current.get("id") != str(result.pk) or not current.get("is_current"):
            raise DomainConflict(
                "An earlier Investor Loss/Profit offset needs review after a Vehicle correction.",
                code="INVESTOR_PROFIT_OFFSET_REVIEW_REQUIRED",
            )


def list_profit_loss_offset_targets(*, actor, company_id, loss_result_id):
    """List only authorized, current unpaid Profit results available for a Loss offset."""
    from apps.vehicles.services import get_vehicle_financial_position

    loss = VehicleResultConfirmation.objects.select_related(
        "sale", "vehicle", "investor",
    ).filter(tenant_id=company_id, pk=loss_result_id).first()
    if loss is None or loss.investor_id is None:
        raise NotFound("Investor Vehicle result not found.")
    company, scope, _ = read_scope(
        actor=actor,
        company_id=company_id,
        action="investment.profit.loss_offset.read",
        branch_id=loss.sale.branch_id,
    )
    if (
        loss.result_kind != VehicleResultConfirmation.ResultKind.LOSS
        or Decimal(loss.investor_share_amount) >= 0
    ):
        raise ValidationError({"loss_result_id": "Choose a confirmed Investor Loss result."})

    loss_position = get_vehicle_financial_position(
        actor=actor,
        company_id=company.pk,
        vehicle_id=loss.vehicle_id,
        authorized_investor_id=loss.investor_id,
    )
    current_loss = loss_position.get("confirmed_result") or {}
    if current_loss.get("id") != str(loss.pk) or not current_loss.get("is_current"):
        raise DomainConflict(
            "The confirmed Loss no longer matches current Vehicle records.",
            code="VEHICLE_RESULT_STALE",
        )
    _assert_investor_offsets_current(
        actor=actor, company=company, investor=loss.investor,
    )

    loss_offset_total = InvestorProfitLossOffset.objects.filter(
        tenant=company, investor=loss.investor, loss_result__sale_id=loss.sale_id, reversal__isnull=True,
    ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    exit_loss_total = InvestorExitLossApplication.objects.filter(
        tenant=company, loss_result__sale_id=loss.sale_id,
    ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    offsetable_loss, _ = _effective_offsetable_investor_loss(company=company, loss_result=loss)
    loss_remaining = max(
        Decimal("0.00"),
        exact_money_difference(offsetable_loss, loss_offset_total, exit_loss_total),
    )
    target_options = []
    if (
        loss_remaining > 0
        and _investor_exit_block_state(company=company, investor=loss.investor) != "SETTLED"
        and not InvestorExitProfitPayment.objects.filter(tenant=company, exit_request__investor=loss.investor).exists()
    ):
        candidates = VehicleResultConfirmation.objects.filter(
            tenant=company,
            investor=loss.investor,
        ).select_related("sale", "vehicle").order_by("vehicle_id", "-version", "-id")
        seen_vehicle_ids = set()
        allowed_branch_ids = scope.allowed_branch_ids
        for candidate in candidates.iterator(chunk_size=100):
            if candidate.vehicle_id in seen_vehicle_ids:
                continue
            seen_vehicle_ids.add(candidate.vehicle_id)
            if (
                candidate.result_kind != VehicleResultConfirmation.ResultKind.PROFIT
                or Decimal(candidate.investor_share_amount) <= 0
            ):
                continue
            if candidate.vehicle_id == loss.vehicle_id:
                continue
            if not scope.is_company_reader and candidate.sale.branch_id not in allowed_branch_ids:
                continue
            try:
                position = get_vehicle_financial_position(
                    actor=actor,
                    company_id=company.pk,
                    vehicle_id=candidate.vehicle_id,
                    authorized_investor_id=loss.investor_id,
                )
            except NotFound:
                continue
            confirmed = position.get("confirmed_result") or {}
            sale_date = position.get("sale_effective_date")
            if (
                confirmed.get("id") != str(candidate.pk)
                or not confirmed.get("is_current")
                or confirmed.get("result_kind") != VehicleResultConfirmation.ResultKind.PROFIT
                or not sale_date
            ):
                continue
            remaining = Decimal(confirmed.get("investor_profit_remaining", "0.00"))
            if remaining <= 0:
                continue
            target_options.append({
                "result_id": str(candidate.pk),
                "vehicle_id": str(candidate.vehicle_id),
                "registration": candidate.vehicle.registration,
                "model": candidate.vehicle.model,
                "sale_branch_id": str(candidate.sale.branch_id),
                "sale_date": sale_date,
                "investor_share_amount": format(
                    Decimal(candidate.investor_share_amount), ".2f",
                ),
                "remaining_amount": format(remaining, ".2f"),
            })

    target_options.sort(key=lambda row: (row["sale_date"], row["registration"], row["result_id"]))
    return {
        "loss_result_id": str(loss.pk),
        "loss_remaining_amount": format(loss_remaining, ".2f"),
        "target_options": target_options,
    }


def create_profit_loss_offset(
    *, actor, company_id, loss_result_id, profit_result_id, amount, reason, key, path,
):
    """Apply an explicitly approved Investor loss against unpaid Vehicle Profit."""
    from apps.vehicles.models import Vehicle
    from apps.vehicles.services import get_vehicle_financial_position

    loss_preview = VehicleResultConfirmation.objects.select_related(
        "sale", "investor",
    ).filter(tenant_id=company_id, pk=loss_result_id).first()
    profit_preview = VehicleResultConfirmation.objects.select_related(
        "sale", "investor",
    ).filter(tenant_id=company_id, pk=profit_result_id).first()
    if (
        loss_preview is None
        or profit_preview is None
        or loss_preview.investor_id is None
        or loss_preview.investor_id != profit_preview.investor_id
    ):
        raise NotFound("Investor Vehicle result not found.")

    requested_amount = Decimal(amount)
    note = (reason or "").strip()
    body = {
        "loss_result_id": str(loss_result_id),
        "profit_result_id": str(profit_result_id),
        "amount": format(requested_amount, ".2f"),
        "reason": note,
    }
    loss_branch_id = loss_preview.sale.branch_id
    profit_branch_id = profit_preview.sale.branch_id
    cross_branch = loss_branch_id != profit_branch_id
    action = (
        "investment.profit.loss_offset.cross_branch"
        if cross_branch else "investment.profit.loss_offset.create"
    )
    audit_action = (
        "investment.profit.loss_offset.cross"
        if cross_branch else "investment.profit.loss_offset.create"
    )

    def operation(company, _branch, revisions, locked_actor):
        investor = Investor.objects.select_for_update().filter(
            tenant=company, pk=loss_preview.investor_id, is_active=True,
        ).first()
        if investor is None:
            raise NotFound("Investor not found.")
        if _investor_exit_block_state(company=company, investor=investor) == "SETTLED":
            raise DomainConflict(
                "Profit/Loss offsets are unavailable after Investor Exit settlement.",
                code="INVESTOR_EXIT_SETTLED",
            )
        if InvestorExitProfitPayment.objects.filter(
            tenant=company, exit_request__investor=investor,
        ).exists():
            raise DomainConflict(
                "Profit/Loss offsets are blocked once an Exit Profit payment exists.",
                code="INVESTOR_EXIT_PROFIT_EXISTS",
            )

        vehicle_ids = sorted({loss_preview.vehicle_id, profit_preview.vehicle_id}, key=str)
        locked_vehicles = list(
            Vehicle.objects.select_for_update().filter(
                tenant=company, pk__in=vehicle_ids,
            ).order_by("id")
        )
        if {row.pk for row in locked_vehicles} != set(vehicle_ids):
            raise NotFound("Vehicle not found.")
        results = {
            str(row.pk): row
            for row in VehicleResultConfirmation.objects.select_for_update(
                of=("self",)
            ).filter(
                tenant=company,
                pk__in=(loss_result_id, profit_result_id),
            ).select_related("sale", "investor").order_by("id")
        }
        loss = results.get(str(loss_result_id))
        profit = results.get(str(profit_result_id))
        if loss is None or profit is None:
            raise NotFound("Investor Vehicle result not found.")
        if (
            loss.investor_id != investor.pk
            or profit.investor_id != investor.pk
            or loss.result_kind != VehicleResultConfirmation.ResultKind.LOSS
            or profit.result_kind != VehicleResultConfirmation.ResultKind.PROFIT
            or Decimal(loss.investor_share_amount) >= 0
            or Decimal(profit.investor_share_amount) <= 0
        ):
            raise ValidationError({
                "profit_result_id": "Choose a later confirmed positive result for the same Investor."
            })

        _assert_investor_offsets_current(
            actor=locked_actor, company=company, investor=investor,
        )
        current_positions = {}
        for row in (loss, profit):
            current_positions[row.vehicle_id] = get_vehicle_financial_position(
                actor=locked_actor,
                company_id=company.pk,
                vehicle_id=row.vehicle_id,
                authorized_investor_id=investor.pk,
            )
        loss_position = current_positions[loss.vehicle_id]
        profit_position = current_positions[profit.vehicle_id]
        loss_current = loss_position.get("confirmed_result") or {}
        profit_current = profit_position.get("confirmed_result") or {}
        if (
            loss_current.get("id") != str(loss.pk)
            or not loss_current.get("is_current")
            or profit_current.get("id") != str(profit.pk)
            or not profit_current.get("is_current")
        ):
            raise DomainConflict(
                "Both Vehicle results must still match their current source records.",
                code="VEHICLE_RESULT_STALE",
            )
        loss_sale_date = loss_position.get("sale_effective_date")
        profit_sale_date = profit_position.get("sale_effective_date")
        if not loss_sale_date or not profit_sale_date:
            raise ValidationError({
                "profit_result_id": "Both Vehicle results must have a Sale date."
            })

        loss_offset_total = InvestorProfitLossOffset.objects.filter(
            tenant=company, investor=investor, loss_result__sale_id=loss.sale_id, reversal__isnull=True,
        ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        exit_loss_total = InvestorExitLossApplication.objects.filter(
            tenant=company, loss_result__sale_id=loss.sale_id,
        ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        offsetable_loss, _ = _effective_offsetable_investor_loss(company=company, loss_result=loss)
        loss_remaining = exact_money_difference(
            offsetable_loss, loss_offset_total, exit_loss_total,
        )
        profit_remaining, _, _, _, _, _ = _investor_sale_profit_remaining(
            company=company, investor_id=investor.pk, result=profit, sale=profit.sale,
        )
        if requested_amount <= 0:
            raise ValidationError({"amount": "Offset amount must be greater than zero."})
        if loss_remaining < 0:
            raise DomainConflict(
                "Existing Loss settlements exceed the current confirmed Loss and require review.",
                code="INVESTOR_LOSS_SETTLEMENT_REVIEW_REQUIRED",
            )
        if requested_amount > loss_remaining:
            raise DomainConflict(
                "Offset exceeds the Investor's remaining confirmed Loss.",
                code="INVESTOR_LOSS_OFFSET_EXCEEDS_LOSS",
            )
        if requested_amount > profit_remaining:
            raise DomainConflict(
                "Offset exceeds the unpaid Investor Profit for this Vehicle Sale.",
                code="INVESTOR_LOSS_OFFSET_EXCEEDS_PROFIT",
            )

        offset = InvestorProfitLossOffset.objects.create(
            tenant=company,
            loss_result=loss,
            profit_result=profit,
            investor=investor,
            branch=profit.sale.branch,
            amount=requested_amount,
            effective_at=timezone.now(),
            actor=locked_actor,
            vehicle_module_revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
            investment_module_revision=revisions[CompanyModuleCode.INVESTMENT],
            reason=note,
        )
        record_event(
            action=audit_action,
            actor=locked_actor,
            subject=locked_actor,
            company=company,
            branch=profit.sale.branch,
            resource=offset,
            reason=note,
            metadata={
                "offset_id": str(offset.pk),
                "investor_id": str(investor.pk),
                "loss_result_id": str(loss.pk),
                "profit_result_id": str(profit.pk),
                "loss_vehicle_id": str(loss.vehicle_id),
                "profit_vehicle_id": str(profit.vehicle_id),
                "loss_branch_id": str(loss.sale.branch_id),
                "profit_branch_id": str(profit.sale.branch_id),
                "amount": format(requested_amount, ".2f"),
                "cash_movement_created": False,
            },
        )
        return DomainMutationResult(201, {
            "offset_id": str(offset.pk),
            "investor_id": str(investor.pk),
            "loss_result_id": str(loss.pk),
            "profit_result_id": str(profit.pk),
            "branch_id": str(profit.sale.branch_id),
            "amount": format(requested_amount, ".2f"),
            "loss_remaining": format(exact_money_difference(loss_remaining, requested_amount), ".2f"),
            "profit_remaining": format(exact_money_difference(profit_remaining, requested_amount), ".2f"),
            "cash_movement_created": False,
        })

    return execute_domain_mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        action=action,
        module_codes=(
            CompanyModuleCode.VEHICLE_MANAGEMENT,
            CompanyModuleCode.INVESTMENT,
        ),
        idempotency_model=InvestmentIdempotencyRecord,
        branch_id=profit_branch_id,
        operation=operation,
    )


def reverse_profit_loss_offset(*, actor, company_id, offset_id, reason, key, path):
    """Append an explicit reversal of an InvestorProfitLossOffset so modified deals can re-offset."""
    from apps.vehicles.models import Vehicle

    note = (reason or "").strip()
    if len(note) < 3:
        raise ValidationError({"reason": "A reason of at least 3 characters is required."})
    offset_preview = InvestorProfitLossOffset.objects.filter(
        tenant_id=company_id, pk=offset_id,
    ).select_related("branch", "loss_result__sale", "profit_result__sale").first()
    if offset_preview is None:
        raise NotFound("Investor Profit/Loss offset not found.")
    cross_branch = (
        offset_preview.loss_result.sale.branch_id
        != offset_preview.profit_result.sale.branch_id
    )
    action = (
        "investment.profit.loss_offset.cross_branch"
        if cross_branch
        else "investment.profit.loss_offset.reverse"
    )
    body = {"offset_id": str(offset_id), "reason": note}

    def operation(company, branch, revisions, locked_actor):
        offset = (
            InvestorProfitLossOffset.objects.select_for_update(of=("self",))
            .filter(tenant=company, pk=offset_id)
            .select_related("loss_result", "profit_result", "investor", "branch")
            .first()
        )
        if offset is None:
            raise NotFound("Investor Profit/Loss offset not found.")
        if InvestorProfitLossOffsetReversal.objects.filter(offset=offset).exists():
            raise DomainConflict("This Profit/Loss offset has already been reversed.", code="OFFSET_ALREADY_REVERSED")
        investor = Investor.objects.select_for_update().filter(
            tenant=company, pk=offset.investor_id, is_active=True,
        ).first()
        if investor is None:
            raise NotFound("Investor not found.")
        if _investor_exit_block_state(company=company, investor=investor) == "SETTLED":
            raise DomainConflict(
                "Profit/Loss offset reversals are unavailable after Investor Exit settlement.",
                code="INVESTOR_EXIT_SETTLED",
            )
        if InvestorExitProfitPayment.objects.filter(
            tenant=company, exit_request__investor=investor,
        ).exists():
            raise DomainConflict(
                "Profit/Loss offset reversals are blocked once an Exit Profit payment exists.",
                code="INVESTOR_EXIT_PROFIT_EXISTS",
            )
        vehicle_ids = sorted({offset.loss_result.vehicle_id, offset.profit_result.vehicle_id}, key=str)
        list(Vehicle.objects.select_for_update().filter(tenant=company, pk__in=vehicle_ids).order_by("id"))

        reversal = InvestorProfitLossOffsetReversal.objects.create(
            tenant=company,
            offset=offset,
            investor=investor,
            branch=offset.branch,
            amount=offset.amount,
            effective_at=timezone.now(),
            reason=note,
            actor=locked_actor,
            vehicle_module_revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
            investment_module_revision=revisions[CompanyModuleCode.INVESTMENT],
        )
        record_event(
            action="investment.profit.loss_offset.reverse",
            actor=locked_actor,
            subject=locked_actor,
            company=company,
            branch=offset.branch,
            resource=reversal,
            resource_type="investment.loss_offset_rev",
            reason=note,
            metadata={
                "offset_id": str(offset.pk),
                "reversal_id": str(reversal.pk),
                "investor_id": str(investor.pk),
                "loss_result_id": str(offset.loss_result_id),
                "profit_result_id": str(offset.profit_result_id),
                "amount": format(offset.amount, ".2f"),
                "cash_movement_created": False,
            },
        )
        return DomainMutationResult(
            201,
            {
                "id": str(reversal.pk),
                "offset_id": str(offset.pk),
                "investor_id": str(investor.pk),
                "loss_result_id": str(offset.loss_result_id),
                "profit_result_id": str(offset.profit_result_id),
                "amount": format(reversal.amount, ".2f"),
                "effective_at": reversal.effective_at.isoformat(),
                "reason": reversal.reason,
                "cash_movement_created": False,
            },
        )

    return execute_domain_mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        action=action,
        module_codes=(CompanyModuleCode.VEHICLE_MANAGEMENT, CompanyModuleCode.INVESTMENT),
        idempotency_model=InvestmentIdempotencyRecord,
        branch_id=None if cross_branch else offset_preview.branch_id,
        operation=operation,
    )


def _date_value(value):
    if value is None:
        value = timezone.now()
    if timezone.is_naive(value):
        raise ValidationError({"effective_at": "An aware timestamp is required."})
    if value > timezone.now():
        raise ValidationError(
            {"effective_at": "An actual Fund cash movement cannot be future-dated."}
        )
    return value


def _investor_default_fund_account(investor):
    """Return (account_id, account_label) for this Investor's active Fund Credit bank, or (None, None)."""
    candidates = (
        InvestorFundCredit.objects.filter(
            Q(investor_id=investor.pk) | Q(attribution_corrections__to_investor_id=investor.pk),
            tenant_id=investor.tenant_id,
            reversal__isnull=True,
        )
        .distinct()
        .order_by("-effective_at", "-created_at", "-pk")
        .prefetch_related(
            "attribution_corrections",
            "amendments__new_account",
            "accounting_source_link__event__movements__account",
        )
    )
    for credit in candidates:
        corrections = sorted(credit.attribution_corrections.all(), key=lambda row: (row.version, str(row.pk)))
        current_investor_id = corrections[-1].to_investor_id if corrections else credit.investor_id
        if current_investor_id != investor.pk:
            continue
        amendments = sorted(credit.amendments.all(), key=lambda row: (row.version, str(row.pk)))
        if amendments:
            account = amendments[-1].new_account
        else:
            try:
                link = credit.accounting_source_link
            except AccountingSourceLink.DoesNotExist:
                link = None
            if link is not None and link.event_id is not None:
                movements = list(link.event.movements.all())
                account = movements[0].account if movements else None
            else:
                account = None
        if account is not None and account.tenant_id == investor.tenant_id and account.is_active:
            return str(account.pk), account.label
    return None, None


def _investor_data(investor):
    try:
        next_cycle = investor.next_cycle_investor
    except ObjectDoesNotExist:
        next_cycle = None
    default_fund_account_id, default_fund_account_label = _investor_default_fund_account(investor)
    return {
        "id": str(investor.pk),
        "company_id": str(investor.tenant_id),
        "name": investor.name,
        "is_active": investor.is_active,
        "default_fund_account_id": default_fund_account_id,
        "default_fund_account_label": default_fund_account_label,
        "cycle_number": getattr(investor, "cycle_number", 1),
        "previous_cycle_investor_id": (
            str(investor.previous_cycle_investor_id)
            if getattr(investor, "previous_cycle_investor_id", None) else None
        ),
        "next_cycle_investor_id": str(next_cycle.pk) if next_cycle else None,
        "created_at": investor.created_at.isoformat(),
        "updated_at": investor.updated_at.isoformat(),
    }


def _profit_share_agreement_data(row):
    return {
        "id": str(row.pk),
        "company_id": str(row.tenant_id),
        "investor_id": str(row.investor_id),
        "share_percentage": format(row.share_percentage, ".4f"),
        "effective_at": row.effective_at.isoformat(),
        "recorded_at": row.created_at.isoformat(),
        "actor_id": str(row.actor_id),
    }


def list_profit_share_agreements(*, actor, company_id, investor_id):
    company = Tenant.objects.filter(pk=company_id, is_active=True).first()
    if company is None:
        raise NotFound("Company not found.")
    investor = Investor.objects.filter(tenant=company, pk=investor_id).first()
    if investor is None:
        raise NotFound("Investor not found.")
    require_action(
        actor, "investment.profile.read", company=company, resource=investor
    )
    rows = InvestorProfitShareAgreement.objects.filter(
        tenant=company, investor=investor
    ).order_by("effective_at", "id")
    return [_profit_share_agreement_data(row) for row in rows]


def create_profit_share_agreement(
    *, actor, company_id, investor_id, share_percentage, effective_at, key, path
):
    share_percentage = Decimal(share_percentage)
    if timezone.is_naive(effective_at):
        raise ValidationError({"effective_at": "An aware timestamp is required."})
    if not Decimal("0.0000") <= share_percentage <= Decimal("100.0000"):
        raise ValidationError({"share_percentage": "Share must be between 0 and 100 percent."})
    body = {
        "investor_id": str(investor_id),
        "share_percentage": format(share_percentage, ".4f"),
        "effective_at": effective_at.isoformat(),
    }

    def operation(company, _branch, _revisions, locked_actor):
        investor = Investor.objects.select_for_update().filter(
            tenant=company, pk=investor_id, is_active=True
        ).first()
        if investor is None:
            raise NotFound("Investor not found.")
        if InvestorProfitShareAgreement.objects.filter(
            tenant=company, investor=investor, effective_at=effective_at
        ).exists():
            raise DomainConflict(
                "An agreement already exists for this effective time.",
                code="AGREEMENT_EFFECTIVE_TIME_EXISTS",
            )
        row = InvestorProfitShareAgreement.objects.create(
            tenant=company, investor=investor,
            share_percentage=share_percentage, effective_at=effective_at,
            actor=locked_actor,
        )
        record_event(
            action="investor.agreement.configure", actor=locked_actor,
            subject=locked_actor, company=company, resource=row,
            metadata={
                "investor_share_agreement_id": str(row.pk),
                "investor_id": str(investor.pk),
                "investor_share_percentage_snapshot": format(share_percentage, ".4f"),
                "effective_from": effective_at.isoformat(),
            },
        )
        return DomainMutationResult(201, _profit_share_agreement_data(row))

    return execute_domain_mutation(
        actor=actor, company_id=company_id, method="POST", path=path, key=key,
        body=body, action="investor.agreement.configure", module_codes=(),
        idempotency_model=InvestmentIdempotencyRecord, operation=operation,
    )


def _credit_allocations_summary(credit):
    use_total = InvestorFundUseAllocation.objects.filter(
        tenant_id=credit.tenant_id, credit=credit
    ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    adj_total = InvestorFundUseAdjustment.objects.filter(
        tenant_id=credit.tenant_id, credit=credit
    ).aggregate(total=Sum("amount_delta"))["total"] or Decimal("0.00")
    rec_total = VehicleCapitalRecoveryCreditAllocation.objects.filter(
        tenant_id=credit.tenant_id, credit=credit, recovery__reversal__isnull=True,
    ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    ret_total = InvestorPrincipalReturnAllocation.objects.filter(
        tenant_id=credit.tenant_id, credit=credit
    ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    ref_total = VehiclePrincipalRefundDebit.objects.filter(
        tenant_id=credit.tenant_id, fund_credit=credit
    ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    loss_total = InvestorExitLossAllocation.objects.filter(
        tenant_id=credit.tenant_id, credit=credit
    ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    with localcontext() as context:
        context.prec = 80
        committed = ret_total + use_total + adj_total - rec_total + ref_total + loss_total
    has_allocations = bool(
        getattr(credit, "has_fund_use", None)
        or getattr(credit, "has_principal_return", None)
        or InvestorFundUseAllocation.objects.filter(tenant_id=credit.tenant_id, credit=credit).exists()
        or InvestorFundUseAdjustment.objects.filter(tenant_id=credit.tenant_id, credit=credit).exists()
        or VehicleCapitalRecoveryCreditAllocation.objects.filter(
            tenant_id=credit.tenant_id, credit=credit, recovery__reversal__isnull=True,
        ).exists()
        or InvestorPrincipalReturnAllocation.objects.filter(tenant_id=credit.tenant_id, credit=credit).exists()
        or VehiclePrincipalRefundDebit.objects.filter(tenant_id=credit.tenant_id, fund_credit=credit).exists()
        or InvestorExitLossAllocation.objects.filter(tenant_id=credit.tenant_id, credit=credit).exists()
    )
    return max(Decimal("0.00"), committed), has_allocations


def _credit_data(credit):
    try:
        link = credit.accounting_source_link
    except AccountingSourceLink.DoesNotExist:
        link = AccountingSourceLink.objects.filter(
            investor_fund_credit=credit
        ).select_related("event").first()
    corrections = list(credit.attribution_corrections.all())
    corrections.sort(key=lambda row: (row.version, str(row.pk)))
    amendments = list(credit.amendments.select_related("previous_account", "new_account").all())
    amendments.sort(key=lambda row: (row.version, str(row.pk)))
    latest_amendment = amendments[-1] if amendments else None
    try:
        reversal = credit.reversal
    except InvestorFundCreditReversal.DoesNotExist:
        reversal = None
    if latest_amendment is not None:
        current_account = latest_amendment.new_account
    elif link is not None and link.event_id is not None:
        movements = list(link.event.movements.all())
        current_account = movements[0].account if movements else None
    else:
        current_account = None
    effective_amount = latest_amendment.new_amount if latest_amendment else credit.amount
    effective_at_val = latest_amendment.new_effective_at if latest_amendment else credit.effective_at
    effective_reference = latest_amendment.new_reference if latest_amendment else credit.reference
    current_investor_id = corrections[-1].to_investor_id if corrections else credit.investor_id
    manual_review_required = getattr(credit, "has_fund_use", None)
    if manual_review_required is None:
        manual_review_required = InvestorFundUseAllocation.objects.filter(
            tenant_id=credit.tenant_id, credit=credit
        ).exists()
    has_principal_return = getattr(credit, "has_principal_return", None)
    if has_principal_return is None:
        has_principal_return = InvestorPrincipalReturnAllocation.objects.filter(
            tenant_id=credit.tenant_id, credit=credit
        ).exists()
    committed_amount, has_allocations = _credit_allocations_summary(credit)
    manual_review_required = any(
        getattr(row, "reconciliation", None) is None
        and (
            getattr(credit, "has_fund_use", None)
            if getattr(credit, "has_fund_use", None) is not None
            else has_allocations
        )
        for row in corrections
    )
    return {
        "id": str(credit.pk),
        "investor_id": str(current_investor_id),
        "original_investor_id": str(credit.investor_id),
        "branch_id": str(credit.branch_id),
        "account_id": str(current_account.pk) if current_account else None,
        "account_label": current_account.label if current_account else None,
        "amount": format(effective_amount, ".2f"),
        "original_amount": format(credit.amount, ".2f"),
        "committed_amount": format(Decimal("0.00") if reversal else committed_amount, ".2f"),
        "has_allocations": has_allocations,
        "reference": effective_reference,
        "original_reference": credit.reference,
        "effective_at": effective_at_val.isoformat(),
        "original_effective_at": credit.effective_at.isoformat(),
        "recorded_at": credit.created_at.isoformat(),
        "accounting_event_id": (
            str(latest_amendment.replacement_event_id)
            if latest_amendment
            else (str(link.event_id) if link else None)
        ),
        "is_reversed": reversal is not None,
        "reversal": (
            {
                "id": str(reversal.pk),
                "amount": format(reversal.amount, ".2f"),
                "account_id": str(reversal.account_id),
                "account_label": reversal.account.label if reversal.account else None,
                "effective_at": reversal.effective_at.isoformat(),
                "recorded_at": reversal.created_at.isoformat(),
                "reason": reversal.reason,
                "accounting_event_id": str(reversal.accounting_event_id),
            }
            if reversal is not None
            else None
        ),
        "correction_version": corrections[-1].version if corrections else 0,
        "amendment_version": latest_amendment.version if latest_amendment else 0,
        "manual_review_required": bool(manual_review_required),
        "attribution_corrections": [
            {
                "id": str(row.pk),
                "from_investor_id": str(row.from_investor_id),
                "to_investor_id": str(row.to_investor_id),
                "amount": format(row.amount, ".2f"),
                "effective_at": row.effective_at.isoformat(),
                "recorded_at": row.created_at.isoformat(),
                "reason": row.reason,
                "is_reconciled": getattr(row, "reconciliation", None) is not None,
                "reconciliation_id": (
                    str(row.reconciliation.pk)
                    if getattr(row, "reconciliation", None) is not None else None
                ),
            }
            for row in corrections
        ],
        "amendments": [
            {
                "id": str(row.pk),
                "version": row.version,
                "previous_amount": format(row.previous_amount, ".2f"),
                "new_amount": format(row.new_amount, ".2f"),
                "previous_account_id": str(row.previous_account_id),
                "previous_account_label": row.previous_account.label if row.previous_account else None,
                "new_account_id": str(row.new_account_id),
                "new_account_label": row.new_account.label if row.new_account else None,
                "previous_effective_at": row.previous_effective_at.isoformat(),
                "new_effective_at": row.new_effective_at.isoformat(),
                "previous_reference": row.previous_reference,
                "new_reference": row.new_reference,
                "reversal_event_id": str(row.reversal_event_id),
                "replacement_event_id": str(row.replacement_event_id),
                "recorded_at": row.created_at.isoformat(),
                "reason": row.reason,
            }
            for row in amendments
        ],
    }


def _return_data(principal_return):
    link = AccountingSourceLink.objects.filter(
        investor_principal_return=principal_return
    ).select_related("event").first()
    return {
        "id": str(principal_return.pk),
        "investor_id": str(principal_return.investor_id),
        "branch_id": str(principal_return.branch_id),
        "amount": format(principal_return.amount, ".2f"),
        "reference": principal_return.reference,
        "effective_at": principal_return.effective_at.isoformat(),
        "recorded_at": principal_return.created_at.isoformat(),
        "accounting_event_id": str(link.event_id) if link else None,
        "allocations": [
            {
                "credit_id": str(row.credit_id),
                "amount": format(row.amount, ".2f"),
            }
            for row in principal_return.allocations.select_related("credit").order_by("credit__effective_at", "credit_id")
        ],
    }


def _available_credit(credit):
    if not hasattr(credit, "fund_available"):
        raise RuntimeError("Fund credit availability must be selected under the transaction lock.")
    if credit.fund_available is None:
        raise DomainConflict("Fund recovery sources require review.", code="FUND_RECOVERY_REVIEW_REQUIRED")
    return credit.fund_available


def assert_investor_accepts_new_funding(*, company, investor):
    """Caller must hold the Investor row lock through the enclosing transaction."""
    _assert_investor_not_in_exit(
        company=company,
        investor=investor,
        message_open="New Fund credit or Vehicle funding is unavailable while Investor Exit is open.",
        message_settled="New Fund credit or Vehicle funding is unavailable after Investor Exit settlement.",
    )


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


def _filter_branch_records(queryset, *, scope, branch_id, field="branch_id"):
    if branch_id is not None:
        if not scope.is_company_reader and branch_id not in scope.allowed_branch_ids:
            raise NotFound("Branch not found.")
        return queryset.filter(**{field: branch_id})
    if scope.is_company_reader:
        return queryset
    return queryset.filter(**{f"{field}__in": scope.allowed_branch_ids})


def list_investors(*, actor, company_id, search=""):
    company, _, _ = read_scope(
        actor=actor, company_id=company_id, action="investment.profile.read"
    )
    qs = Investor.objects.filter(tenant=company, is_active=True)
    if search:
        qs = qs.filter(name__icontains=search.strip())
    return qs.order_by("-created_at", "-id")


def get_investor(*, actor, company_id, investor_id):
    company, _, _ = read_scope(
        actor=actor, company_id=company_id, action="investment.profile.read"
    )
    investor = Investor.objects.filter(
        tenant=company, pk=investor_id, is_active=True
    ).first()
    if investor is None:
        raise NotFound("Investor not found.")
    return investor


def create_investor(*, actor, company_id, key, path, name):
    body = {"name": name.strip()}

    def operation(company, _branch, revisions, locked_actor):
        if not body["name"]:
            raise ValidationError({"name": "A name is required."})
        investor = Investor.objects.create(
            tenant=company,
            name=body["name"],
            created_by=locked_actor,
            updated_by=locked_actor,
        )
        record_event(
            action="investor.profile.create",
            actor=locked_actor,
            subject=locked_actor,
            company=company,
            resource=investor,
            metadata={"investor_id": str(investor.pk), "new_name": investor.name},
        )
        return DomainMutationResult(201, _investor_data(investor))

    return execute_domain_mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        action="investment.profile.manage",
        module_codes=(CompanyModuleCode.INVESTMENT,),
        idempotency_model=InvestmentIdempotencyRecord,
        operation=operation,
    )


def update_investor(*, actor, company_id, investor_id, key, path, values):
    body = {"name": values["name"].strip()}

    def operation(company, _branch, revisions, locked_actor):
        investor = Investor.objects.select_for_update().filter(
            tenant=company, pk=investor_id, is_active=True
        ).first()
        if investor is None:
            raise NotFound("Investor not found.")
        old_name = investor.name
        if not body["name"]:
            raise ValidationError({"name": "A name is required."})
        investor.name = body["name"]
        investor.updated_by = locked_actor
        investor.save(update_fields=("name", "updated_by", "updated_at"))
        record_event(
            action="investor.profile.update",
            actor=locked_actor,
            subject=locked_actor,
            company=company,
            resource=investor,
            metadata={
                "investor_id": str(investor.pk),
                "old_name": old_name,
                "new_name": investor.name,
            },
        )
        return DomainMutationResult(200, _investor_data(investor))

    return execute_domain_mutation(
        actor=actor,
        company_id=company_id,
        method="PATCH",
        path=path,
        key=key,
        body=body,
        action="investment.profile.manage",
        module_codes=(CompanyModuleCode.INVESTMENT,),
        idempotency_model=InvestmentIdempotencyRecord,
        operation=operation,
    )


def start_investor_new_cycle(*, actor, company_id, investor_id, reason, key, path, name=None):
    """Start a fresh post-Exit investment cycle linked immutably to a SETTLED Investor profile."""
    note = (reason or "").strip()
    if len(note) < 3:
        raise ValidationError({"reason": "A reason of at least 3 characters is required."})
    custom_name = name.strip() if name else None
    body = {
        "investor_id": str(investor_id),
        "name": custom_name,
        "reason": note,
    }

    def operation(company, _branch, revisions, locked_actor):
        old_investor = Investor.objects.select_for_update().filter(
            tenant=company, pk=investor_id, is_active=True,
        ).first()
        if old_investor is None:
            raise NotFound("Investor not found.")
        if _investor_exit_block_state(company=company, investor=old_investor) != "SETTLED":
            raise DomainConflict(
                "A new investment cycle can only start after the prior Exit settlement is closed.",
                code="INVESTOR_EXIT_NOT_SETTLED",
            )
        if Investor.objects.filter(tenant=company, previous_cycle_investor=old_investor).exists():
            raise DomainConflict(
                "A new investment cycle has already been started for this Investor.",
                code="INVESTOR_NEW_CYCLE_EXISTS",
            )
        next_cycle_num = getattr(old_investor, "cycle_number", 1) + 1
        new_investor = Investor.objects.create(
            tenant=company,
            name=custom_name or old_investor.name,
            cycle_number=next_cycle_num,
            previous_cycle_investor=old_investor,
            created_by=locked_actor,
            updated_by=locked_actor,
        )
        record_event(
            action="investor.profile.create",
            actor=locked_actor,
            subject=locked_actor,
            company=company,
            resource=new_investor,
            reason=note,
            metadata={
                "investor_id": str(new_investor.pk),
                "new_name": new_investor.name,
            },
        )
        record_event(
            action="investment.investor.cycle.start",
            actor=locked_actor,
            subject=locked_actor,
            company=company,
            resource=new_investor,
            reason=note,
            metadata={
                "previous_investor_id": str(old_investor.pk),
                "investor_id": str(new_investor.pk),
                "cycle_number": next_cycle_num,
            },
        )
        return DomainMutationResult(201, _investor_data(new_investor))

    return execute_domain_mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        action="investment.investor.cycle.start",
        module_codes=(CompanyModuleCode.INVESTMENT,),
        idempotency_model=InvestmentIdempotencyRecord,
        operation=operation,
    )


def _interim_cycle_due_date(period_month, cycle_day):
    if cycle_day is None:
        return None
    last_day = calendar.monthrange(period_month.year, period_month.month)[1]
    return period_month.replace(day=min(int(cycle_day), last_day))


def list_interim_configurations(*, actor, company_id, investor_id):
    company, _, _ = read_scope(
        actor=actor, company_id=company_id, action="investment.interim.read"
    )
    investor = Investor.objects.filter(tenant=company, pk=investor_id, is_active=True).first()
    if investor is None:
        raise NotFound("Investor not found.")
    return investor.interim_configurations.order_by("effective_date", "id")


def create_interim_configuration(
    *, actor, company_id, investor_id, key, path, amount, effective_date, cycle_day=None
):
    if effective_date.day != 1:
        raise ValidationError({
            "effective_date": "Interim effective date must be the first day of the month (no daily proration)."
        })
    body = {
        "investor_id": str(investor_id),
        "amount": format(Decimal(amount), ".2f"),
        "effective_date": effective_date.isoformat(),
        "cycle_day": cycle_day,
    }

    def operation(company, _branch, revisions, locked_actor):
        investor = Investor.objects.select_for_update().filter(
            tenant=company, pk=investor_id, is_active=True
        ).first()
        if investor is None:
            raise NotFound("Investor not found.")
        if _investor_exit_block_state(company=company, investor=investor) == "SETTLED":
            raise DomainConflict(
                "Interim configuration is unavailable after Investor Exit settlement.",
                code="INVESTOR_EXIT_SETTLED",
            )
        same_month_rows = InvestorInterimConfiguration.objects.filter(
            tenant=company, investor=investor, effective_date=effective_date,
        ).order_by("-version", "-id")
        latest_same_month = same_month_rows.first()
        latest_cfg = InvestorInterimConfiguration.objects.filter(
            tenant=company, investor=investor,
        ).order_by("-effective_date", "-version", "-id").first()
        current_month_start = timezone.localdate(timezone.now(), INVESTOR_PROFIT_TIME_ZONE).replace(day=1)
        if latest_cfg is not None:
            if effective_date < latest_cfg.effective_date:
                raise DomainConflict(
                    "Cannot backdate an Interim configuration before an existing saved cycle.",
                    code="INTERIM_CONFIGURATION_BACKDATED",
                )
            if latest_same_month is None and latest_cfg.effective_date <= current_month_start and effective_date <= current_month_start:
                raise DomainConflict(
                    "Interim changes during an active cycle must start from the next month (no proration).",
                    code="INTERIM_NEXT_CYCLE_REQUIRED",
                )
        if InvestorInterimPayment.objects.filter(
            tenant=company, investor=investor, reversal__isnull=True, period_month__gte=effective_date,
        ).exists():
            raise DomainConflict(
                "An Interim payment already exists for this or a later cycle.",
                code="INTERIM_CYCLE_ALREADY_PAID",
            )
        next_version = (latest_same_month.version + 1) if latest_same_month else 1
        config = InvestorInterimConfiguration.objects.create(
            tenant=company,
            investor=investor,
            amount=Decimal(amount),
            effective_date=effective_date,
            version=next_version,
            cycle_day=cycle_day,
            actor=locked_actor,
            module_revision=revisions[CompanyModuleCode.INVESTMENT],
        )
        record_event(
            action="investor.interim.configure",
            actor=locked_actor,
            subject=locked_actor,
            company=company,
            resource=config,
            metadata={
                "investor_id": str(investor.pk),
                "amount": format(config.amount, ".2f"),
                "cycle_day": config.cycle_day,
            },
        )
        return DomainMutationResult(
            201,
            {
                "id": str(config.pk),
                "investor_id": str(investor.pk),
                "amount": format(config.amount, ".2f"),
                "effective_date": config.effective_date.isoformat(),
                "cycle_day": config.cycle_day,
                "recorded_at": config.created_at.isoformat(),
                "actor_id": str(config.actor_id),
            },
        )

    return execute_domain_mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        action="investment.interim.manage",
        module_codes=(CompanyModuleCode.INVESTMENT,),
        idempotency_model=InvestmentIdempotencyRecord,
        operation=operation,
    )


def _interim_payment_data(payment, *, accounting_event_id=None):
    reversal = getattr(payment, "reversal", None)
    data = {
        "payment_id": str(payment.pk),
        "investor_id": str(payment.investor_id),
        "configuration_id": str(payment.configuration_id),
        "branch_id": str(payment.branch_id),
        "account_id": str(payment.account_id),
        "amount": format(Decimal(payment.amount), ".2f"),
        "period_month": payment.period_month.isoformat(),
        "effective_at": payment.effective_at.isoformat(),
        "recorded_at": payment.created_at.isoformat(),
        "actor_id": str(payment.actor_id),
        "description": payment.description,
        "is_reversed": reversal is not None,
        "reversal_id": str(reversal.pk) if reversal else None,
        "reversed_at": reversal.effective_at.isoformat() if reversal else None,
        "reversal_reason": reversal.reason if reversal else None,
    }
    if accounting_event_id:
        data["accounting_event_id"] = str(accounting_event_id)
    return data


def list_interim_payments(
    *, actor, company_id, investor_id, period_month, branch_id=None,
):
    company, scope, _ = read_scope(
        actor=actor,
        company_id=company_id,
        action="investment.interim.read",
        branch_id=branch_id,
    )
    investor = Investor.objects.filter(
        tenant=company, pk=investor_id, is_active=True,
    ).first()
    if investor is None:
        raise NotFound("Investor not found.")
    queryset = InvestorInterimPayment.objects.filter(
        tenant=company, investor=investor, period_month=period_month,
    ).select_related("branch", "account", "reversal")
    queryset = _filter_branch_records(queryset, scope=scope, branch_id=branch_id)
    return queryset.order_by("-effective_at", "-id")


def create_interim_payment(
    *, actor, company_id, investor_id, branch_id, account_id, amount,
    effective_at, key, path, target_period_month=None,
):
    when = _date_value(effective_at)
    requested_amount = Decimal(amount)
    cash_month = timezone.localdate(when, INVESTOR_PROFIT_TIME_ZONE).replace(day=1)
    if target_period_month is not None:
        if target_period_month.day != 1:
            raise ValidationError({"target_period_month": "Target period month must be the first day of a month."})
        if target_period_month > cash_month:
            raise ValidationError({"target_period_month": "Target period month cannot be after the payment month."})
        period_month = target_period_month
    else:
        period_month = cash_month
    body = {
        "investor_id": str(investor_id),
        "branch_id": str(branch_id),
        "account_id": str(account_id),
        "amount": format(requested_amount, ".2f"),
        "effective_at": when.isoformat(),
        "period_month": period_month.isoformat(),
    }

    def operation(company, branch, revisions, locked_actor):
        investor = Investor.objects.select_for_update().filter(
            tenant=company, pk=investor_id, is_active=True,
        ).first()
        if investor is None:
            raise NotFound("Investor not found.")
        _assert_investor_not_in_exit(
            company=company,
            investor=investor,
            message_open="Interim payouts are blocked while Investor Exit is open.",
            message_settled="Interim payouts are unavailable after Investor Exit settlement.",
        )
        # Monthly Interim payouts are permitted during a Company Capital overdraft;
        # deal-level Vehicle Profit payouts still enforce _assert_no_company_capital_overdraft.
        if _investor_has_stale_vehicle_result(actor=locked_actor, company=company, investor=investor):
            raise DomainConflict(
                "Interim payouts are blocked while confirmed Vehicle results require review.",
                code="INVESTOR_RESULT_REVIEW_REQUIRED",
            )
        configuration = InvestorInterimConfiguration.objects.filter(
            tenant=company,
            investor=investor,
            effective_date__lte=period_month,
        ).order_by("-effective_date", "-version", "-id").first()
        if configuration is None or configuration.amount <= 0:
            raise DomainConflict(
                "No positive Monthly Interim amount is configured for this payment month.",
                code="INTERIM_NOT_CONFIGURED",
            )
        already_paid = InvestorInterimPayment.objects.filter(
            tenant=company, investor=investor, period_month=period_month, reversal__isnull=True,
        ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        remaining = exact_money_difference(configuration.amount, already_paid)
        if requested_amount <= 0:
            raise ValidationError({"amount": "Payment amount must be greater than zero."})
        if requested_amount > remaining:
            raise DomainConflict(
                "This payment would exceed the configured Monthly Interim amount for the month.",
                code="INTERIM_MONTHLY_LIMIT_EXCEEDED",
            )
        account = AccountingAccount.objects.filter(
            tenant=company, pk=account_id, is_active=True,
        ).first()
        if account is None:
            raise NotFound("Cash/Bank account not found.")
        description = f"Monthly Interim payment for {period_month:%Y-%m}"
        payment = InvestorInterimPayment(
            tenant=company,
            investor=investor,
            configuration=configuration,
            branch=branch,
            account=account,
            amount=requested_amount,
            period_month=period_month,
            effective_at=when,
            actor=locked_actor,
            investment_module_revision=revisions[CompanyModuleCode.INVESTMENT],
            accounting_module_revision=revisions[CompanyModuleCode.ACCOUNTING],
            description=description,
            source_reference="",
        )
        payment.source_reference = f"INVESTOR-INTERIM-PAYMENT-{payment.pk}"
        payment.save()
        event, _movement, _event_data = record_investor_interim_payment(
            tenant=company,
            payment=payment,
            actor=locked_actor,
            accounting_revision=revisions[CompanyModuleCode.ACCOUNTING],
        )
        record_event(
            action="investment.interim.payment.create",
            actor=locked_actor,
            subject=locked_actor,
            company=company,
            branch=branch,
            resource=payment,
            reason=description,
            metadata={
                "payment_id": str(payment.pk),
                "investor_id": str(investor.pk),
                "configuration_id": str(configuration.pk),
                "branch_id": str(branch.pk),
                "account_id": str(account.pk),
                "amount": format(requested_amount, ".2f"),
                "period_month": period_month.isoformat(),
                "accounting_event_id": str(event.pk),
                "cash_movement_created": "true",
            },
        )
        return DomainMutationResult(
            201,
            _interim_payment_data(payment, accounting_event_id=event.pk),
        )

    return execute_domain_mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        action="investment.interim.payment.create",
        module_codes=(CompanyModuleCode.INVESTMENT, CompanyModuleCode.ACCOUNTING),
        idempotency_model=InvestmentIdempotencyRecord,
        operation=operation,
        branch_id=branch_id,
    )


def _profit_calendar_data(row):
    return {
        "id": str(row.pk),
        "investor_id": str(row.investor_id),
        "effective_start": row.effective_start.isoformat(),
        "duration_months": row.duration_months,
        "version": row.version,
        "recorded_at": row.created_at.isoformat(),
        "actor_id": str(row.actor_id),
    }


def list_profit_calendar_configurations(*, actor, company_id, investor_id):
    company, scope, _ = read_scope(
        actor=actor, company_id=company_id,
        action="investment.profit.calendar.read",
    )
    investor = Investor.objects.filter(
        tenant=company, pk=investor_id, is_active=True,
    ).first()
    if investor is None:
        raise NotFound("Investor not found.")
    return [
        _profit_calendar_data(row)
        for row in InvestorProfitCalendarConfiguration.objects.filter(
            tenant=company, investor=investor,
        ).order_by("effective_start", "version", "id")
    ]


def list_investor_profit_period_projection(*, actor, company_id, investor_id):
    """Return a Company Accountant-only calculation projection, never a payable."""
    company, _scope, _branch = read_scope(
        actor=actor, company_id=company_id,
        action="investment.profit.calendar.read",
    )
    investor = Investor.objects.filter(
        tenant=company, pk=investor_id, is_active=True,
    ).first()
    if investor is None:
        raise NotFound("Investor not found.")
    return _compute_investor_profit_period_projection(
        company=company, investor=investor, actor=actor,
    )


def _compute_investor_profit_period_projection(*, company, investor, actor, authorized_investor_id=None):
    from apps.investment.finance import exact_money_difference, exact_money_sum, summarize_investor_profit_periods
    from apps.vehicles.models import VehiclePurchase
    from apps.vehicles.services import (
        _is_expense_stock_returned,
        _purchase_effective_state,
        get_vehicle_financial_position,
    )

    credit_rows = with_effective_fund_credit_state(
        InvestorFundCredit.objects.filter(tenant=company, reversal__isnull=True)
    ).filter(current_investor_id=investor.pk)
    first_credit_at = credit_rows.order_by("effective_effective_at", "id").values_list(
        "effective_effective_at", flat=True
    ).first()
    configured = list(InvestorProfitCalendarConfiguration.objects.filter(
        tenant=company, investor=investor,
    ).order_by("effective_start", "version", "id"))
    if configured:
        calendar_versions = [
            {"effective_start": row.effective_start.isoformat(),
             "duration_months": row.duration_months, "version": row.version}
            for row in configured
        ]
        active = [row for row in configured if row.effective_start <= timezone.localdate(timezone=INVESTOR_PROFIT_TIME_ZONE)]
        calendar = {
            "status": "CONFIGURED" if active else "SCHEDULED",
            "start_date": active[-1].effective_start.isoformat() if active else configured[0].effective_start.isoformat(),
            "duration_months": active[-1].duration_months if active else configured[0].duration_months,
            "versions": [_profit_calendar_data(row) for row in configured],
        }
    elif first_credit_at:
        first_credit_date = timezone.localdate(first_credit_at, INVESTOR_PROFIT_TIME_ZONE)
        calendar_versions = [{
            "effective_start": first_credit_date.isoformat(),
            "duration_months": 6,
            "version": 1,
        }]
        calendar = {
            "status": "DEFAULT_FROM_FIRST_FUND_CREDIT",
            "start_date": first_credit_date.isoformat(),
            "duration_months": 6,
            "versions": [],
        }
    else:
        calendar_versions = []
        calendar = {
            "status": "NOT_AVAILABLE", "start_date": None,
            "duration_months": None, "versions": [],
        }

    from apps.vehicles.services import _effective_expense_investor_ids_qs, _expense_effective_state, _purchase_effective_state

    vehicle_results = []
    confirmed_vehicle_ids = set(
        VehicleResultConfirmation.objects.filter(
            tenant=company, investor=investor,
        ).values_list("vehicle_id", flat=True)
    )
    purchases = VehiclePurchase.objects.filter(
        Q(investor=investor)
        | Q(corrections__has_investor_override=True, corrections__investor=investor)
        | Q(vehicle__direct_expenses__pk__in=_effective_expense_investor_ids_qs(investor.pk))
        | Q(vehicle__result_confirmations__investor=investor),
        tenant=company,
    ).select_related("vehicle").prefetch_related(
        "corrections",
        "vehicle__direct_expenses__reversal",
        "vehicle__direct_expenses__corrections",
        "vehicle__direct_expenses__corrections__investor",
        "vehicle__direct_expenses__stock_movements",
    ).distinct().order_by("purchased_at", "id")
    seen_vehicle_ids = set()
    for purchase in purchases.iterator(chunk_size=100):
        if purchase.vehicle_id in seen_vehicle_ids:
            continue
        seen_vehicle_ids.add(purchase.vehicle_id)
        purchase_state = _purchase_effective_state(purchase)
        owns_effective_purchase = bool(
            purchase_state["investor_id"] == investor.pk
            and Decimal(purchase_state["investor_fund_amount"] or "0") > 0
        )
        owns_active_expense = any(
            not _is_expense_stock_returned(row)
            and getattr(row, "reversal", None) is None
            and _expense_effective_state(row)["investor_id"] == investor.pk
            and Decimal(_expense_effective_state(row)["investor_fund_amount"] or "0") > 0
            for row in purchase.vehicle.direct_expenses.all()
        )
        if not owns_effective_purchase and not owns_active_expense and purchase.vehicle_id not in confirmed_vehicle_ids:
            continue
        position = get_vehicle_financial_position(
            actor=actor, company_id=company.pk, vehicle_id=purchase.vehicle_id,
            authorized_investor_id=authorized_investor_id,
        )
        sale_date = position["sale_effective_date"]
        confirmed = position["confirmed_result"]
        if not sale_date:
            continue
        if not confirmed:
            vehicle_results.append({
                "id": None, "vehicle_id": str(purchase.vehicle_id),
                "effective_sale_date": sale_date, "status": "NOT_CONFIRMED",
            })
            continue
        vehicle_results.append({
            "id": confirmed["id"], "vehicle_id": str(purchase.vehicle_id),
            "source_version": confirmed["source_version"],
            "sale_id": position["sale_id"],
            "investor_id": str(investor.pk),
            "effective_sale_date": sale_date,
            "status": "CURRENT" if confirmed["is_current"] else "STALE_REVIEW_REQUIRED",
            "result_kind": confirmed["result_kind"],
            "investor_share_amount": confirmed["investor_share_amount"],
            "unpaid_profit": confirmed["investor_profit_remaining"],
            "vehicle_label": purchase.vehicle.registration,
        })

    current_results_by_sale = {
        row["sale_id"]: row for row in vehicle_results
        if row.get("sale_id") and row.get("id")
    }
    deal_profit_payments = []
    for payment in InvestorVehicleProfitPayment.objects.filter(
        tenant=company, investor=investor,
    ).select_related("result_confirmation__sale").order_by("effective_at", "id"):
        current = current_results_by_sale.get(str(payment.result_confirmation.sale_id))
        matching_current_result = bool(
            current
            and current["status"] == "CURRENT"
            and current["investor_id"] == str(payment.investor_id)
        )
        deal_profit_payments.append({
            "id": str(payment.pk),
            "vehicle_result_id": current["id"] if matching_current_result else str(payment.result_confirmation_id),
            "effective_sale_date": current["effective_sale_date"] if matching_current_result else None,
            "amount": format(payment.amount, ".2f"),
            "effective_at": payment.effective_at.isoformat(),
        })

    loss_offsets = []
    for offset in InvestorProfitLossOffset.objects.filter(
        tenant=company, investor=investor, reversal__isnull=True,
    ).select_related(
        "loss_result__sale", "profit_result__sale",
    ).order_by("effective_at", "id"):
        current_loss = current_results_by_sale.get(str(offset.loss_result.sale_id))
        current_profit = current_results_by_sale.get(str(offset.profit_result.sale_id))
        valid_link = bool(
            current_loss and current_profit
            and current_loss["status"] == "CURRENT"
            and current_profit["status"] == "CURRENT"
            and current_loss["result_kind"] == VehicleResultConfirmation.ResultKind.LOSS
            and current_profit["result_kind"] == VehicleResultConfirmation.ResultKind.PROFIT
            and current_loss["id"] == str(offset.loss_result_id)
            and current_profit["id"] == str(offset.profit_result_id)
            and current_loss["investor_id"] == str(investor.pk)
            and current_profit["investor_id"] == str(investor.pk)
        )
        loss_offsets.append({
            "id": str(offset.pk),
            "loss_result_id": str(offset.loss_result_id),
            "profit_result_id": str(offset.profit_result_id),
            "valid_link": valid_link,
            "effective_sale_date": current_profit["effective_sale_date"] if valid_link else None,
            "amount": format(offset.amount, ".2f"),
        })
    interim_payments = [
        {
            "id": str(payment.pk),
            "effective_payment_date": timezone.localdate(payment.effective_at, INVESTOR_PROFIT_TIME_ZONE).isoformat(),
            "amount": format(payment.amount, ".2f"),
            "effective_at": payment.effective_at.isoformat(),
        }
        for payment in InvestorInterimPayment.objects.filter(
            tenant=company, investor=investor, reversal__isnull=True,
        ).order_by("effective_at", "id")
    ]
    overdraft_refills = []
    for refill in InvestorProfitOverdraftRefill.objects.filter(
        tenant=company, investor=investor,
    ).select_related("result_confirmation__sale").order_by("effective_at", "id"):
        current = current_results_by_sale.get(str(refill.sale_id))
        matching_current_result = bool(
            current
            and current["status"] == "CURRENT"
            and current["investor_id"] == str(refill.investor_id)
        )
        overdraft_refills.append({
            "id": str(refill.pk),
            "result_confirmation_id": current["id"] if matching_current_result else str(refill.result_confirmation_id),
            "credit_id": str(refill.credit_id),
            "effective_sale_date": current["effective_sale_date"] if matching_current_result else None,
            "amount": format(refill.amount, ".2f"),
            "effective_at": refill.effective_at.isoformat(),
        })

    periods, unassigned_count = summarize_investor_profit_periods(
        vehicle_results, calendar_versions,
        deal_profit_payments=deal_profit_payments,
        interim_payments=interim_payments,
        loss_offsets=loss_offsets,
        overdraft_refills=overdraft_refills,
    )
    if not calendar_versions:
        status = "CALENDAR_NOT_AVAILABLE"
    elif unassigned_count:
        status = "REVIEW_REQUIRED"
    else:
        status = "CALCULATED_NOT_RECONCILED"
    # Deal payments, Interim advances and offsets are verified facts, but this
    # route has no persisted period-reconciliation record. Expose each paid
    # source separately while withholding any provisional period net.
    reconciliations = list(
        InvestorProfitPeriodReconciliation.objects.filter(
            tenant=company, investor=investor,
        ).order_by("period_start", "period_end", "version", "id")
    )
    latest_by_period = {}
    for reconciliation in reconciliations:
        latest_by_period[(reconciliation.period_start, reconciliation.period_end)] = reconciliation
    current_period_keys = set()
    gross_periods = []
    for row in periods:
        period_key = (date.fromisoformat(row["period_start"]), date.fromisoformat(row["period_end"]))
        current_period_keys.add(period_key)
        latest = latest_by_period.get(period_key)
        source_matches = bool(latest and latest.source_version == row["source_version"])
        pending_restatement_adjustment = None
        if latest and not source_matches:
            current_net_position = exact_money_difference(
                row["gross_investor_profit"], row["deal_profit_paid"],
                row["interim_paid"], row["loss_offset_applied"],
            )
            pending_restatement_adjustment = format(
                exact_money_difference(current_net_position, latest.net_position), ".2f",
            )
        gross_periods.append({
            "period_start": row["period_start"],
            "period_end": row["period_end"],
            "duration_months": row["duration_months"],
            "gross_investor_profit": row["gross_investor_profit"],
            "investor_loss_share": row["investor_loss_share"],
            "deal_profit_paid": row["deal_profit_paid"],
            "interim_paid": row["interim_paid"],
            "loss_offset_applied": row["loss_offset_applied"],
            "overdraft_refill_applied": row["overdraft_refill_applied"],
            "result_count": row["result_count"],
            "status": row["status"],
            "source_version": row["source_version"],
            "paid_status": "NOT_RECONCILED",
            "reconciliation_status": (
                "RECONCILED" if source_matches
                else "RESTATEMENT_REQUIRED" if latest
                else "NOT_RECONCILED"
            ),
            "reconciliation_id": str(latest.pk) if latest else None,
            "reconciliation_version": latest.version if latest else None,
            "last_reconciled_net_position": (
                format(latest.net_position, ".2f") if latest else None
            ),
            "last_restatement_adjustment": (
                format(latest.restatement_adjustment, ".2f") if latest else None
            ),
            "pending_restatement_adjustment": pending_restatement_adjustment,
        })
    for key, latest in latest_by_period.items():
        if key in current_period_keys:
            continue
        gross_periods.append({
            "period_start": latest.period_start.isoformat(),
            "period_end": latest.period_end.isoformat(),
            "duration_months": latest.duration_months,
            "gross_investor_profit": format(latest.gross_investor_profit, ".2f"),
            "investor_loss_share": format(latest.investor_loss_share, ".2f"),
            "deal_profit_paid": format(latest.deal_profit_paid, ".2f"),
            "interim_paid": format(latest.interim_paid, ".2f"),
            "loss_offset_applied": format(latest.loss_offset_applied, ".2f"),
            "overdraft_refill_applied": "0.00",
            "result_count": latest.result_count,
            "status": "SOURCE_REVIEW_REQUIRED",
            "source_version": None,
            "paid_status": "NOT_RECONCILED",
            "reconciliation_status": "SOURCE_REVIEW_REQUIRED",
            "reconciliation_id": str(latest.pk),
            "reconciliation_version": latest.version,
            "last_reconciled_net_position": format(latest.net_position, ".2f"),
            "last_restatement_adjustment": format(latest.restatement_adjustment, ".2f"),
            "pending_restatement_adjustment": None,
        })
    gross_periods.sort(key=lambda row: (row["period_start"], row["period_end"]))
    from apps.investment.models import (
        InvestorExitOverdraftSettlement,
        InvestorExitProfitPayment,
        InvestorExitSettlementClosure,
        InvestorProfitFutureAdjustment,
        InvestorProfitPeriodPosition,
        InvestorProfitRecoveryReceipt,
    )
    from apps.investment.period_positions import (
        compute_exit_overpayment_settled_by_period,
        position_data,
    )
    recovery_received_by_period = {
        (row["position__reconciliation__period_start"].isoformat(), row["position__reconciliation__period_end"].isoformat()): row["total"]
        for row in InvestorProfitRecoveryReceipt.objects.filter(
            tenant=company, position__reconciliation__investor=investor,
        ).values("position__reconciliation__period_start", "position__reconciliation__period_end").annotate(total=Sum("amount"))
    }
    exit_overpayment_settled_by_period = compute_exit_overpayment_settled_by_period(
        tenant_id=company.pk, investor_id=investor.pk,
    )
    profit_paid_by_period = {}
    with localcontext() as context:
        context.prec = 80
        for row in InvestorExitProfitPayment.objects.filter(
            tenant=company, exit_request__investor=investor,
        ).values("position__reconciliation__period_start", "position__reconciliation__period_end").annotate(total=Sum("amount")):
            key = (row["position__reconciliation__period_start"].isoformat(), row["position__reconciliation__period_end"].isoformat())
            profit_paid_by_period[key] = profit_paid_by_period.get(key, Decimal("0.00")) + Decimal(row["total"])
        exit_od_profit_offset_by_period = {}
        for row in InvestorExitOverdraftSettlement.objects.filter(
            tenant=company,
            source=InvestorExitOverdraftSettlement.Source.PROFIT_OFFSET,
            position__reconciliation__investor=investor,
        ).values("position__reconciliation__period_start", "position__reconciliation__period_end").annotate(total=Sum("amount")):
            key = (row["position__reconciliation__period_start"].isoformat(), row["position__reconciliation__period_end"].isoformat())
            exit_od_profit_offset_by_period[key] = exit_od_profit_offset_by_period.get(key, Decimal("0.00")) + Decimal(row["total"])
        future_recovered, future_applied = {}, {}
        for adjustment in InvestorProfitFutureAdjustment.objects.filter(
            tenant=company, recoverable_position__reconciliation__investor=investor,
        ).select_related("recoverable_position__reconciliation", "profit_position__reconciliation"):
            source = adjustment.recoverable_position.reconciliation
            target = adjustment.profit_position.reconciliation
            source_key = (source.period_start.isoformat(), source.period_end.isoformat())
            target_key = (target.period_start.isoformat(), target.period_end.isoformat())
            future_recovered[source_key] = future_recovered.get(source_key, Decimal("0.00")) + Decimal(adjustment.amount)
            future_applied[target_key] = future_applied.get(target_key, Decimal("0.00")) + Decimal(adjustment.amount)
    confirmed_positions = {}
    for confirmed_position in InvestorProfitPeriodPosition.objects.filter(
        tenant=company, reconciliation__investor=investor,
    ).select_related("reconciliation").order_by("reconciliation__version"):
        calculation = confirmed_position.reconciliation
        confirmed_positions[(calculation.period_start.isoformat(), calculation.period_end.isoformat())] = confirmed_position
    for period in gross_periods:
        confirmed_position = confirmed_positions.get((period["period_start"], period["period_end"]))
        period["confirmed_position"] = position_data(
            confirmed_position,
            is_current=bool(not unassigned_count and period["reconciliation_status"] == "RECONCILED"
                            and period["reconciliation_id"] == str(confirmed_position.reconciliation_id)),
            recovery_received=recovery_received_by_period.get((period["period_start"], period["period_end"]), Decimal("0")),
            profit_paid=profit_paid_by_period.get((period["period_start"], period["period_end"]), Decimal("0")),
            future_recovered=future_recovered.get((period["period_start"], period["period_end"]), Decimal("0")),
            future_applied=future_applied.get((period["period_start"], period["period_end"]), Decimal("0")),
            exit_overpayment_settled=exit_overpayment_settled_by_period.get((period["period_start"], period["period_end"]), Decimal("0")),
            overdraft_refill_applied=Decimal(period.get("overdraft_refill_applied") or "0"),
            exit_overdraft_profit_offset=exit_od_profit_offset_by_period.get((period["period_start"], period["period_end"]), Decimal("0")),
        ) if confirmed_position else None
        cp = period["confirmed_position"]
        if cp is not None:
            if cp["kind"] == "BALANCED":
                period["paid_status"] = "PAID"
            elif cp["kind"] == "PAYABLE":
                settled_after = (
                    Decimal(cp["profit_paid"])
                    + Decimal(cp["future_profit_applied"])
                    + Decimal(cp.get("exit_overdraft_profit_offset") or "0")
                )
                prior_paid = (
                    Decimal(period["deal_profit_paid"])
                    + Decimal(period["interim_paid"])
                    + Decimal(period["loss_offset_applied"])
                    + Decimal(period.get("overdraft_refill_applied") or "0")
                )
                period["paid_status"] = "PARTIALLY_PAID" if (settled_after + prior_paid) > 0 else "NO_PAYMENT"
            else:
                exit_settled = exit_overpayment_settled_by_period.get((period["period_start"], period["period_end"]), Decimal("0"))
                recovered_after = Decimal(cp["recovery_received"]) + Decimal(cp["future_profit_recovered"]) + exit_settled
                period["paid_status"] = "PARTIALLY_RECOVERED" if recovered_after > 0 else "OVERPAID_RECOVERY_PENDING"
        period["future_profit_targets"] = []
        current_position = period["confirmed_position"]
        if current_position and current_position["is_current"] and current_position["kind"] == "PAYABLE":
            for result in vehicle_results:
                if (
                    result.get("status") == "CURRENT" and result.get("result_kind") == "PROFIT"
                    and period["period_start"] <= result["effective_sale_date"] <= period["period_end"]
                ):
                    available = min(Decimal(current_position["amount"]), Decimal(result["unpaid_profit"]))
                    if available > 0:
                        period["future_profit_targets"].append({
                            "profit_position_id": current_position["id"], "profit_result_id": result["id"],
                            "source_version": current_position["source_version"],
                            "amount": format(available, ".2f"), "label": result["vehicle_label"],
                        })
    projection_status = status
    if calendar_versions and not unassigned_count:
        if any(row["reconciliation_status"] == "SOURCE_REVIEW_REQUIRED" for row in gross_periods):
            projection_status = "REVIEW_REQUIRED"
        elif gross_periods and all(row["reconciliation_status"] == "RECONCILED" for row in gross_periods):
            projection_status = "RECONCILED"
        else:
            projection_status = "CALCULATED_NOT_RECONCILED"
    if InvestorExitSettlementClosure.objects.filter(
        tenant=company, exit_request__investor=investor,
    ).exists():
        settlement_status = "SETTLED"
    elif InvestorExitRequest.objects.filter(
        tenant=company, investor=investor,
        status__in=(InvestorExitRequest.Status.REQUESTED, InvestorExitRequest.Status.CANCELLATION_PENDING),
    ).exists():
        settlement_status = "EXIT_IN_PROGRESS"
    elif gross_periods and not unassigned_count and all(
        row.get("confirmed_position") and row["confirmed_position"]["is_current"] and row["confirmed_position"]["kind"] == "BALANCED"
        for row in gross_periods
    ):
        settlement_status = "BALANCED"
    elif any(row.get("confirmed_position") for row in gross_periods):
        settlement_status = "OPEN_OBLIGATIONS"
    else:
        settlement_status = "NOT_STARTED"
    return {
        "company_id": str(company.pk),
        "investor_id": str(investor.pk),
        "calendar": calendar,
        "status": projection_status,
        "periods": gross_periods,
        "unassigned_result_count": unassigned_count,
        "settlement_status": settlement_status,
        "notice": "Reconciliation stores a calculation snapshot. A separately confirmed position identifies payable or recoverable. Actual payments, repayments and final Exit settlement remain separate workflows.",
    }


def _profit_period_reconciliation_data(row):
    return {
        "id": str(row.pk),
        "investor_id": str(row.investor_id),
        "period_start": row.period_start.isoformat(),
        "period_end": row.period_end.isoformat(),
        "duration_months": row.duration_months,
        "result_count": row.result_count,
        "version": row.version,
        "source_version": row.source_version,
        "gross_investor_profit": format(row.gross_investor_profit, ".2f"),
        "investor_loss_share": format(row.investor_loss_share, ".2f"),
        "deal_profit_paid": format(row.deal_profit_paid, ".2f"),
        "interim_paid": format(row.interim_paid, ".2f"),
        "loss_offset_applied": format(row.loss_offset_applied, ".2f"),
        "net_position": format(row.net_position, ".2f"),
        "restatement_adjustment": format(row.restatement_adjustment, ".2f"),
        "previous_reconciliation_id": (
            str(row.previous_reconciliation_id) if row.previous_reconciliation_id else None
        ),
        "reason": row.reason,
        "confirmed_at": row.confirmed_at.isoformat(),
        "confirmed_by_id": str(row.confirmed_by_id),
    }


def _period_has_blocking_source_issues(*, company, investor, actor, period_start, period_end):
    """Return True only when stale, unconfirmed, or unassigned sources affect [period_start, period_end] or pre-calendar history."""
    from apps.investment.finance import investor_profit_period_for_date
    from apps.vehicles.models import VehiclePurchase
    from apps.vehicles.services import (
        _effective_expense_investor_ids_qs,
        _expense_effective_state,
        _is_expense_stock_returned,
        _purchase_effective_state,
        get_vehicle_financial_position,
    )

    credit_rows = with_effective_fund_credit_state(
        InvestorFundCredit.objects.filter(tenant=company, reversal__isnull=True)
    ).filter(current_investor_id=investor.pk)
    first_credit_at = credit_rows.order_by("effective_effective_at", "id").values_list(
        "effective_effective_at", flat=True
    ).first()
    configured = list(InvestorProfitCalendarConfiguration.objects.filter(
        tenant=company, investor=investor,
    ).order_by("effective_start", "version", "id"))
    if configured:
        calendar_versions = [
            {"effective_start": row.effective_start.isoformat(),
             "duration_months": row.duration_months, "version": row.version}
            for row in configured
        ]
    elif first_credit_at:
        first_credit_date = timezone.localdate(first_credit_at, INVESTOR_PROFIT_TIME_ZONE)
        calendar_versions = [{
            "effective_start": first_credit_date.isoformat(),
            "duration_months": 6,
            "version": 1,
        }]
    else:
        return True

    def _date_in_target_or_unmapped(d):
        if d is None:
            return True
        if isinstance(d, str):
            d = date.fromisoformat(d)
        if period_start <= d <= period_end:
            return True
        return investor_profit_period_for_date(d, calendar_versions) is None

    confirmed_vehicle_ids = set(
        VehicleResultConfirmation.objects.filter(tenant=company, investor=investor).values_list("vehicle_id", flat=True)
    )
    purchases = VehiclePurchase.objects.filter(
        Q(investor=investor)
        | Q(corrections__has_investor_override=True, corrections__investor=investor)
        | Q(vehicle__direct_expenses__pk__in=_effective_expense_investor_ids_qs(investor.pk))
        | Q(vehicle__result_confirmations__investor=investor),
        tenant=company,
    ).select_related("vehicle").prefetch_related(
        "corrections",
        "vehicle__direct_expenses__reversal",
        "vehicle__direct_expenses__corrections",
        "vehicle__direct_expenses__corrections__investor",
        "vehicle__direct_expenses__stock_movements",
    ).distinct().order_by("purchased_at", "id")
    seen_vehicles = set()
    for purchase in purchases.iterator(chunk_size=100):
        if purchase.vehicle_id in seen_vehicles:
            continue
        seen_vehicles.add(purchase.vehicle_id)
        purchase_state = _purchase_effective_state(purchase)
        owns_effective_purchase = bool(
            purchase_state["investor_id"] == investor.pk
            and Decimal(purchase_state["investor_fund_amount"] or "0") > 0
        )
        owns_active_expense = any(
            not _is_expense_stock_returned(row)
            and getattr(row, "reversal", None) is None
            and _expense_effective_state(row)["investor_id"] == investor.pk
            and Decimal(_expense_effective_state(row)["investor_fund_amount"] or "0") > 0
            for row in purchase.vehicle.direct_expenses.all()
        )
        if not owns_effective_purchase and not owns_active_expense and purchase.vehicle_id not in confirmed_vehicle_ids:
            continue
        pos = get_vehicle_financial_position(
            actor=actor, company_id=company.pk, vehicle_id=purchase.vehicle_id,
        )
        sale_date = pos["sale_effective_date"]
        confirmed = pos["confirmed_result"]
        if not sale_date:
            continue
        if (not confirmed or not confirmed["is_current"]) and _date_in_target_or_unmapped(sale_date):
            return True

    for offset in InvestorProfitLossOffset.objects.filter(
        tenant=company, investor=investor, reversal__isnull=True,
    ).select_related("loss_result__sale", "profit_result__sale"):
        profit_date = timezone.localdate(offset.profit_result.sale.sold_at, INVESTOR_PROFIT_TIME_ZONE) if offset.profit_result.sale_id else None
        loss_date = timezone.localdate(offset.loss_result.sale.sold_at, INVESTOR_PROFIT_TIME_ZONE) if offset.loss_result.sale_id else None
        if _date_in_target_or_unmapped(profit_date) or _date_in_target_or_unmapped(loss_date):
            profit_pos = get_vehicle_financial_position(
                actor=actor, company_id=company.pk, vehicle_id=offset.profit_result.vehicle_id,
            ).get("confirmed_result") or {}
            loss_pos = get_vehicle_financial_position(
                actor=actor, company_id=company.pk, vehicle_id=offset.loss_result.vehicle_id,
            ).get("confirmed_result") or {}
            if (
                not profit_pos.get("is_current")
                or profit_pos.get("id") != str(offset.profit_result_id)
                or not loss_pos.get("is_current")
                or loss_pos.get("id") != str(offset.loss_result_id)
            ):
                return True

    for payment in InvestorInterimPayment.objects.filter(
        tenant=company, investor=investor, reversal__isnull=True,
    ):
        paid_date = timezone.localdate(payment.effective_at, INVESTOR_PROFIT_TIME_ZONE)
        if investor_profit_period_for_date(paid_date, calendar_versions) is None:
            return True

    return False


def reconcile_investor_profit_period(
    *, actor, company_id, investor_id, period_start, expected_source_version,
    reason, key, path,
):
    from apps.investment.finance import exact_money_difference, exact_money_sum
    reason = (reason or "").strip()
    body = {
        "investor_id": str(investor_id),
        "period_start": period_start.isoformat(),
        "expected_source_version": expected_source_version,
        "reason": reason,
    }

    def operation(company, _branch, revisions, locked_actor):
        investor = Investor.objects.select_for_update().filter(
            tenant=company, pk=investor_id, is_active=True,
        ).first()
        if investor is None:
            raise NotFound("Investor not found.")

        projection = list_investor_profit_period_projection(
            actor=locked_actor, company_id=company.pk, investor_id=investor.pk,
        )
        period = next((
            row for row in projection["periods"]
            if row["period_start"] == period_start.isoformat()
            and row["source_version"] is not None
            and row["status"] != "SOURCE_REVIEW_REQUIRED"
        ), None)
        if period is None:
            raise DomainConflict(
                "No current calculated Investor period matches this start date.",
                code="INVESTOR_PERIOD_NOT_AVAILABLE",
            )
        if period["source_version"] != expected_source_version:
            raise DomainConflict(
                "Investor period sources changed. Reload before confirming.",
                code="INVESTOR_PERIOD_SOURCE_STALE",
            )

        period_end = date.fromisoformat(period["period_end"])
        if projection["unassigned_result_count"] and _period_has_blocking_source_issues(
            company=company,
            investor=investor,
            actor=locked_actor,
            period_start=period_start,
            period_end=period_end,
        ):
            raise DomainConflict(
                "Review all unassigned or stale Investor results before confirming a period.",
                code="INVESTOR_PERIOD_SOURCES_REVIEW_REQUIRED",
            )
        latest_same_start = InvestorProfitPeriodReconciliation.objects.filter(
            tenant=company, investor=investor, period_start=period_start,
        ).order_by("-version", "-id").first()
        if latest_same_start and latest_same_start.period_end != period_end:
            raise DomainConflict(
                "The period boundary differs from a saved reconciliation; review the calendar history.",
                code="INVESTOR_PERIOD_BOUNDARY_REVIEW_REQUIRED",
            )
        previous = latest_same_start
        if previous and previous.source_version == expected_source_version:
            return DomainMutationResult(200, _profit_period_reconciliation_data(previous))

        gross = Decimal(period["gross_investor_profit"])
        loss_share = Decimal(period["investor_loss_share"])
        deal_paid = Decimal(period["deal_profit_paid"])
        interim_paid = Decimal(period["interim_paid"])
        loss_offset = Decimal(period["loss_offset_applied"])
        net_position = exact_money_difference(gross, deal_paid, interim_paid, loss_offset)
        adjustment = exact_money_difference(net_position, previous.net_position) if previous else Decimal("0.00")
        # The DB enforces non-future confirmations. Use its clock for this
        # server-generated timestamp so host/DB clock skew cannot reject it.
        from django.db import connection
        with connection.cursor() as cursor:
            cursor.execute("SELECT clock_timestamp()")
            confirmed_at = cursor.fetchone()[0]
        reconciliation = InvestorProfitPeriodReconciliation.objects.create(
            tenant=company,
            investor=investor,
            period_start=period_start,
            period_end=period_end,
            duration_months=period["duration_months"],
            result_count=period["result_count"],
            version=(previous.version + 1) if previous else 1,
            source_version=expected_source_version,
            gross_investor_profit=gross,
            investor_loss_share=loss_share,
            deal_profit_paid=deal_paid,
            interim_paid=interim_paid,
            loss_offset_applied=loss_offset,
            net_position=net_position,
            restatement_adjustment=adjustment,
            previous_reconciliation=previous,
            reason=reason,
            confirmed_by=locked_actor,
            confirmed_at=confirmed_at,
            investment_module_revision=revisions[CompanyModuleCode.INVESTMENT],
            vehicle_module_revision=revisions[CompanyModuleCode.VEHICLE_MANAGEMENT],
            accounting_module_revision=revisions[CompanyModuleCode.ACCOUNTING],
        )
        record_event(
            action="investment.profit.period.reconcile",
            actor=locked_actor,
            subject=locked_actor,
            company=company,
            # The global audit resource-type column is capped at 40 chars;
            # retain the Investor identity there and carry the exact snapshot
            # UUID in allowlisted metadata.
            resource=investor,
            reason=reason,
            metadata={
                "investor_id": str(investor.pk),
                "period_start": period["period_start"],
                "period_end": period["period_end"],
                "reconciliation_id": str(reconciliation.pk),
                "version": reconciliation.version,
                "source_version": reconciliation.source_version,
                "net_position": format(net_position, ".2f"),
                "restatement_adjustment": format(adjustment, ".2f"),
                "cash_movement_created": False,
            },
        )
        return DomainMutationResult(201, _profit_period_reconciliation_data(reconciliation))

    return execute_domain_mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        action="investment.profit.period.reconcile",
        module_codes=(
            CompanyModuleCode.INVESTMENT,
            CompanyModuleCode.VEHICLE_MANAGEMENT,
            CompanyModuleCode.ACCOUNTING,
        ),
        idempotency_model=InvestmentIdempotencyRecord,
        operation=operation,
    )


def configure_profit_calendar(
    *, actor, company_id, investor_id, effective_start, duration_months, key, path,
):
    effective_start = effective_start
    duration_months = int(duration_months)
    body = {
        "investor_id": str(investor_id),
        "effective_start": effective_start.isoformat(),
        "duration_months": duration_months,
    }

    def operation(company, _branch, revisions, locked_actor):
        from apps.investment.finance import _add_months, investor_profit_period_for_date

        investor = Investor.objects.select_for_update().filter(
            tenant=company, pk=investor_id, is_active=True,
        ).first()
        if investor is None:
            raise NotFound("Investor not found.")
        rows = list(
            InvestorProfitCalendarConfiguration.objects.select_for_update().filter(
                tenant=company, investor=investor,
            ).order_by("effective_start", "version", "id")
        )
        if rows:
            today = timezone.localdate(timezone=INVESTOR_PROFIT_TIME_ZONE)
            versions = [
                {"effective_start": row.effective_start,
                 "duration_months": row.duration_months, "version": row.version}
                for row in rows
            ]
            current_period = investor_profit_period_for_date(today, versions)
            if current_period is not None:
                current_start = date.fromisoformat(current_period.start)
                next_boundary = _add_months(current_start, current_period.duration_months)
                if effective_start not in (current_start, next_boundary):
                    raise DomainConflict(
                        f"A calendar change must start at {current_period.start} or the next boundary {next_boundary.isoformat()}.",
                        code="PROFIT_CALENDAR_BOUNDARY_REQUIRED",
                    )
                if InvestorProfitPeriodReconciliation.objects.filter(
                    tenant=company, investor=investor, period_start__gte=effective_start,
                ).exists():
                    raise DomainConflict(
                        "Cannot modify a period calendar boundary after Profit period reconciliations exist on or after it.",
                        code="PROFIT_CALENDAR_RECONCILED_LOCKED",
                    )
            else:
                if effective_start < today.replace(day=1):
                    raise DomainConflict(
                        "Scheduled calendar updates cannot start before the current month.",
                        code="PROFIT_CALENDAR_BOUNDARY_REQUIRED",
                    )
            same_boundary = [row for row in rows if row.effective_start == effective_start]
            latest = same_boundary[-1] if same_boundary else None
            if latest and latest.duration_months == duration_months:
                return DomainMutationResult(200, _profit_calendar_data(latest))
            version = (latest.version + 1) if latest else 1
        else:
            version = 1

        row = InvestorProfitCalendarConfiguration.objects.create(
            tenant=company,
            investor=investor,
            effective_start=effective_start,
            duration_months=duration_months,
            version=version,
            actor=locked_actor,
            module_revision=revisions[CompanyModuleCode.INVESTMENT],
        )
        record_event(
            action="investor.profit_calendar.configure",
            actor=locked_actor,
            subject=locked_actor,
            company=company,
            resource=investor,
            metadata={
                "calendar_id": str(row.pk),
                "investor_id": str(investor.pk),
                "effective_start": row.effective_start.isoformat(),
                "duration_months": row.duration_months,
                "version": row.version,
            },
        )
        return DomainMutationResult(201, _profit_calendar_data(row))

    return execute_domain_mutation(
        actor=actor, company_id=company_id, method="POST", path=path, key=key,
        body=body, action="investment.profit.calendar.manage",
        module_codes=(CompanyModuleCode.INVESTMENT,),
        idempotency_model=InvestmentIdempotencyRecord, operation=operation,
    )


def list_fund_credits(*, actor, company_id, investor_id=None, branch_id=None):
    company, scope, _ = read_scope(
        actor=actor,
        company_id=company_id,
        action="investment.fund.read",
        branch_id=branch_id,
    )
    queryset = with_effective_fund_credit_state(
        InvestorFundCredit.objects.filter(tenant=company)
        .select_related(
            "investor",
            "branch",
            "reversal",
            "reversal__account",
            "accounting_source_link__event",
        )
        .annotate(
            has_fund_use=Exists(
                InvestorFundUseAllocation.objects.filter(
                    tenant_id=company.pk, credit_id=OuterRef("pk")
                )
            ),
            has_principal_return=Exists(
                InvestorPrincipalReturnAllocation.objects.filter(
                    tenant_id=company.pk, credit_id=OuterRef("pk")
                )
            ),
        )
        .prefetch_related(
            Prefetch(
                "attribution_corrections",
                queryset=InvestorFundCreditCorrection.objects.select_related(
                    "from_investor", "to_investor"
                ).order_by("version", "id"),
            ),
            Prefetch(
                "amendments",
                queryset=InvestorFundCreditAmendment.objects.select_related(
                    "previous_account", "new_account"
                ).order_by("version", "id"),
            ),
            "accounting_source_link__event__movements__account",
        )
    )
    if investor_id is not None:
        queryset = queryset.filter(current_investor_id=investor_id)
    queryset = _filter_branch_records(queryset, scope=scope, branch_id=branch_id)
    return queryset.order_by("-effective_effective_at", "-id")


def reconcile_credit_attribution_correction(
    *, actor, company_id, correction_id, reason, key, path, compensating_credit_id=None,
):
    """Explicitly reconcile historical allocations on a re-attributed Fund Credit to clear portfolio freeze."""
    note = (reason or "").strip()
    if len(note) < 3:
        raise ValidationError({"reason": "A reconciliation reason of at least 3 characters is required."})
    correction_preview = InvestorFundCreditCorrection.objects.filter(
        tenant_id=company_id, pk=correction_id,
    ).select_related("credit").first()
    if correction_preview is None:
        raise NotFound("Fund credit attribution correction not found.")
    body = {
        "correction_id": str(correction_id),
        "compensating_credit_id": str(compensating_credit_id) if compensating_credit_id else None,
        "reason": note,
    }

    def operation(company, branch, revisions, locked_actor):
        correction = (
            InvestorFundCreditCorrection.objects.select_for_update(of=("self",))
            .filter(tenant=company, pk=correction_id)
            .select_related("credit", "from_investor", "to_investor")
            .first()
        )
        if correction is None:
            raise NotFound("Fund credit attribution correction not found.")
        existing = InvestorFundCreditCorrectionReconciliation.objects.filter(
            tenant=company, correction=correction,
        ).first()
        if existing is not None:
            return DomainMutationResult(
                200,
                {
                    "id": str(existing.pk),
                    "correction_id": str(correction.pk),
                    "credit_id": str(existing.credit_id),
                    "compensating_credit_id": str(existing.compensating_credit_id) if existing.compensating_credit_id else None,
                    "reconciled_use_amount": format(existing.reconciled_use_amount, ".2f"),
                    "reconciled_return_amount": format(existing.reconciled_return_amount, ".2f"),
                    "reconciled_recovery_amount": format(existing.reconciled_recovery_amount, ".2f"),
                    "credit_adjustment_amount": format(existing.credit_adjustment_amount, ".2f"),
                    "effective_at": existing.effective_at.isoformat(),
                    "reason": existing.reason,
                },
            )
        if InvestorFundCreditCorrection.objects.filter(
            tenant=company,
            credit=correction.credit,
            version__lt=correction.version,
            reconciliation__isnull=True,
        ).exists():
            raise DomainConflict(
                "Reconcile earlier corrections on this Fund credit in chronological order.",
                code="CREDIT_CORRECTION_RECONCILIATION_ORDER",
            )
        credit = InvestorFundCredit.objects.select_for_update().filter(
            tenant=company, pk=correction.credit_id,
        ).first()
        from_inv = Investor.objects.select_for_update().filter(
            tenant=company, pk=correction.from_investor_id,
        ).first()
        to_inv = Investor.objects.select_for_update().filter(
            tenant=company, pk=correction.to_investor_id,
        ).first()
        for inv in (from_inv, to_inv):
            if inv is not None and _investor_exit_block_state(company=company, investor=inv) == "SETTLED":
                raise DomainConflict(
                    "Credit correction reconciliation is unavailable after Investor Exit settlement.",
                    code="INVESTOR_EXIT_SETTLED",
                )
        use_amt = (
            (InvestorFundUseAllocation.objects.filter(tenant=company, credit=credit).aggregate(total=Sum("amount"))["total"] or Decimal("0.00"))
            + (InvestorFundUseAdjustment.objects.filter(tenant=company, credit=credit).aggregate(total=Sum("amount_delta"))["total"] or Decimal("0.00"))
        )
        return_amt = InvestorPrincipalReturnAllocation.objects.filter(
            tenant=company, credit=credit,
        ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        rec_amt = (
            (VehicleCapitalRecoveryCreditAllocation.objects.filter(
                tenant=company, credit=credit, recovery__reversal__isnull=True,
            ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00"))
            - (VehiclePrincipalRefundDebit.objects.filter(
                tenant=company, fund_credit=credit, recovery_allocation__recovery__reversal__isnull=True,
            ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00"))
        )
        prior_adj = InvestorFundCreditCorrectionReconciliation.objects.filter(
            tenant=company, credit=credit,
        ).aggregate(total=Sum("credit_adjustment_amount"))["total"] or Decimal("0.00")
        with localcontext() as context:
            context.prec = 80
            net_adjustment = Decimal(use_amt) + Decimal(return_amt) - Decimal(rec_amt) - Decimal(prior_adj)
        comp_credit = None
        if net_adjustment != 0:
            if not compensating_credit_id:
                raise ValidationError({
                    "compensating_credit_id": "A compensating Fund credit is required to absorb historical allocations.",
                })
            comp_credit = (
                with_effective_fund_credit_state(
                    exclude_reversed_fund_credits(
                        InvestorFundCredit.objects.select_for_update().filter(tenant=company)
                    )
                )
                .filter(pk=compensating_credit_id)
                .first()
            )
            expected_comp_investor = correction.from_investor_id if net_adjustment > 0 else correction.to_investor_id
            if comp_credit is None or comp_credit.pk == credit.pk or comp_credit.current_investor_id != expected_comp_investor:
                raise ValidationError({
                    "compensating_credit_id": "Choose an active unreversed Fund credit belonging to the originating Investor.",
                })
        elif compensating_credit_id:
            comp_credit = (
                exclude_reversed_fund_credits(
                    InvestorFundCredit.objects.select_for_update().filter(tenant=company, pk=compensating_credit_id)
                ).first()
            )
            if comp_credit is None or comp_credit.pk == credit.pk:
                raise ValidationError({"compensating_credit_id": "Compensating Fund credit is invalid."})

        recon = InvestorFundCreditCorrectionReconciliation.objects.create(
            tenant=company,
            correction=correction,
            credit=credit,
            compensating_credit=comp_credit,
            reconciled_use_amount=use_amt,
            reconciled_return_amount=return_amt,
            reconciled_recovery_amount=rec_amt,
            credit_adjustment_amount=net_adjustment,
            reason=note,
            effective_at=timezone.now(),
            actor=locked_actor,
            module_revision=revisions[CompanyModuleCode.INVESTMENT],
        )
        record_event(
            action="investment.fund.credit.reconcile",
            actor=locked_actor,
            subject=locked_actor,
            company=company,
            branch=credit.branch,
            resource=recon,
            resource_type="investment.credit_corr_recon",
            reason=note,
            metadata={
                "correction_id": str(correction.pk),
                "reconciliation_id": str(recon.pk),
                "credit_id": str(credit.pk),
                "compensating_credit_id": str(comp_credit.pk) if comp_credit else None,
                "credit_adjustment_amount": format(net_adjustment, ".2f"),
                "cash_movement_created": False,
            },
        )
        return DomainMutationResult(
            201,
            {
                "id": str(recon.pk),
                "correction_id": str(correction.pk),
                "credit_id": str(credit.pk),
                "compensating_credit_id": str(comp_credit.pk) if comp_credit else None,
                "reconciled_use_amount": format(use_amt, ".2f"),
                "reconciled_return_amount": format(return_amt, ".2f"),
                "reconciled_recovery_amount": format(rec_amt, ".2f"),
                "credit_adjustment_amount": format(net_adjustment, ".2f"),
                "effective_at": recon.effective_at.isoformat(),
                "reason": recon.reason,
                "cash_movement_created": False,
            },
        )

    return execute_domain_mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        action="investment.fund.credit.reconcile",
        module_codes=(CompanyModuleCode.INVESTMENT,),
        idempotency_model=InvestmentIdempotencyRecord,
        operation=operation,
    )


def correct_fund_credit_investor(
    *, actor, company_id, credit_id, to_investor_id, reason, key, path
):
    reason = (reason or "").strip()
    body = {
        "credit_id": str(credit_id),
        "to_investor_id": str(to_investor_id),
        "reason": reason,
    }
    source_branch_id = InvestorFundCredit.objects.filter(
        tenant_id=company_id, pk=credit_id
    ).values_list("branch_id", flat=True).first()
    if source_branch_id is None:
        raise NotFound("Fund Credit not found.")

    def operation(company, branch, revisions, locked_actor):
        credit = InvestorFundCredit.objects.select_for_update().filter(
            tenant=company, pk=credit_id, branch=branch
        ).first()
        if credit is None:
            raise NotFound("Fund Credit not found.")
        if InvestorFundCreditReversal.objects.filter(credit=credit).exists():
            raise DomainConflict(
                "This Fund credit has already been reversed.",
                code="FUND_CREDIT_ALREADY_REVERSED",
            )
        prior = credit.attribution_corrections.order_by("-version", "-id").first()
        from_investor_id = prior.to_investor_id if prior else credit.investor_id
        if str(from_investor_id) == str(to_investor_id):
            raise ValidationError({"to_investor_id": "Choose a different Investor."})
        to_investor = Investor.objects.select_for_update().filter(
            tenant=company, pk=to_investor_id, is_active=True
        ).first()
        if to_investor is None:
            raise NotFound("Investor not found.")
        assert_investor_accepts_new_funding(company=company, investor=to_investor)
        if not reason:
            raise ValidationError({"reason": "A correction reason is required."})
        latest_amendment = credit.amendments.order_by("-version", "-id").first()
        effective_amount = latest_amendment.new_amount if latest_amendment else credit.amount
        effective_at_val = (
            latest_amendment.new_effective_at if latest_amendment else credit.effective_at
        )
        correction = InvestorFundCreditCorrection.objects.create(
            tenant=company,
            credit=credit,
            version=(prior.version + 1 if prior else 1),
            from_investor_id=from_investor_id,
            to_investor=to_investor,
            amount=effective_amount,
            effective_at=effective_at_val,
            reason=reason,
            actor=locked_actor,
            module_revision=revisions[CompanyModuleCode.INVESTMENT],
        )
        record_event(
            action="investment.fund.credit.correct",
            actor=locked_actor,
            subject=locked_actor,
            company=company,
            branch=branch,
            resource=correction,
            reason=reason,
            metadata={
                "credit_id": str(credit.pk),
                "correction_id": str(correction.pk),
                "old_investor_id": str(from_investor_id),
                "new_investor_id": str(to_investor.pk),
                "amount": format(effective_amount, ".2f"),
                "version": correction.version,
            },
        )
        return DomainMutationResult(201, _credit_data(credit))

    return execute_domain_mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        action="investment.fund.credit.correct",
        module_codes=(CompanyModuleCode.INVESTMENT,),
        idempotency_model=InvestmentIdempotencyRecord,
        operation=operation,
        branch_id=source_branch_id,
    )


def edit_fund_credit(
    *,
    actor,
    company_id,
    credit_id,
    mode,
    reason,
    key,
    path,
    amount=None,
    account_id=None,
    reference=None,
    effective_at=None,
):
    reason = (reason or "").strip()
    if mode not in {"REVERSE_AND_REPLACE", "REVERSE_ONLY"}:
        raise ValidationError({"mode": "Unsupported Fund credit edit mode."})
    if len(reason) < 3:
        raise ValidationError({"reason": "A reason of at least 3 characters is required."})

    if mode == "REVERSE_AND_REPLACE":
        if amount is None or Decimal(amount) <= 0:
            raise ValidationError({"amount": "Amount must be greater than zero."})
        new_amount = Decimal(amount)
        new_reference = (reference or "").strip()
        if not new_reference:
            raise ValidationError({"reference": "A reference is required."})
        if account_id is None:
            raise ValidationError({"account_id": "A Cash/Bank account is required."})
        new_effective_at = _date_value(effective_at)
        body = {
            "credit_id": str(credit_id),
            "mode": mode,
            "amount": format(new_amount, ".2f"),
            "account_id": str(account_id),
            "reference": new_reference,
            "effective_at": new_effective_at.isoformat(),
            "reason": reason,
        }
        action_name = "investment.fund.credit.amend"
    else:
        when = _date_value(effective_at) if effective_at else None
        new_amount = None
        new_reference = ""
        new_effective_at = when
        body = {
            "credit_id": str(credit_id),
            "mode": mode,
            "effective_at": when.isoformat() if when else None,
            "reason": reason,
        }
        action_name = "investment.fund.credit.reverse"

    source_branch_id = InvestorFundCredit.objects.filter(
        tenant_id=company_id, pk=credit_id
    ).values_list("branch_id", flat=True).first()
    if source_branch_id is None:
        raise NotFound("Fund Credit not found.")

    def operation(company, branch, revisions, locked_actor):
        credit = InvestorFundCredit.objects.select_for_update().filter(
            tenant=company, pk=credit_id, branch=branch
        ).first()
        if credit is None:
            raise NotFound("Fund Credit not found.")
        if InvestorFundCreditReversal.objects.filter(credit=credit).exists():
            raise DomainConflict(
                "This Fund credit has already been reversed.",
                code="FUND_CREDIT_ALREADY_REVERSED",
            )
        prior_correction = credit.attribution_corrections.order_by("-version", "-id").first()
        current_investor_id = (
            prior_correction.to_investor_id if prior_correction else credit.investor_id
        )
        investor = Investor.objects.select_for_update().filter(
            tenant=company, pk=current_investor_id
        ).first()
        if investor is None:
            raise NotFound("Investor not found.")
        if _investor_exit_block_state(company=company, investor=investor) == "SETTLED":
            raise DomainConflict(
                "Fund credit edits are unavailable after Investor Exit settlement.",
                code="INVESTOR_EXIT_SETTLED",
            )

        latest_amendment = credit.amendments.select_related("new_account").order_by(
            "-version", "-id"
        ).first()
        old_amount = latest_amendment.new_amount if latest_amendment else credit.amount
        old_effective_at = (
            latest_amendment.new_effective_at if latest_amendment else credit.effective_at
        )
        old_reference = (
            latest_amendment.new_reference if latest_amendment else credit.reference
        )
        if latest_amendment is not None:
            old_account_id = latest_amendment.new_account_id
        else:
            link = (
                AccountingSourceLink.objects.filter(
                    tenant=company, investor_fund_credit=credit
                )
                .select_related("event")
                .first()
            )
            movement = (
                AccountMovement.objects.filter(tenant=company, event=link.event).first()
                if link
                else None
            )
            if movement is None:
                raise DomainConflict(
                    "Fund credit accounting source is missing.",
                    code="FUND_CREDIT_SOURCE_MISSING",
                )
            old_account_id = movement.account_id

        committed_amount, has_allocations = _credit_allocations_summary(credit)
        avail_row = with_fund_credit_available(
            InvestorFundCredit.objects.filter(tenant=company, pk=credit.pk)
        ).first()
        current_available = Decimal(_available_credit(avail_row))

        if mode == "REVERSE_ONLY":
            if has_allocations or current_available < old_amount:
                raise DomainConflict(
                    "This Fund credit has Vehicle funding, recovery, refund, exit loss, or Principal Return history and cannot be cancelled. Use Edit Details instead.",
                    code="FUND_CREDIT_IN_USE",
                )
            event, _movement, old_account, _data = record_investor_fund_credit_reversal(
                tenant=company,
                credit=credit,
                branch=branch,
                account_id=old_account_id,
                amount=old_amount,
                effective_at=new_effective_at or old_effective_at,
                reason=reason,
                actor=locked_actor,
                accounting_revision=revisions[CompanyModuleCode.ACCOUNTING],
            )
            reversal = InvestorFundCreditReversal.objects.create(
                tenant=company,
                investor_id=current_investor_id,
                credit=credit,
                branch=branch,
                account=old_account,
                accounting_event=event,
                amount=old_amount,
                effective_at=new_effective_at or old_effective_at,
                reason=reason,
                actor=locked_actor,
                investment_module_revision=revisions[CompanyModuleCode.INVESTMENT],
                accounting_module_revision=revisions[CompanyModuleCode.ACCOUNTING],
            )
            record_event(
                action="investment.fund.credit.reverse",
                actor=locked_actor,
                subject=locked_actor,
                company=company,
                branch=branch,
                resource=reversal,
                reason=reason,
                metadata={
                    "credit_id": str(credit.pk),
                    "investor_id": str(current_investor_id),
                    "branch_id": str(branch.pk),
                    "old_account_id": str(old_account.pk),
                    "amount": format(old_amount, ".2f"),
                    "old_reference": old_reference,
                    "accounting_event_id": str(event.pk),
                },
            )
            return DomainMutationResult(200, _credit_data(credit))

        if (
            new_amount == old_amount
            and account_id == old_account_id
            and new_effective_at == old_effective_at
            and new_reference == old_reference
        ):
            raise ValidationError(
                {
                    "detail": "Change at least one field (Amount, Date, Account, or Reference) before saving."
                }
            )
        if new_amount < committed_amount:
            raise DomainConflict(
                f"Amount cannot be lower than already used or returned principal ({format(committed_amount, '.2f')}).",
                code="FUND_CREDIT_BELOW_USED",
            )
        reduction = old_amount - new_amount
        if reduction > 0 and reduction > current_available:
            raise DomainConflict(
                "Reduction exceeds this credit's unreserved Available Fund.",
                code="FUND_AVAILABLE_INSUFFICIENT",
            )

        next_version = (latest_amendment.version + 1) if latest_amendment else 1
        rev_event, rep_event, old_account, new_account = (
            record_investor_fund_credit_amendment(
                tenant=company,
                credit=credit,
                branch=branch,
                old_account_id=old_account_id,
                new_account_id=account_id,
                old_amount=old_amount,
                new_amount=new_amount,
                old_effective_at=old_effective_at,
                new_effective_at=new_effective_at,
                new_reference=new_reference,
                version=next_version,
                reason=reason,
                actor=locked_actor,
                accounting_revision=revisions[CompanyModuleCode.ACCOUNTING],
            )
        )
        amendment = InvestorFundCreditAmendment.objects.create(
            tenant=company,
            credit=credit,
            version=next_version,
            previous_amount=old_amount,
            new_amount=new_amount,
            previous_account=old_account,
            new_account=new_account,
            previous_effective_at=old_effective_at,
            new_effective_at=new_effective_at,
            previous_reference=old_reference,
            new_reference=new_reference,
            reversal_event=rev_event,
            replacement_event=rep_event,
            reason=reason,
            actor=locked_actor,
            investment_module_revision=revisions[CompanyModuleCode.INVESTMENT],
            accounting_module_revision=revisions[CompanyModuleCode.ACCOUNTING],
        )
        record_event(
            action="investment.fund.credit.amend",
            actor=locked_actor,
            subject=locked_actor,
            company=company,
            branch=branch,
            resource=amendment,
            reason=reason,
            metadata={
                "credit_id": str(credit.pk),
                "amendment_id": str(amendment.pk),
                "investor_id": str(current_investor_id),
                "branch_id": str(branch.pk),
                "amount": format(new_amount, ".2f"),
                "old_account_id": str(old_account.pk),
                "new_account_id": str(new_account.pk),
                "old_reference": old_reference,
                "new_reference": new_reference,
                "accounting_event_id": str(rep_event.pk),
                "version": next_version,
            },
        )
        return DomainMutationResult(200, _credit_data(credit))

    return execute_domain_mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        action=action_name,
        module_codes=(CompanyModuleCode.INVESTMENT, CompanyModuleCode.ACCOUNTING),
        idempotency_model=InvestmentIdempotencyRecord,
        operation=operation,
        branch_id=source_branch_id,
    )


def _fund_credit_positions(*, company, scope, branch_id, investor_id=None, branch_limit=None):
    credits = with_effective_fund_credit_state(
        InvestorFundCredit.objects.filter(tenant=company, reversal__isnull=True)
    )
    if investor_id is not None:
        credits = credits.filter(current_investor_id=investor_id)
    credits = _filter_branch_records(credits, scope=scope, branch_id=branch_id)
    allowed_branches = None if scope.is_company_reader else scope.allowed_branch_ids
    if branch_limit is not None:
        branch_limit = frozenset(branch_limit)
        if branch_id is not None and branch_id not in branch_limit:
            raise NotFound("Branch not found.")
        credits = credits.filter(branch_id__in=branch_limit)
        allowed_branches = branch_limit if allowed_branches is None else branch_limit & allowed_branches
    if _has_credit_attribution_review(
        company=company, investor_id=investor_id, branch_id=branch_id,
        allowed_branch_ids=allowed_branches,
    ):
        raise DomainConflict("Fund recovery sources require review.", code="FUND_RECOVERY_REVIEW_REQUIRED")
    return with_fund_credit_available(credits)


def fund_credit_availability_rows(*, actor, company_id, branch_id=None, branch_limit=None):
    """Return the same scoped, reserve-aware credit positions used by Fund Summary."""
    company, scope, _ = read_scope(
        actor=actor, company_id=company_id, action="investment.fund.read", branch_id=branch_id,
    )
    credits = _fund_credit_positions(
        company=company, scope=scope, branch_id=branch_id, branch_limit=branch_limit,
    ).order_by("effective_effective_at", "id")
    return [
        (credit.pk, credit.effective_reference, credit.effective_effective_at,
         credit.effective_amount, _available_credit(credit))
        for credit in credits
    ]


def fund_summary(*, actor, company_id, investor_id=None, branch_id=None, allow_inactive_investor=False):
    company, scope, _ = read_scope(
        actor=actor,
        company_id=company_id,
        action="investment.fund.read",
        branch_id=branch_id,
    )
    returns = InvestorPrincipalReturn.objects.filter(tenant=company)
    if investor_id is not None:
        investor_qs = Investor.objects.filter(tenant=company, pk=investor_id)
        if not allow_inactive_investor:
            investor_qs = investor_qs.filter(is_active=True)
        if not investor_qs.exists():
            raise NotFound("Investor not found.")
        returns = returns.filter(investor_id=investor_id)
    returns = _filter_branch_records(returns, scope=scope, branch_id=branch_id)
    credits = _fund_credit_positions(
        company=company, scope=scope, branch_id=branch_id, investor_id=investor_id,
    )
    credits = credits.annotate(fund_gross=Func(F("pk"), function="investment_credit_gross_available", output_field=DecimalField(max_digits=38, decimal_places=2)))
    credit_totals = credits.aggregate(
        total=Sum("effective_amount"), available=Sum("fund_available"),
        gross=Sum("fund_gross"),
        review_count=Count("id", filter=Q(fund_available__isnull=True)),
    )
    if credit_totals["review_count"]:
        raise DomainConflict("Fund recovery sources require review.", code="FUND_RECOVERY_REVIEW_REQUIRED")
    credit_total = credit_totals["total"] or Decimal("0.00")
    return_total = returns.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    use_credit_ids = credits.order_by().values("id")
    from apps.investment.models import (
        InvestorExitLossAllocation,
        InvestorExitOverdraftAllocation,
        InvestorFundCreditCorrectionReconciliation,
        VehicleCompanyLossFundAllocation,
        VehiclePrincipalRefundDebit,
    )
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
    loss_restored_total = (
        VehicleCompanyLossFundAllocation.objects.filter(
            tenant=company,
            credit_id__in=use_credit_ids,
            recovery__reversal__isnull=True,
            result_confirmation__sale__reversal__isnull=True,
        )
        .filter(~Exists(newer_loss_res))
        .aggregate(total=Sum("amount"))["total"]
        or Decimal("0.00")
    )
    corr_recon_plus = (
        InvestorFundCreditCorrectionReconciliation.objects.filter(
            tenant=company, credit_id__in=use_credit_ids,
        ).aggregate(total=Sum("credit_adjustment_amount"))["total"]
        or Decimal("0.00")
    )
    corr_recon_minus = (
        InvestorFundCreditCorrectionReconciliation.objects.filter(
            tenant=company, compensating_credit_id__in=use_credit_ids,
        ).aggregate(total=Sum("credit_adjustment_amount"))["total"]
        or Decimal("0.00")
    )
    exit_od_recovered = (
        InvestorExitOverdraftAllocation.objects.filter(
            tenant=company, credit_id__in=use_credit_ids,
        ).aggregate(total=Sum("amount"))["total"]
        or Decimal("0.00")
    )
    with localcontext() as context:
        context.prec = 80
        used_total = (
            (InvestorFundUseAllocation.objects.filter(credit_id__in=use_credit_ids).aggregate(total=Sum("amount"))["total"] or Decimal("0.00"))
            + (InvestorFundUseAdjustment.objects.filter(credit_id__in=use_credit_ids).aggregate(total=Sum("amount_delta"))["total"] or Decimal("0.00"))
            - (VehicleCapitalRecoveryCreditAllocation.objects.filter(credit_id__in=use_credit_ids, recovery__reversal__isnull=True).aggregate(total=Sum("amount"))["total"] or Decimal("0.00"))
            - Decimal(loss_restored_total)
            - Decimal(corr_recon_plus)
            + Decimal(corr_recon_minus)
            - (InvestorProfitOverdraftRefill.objects.filter(credit_id__in=use_credit_ids).aggregate(total=Sum("amount"))["total"] or Decimal("0.00"))
            - Decimal(exit_od_recovered)
            + (VehiclePrincipalRefundDebit.objects.filter(fund_credit_id__in=use_credit_ids).aggregate(total=Sum("amount"))["total"] or Decimal("0.00"))
            + (InvestorExitLossAllocation.objects.filter(tenant=company, credit_id__in=use_credit_ids).aggregate(total=Sum("amount"))["total"] or Decimal("0.00"))
        )
        reserved_amount = (credit_totals["gross"] or Decimal("0.00")) - (credit_totals["available"] or Decimal("0.00"))

    from apps.vehicles.services import get_vehicle_financial_position

    confirmations_qs = VehicleResultConfirmation.objects.filter(
        tenant=company,
        investor__isnull=False,
    )
    if investor_id is not None:
        confirmations_qs = confirmations_qs.filter(investor_id=investor_id)
    if branch_id is not None:
        confirmations_qs = confirmations_qs.filter(sale__branch_id=branch_id)
    elif not scope.is_company_reader:
        confirmations_qs = confirmations_qs.filter(sale__branch_id__in=scope.allowed_branch_ids)

    latest_by_vehicle = {}
    for row in confirmations_qs.order_by("vehicle_id", "-version"):
        if row.vehicle_id not in latest_by_vehicle:
            latest_by_vehicle[row.vehicle_id] = row

    latest_results = []
    for row in latest_by_vehicle.values():
        try:
            pos = get_vehicle_financial_position(
                actor=actor,
                company_id=company.pk,
                vehicle_id=row.vehicle_id,
                authorized_investor_id=row.investor_id,
            )
        except NotFound:
            continue
        confirmed = pos.get("confirmed_result")
        if confirmed and confirmed.get("id") == str(row.pk) and confirmed.get("is_current"):
            latest_results.append(row)
    with localcontext() as context:
        context.prec = 80
        investor_share_total = sum(
            (Decimal(row.investor_share_amount) for row in latest_results),
            Decimal("0.00"),
        )
    profit_results = [
        row for row in latest_results
        if row.result_kind == VehicleResultConfirmation.ResultKind.PROFIT
    ]
    all_sale_ids = [row.sale_id for row in latest_results if row.sale_id is not None]
    paid_by_sale = {}
    offset_by_sale = {}
    if all_sale_ids:
        paid_by_sale = {
            row["result_confirmation__sale_id"]: Decimal(row["total"] or Decimal("0.00"))
            for row in InvestorVehicleProfitPayment.objects.filter(
                tenant=company, result_confirmation__sale_id__in=all_sale_ids,
            ).values("result_confirmation__sale_id").annotate(total=Sum("amount"))
        }
        offset_by_sale = {
            row["profit_result__sale_id"]: Decimal(row["total"] or Decimal("0.00"))
            for row in InvestorProfitLossOffset.objects.filter(
                tenant=company, profit_result__sale_id__in=all_sale_ids, reversal__isnull=True,
            ).values("profit_result__sale_id").annotate(total=Sum("amount"))
        }

    share_by_investor = {}
    deal_paid_by_investor = {}
    loss_offset_by_investor = {}
    with localcontext() as context:
        context.prec = 80
        for row in profit_results:
            inv_id = row.investor_id
            share_by_investor[inv_id] = (
                share_by_investor.get(inv_id, Decimal("0.00"))
                + Decimal(row.investor_share_amount)
            )
        for row in latest_results:
            inv_id = row.investor_id
            deal_paid_by_investor[inv_id] = (
                deal_paid_by_investor.get(inv_id, Decimal("0.00"))
                + paid_by_sale.get(row.sale_id, Decimal("0.00"))
            )
            loss_offset_by_investor[inv_id] = (
                loss_offset_by_investor.get(inv_id, Decimal("0.00"))
                + offset_by_sale.get(row.sale_id, Decimal("0.00"))
            )

    interim_qs = InvestorInterimPayment.objects.filter(tenant=company, reversal__isnull=True)
    exit_profit_qs = InvestorExitProfitPayment.objects.filter(tenant=company)
    recovery_qs = InvestorProfitRecoveryReceipt.objects.filter(tenant=company)
    overdraft_refill_qs = InvestorProfitOverdraftRefill.objects.filter(tenant=company, sale__reversal__isnull=True)
    from apps.investment.models import InvestorExitOverdraftSettlement
    exit_od_offset_qs = InvestorExitOverdraftSettlement.objects.filter(
        tenant=company, source=InvestorExitOverdraftSettlement.Source.PROFIT_OFFSET,
    )
    if investor_id is not None:
        interim_qs = interim_qs.filter(investor_id=investor_id)
        exit_profit_qs = exit_profit_qs.filter(exit_request__investor_id=investor_id)
        recovery_qs = recovery_qs.filter(position__reconciliation__investor_id=investor_id)
        overdraft_refill_qs = overdraft_refill_qs.filter(investor_id=investor_id)
        exit_od_offset_qs = exit_od_offset_qs.filter(exit_request__investor_id=investor_id)
    if branch_id is not None:
        interim_qs = interim_qs.filter(branch_id=branch_id)
        exit_profit_qs = exit_profit_qs.filter(branch_id=branch_id)
        recovery_qs = recovery_qs.filter(branch_id=branch_id)
        overdraft_refill_qs = overdraft_refill_qs.filter(sale__branch_id=branch_id)
        exit_od_offset_qs = exit_od_offset_qs.filter(branch_id=branch_id)
    elif not scope.is_company_reader:
        interim_qs = interim_qs.filter(branch_id__in=scope.allowed_branch_ids)
        exit_profit_qs = exit_profit_qs.filter(branch_id__in=scope.allowed_branch_ids)
        recovery_qs = recovery_qs.filter(branch_id__in=scope.allowed_branch_ids)
        overdraft_refill_qs = overdraft_refill_qs.filter(sale__branch_id__in=scope.allowed_branch_ids)
        exit_od_offset_qs = exit_od_offset_qs.filter(branch_id__in=scope.allowed_branch_ids)

    interim_by_investor = {
        row["investor_id"]: Decimal(row["total"] or Decimal("0.00"))
        for row in interim_qs.values("investor_id").annotate(total=Sum("amount"))
    }
    exit_profit_by_investor = {
        row["exit_request__investor_id"]: Decimal(row["total"] or Decimal("0.00"))
        for row in exit_profit_qs.values("exit_request__investor_id").annotate(total=Sum("amount"))
    }
    recovery_by_investor = {
        row["position__reconciliation__investor_id"]: Decimal(row["total"] or Decimal("0.00"))
        for row in recovery_qs.values("position__reconciliation__investor_id").annotate(total=Sum("amount"))
    }
    overdraft_refill_by_investor = {
        row["investor_id"]: Decimal(row["total"] or Decimal("0.00"))
        for row in overdraft_refill_qs.values("investor_id").annotate(total=Sum("amount"))
    }
    exit_od_offset_by_investor = {
        row["exit_request__investor_id"]: Decimal(row["total"] or Decimal("0.00"))
        for row in exit_od_offset_qs.values("exit_request__investor_id").annotate(total=Sum("amount"))
    }

    investor_ids_with_profit = (
        set(share_by_investor)
        | set(deal_paid_by_investor)
        | set(loss_offset_by_investor)
        | set(interim_by_investor)
        | set(exit_profit_by_investor)
        | set(recovery_by_investor)
        | set(overdraft_refill_by_investor)
        | set(exit_od_offset_by_investor)
    )
    from apps.investment.period_positions import compute_exit_overpayment_settled_by_period

    investor_profit_payable = Decimal("0.00")
    with localcontext() as context:
        context.prec = 80
        for inv_id in investor_ids_with_profit:
            exit_overpay_settled = sum(
                compute_exit_overpayment_settled_by_period(
                    tenant_id=company.pk, investor_id=inv_id,
                ).values(),
                Decimal("0.00"),
            )
            net_investor_payable = (
                share_by_investor.get(inv_id, Decimal("0.00"))
                - deal_paid_by_investor.get(inv_id, Decimal("0.00"))
                - loss_offset_by_investor.get(inv_id, Decimal("0.00"))
                - interim_by_investor.get(inv_id, Decimal("0.00"))
                - exit_profit_by_investor.get(inv_id, Decimal("0.00"))
                - overdraft_refill_by_investor.get(inv_id, Decimal("0.00"))
                - exit_od_offset_by_investor.get(inv_id, Decimal("0.00"))
                + recovery_by_investor.get(inv_id, Decimal("0.00"))
                + exit_overpay_settled
            )
            investor_profit_payable += max(Decimal("0.00"), net_investor_payable)

    result = {
        "company_id": str(company.pk),
        "investor_id": str(investor_id) if investor_id else None,
        "branch_id": str(branch_id) if branch_id else None,
        "credit_total": format(credit_total, ".2f"),
        "principal_return_total": format(return_total, ".2f"),
        "used_total": format(used_total, ".2f"),
        "reserved_amount": format(reserved_amount, ".2f"),
        "available_amount": format(credit_totals["available"] or Decimal("0.00"), ".2f"),
        "investor_share_total": format(investor_share_total, ".2f"),
        "investor_profit_payable": format(investor_profit_payable, ".2f"),
    }
    # The Branch Accountant receives only the sum inside their authorized
    # source-Branch filter; it is never the pooled Company balance.
    return result


def pool_summary(*, actor, company_id, branch_id=None):
    """Return Investor Pool summary metrics without mixing in Company Running Capital."""
    from apps.vehicles.services import operational_summary

    company, _, _ = read_scope(
        actor=actor,
        company_id=company_id,
        action="investment.fund.read",
        branch_id=branch_id,
    )
    fund = fund_summary(actor=actor, company_id=company_id, branch_id=branch_id)
    ops = operational_summary(actor=actor, company_id=company_id, branch_id=branch_id)
    interim = interim_overview(actor=actor, company_id=company_id, branch_id=branch_id)
    active_investor_count = Investor.objects.filter(tenant=company, is_active=True).count()
    return {
        "company_id": str(company.pk),
        "branch_id": str(branch_id) if branch_id else None,
        "credit_total": fund["credit_total"],
        "principal_return_total": fund["principal_return_total"],
        "used_total": fund["used_total"],
        "reserved_amount": fund["reserved_amount"],
        "available_amount": fund["available_amount"],
        "investor_share_total": fund["investor_share_total"],
        "investor_profit_payable": fund["investor_profit_payable"],
        "active_investor_count": active_investor_count,
        "stock_vehicle_count": ops["vehicle_count"],
        "unsold_stock_count": ops["unsold_vehicle_count"],
        "sold_stock_count": ops["sold_vehicle_count"],
        "stock_buyer_receivable": ops["buyer_receivable"],
        "stock_refund_obligation": ops["refund_obligation"],
        "interim_due_count": interim["due_count"],
        "interim_due_total": interim["due_total"],
    }


def pool_breakdown(*, actor, company_id, branch_id=None):
    """Return per-Investor account breakdown for Company-wide Owner/Accountant inspection."""
    from django.core.exceptions import PermissionDenied
    from apps.vehicles.models import Vehicle
    from apps.vehicles.services import (
        _expense_effective_state,
        _is_expense_stock_returned,
        _purchase_effective_state,
    )

    company, scope, branch = read_scope(
        actor=actor,
        company_id=company_id,
        action="investment.fund.read",
        branch_id=branch_id,
    )
    require_action(actor, "vehicle.read", company=company, branch=branch)
    if not scope.is_company_reader:
        raise PermissionDenied("Company-wide Owner or Accountant access required.")

    investors = list(Investor.objects.filter(tenant=company).order_by("-is_active", "name", "id"))
    interim = interim_overview(actor=actor, company_id=company_id, branch_id=None)
    interim_due_by_investor = {}
    with localcontext() as context:
        context.prec = 80
        for item in interim.get("due_items", []):
            inv_key = str(item["investor_id"])
            interim_due_by_investor[inv_key] = (
                interim_due_by_investor.get(inv_key, Decimal("0.00"))
                + Decimal(item.get("outstanding_amount") or item.get("configured_amount") or "0.00")
            )

    latest_exit_by_investor = {}
    for req in InvestorExitRequest.objects.filter(tenant=company).order_by("investor_id", "-created_at", "-id"):
        inv_key = str(req.investor_id)
        if inv_key not in latest_exit_by_investor:
            latest_exit_by_investor[inv_key] = req.status

    vehicles_qs = (
        Vehicle.objects.filter(tenant=company)
        .select_related("purchase", "purchase__reversal", "confirmed_sale", "confirmed_sale__reversal")
        .prefetch_related(
            "purchase__corrections",
            "direct_expenses__reversal",
            "direct_expenses__corrections",
            "direct_expenses__stock_movements",
        )
    )
    if branch is not None:
        vehicles_qs = vehicles_qs.filter(current_branch=branch)

    veh_stats = {}
    for vehicle in vehicles_qs:
        purchase = getattr(vehicle, "purchase", None)
        has_active_purchase = bool(purchase is not None and getattr(purchase, "reversal", None) is None)
        p_state = _purchase_effective_state(purchase) if has_active_purchase else None
        inv_id = p_state["investor_id"] if p_state else None
        rc_total = Decimal(p_state["running_capital_amount"] or "0.00") if p_state else Decimal("0.00")
        exp_inv_id = None
        for exp in vehicle.direct_expenses.all():
            if getattr(exp, "reversal", None) is not None or _is_expense_stock_returned(exp):
                continue
            e_state = _expense_effective_state(exp)
            if e_state["investor_id"] is not None and exp_inv_id is None:
                exp_inv_id = e_state["investor_id"]
            with localcontext() as context:
                context.prec = 80
                rc_total += Decimal(e_state["running_capital_amount"] or "0.00")
        effective_inv_id = inv_id or exp_inv_id
        if effective_inv_id is None:
            continue
        inv_key = str(effective_inv_id)
        bucket = veh_stats.setdefault(
            inv_key,
            {
                "vehicle_count": 0,
                "unsold_stock_count": 0,
                "sold_stock_count": 0,
                "running_capital": Decimal("0.00"),
            },
        )
        sale = getattr(vehicle, "confirmed_sale", None)
        is_sold = bool(sale is not None and getattr(sale, "reversal", None) is None)
        bucket["vehicle_count"] += 1
        if is_sold:
            bucket["sold_stock_count"] += 1
        else:
            bucket["unsold_stock_count"] += 1
        with localcontext() as context:
            context.prec = 80
            bucket["running_capital"] += rc_total

    rows = []
    for inv in investors:
        inv_key = str(inv.pk)
        _, account_label = _investor_default_fund_account(inv)
        stats = veh_stats.get(
            inv_key,
            {
                "vehicle_count": 0,
                "unsold_stock_count": 0,
                "sold_stock_count": 0,
                "running_capital": Decimal("0.00"),
            },
        )
        manual_review_required = False
        try:
            summary = fund_summary(
                actor=actor,
                company_id=company_id,
                investor_id=inv.pk,
                allow_inactive_investor=True,
            )
        except DomainConflict:
            manual_review_required = True
            summary = None

        rows.append(
            {
                "investor_id": inv_key,
                "name": inv.name,
                "is_active": inv.is_active,
                "cycle_number": getattr(inv, "cycle_number", 1),
                "default_fund_account_label": account_label,
                "manual_review_required": manual_review_required,
                "credit_total": summary["credit_total"] if summary else None,
                "principal_return_total": summary["principal_return_total"] if summary else None,
                "used_total": summary["used_total"] if summary else None,
                "reserved_amount": summary["reserved_amount"] if summary else None,
                "available_amount": summary["available_amount"] if summary else None,
                "investor_share_total": summary["investor_share_total"] if summary else None,
                "investor_profit_payable": summary["investor_profit_payable"] if summary else None,
                "interim_due_amount": format(interim_due_by_investor.get(inv_key, Decimal("0.00")), ".2f"),
                "vehicle_count": stats["vehicle_count"],
                "unsold_stock_count": stats["unsold_stock_count"],
                "sold_stock_count": stats["sold_stock_count"],
                "company_running_capital_on_vehicles": format(stats["running_capital"], ".2f"),
                "exit_status": latest_exit_by_investor.get(inv_key, "NONE"),
            }
        )
    return {
        "company_id": str(company.pk),
        "branch_id": str(branch.pk) if branch else None,
        "investors": rows,
    }


def create_fund_credit(
    *, actor, company_id, key, path, investor_id, branch_id, account_id,
    amount, reference, effective_at,
):
    effective_at = _date_value(effective_at)
    body = {
        "investor_id": str(investor_id),
        "branch_id": str(branch_id),
        "account_id": str(account_id),
        "amount": format(Decimal(amount), ".2f"),
        "reference": reference.strip(),
        "effective_at": effective_at.isoformat(),
    }

    def operation(company, branch, revisions, locked_actor):
        from apps.common.business_scope import business_scope

        scope = business_scope(actor=locked_actor, company=company)
        investor = Investor.objects.select_for_update().filter(
            tenant=company, pk=investor_id, is_active=True
        ).first()
        if investor is None:
            raise NotFound("Investor not found.")
        assert_investor_accepts_new_funding(company=company, investor=investor)
        credit = InvestorFundCredit.objects.create(
            tenant=company,
            investor=investor,
            branch=branch,
            amount=Decimal(amount),
            effective_at=effective_at,
            reference=body["reference"],
            actor=locked_actor,
            module_revision=revisions[CompanyModuleCode.INVESTMENT],
        )
        event, _movement, event_data = record_capital_movement(
            tenant=company,
            branch=branch,
            account_id=account_id,
            amount=credit.amount,
            actor=locked_actor,
            accounting_revision=revisions[CompanyModuleCode.ACCOUNTING],
            event_type=AccountingEvent.EventType.CAPITAL_INFLOW,
            source_record=credit,
            description=f"Investor Fund credit: {investor.name}",
            source_reference=credit.reference,
            effective_at=effective_at,
        )
        record_event(
            action="investment.fund.credit",
            actor=locked_actor,
            subject=locked_actor,
            company=company,
            branch=branch,
            resource=credit,
            metadata={
                "investor_id": str(investor.pk),
                "amount": format(credit.amount, ".2f"),
                "accounting_event_id": str(event.pk),
                "branch_id": str(branch.pk),
            },
        )
        result = _credit_data(credit)
        result["accounting_event_id"] = event_data["id"]
        return DomainMutationResult(201, result)

    return execute_domain_mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        action="investment.fund.credit",
        module_codes=(CompanyModuleCode.INVESTMENT, CompanyModuleCode.ACCOUNTING),
        idempotency_model=InvestmentIdempotencyRecord,
        operation=operation,
        branch_id=branch_id,
    )


def list_principal_returns(*, actor, company_id, investor_id=None, branch_id=None):
    company, scope, _ = read_scope(
        actor=actor,
        company_id=company_id,
        action="investment.fund.read",
        branch_id=branch_id,
    )
    queryset = InvestorPrincipalReturn.objects.filter(tenant=company).select_related(
        "investor", "branch"
    )
    if investor_id is not None:
        queryset = queryset.filter(investor_id=investor_id)
    queryset = _filter_branch_records(queryset, scope=scope, branch_id=branch_id)
    return queryset.order_by("-effective_at", "-id").prefetch_related("allocations")


def create_principal_return(
    *, actor, company_id, key, path, investor_id, branch_id, account_id,
    amount, reference, effective_at,
):
    effective_at = _date_value(effective_at)
    amount = Decimal(amount)
    body = {
        "investor_id": str(investor_id),
        "branch_id": str(branch_id),
        "account_id": str(account_id),
        "amount": format(amount, ".2f"),
        "reference": reference.strip(),
        "effective_at": effective_at.isoformat(),
    }

    def operation(company, branch, revisions, locked_actor):
        from apps.common.business_scope import business_scope

        scope = business_scope(actor=locked_actor, company=company)
        investor = Investor.objects.select_for_update().filter(
            tenant=company, pk=investor_id, is_active=True
        ).first()
        if investor is None:
            raise NotFound("Investor not found.")
        _assert_investor_not_in_exit(
            company=company,
            investor=investor,
            message_open="Ordinary principal returns are blocked while Investor Exit is open; use Exit settlement.",
            message_settled="Principal returns are unavailable after Investor Exit settlement.",
        )
        if _has_credit_attribution_review(company=company, investor_id=investor.pk):
            raise DomainConflict("Fund recovery sources require review.", code="FUND_RECOVERY_REVIEW_REQUIRED")
        credits = list(
            with_fund_credit_available(with_effective_fund_credit_state(
                exclude_reversed_fund_credits(
                    InvestorFundCredit.objects.select_for_update().filter(
                        **({"tenant": company} if scope.is_company_accountant else {"tenant": company, "branch": branch})
                    )
                )
            ))
            .filter(current_investor_id=investor.pk)
            .order_by("effective_effective_at", "id")
        )
        if not credits:
            raise DomainConflict(
                "No returnable Fund credit exists for this Investor.",
                code="FUND_AVAILABLE_INSUFFICIENT",
            )
        company_credits = list(
            with_fund_credit_available(with_effective_fund_credit_state(
                exclude_reversed_fund_credits(
                    InvestorFundCredit.objects.select_for_update().filter(tenant=company)
                )
            ))
            .filter(current_investor_id=investor.pk)
            .order_by("effective_effective_at", "id")
        )
        company_net_available = Decimal("0.00")
        with localcontext() as context:
            context.prec = 80
            for c_row in company_credits:
                company_net_available += Decimal(_available_credit(c_row))
        remaining_by_credit = {}
        with localcontext() as context:
            context.prec = 80
            available_total = Decimal("0.00")
            for credit in credits:
                remaining = Decimal(_available_credit(credit))
                remaining_by_credit[credit.pk] = remaining
                if remaining > 0:
                    available_total += remaining
        if amount <= 0 or amount > available_total or company_net_available <= 0 or amount > company_net_available:
            raise DomainConflict(
                "Return exceeds the Investor's available Fund or overall net balance.",
                code="FUND_AVAILABLE_INSUFFICIENT",
            )
        # Prefer credits in the payout Branch first for clean cashbook affinity, then cross-branch.
        ordered_credits = sorted(
            credits,
            key=lambda c: (0 if c.branch_id == branch.pk else 1, c.effective_effective_at, str(c.pk)),
        )
        principal_return = InvestorPrincipalReturn.objects.create(
            tenant=company,
            investor=investor,
            branch=branch,
            amount=amount,
            effective_at=effective_at,
            reference=body["reference"],
            actor=locked_actor,
            module_revision=revisions[CompanyModuleCode.INVESTMENT],
        )
        source_branch_ids = set()
        with localcontext() as context:
            context.prec = 80
            unallocated = Decimal(amount)
            for credit in ordered_credits:
                available = remaining_by_credit[credit.pk]
                if available <= 0:
                    continue
                allocation_amount = min(available, unallocated)
                if allocation_amount > 0:
                    InvestorPrincipalReturnAllocation.objects.create(
                        tenant=company,
                        principal_return=principal_return,
                        credit=credit,
                        amount=allocation_amount,
                        actor=locked_actor,
                    )
                    source_branch_ids.add(str(credit.branch_id))
                    unallocated -= allocation_amount
                if unallocated == 0:
                    break
        event, _movement, _event_data = record_capital_movement(
            tenant=company,
            branch=branch,
            account_id=account_id,
            amount=principal_return.amount,
            actor=locked_actor,
            accounting_revision=revisions[CompanyModuleCode.ACCOUNTING],
            event_type=AccountingEvent.EventType.CAPITAL_OUTFLOW,
            source_record=principal_return,
            description=f"Investor principal return: {investor.name}",
            source_reference=principal_return.reference,
            effective_at=effective_at,
        )
        record_event(
            action="investment.fund.principal_return",
            actor=locked_actor,
            subject=locked_actor,
            company=company,
            branch=branch,
            resource=principal_return,
            metadata={
                "investor_id": str(investor.pk),
                "amount": format(amount, ".2f"),
                "accounting_event_id": str(event.pk),
                "branch_id": str(branch.pk),
                "source_branch_ids": ",".join(sorted(source_branch_ids)),
            },
        )
        return DomainMutationResult(201, _return_data(principal_return))

    return execute_domain_mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        action="investment.fund.return",
        module_codes=(CompanyModuleCode.INVESTMENT, CompanyModuleCode.ACCOUNTING),
        idempotency_model=InvestmentIdempotencyRecord,
        operation=operation,
        branch_id=branch_id,
    )


def interim_overview(*, actor, company_id, investor_id=None, branch_id=None):
    company, scope, _ = read_scope(
        actor=actor,
        company_id=company_id,
        action="investment.interim.read",
        branch_id=branch_id,
    )
    if branch_id is not None and not scope.is_company_reader and branch_id not in scope.allowed_branch_ids:
        raise NotFound("Branch not found.")
    investors_qs = Investor.objects.filter(tenant=company, is_active=True).order_by("name", "id")
    if branch_id is not None or not scope.is_company_reader:
        target_branch_ids = [branch_id] if branch_id is not None else list(scope.allowed_branch_ids)
        scoped_investor_ids = (
            set(
                with_current_fund_credit_owner(
                    InvestorFundCredit.objects.filter(tenant=company, reversal__isnull=True)
                )
                .filter(branch_id__in=target_branch_ids)
                .values_list("current_investor_id", flat=True)
            )
            | set(
                InvestorInterimPayment.objects.filter(
                    tenant=company, branch_id__in=target_branch_ids,
                ).values_list("investor_id", flat=True)
            )
        )
        investors_qs = investors_qs.filter(pk__in=scoped_investor_ids)
    if investor_id is not None:
        investors_qs = investors_qs.filter(pk=investor_id)
        if not investors_qs.exists():
            raise NotFound("Investor not found.")
    investors = list(investors_qs)
    investor_ids = [row.pk for row in investors]

    configs_by_investor = {row.pk: [] for row in investors}
    if investor_ids:
        for cfg in InvestorInterimConfiguration.objects.filter(
            tenant=company, investor_id__in=investor_ids,
        ).order_by("investor_id", "effective_date", "version", "id"):
            configs_by_investor[cfg.investor_id].append(cfg)

    paid_map = {}
    if investor_ids:
        paid_qs = InvestorInterimPayment.objects.filter(
            tenant=company, investor_id__in=investor_ids, reversal__isnull=True,
        )
        paid_qs = _filter_branch_records(paid_qs, scope=scope, branch_id=branch_id)
        for row in paid_qs.values("investor_id", "period_month").annotate(total=Sum("amount")):
            paid_map[(row["investor_id"], row["period_month"])] = row["total"] or Decimal("0.00")

    schedule_action_map = {}
    schedule_actions = []
    if investor_ids:
        actions_qs = InvestorInterimScheduleAction.objects.filter(
            tenant=company, investor_id__in=investor_ids,
        ).select_related("investor").order_by("-created_at", "-id")
        for act in actions_qs:
            key = (act.investor_id, act.period_month)
            if key not in schedule_action_map:
                schedule_action_map[key] = act
            if len(schedule_actions) < 50:
                schedule_actions.append({
                    "id": str(act.pk),
                    "investor_id": str(act.investor_id),
                    "investor_name": act.investor.name,
                    "period_month": act.period_month.isoformat(),
                    "action_type": act.action_type,
                    "note": act.note,
                    "deferred_to_date": act.deferred_to_date.isoformat() if act.deferred_to_date else None,
                    "created_at": act.created_at.isoformat(),
                })

    current_month = timezone.localdate(timezone.now(), INVESTOR_PROFIT_TIME_ZONE).replace(day=1)
    current_month_idx = current_month.year * 12 + (current_month.month - 1)

    configurations = []
    due_items = []
    skipped_items = []
    upcoming_items = []
    today_local = timezone.localdate(timezone.now(), INVESTOR_PROFIT_TIME_ZONE)
    due_total = Decimal("0.00")

    for inv in investors:
        inv_configs = configs_by_investor.get(inv.pk, [])
        if not inv_configs:
            continue
        latest_cfg = inv_configs[-1]
        configurations.append({
            "id": str(latest_cfg.pk),
            "investor_id": str(inv.pk),
            "investor_name": inv.name,
            "amount": format(latest_cfg.amount, ".2f"),
            "effective_date": latest_cfg.effective_date.isoformat(),
            "cycle_day": latest_cfg.cycle_day,
        })
        if (
            _investor_exit_block_state(company=company, investor=inv) in ("OPEN", "SETTLED")
            or _investor_has_stale_vehicle_result(actor=actor, company=company, investor=inv)
        ):
            continue
        first_month = inv_configs[0].effective_date.replace(day=1)
        start_idx = max(
            first_month.year * 12 + (first_month.month - 1),
            current_month_idx - 23,
        )
        for idx in range(start_idx, current_month_idx + 1):
            yr, m_zero = divmod(idx, 12)
            month_date = first_month.replace(year=yr, month=m_zero + 1, day=1)
            active_cfg = None
            for cfg in inv_configs:
                if cfg.effective_date <= month_date:
                    active_cfg = cfg
                else:
                    break
            if active_cfg is None or active_cfg.amount <= 0:
                continue
            paid = paid_map.get((inv.pk, month_date), Decimal("0.00"))
            remaining = exact_money_difference(active_cfg.amount, paid)
            if remaining > 0:
                due_date = _interim_cycle_due_date(month_date, active_cfg.cycle_day)
                latest_action = schedule_action_map.get((inv.pk, month_date))
                entry = {
                    "investor_id": str(inv.pk),
                    "investor_name": inv.name,
                    "period_month": month_date.isoformat(),
                    "period_label": month_date.strftime("%b %Y"),
                    "configured_amount": format(active_cfg.amount, ".2f"),
                    "paid_amount": format(paid, ".2f"),
                    "remaining_amount": format(remaining, ".2f"),
                    "effective_date": active_cfg.effective_date.isoformat(),
                    "cycle_day": active_cfg.cycle_day,
                    "due_date": due_date.isoformat() if due_date else None,
                    "schedule_status": latest_action.action_type if latest_action else None,
                    "schedule_note": latest_action.note if latest_action else None,
                    "deferred_to_date": (
                        latest_action.deferred_to_date.isoformat()
                        if latest_action and latest_action.deferred_to_date
                        else None
                    ),
                }
                if latest_action and latest_action.action_type == InvestorInterimScheduleAction.ActionType.SKIP:
                    skipped_items.append(entry)
                elif due_date is not None and today_local < due_date:
                    # Cycle day not reached yet: upcoming, not pending-due.
                    upcoming_items.append(entry)
                else:
                    due_total += remaining
                    due_items.append(entry)

    due_items.sort(key=lambda item: (item["period_month"], item["investor_name"]), reverse=True)

    payments_qs = InvestorInterimPayment.objects.filter(tenant=company).select_related(
        "investor", "branch", "account", "reversal",
    )
    if investor_id is not None:
        payments_qs = payments_qs.filter(investor_id=investor_id)
    payments_qs = _filter_branch_records(payments_qs, scope=scope, branch_id=branch_id)
    payments = [
        {
            "id": str(row.pk),
            "investor_id": str(row.investor_id),
            "investor_name": row.investor.name,
            "branch_id": str(row.branch_id),
            "branch_name": row.branch.name,
            "account_id": str(row.account_id),
            "account_name": row.account.label,
            "amount": format(row.amount, ".2f"),
            "period_month": row.period_month.isoformat(),
            "effective_at": row.effective_at.isoformat(),
            "is_reversed": hasattr(row, "reversal"),
            "reversed_at": row.reversal.effective_at.isoformat() if hasattr(row, "reversal") else None,
            "reversal_reason": row.reversal.reason if hasattr(row, "reversal") else None,
        }
        for row in payments_qs.order_by("-effective_at", "-id")[:50]
    ]

    return {
        "company_id": str(company.pk),
        "current_month": current_month.isoformat(),
        "due_count": len(due_items),
        "due_total": format(due_total, ".2f"),
        "due_items": due_items,
        "upcoming_items": upcoming_items,
        "skipped_items": skipped_items,
        "schedule_actions": schedule_actions,
        "configurations": configurations,
        "payments": payments,
    }


def list_interim_schedule_actions(*, actor, company_id, investor_id):
    company, _, _ = read_scope(
        actor=actor, company_id=company_id, action="investment.interim.read"
    )
    investor = Investor.objects.filter(tenant=company, pk=investor_id, is_active=True).first()
    if investor is None:
        raise NotFound("Investor not found.")
    return InvestorInterimScheduleAction.objects.filter(
        tenant=company, investor=investor,
    ).order_by("-created_at", "-id")


def create_interim_schedule_action(
    *, actor, company_id, investor_id, period_month, action_type, note,
    deferred_to_date=None, key, path,
):
    note = (note or "").strip()
    if len(note) < 3:
        raise ValidationError({"note": "A schedule action note is required."})
    if action_type == InvestorInterimScheduleAction.ActionType.DELAY and deferred_to_date is None:
        raise ValidationError({"deferred_to_date": "A deferred date is required for DELAY."})
    body = {
        "investor_id": str(investor_id),
        "period_month": period_month.isoformat(),
        "action_type": action_type,
        "note": note,
        "deferred_to_date": deferred_to_date.isoformat() if deferred_to_date else None,
    }

    def operation(company, _branch, revisions, locked_actor):
        investor = Investor.objects.select_for_update().filter(
            tenant=company, pk=investor_id, is_active=True
        ).first()
        if investor is None:
            raise NotFound("Investor not found.")
        if _investor_exit_block_state(company=company, investor=investor) == "SETTLED":
            raise DomainConflict(
                "Interim schedule actions are unavailable after Investor Exit settlement.",
                code="INVESTOR_EXIT_SETTLED",
            )
        row = InvestorInterimScheduleAction.objects.create(
            tenant=company,
            investor=investor,
            period_month=period_month,
            action_type=action_type,
            note=note,
            deferred_to_date=deferred_to_date,
            actor=locked_actor,
            module_revision=revisions[CompanyModuleCode.INVESTMENT],
        )
        record_event(
            action="investor.interim.schedule.action",
            actor=locked_actor,
            subject=locked_actor,
            company=company,
            resource=row,
            resource_type="invest.interim_sched",
            reason=note,
            metadata={
                "investor_id": str(investor.pk),
                "period_month": period_month.isoformat(),
                "action_type": action_type,
            },
        )
        return DomainMutationResult(
            201,
            {
                "id": str(row.pk),
                "investor_id": str(investor.pk),
                "period_month": row.period_month.isoformat(),
                "action_type": row.action_type,
                "note": row.note,
                "deferred_to_date": row.deferred_to_date.isoformat() if row.deferred_to_date else None,
                "created_at": row.created_at.isoformat(),
                "actor_id": str(row.actor_id),
            },
        )

    return execute_domain_mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        action="investment.interim.manage",
        module_codes=(CompanyModuleCode.INVESTMENT,),
        idempotency_model=InvestmentIdempotencyRecord,
        operation=operation,
    )


def reverse_interim_payment(
    *, actor, company_id, investor_id, payment_id, branch_id, account_id,
    reason, key, path, effective_at=None,
):
    reason = (reason or "").strip()
    if len(reason) < 3:
        raise ValidationError({"reason": "A reversal reason is required."})
    when = _date_value(effective_at) if effective_at else timezone.now()
    body = {
        "investor_id": str(investor_id),
        "payment_id": str(payment_id),
        "branch_id": str(branch_id),
        "account_id": str(account_id),
        "effective_at": effective_at.isoformat() if effective_at else None,
        "reason": reason,
    }

    def operation(company, branch, revisions, locked_actor):
        from apps.common.business_scope import business_scope

        scope = business_scope(actor=locked_actor, company=company)
        investor = Investor.objects.select_for_update().filter(
            tenant=company, pk=investor_id, is_active=True
        ).first()
        if investor is None:
            raise NotFound("Investor not found.")
        _assert_investor_not_in_exit(
            company=company,
            investor=investor,
            message_open="Interim payment reversals are blocked while Investor Exit is open.",
            message_settled="Interim payment reversals are unavailable after Investor Exit settlement.",
        )
        payment = InvestorInterimPayment.objects.select_for_update().filter(
            tenant=company, investor=investor, pk=payment_id,
        ).first()
        if payment is None:
            raise NotFound("Interim payment not found.")
        if hasattr(payment, "reversal"):
            raise DomainConflict(
                "This Monthly Interim payment has already been reversed.",
                code="INTERIM_PAYMENT_ALREADY_REVERSED",
            )
        account = AccountingAccount.objects.filter(
            tenant=company, pk=account_id, is_active=True,
        ).first()
        if account is None:
            raise NotFound("Cash/Bank account not found.")
        event, _movement, _event_data = record_investor_interim_payment_reversal(
            tenant=company,
            payment=payment,
            branch=branch,
            account=account,
            amount=payment.amount,
            effective_at=when,
            reason=reason,
            actor=locked_actor,
            accounting_revision=revisions[CompanyModuleCode.ACCOUNTING],
        )
        reversal = InvestorInterimPaymentReversal.objects.create(
            tenant=company,
            investor=investor,
            payment=payment,
            branch=branch,
            account=account,
            accounting_event=event,
            amount=payment.amount,
            effective_at=when,
            reason=reason,
            actor=locked_actor,
            investment_module_revision=revisions[CompanyModuleCode.INVESTMENT],
            accounting_module_revision=revisions[CompanyModuleCode.ACCOUNTING],
        )
        record_event(
            action="investment.interim.payment.reverse",
            actor=locked_actor,
            subject=locked_actor,
            company=company,
            branch=branch,
            resource=reversal,
            resource_type="invest.interim_rev",
            reason=reason,
            metadata={
                "reversal_id": str(reversal.pk),
                "payment_id": str(payment.pk),
                "investor_id": str(investor.pk),
                "branch_id": str(branch.pk),
                "account_id": str(account.pk),
                "amount": format(reversal.amount, ".2f"),
                "period_month": payment.period_month.isoformat(),
                "accounting_event_id": str(event.pk),
            },
        )
        return DomainMutationResult(
            201,
            {
                "reversal_id": str(reversal.pk),
                "payment_id": str(payment.pk),
                "investor_id": str(investor.pk),
                "branch_id": str(branch.pk),
                "account_id": str(account.pk),
                "amount": format(reversal.amount, ".2f"),
                "period_month": payment.period_month.isoformat(),
                "effective_at": reversal.effective_at.isoformat(),
                "reason": reversal.reason,
                "accounting_event_id": str(event.pk),
            },
        )

    return execute_domain_mutation(
        actor=actor,
        company_id=company_id,
        branch_id=branch_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        action="investment.interim.manage",
        module_codes=(CompanyModuleCode.INVESTMENT, CompanyModuleCode.ACCOUNTING),
        idempotency_model=InvestmentIdempotencyRecord,
        operation=operation,
    )


def list_profit_period_reconciliations(*, actor, company_id, investor_id):
    company, _, _ = read_scope(
        actor=actor, company_id=company_id, action="investment.profit.calendar.read",
    )
    investor = Investor.objects.filter(tenant=company, pk=investor_id, is_active=True).first()
    if investor is None:
        raise NotFound("Investor not found.")
    return InvestorProfitPeriodReconciliation.objects.filter(
        tenant=company, investor=investor,
    ).order_by("-confirmed_at", "-version", "-id")


def list_profit_positions(*, actor, company_id, investor_id):
    from apps.investment.models import InvestorProfitPeriodPosition
    from apps.investment.period_positions import (
        compute_exit_overpayment_settled_by_period,
        position_data,
    )

    company, _, _ = read_scope(
        actor=actor, company_id=company_id, action="investment.profit.calendar.read",
    )
    investor = Investor.objects.filter(tenant=company, pk=investor_id, is_active=True).first()
    if investor is None:
        raise NotFound("Investor not found.")
    positions = list(
        InvestorProfitPeriodPosition.objects.filter(
            tenant=company, reconciliation__investor=investor,
        ).select_related("reconciliation").order_by("-created_at", "-id")
    )
    projection = _compute_investor_profit_period_projection(
        company=company, investor=investor, actor=actor,
    )
    live_by_period = {
        (date.fromisoformat(row["period_start"]), date.fromisoformat(row["period_end"])): row
        for row in projection["periods"]
    }
    exit_overpayment_settled_by_period = compute_exit_overpayment_settled_by_period(
        tenant_id=company.pk, investor_id=investor.pk,
    )
    latest_by_period = {}
    for pos in positions:
        key = (pos.reconciliation.period_start, pos.reconciliation.period_end)
        if key not in latest_by_period or pos.reconciliation.version > latest_by_period[key]:
            latest_by_period[key] = pos.reconciliation.version
    result = []
    for pos in positions:
        key = (pos.reconciliation.period_start, pos.reconciliation.period_end)
        live_period = live_by_period.get(key)
        is_current = bool(
            not projection["unassigned_result_count"]
            and pos.reconciliation.version == latest_by_period[key]
            and live_period is not None
            and live_period.get("reconciliation_status") == "RECONCILED"
            and live_period.get("source_version") == pos.reconciliation.source_version
            and live_period.get("reconciliation_id") == str(pos.reconciliation_id)
        )
        pkey_iso = (key[0].isoformat(), key[1].isoformat())
        result.append(
            position_data(
                pos,
                is_current=is_current,
                exit_overpayment_settled=exit_overpayment_settled_by_period.get(pkey_iso, Decimal("0.00")),
            )
        )
    return result


def list_profit_future_adjustments(*, actor, company_id, investor_id):
    from apps.investment.models import InvestorProfitFutureAdjustment

    company, _, _ = read_scope(
        actor=actor, company_id=company_id, action="investment.profit.calendar.read",
    )
    investor = Investor.objects.filter(tenant=company, pk=investor_id, is_active=True).first()
    if investor is None:
        raise NotFound("Investor not found.")
    rows = InvestorProfitFutureAdjustment.objects.filter(
        tenant=company, recoverable_position__reconciliation__investor=investor,
    ).select_related(
        "recoverable_position__reconciliation",
        "profit_position__reconciliation",
        "profit_result",
    ).order_by("-created_at", "-id")
    return [
        {
            "id": str(row.pk),
            "recoverable_position_id": str(row.recoverable_position_id),
            "profit_position_id": str(row.profit_position_id),
            "profit_result_id": str(row.profit_result_id),
            "amount": format(row.amount, ".2f"),
            "reason": row.reason,
            "actor_id": str(row.actor_id),
            "created_at": row.created_at.isoformat(),
        }
        for row in rows
    ]


def list_profit_recovery_receipts(*, actor, company_id, investor_id):
    from apps.investment.models import InvestorProfitRecoveryReceipt

    company, scope, _ = read_scope(
        actor=actor, company_id=company_id, action="investment.profit.calendar.read",
    )
    investor = Investor.objects.filter(tenant=company, pk=investor_id, is_active=True).first()
    if investor is None:
        raise NotFound("Investor not found.")
    qs = InvestorProfitRecoveryReceipt.objects.filter(
        tenant=company, position__reconciliation__investor=investor,
    ).select_related("branch", "account")
    qs = _filter_branch_records(qs, scope=scope, branch_id=None)
    return [
        {
            "id": str(row.pk),
            "position_id": str(row.position_id),
            "branch_id": str(row.branch_id),
            "branch_name": row.branch.name,
            "account_id": str(row.account_id),
            "account_name": row.account.label,
            "amount": format(row.amount, ".2f"),
            "effective_at": row.effective_at.isoformat(),
            "reason": row.reason,
            "actor_id": str(row.actor_id),
            "created_at": row.created_at.isoformat(),
        }
        for row in qs.order_by("-effective_at", "-id")
    ]
