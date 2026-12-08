"""Company-wide Exit review from authoritative financial sources."""
import hashlib
import json
from datetime import datetime
from decimal import Decimal, localcontext

from apps.investment.finance import exact_money_difference

from django.core.exceptions import PermissionDenied
from django.db.models import Q, Sum
from django.utils import timezone
from rest_framework.exceptions import NotFound


def exit_settlement_position(*, actor, company_id, investor_id, exit_request_id):
    from apps.investment.models import Investor, InvestorExitRequest, InvestorProfitLossOffset, InvestorExitLossApplication
    from apps.investment.fund_position import investor_fund_position, FundPositionReviewRequired
    from apps.investment.services import list_investor_profit_period_projection, read_scope
    from apps.investment.portal import _exit_request_data
    from apps.vehicles.models import VehiclePurchase
    from apps.vehicles.services import (
        _effective_expense_investor_ids_qs,
        _purchase_effective_state,
        get_vehicle_financial_position,
    )

    company, _scope, _branch = read_scope(actor=actor, company_id=company_id,
                                         action="investment.exit.settlement.read")
    investor = Investor.objects.filter(tenant=company, pk=investor_id).first()
    request = InvestorExitRequest.objects.filter(
        tenant=company, investor=investor, pk=exit_request_id,
    ).first() if investor else None
    if request is None:
        raise NotFound("Investor Exit request not found.")
    blockers = []
    if request.status != InvestorExitRequest.Status.REQUESTED:
        blockers.append("EXIT_REQUEST_NOT_ACTIVE")
    deadline = _exit_request_data(request)["notice_deadline"]
    if timezone.now() < datetime.fromisoformat(deadline):
        blockers.append("EXIT_NOTICE_NOT_EXPIRED")
    fund = None
    try:
        fund = investor_fund_position(company=company, investor=investor)
        if fund.principal_refund_due:
            blockers.append("BUYER_PRINCIPAL_REFUND_OPEN")
    except FundPositionReviewRequired:
        blockers.append("FUND_SOURCE_REVIEW_REQUIRED")
    vehicles, confirmed_losses, residual_loss = [], [], Decimal("0")
    offsets = {
        row["loss_result_id"]: row["total"] for row in InvestorProfitLossOffset.objects.filter(
            tenant=company, investor=investor,
        ).values("loss_result_id").annotate(total=Sum("amount"))
    }
    applied_losses = {
        row["loss_result_id"]: row["total"] for row in InvestorExitLossApplication.objects.filter(
            tenant=company,
        ).values("loss_result_id").annotate(total=Sum("amount"))
    }
    expense_vehicle_ids = set(
        VehiclePurchase.objects.filter(
            tenant=company,
            vehicle__direct_expenses__pk__in=_effective_expense_investor_ids_qs(investor.pk),
        ).values_list("vehicle_id", flat=True)
    )
    purchases = VehiclePurchase.objects.filter(tenant=company).filter(
        Q(investor=investor)
        | Q(corrections__has_investor_override=True, corrections__investor=investor)
        | Q(vehicle__direct_expenses__pk__in=_effective_expense_investor_ids_qs(investor.pk)),
    ).distinct().select_related("vehicle").prefetch_related("corrections", "corrections__investor")
    for purchase in purchases:
        effective_investor_id = _purchase_effective_state(purchase)["investor_id"]
        if effective_investor_id != investor.pk and purchase.vehicle_id not in expense_vehicle_ids:
            continue
        position = get_vehicle_financial_position(actor=actor, company_id=company.pk, vehicle_id=purchase.vehicle_id)
        if effective_investor_id != investor.pk:
            blockers.append("VEHICLE_INVESTOR_ATTRIBUTION_REVIEW_REQUIRED")
        confirmed = position.get("confirmed_result")
        if not position["sale_id"]:
            blockers.append("OPEN_FUNDED_VEHICLE")
        elif Decimal(position["buyer_receivable"] or "0") or Decimal(position["buyer_refund_payable"] or "0"):
            blockers.append("BUYER_BALANCE_OPEN")
        if not confirmed or not confirmed["is_current"]:
            blockers.append("VEHICLE_RESULT_REVIEW_REQUIRED")
        else:
            current_result_id = confirmed["id"]
            stale_loss_settlement = (
                InvestorProfitLossOffset.objects.filter(
                    tenant=company, loss_result__sale_id=position["sale_id"],
                ).exclude(loss_result_id=current_result_id).exists()
                or InvestorExitLossApplication.objects.filter(
                    tenant=company, loss_result__sale_id=position["sale_id"],
                ).exclude(loss_result_id=current_result_id).exists()
            )
            if stale_loss_settlement:
                blockers.append("VEHICLE_RESULT_REVIEW_REQUIRED")
        if confirmed and confirmed["is_current"] and confirmed["result_kind"] == "LOSS":
            from uuid import UUID
            result_id = UUID(confirmed["id"])
            outstanding_loss = max(
                Decimal("0.00"),
                exact_money_difference(
                    abs(Decimal(confirmed["investor_share_amount"])),
                    offsets.get(result_id, Decimal("0.00")),
                    applied_losses.get(result_id, Decimal("0.00")),
                ),
            )
            with localcontext() as context:
                context.prec = 80
                residual_loss += outstanding_loss
            if outstanding_loss:
                confirmed_losses.append({"loss_result_id": str(result_id), "vehicle_id": str(purchase.vehicle_id),
                                         "label": purchase.vehicle.registration,
                                         "amount": format(outstanding_loss, ".2f")})
        elif confirmed and confirmed["is_current"] and Decimal(position["investor_fund_cost"]) > 0 and not position["capital_recovery"]["is_complete"]:
            blockers.append("VEHICLE_CAPITAL_RECOVERY_REQUIRED")
        vehicles.append({"vehicle_id": str(purchase.vehicle_id), "label": purchase.vehicle.registration,
                         "source_version": position["source_version"], "status": position["status"]})
    from apps.investment.models import (
        InvestorExitOverpaymentDisposition,
        InvestorExitSettlementClosure,
        InvestorFundCreditCorrection,
        InvestorProfitPeriodPosition,
    )
    periods = list_investor_profit_period_projection(actor=actor, company_id=company.pk, investor_id=investor.pk)
    obligations = []
    if periods["unassigned_result_count"]:
        blockers.append("PERIOD_SOURCE_REVIEW_REQUIRED")
    has_credit_correction = InvestorFundCreditCorrection.objects.filter(
        tenant=company,
    ).filter(Q(from_investor=investor) | Q(to_investor=investor)).exists()
    position_objs = {
        str(pos.pk): pos
        for pos in InvestorProfitPeriodPosition.objects.filter(
            tenant=company, reconciliation__investor=investor,
        ).select_related("reconciliation")
    }
    disposition_rows = list(
        InvestorExitOverpaymentDisposition.objects.filter(
            tenant=company, exit_request=request,
        ).prefetch_related(
            "repayments__corrections",
            "repayments__branch",
            "repayments__account",
            "excess_choices",
            "refunds__branch",
            "refunds__account",
        ).order_by("created_at", "id")
    )
    dispositions_by_position = {str(row.position_id): row for row in disposition_rows}
    for period in periods["periods"]:
        confirmed = period["confirmed_position"]
        if not confirmed or not confirmed["is_current"]:
            blockers.append("PERIOD_POSITION_CONFIRMATION_REQUIRED")
        else:
            pos_obj = position_objs.get(confirmed["id"])
            eligible_overpayment = bool(
                has_credit_correction
                and pos_obj is not None
                and pos_obj.reconciliation.previous_reconciliation_id is not None
                and confirmed.get("kind") == "RECOVERABLE"
                and Decimal(confirmed.get("amount", "0")) > 0
            )
            disp_obj = dispositions_by_position.get(confirmed["id"])
            obligations.append({
                **confirmed,
                "period_start": period["period_start"],
                "period_end": period["period_end"],
                "eligible_for_overpayment_disposition": eligible_overpayment,
                "overpayment_disposition": _overpayment_disposition_data(disp_obj) if disp_obj else None,
            })
    closure = InvestorExitSettlementClosure.objects.filter(tenant=company, exit_request=request).first()
    result = {
        "investor_id": str(investor.pk), "exit_request_id": str(request.pk), "notice_deadline": deadline,
        "principal_available": format(fund.available, ".2f") if fund else None,
        "residual_confirmed_loss": format(residual_loss, ".2f"), "vehicles": vehicles,
        "confirmed_positions": obligations, "confirmed_losses": confirmed_losses, "blockers": sorted(set(blockers)),
        "settlement_order": ["PRINCIPAL", "RESIDUAL_LOSS", "REMAINING_PROFIT", "CLOSE"],
        "closure_implemented": closure is not None,
        "closure": {
            "closed_at": closure.closed_at.isoformat(),
            "is_early_closure": closure.is_early_closure,
            "reason": closure.reason,
        } if closure else None,
        "overpayment_dispositions": [_overpayment_disposition_data(d) for d in disposition_rows],
        "settlement_status": request.status,
    }
    result["source_version"] = hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest()
    return result


def record_exit_principal_payment(*, actor, company_id, investor_id, exit_request_id,
                                  branch_id, account_id, amount, reference, effective_at,
                                  expected_source_version, reason, key, path):
    """Record a Company-approved partial Exit principal payment from one source Branch."""
    from apps.accounts.audit import record_event
    from apps.accounting.models import AccountingAccount
    from apps.accounting.services import record_capital_movement
    from apps.common.domain_mutations import DomainConflict, DomainMutationResult, execute_domain_mutation
    from apps.investment.models import (
        InvestmentIdempotencyRecord, Investor, InvestorExitRequest, InvestorFundCredit,
        InvestorPrincipalReturn, InvestorPrincipalReturnAllocation,
    )
    from apps.investment.selectors import (
    exclude_reversed_fund_credits,
    with_current_fund_credit_owner,
    with_effective_fund_credit_state,
    with_fund_credit_available,
)
    from apps.investment.services import _available_credit, _return_data
    from apps.tenants.models import Branch, CompanyModuleCode

    amount = Decimal(amount)
    reason, reference = reason.strip(), reference.strip()
    if amount <= 0 or len(reason) < 3 or len(reference) < 3 or effective_at > timezone.now():
        raise DomainConflict("A positive current Exit payment, reference and reason are required.",
                             code="EXIT_PRINCIPAL_PAYMENT_INVALID")
    body = {
        "investor_id": str(investor_id), "exit_request_id": str(exit_request_id),
        "branch_id": str(branch_id), "account_id": str(account_id), "amount": format(amount, ".2f"),
        "reference": reference, "effective_at": effective_at.isoformat(),
        "expected_source_version": expected_source_version, "reason": reason,
    }

    def operation(company, _branch, revisions, locked_actor):
        investor = Investor.objects.select_for_update().filter(
            tenant=company, pk=investor_id, is_active=True,
        ).first()
        if investor is None:
            raise NotFound("Investor not found.")
        exit_request = InvestorExitRequest.objects.select_for_update().filter(
            tenant=company, investor=investor, pk=exit_request_id,
            status=InvestorExitRequest.Status.REQUESTED,
        ).first()
        if exit_request is None:
            raise NotFound("Open Investor Exit request not found.")
        current = exit_settlement_position(
            actor=locked_actor, company_id=company.pk, investor_id=investor.pk,
            exit_request_id=exit_request.pk,
        )
        if current["source_version"] != expected_source_version:
            raise DomainConflict("Exit sources changed. Reload the settlement review.",
                                 code="EXIT_SETTLEMENT_SOURCE_STALE")
        blocking = [item for item in current["blockers"] if item != "EXIT_NOTICE_NOT_EXPIRED"]
        if blocking:
            raise DomainConflict(
                "Resolve current Exit source blockers before principal payment: " + ", ".join(blocking),
                code="EXIT_SETTLEMENT_BLOCKED",
            )
        branch = Branch.objects.filter(tenant=company, pk=branch_id).first()
        account = AccountingAccount.objects.select_for_update().filter(
            tenant=company, pk=account_id, is_active=True,
        ).first()
        if branch is None or account is None:
            raise NotFound("Payment Branch or Cash/Bank account not found.")
        if not branch.is_active:
            raise DomainConflict("Inactive Branch cannot accept new operations.", code="BRANCH_INACTIVE")
        credits = list(with_fund_credit_available(with_effective_fund_credit_state(
            exclude_reversed_fund_credits(
                InvestorFundCredit.objects.select_for_update().filter(tenant=company, branch=branch)
            )
        )).filter(current_investor_id=investor.pk).order_by("effective_effective_at", "id"))
        remaining_by_credit = {}
        with localcontext() as context:
            context.prec = 80
            available_total = Decimal("0.00")
            for credit in credits:
                available = Decimal(_available_credit(credit))
                remaining_by_credit[credit.pk] = available
                available_total += available
        if amount > available_total:
            raise DomainConflict("Exit principal payment exceeds this Branch's unreserved Available Fund.",
                                 code="EXIT_PRINCIPAL_AVAILABLE_INSUFFICIENT")
        principal_return = InvestorPrincipalReturn.objects.create(
            tenant=company, investor=investor, exit_request=exit_request, branch=branch,
            amount=amount, effective_at=effective_at, reference=reference,
            actor=locked_actor, module_revision=exit_request.investment_module_revision,
        )
        with localcontext() as context:
            context.prec = 80
            unallocated = Decimal(amount)
            for credit in credits:
                lot_available = remaining_by_credit[credit.pk]
                allocation_amount = min(lot_available, unallocated)
                if allocation_amount > 0:
                    InvestorPrincipalReturnAllocation.objects.create(
                        tenant=company, principal_return=principal_return, credit=credit,
                        amount=allocation_amount, actor=locked_actor,
                    )
                    unallocated -= allocation_amount
                if unallocated == 0:
                    break
        event, movement, _data = record_capital_movement(
            tenant=company, branch=branch, account_id=account.pk, amount=amount,
            actor=locked_actor, accounting_revision=revisions[CompanyModuleCode.ACCOUNTING],
            event_type="CAPITAL_OUTFLOW", source_record=principal_return,
            description=f"Investor Exit principal return: {investor.name}",
            source_reference=reference, effective_at=effective_at,
        )
        record_event(
            action="investment.exit.settlement.principal", actor=locked_actor,
            subject=locked_actor, company=company, branch=branch, resource=principal_return,
            reason=reason, metadata={
                "investor_id": str(investor.pk), "exit_request_id": str(exit_request.pk),
                "amount": format(amount, ".2f"), "accounting_event_id": str(event.pk),
                "branch_id": str(branch.pk),
            },
        )
        data = _return_data(principal_return)
        data.update({"exit_request_id": str(exit_request.pk), "accounting_event_id": str(event.pk),
                     "movement_id": str(movement.pk)})
        return DomainMutationResult(201, data)

    return execute_domain_mutation(
        actor=actor, company_id=company_id, method="POST", path=path, key=key, body=body,
        action="investment.exit.settlement.principal",
        module_codes=(CompanyModuleCode.ACCOUNTING,),
        idempotency_model=InvestmentIdempotencyRecord, operation=operation,
    )


def record_exit_loss_application(*, actor, company_id, investor_id, exit_request_id,
                                 loss_result_id, branch_id, account_id, source, amount,
                                 effective_at, expected_source_version, reason, key, path):
    """Apply one confirmed Investor Loss from Available Fund or actual receipt."""
    from apps.accounts.audit import record_event
    from apps.accounts.policy import require_action
    from apps.accounting.models import AccountingAccount
    from apps.common.domain_mutations import DomainConflict, DomainMutationResult, execute_domain_mutation
    from apps.investment.models import (
        InvestmentIdempotencyRecord, Investor, InvestorExitRequest, InvestorExitLossApplication,
        InvestorExitLossAllocation, InvestorFundCredit, VehicleResultConfirmation,
    )
    from apps.investment.selectors import (
    exclude_reversed_fund_credits,
    with_current_fund_credit_owner,
    with_effective_fund_credit_state,
    with_fund_credit_available,
)
    from apps.investment.services import _available_credit
    from apps.tenants.models import Branch, CompanyModuleCode

    amount, reason = Decimal(amount), reason.strip()
    if amount <= 0 or effective_at > timezone.now() or len(reason) < 3:
        raise DomainConflict("Enter a positive current Loss application and reason.", code="EXIT_LOSS_APPLICATION_INVALID")
    body = {"investor_id": str(investor_id), "exit_request_id": str(exit_request_id),
            "loss_result_id": str(loss_result_id), "branch_id": str(branch_id), "account_id": str(account_id) if account_id else None,
            "source": source, "amount": format(amount, ".2f"), "effective_at": effective_at.isoformat(),
            "expected_source_version": expected_source_version, "reason": reason}

    def operation(company, _branch, revisions, locked_actor):
        investor = Investor.objects.select_for_update().filter(tenant=company, pk=investor_id, is_active=True).first()
        if investor is None:
            raise NotFound("Investor not found.")
        exit_request = InvestorExitRequest.objects.select_for_update().filter(
            tenant=company, pk=exit_request_id, investor=investor, status=InvestorExitRequest.Status.REQUESTED,
        ).first()
        if exit_request is None:
            raise NotFound("Open Investor Exit request not found.")
        current = exit_settlement_position(actor=locked_actor, company_id=company.pk,
                                           investor_id=investor.pk, exit_request_id=exit_request.pk)
        if current["source_version"] != expected_source_version:
            raise DomainConflict("Exit sources changed. Reload the settlement review.", code="EXIT_SETTLEMENT_SOURCE_STALE")
        blocking = [item for item in current["blockers"] if item != "EXIT_NOTICE_NOT_EXPIRED"]
        if blocking:
            raise DomainConflict("Resolve current Exit source blockers first: " + ", ".join(blocking), code="EXIT_SETTLEMENT_BLOCKED")
        loss_item = next((item for item in current["confirmed_losses"] if item["loss_result_id"] == str(loss_result_id)), None)
        if loss_item is None or amount > Decimal(loss_item["amount"]):
            raise DomainConflict("Loss application exceeds the current confirmed outstanding Loss.", code="EXIT_LOSS_EXCEEDS_BALANCE")
        result = VehicleResultConfirmation.objects.select_for_update().filter(
            tenant=company, investor=investor, pk=loss_result_id, result_kind=VehicleResultConfirmation.ResultKind.LOSS,
        ).first()
        if result is None:
            raise DomainConflict("The confirmed Vehicle Loss is no longer current.", code="EXIT_LOSS_SOURCE_STALE")
        branch = Branch.objects.filter(tenant=company, pk=branch_id).first()
        account = AccountingAccount.objects.select_for_update().filter(tenant=company, pk=account_id, is_active=True).first() if account_id else None
        if branch is None or (source == InvestorExitLossApplication.Source.DIRECT_RECEIPT and account is None):
            raise NotFound("Payment Branch or Cash/Bank account not found.")
        if not branch.is_active:
            raise DomainConflict("Inactive Branch cannot accept new operations.", code="BRANCH_INACTIVE")
        if source == InvestorExitLossApplication.Source.DIRECT_RECEIPT:
            from apps.investment.fund_position import FundPositionReviewRequired, investor_fund_position
            try:
                fund = investor_fund_position(company=company, investor=investor)
            except FundPositionReviewRequired as exc:
                raise DomainConflict(str(exc), code="EXIT_LOSS_FUND_REVIEW_REQUIRED") from exc
            if fund.available > 0:
                raise DomainConflict(
                    "Use the Investor's eligible Available Fund before a direct Exit Loss receipt.",
                    code="EXIT_LOSS_FUND_FIRST_REQUIRED",
                )
            require_action(locked_actor, "accounting.receipt.create", company=company, branch=branch)
        application = InvestorExitLossApplication.objects.create(
            tenant=company, exit_request=exit_request, loss_result=result, branch=branch, account=account,
            source=source, amount=amount, effective_at=effective_at, reason=reason, actor=locked_actor,
            investment_revision=exit_request.investment_module_revision,
            accounting_revision=revisions[CompanyModuleCode.ACCOUNTING],
        )
        if source == InvestorExitLossApplication.Source.AVAILABLE_FUND:
            credits = list(with_fund_credit_available(with_effective_fund_credit_state(
                exclude_reversed_fund_credits(
                    InvestorFundCredit.objects.select_for_update().filter(tenant=company)
                )
            )).filter(current_investor_id=investor.pk).order_by("effective_effective_at", "id"))
            with localcontext() as context:
                context.prec = 80
                available_total = sum((Decimal(_available_credit(credit)) for credit in credits), Decimal("0.00"))
                if Decimal(amount) > available_total:
                    raise DomainConflict("Loss application exceeds this Investor's unreserved Available Fund.", code="EXIT_LOSS_FUND_INSUFFICIENT")
                left = Decimal(amount)
                for credit in credits:
                    take = min(left, Decimal(_available_credit(credit)))
                    if take > 0:
                        InvestorExitLossAllocation.objects.create(tenant=company, application=application,
                                                                  credit=credit, amount=take, actor=locked_actor)
                        left -= take
                    if left == 0:
                        break
        else:
            from apps.accounting.services import record_investor_exit_loss_recovery
            event, movement = record_investor_exit_loss_recovery(
                tenant=company, application=application, actor=locked_actor,
                accounting_revision=revisions[CompanyModuleCode.ACCOUNTING],
            )
        record_event(action="investment.exit.settlement.loss", actor=locked_actor, subject=locked_actor,
                     company=company, branch=branch, resource=application, reason=reason,
                     metadata={"investor_id": str(investor.pk), "exit_request_id": str(exit_request.pk),
                               "loss_result_id": str(result.pk), "source": source, "amount": format(amount, ".2f"),
                               "accounting_event_id": str(event.pk) if source == InvestorExitLossApplication.Source.DIRECT_RECEIPT else None})
        return DomainMutationResult(201, {"id": str(application.pk), "exit_request_id": str(exit_request.pk),
                                          "loss_result_id": str(result.pk), "source": source,
                                          "amount": format(amount, ".2f"),
                                          "accounting_event_id": str(event.pk) if source == InvestorExitLossApplication.Source.DIRECT_RECEIPT else None,
                                          "allocations": [{"credit_id": str(row.credit_id), "amount": format(row.amount, ".2f")}
                                                          for row in application.allocations.all()]})

    return execute_domain_mutation(actor=actor, company_id=company_id, method="POST", path=path, key=key,
                                   body=body, action="investment.exit.settlement.loss",
                                   module_codes=(CompanyModuleCode.ACCOUNTING,),
                                   idempotency_model=InvestmentIdempotencyRecord, operation=operation)


def record_exit_profit_payment(*, actor, company_id, investor_id, exit_request_id,
                               position_id, branch_id, account_id, amount, effective_at,
                               expected_source_version, reason, key, path):
    """Pay a partial current Exit Profit payable through Accounting."""
    from apps.accounts.audit import record_event
    from apps.accounts.policy import require_action
    from apps.accounting.models import AccountingAccount
    from apps.common.domain_mutations import DomainConflict, DomainMutationResult, execute_domain_mutation
    from apps.investment.models import InvestmentIdempotencyRecord, Investor, InvestorExitRequest, InvestorExitProfitPayment, InvestorProfitPeriodPosition
    from apps.investment.services import list_investor_profit_period_projection
    from apps.tenants.models import Branch, CompanyModuleCode

    amount, reason = Decimal(amount), reason.strip()
    if amount <= 0 or effective_at > timezone.now() or len(reason) < 3:
        raise DomainConflict("Enter a positive current Exit Profit payment and reason.", code="EXIT_PROFIT_PAYMENT_INVALID")
    body = {"investor_id": str(investor_id), "exit_request_id": str(exit_request_id), "position_id": str(position_id),
            "branch_id": str(branch_id), "account_id": str(account_id), "amount": format(amount, ".2f"),
            "effective_at": effective_at.isoformat(), "expected_source_version": expected_source_version, "reason": reason}

    def operation(company, _branch, revisions, locked_actor):
        investor = Investor.objects.select_for_update().filter(tenant=company, pk=investor_id, is_active=True).first()
        if investor is None:
            raise NotFound("Investor not found.")
        exit_request = InvestorExitRequest.objects.select_for_update().filter(
            tenant=company, pk=exit_request_id, investor=investor, status=InvestorExitRequest.Status.REQUESTED,
        ).first()
        if exit_request is None:
            raise NotFound("Open Investor Exit request not found.")
        current_exit = exit_settlement_position(actor=locked_actor, company_id=company.pk,
                                                investor_id=investor.pk, exit_request_id=exit_request.pk)
        if current_exit["source_version"] != expected_source_version:
            raise DomainConflict("Exit sources changed. Reload the settlement review.", code="EXIT_SETTLEMENT_SOURCE_STALE")
        blocking = [item for item in current_exit["blockers"] if item != "EXIT_NOTICE_NOT_EXPIRED"]
        if blocking:
            raise DomainConflict("Resolve current Exit source blockers first: " + ", ".join(blocking), code="EXIT_SETTLEMENT_BLOCKED")
        if Decimal(current_exit["principal_available"] or "0") != 0 or Decimal(current_exit["residual_confirmed_loss"]) != 0:
            raise DomainConflict(
                "Settle returnable Principal and confirmed residual Loss before Exit Profit.",
                code="EXIT_PROFIT_SETTLEMENT_ORDER_REQUIRED",
            )
        projection = list_investor_profit_period_projection(actor=locked_actor, company_id=company.pk, investor_id=investor.pk)
        position_data_current = next((row["confirmed_position"] for row in projection["periods"]
                                      if row["confirmed_position"] and row["confirmed_position"]["id"] == str(position_id)), None)
        if (not position_data_current or not position_data_current["is_current"] or position_data_current["kind"] != "PAYABLE"
            or amount > Decimal(position_data_current["amount"])):
            raise DomainConflict("Payment exceeds the current confirmed Exit Profit payable.", code="EXIT_PROFIT_EXCEEDS_BALANCE")
        position = InvestorProfitPeriodPosition.objects.select_for_update(of=("self",)).filter(
            tenant=company, pk=position_id, reconciliation__investor=investor,
        ).select_related("reconciliation").first()
        branch = Branch.objects.filter(tenant=company, pk=branch_id).first()
        account = AccountingAccount.objects.select_for_update().filter(tenant=company, pk=account_id, is_active=True).first()
        if position is None or branch is None or account is None:
            raise NotFound("Confirmed Profit position, Branch or Cash/Bank account not found.")
        if not branch.is_active:
            raise DomainConflict("Inactive Branch cannot accept new operations.", code="BRANCH_INACTIVE")
        require_action(locked_actor, "accounting.payment.create", company=company, branch=branch)
        payment = InvestorExitProfitPayment.objects.create(
            tenant=company, exit_request=exit_request, position=position, branch=branch, account=account,
            amount=amount, effective_at=effective_at, reason=reason, actor=locked_actor,
            investment_revision=exit_request.investment_module_revision,
            accounting_revision=revisions[CompanyModuleCode.ACCOUNTING],
        )
        from apps.accounting.services import record_investor_exit_profit_payment
        event, movement = record_investor_exit_profit_payment(
            tenant=company, payment=payment, actor=locked_actor,
            accounting_revision=revisions[CompanyModuleCode.ACCOUNTING],
        )
        record_event(action="investment.exit.settlement.profit", actor=locked_actor, subject=locked_actor,
                     company=company, branch=branch, resource=payment, reason=reason,
                     metadata={"investor_id": str(investor.pk), "exit_request_id": str(exit_request.pk),
                               "reconciliation_id": str(position.reconciliation_id), "amount": format(amount, ".2f"),
                               "accounting_event_id": str(event.pk), "branch_id": str(branch.pk)})
        return DomainMutationResult(201, {"id": str(payment.pk), "exit_request_id": str(exit_request.pk),
                                          "position_id": str(position.pk), "amount": format(amount, ".2f"),
                                          "accounting_event_id": str(event.pk), "movement_id": str(movement.pk)})

    return execute_domain_mutation(actor=actor, company_id=company_id, method="POST", path=path, key=key,
                                   body=body, action="investment.exit.settlement.profit",
                                   module_codes=(CompanyModuleCode.ACCOUNTING,),
                                   idempotency_model=InvestmentIdempotencyRecord, operation=operation)


def _overpayment_disposition_data(disposition):
    repayments = []
    with localcontext() as context:
        context.prec = 80
        total_repaid = Decimal("0.00")
        for row in disposition.repayments.all():
            corrections = sorted(row.corrections.all(), key=lambda c: c.version)
            latest = corrections[-1] if corrections else None
            effective_amount = Decimal(latest.applied_amount) if latest else Decimal(row.amount)
            effective_note = latest.note if latest else row.note
            total_repaid += effective_amount
            repayments.append({
                "id": str(row.pk),
                "branch_id": str(row.branch_id),
                "branch_name": row.branch.name if row.branch_id else None,
                "account_id": str(row.account_id),
                "account_label": row.account.label if row.account_id else None,
                "accounting_event_id": str(row.accounting_event_id),
                "receipt_amount": format(row.amount, ".2f"),
                "applied_amount": format(effective_amount, ".2f"),
                "note": effective_note,
                "effective_at": row.effective_at.isoformat(),
                "created_at": row.created_at.isoformat(),
                "has_corrections": bool(corrections),
                "correction_history": [
                    {
                        "id": str(corr.pk),
                        "version": corr.version,
                        "applied_amount": format(corr.applied_amount, ".2f"),
                        "note": corr.note,
                        "reason": corr.reason,
                        "created_at": corr.created_at.isoformat(),
                    }
                    for corr in corrections
                ],
            })
        if disposition.disposition == disposition.Disposition.WAIVE:
            remaining_open = Decimal("0.00")
            excess_amount = total_repaid
        else:
            remaining_open = max(Decimal("0.00"), Decimal(disposition.original_amount) - total_repaid)
            excess_amount = max(Decimal("0.00"), total_repaid - Decimal(disposition.original_amount))
        excess_choices = sorted(disposition.excess_choices.all(), key=lambda c: c.version)
        latest_excess = excess_choices[-1] if excess_choices else None
        refunds = []
        total_refunded = Decimal("0.00")
        for ref in disposition.refunds.all():
            total_refunded += Decimal(ref.amount)
            refunds.append({
                "id": str(ref.pk),
                "branch_id": str(ref.branch_id),
                "branch_name": ref.branch.name if ref.branch_id else None,
                "account_id": str(ref.account_id),
                "account_label": ref.account.label if ref.account_id else None,
                "accounting_event_id": str(ref.accounting_event_id),
                "amount": format(ref.amount, ".2f"),
                "effective_at": ref.effective_at.isoformat(),
                "reason": ref.reason,
                "created_at": ref.created_at.isoformat(),
            })
        due_back_remaining = max(Decimal("0.00"), excess_amount - total_refunded)
    return {
        "id": str(disposition.pk),
        "exit_request_id": str(disposition.exit_request_id),
        "position_id": str(disposition.position_id),
        "branch_id": str(disposition.branch_id) if disposition.branch_id else None,
        "disposition": disposition.disposition,
        "original_amount": format(disposition.original_amount, ".2f"),
        "total_repaid": format(total_repaid, ".2f"),
        "remaining_open_amount": format(remaining_open, ".2f"),
        "excess_amount": format(excess_amount, ".2f"),
        "excess_choice": latest_excess.choice if latest_excess else None,
        "excess_choice_reason": latest_excess.reason if latest_excess else None,
        "total_refunded": format(total_refunded, ".2f"),
        "excess_due_back_remaining": format(due_back_remaining, ".2f"),
        "reason": disposition.reason,
        "created_at": disposition.created_at.isoformat(),
        "repayments": repayments,
        "refunds": refunds,
    }


def list_company_exit_requests(*, actor, company_id, status_filter=None):
    """Company-wide Exit queue (active first, newest-first within status group)."""
    from django.db.models import Case, IntegerField, When
    from apps.investment.models import InvestorExitRequest
    from apps.investment.portal import _exit_request_data
    from apps.investment.services import read_scope

    company, _scope, _branch = read_scope(
        actor=actor, company_id=company_id, action="investment.exit.settlement.read",
    )
    qs = InvestorExitRequest.objects.filter(tenant=company).select_related(
        "investor", "settlement_closure",
    ).prefetch_related("notice_extensions", "history")
    if status_filter:
        qs = qs.filter(status=status_filter)
    qs = qs.annotate(
        active_rank=Case(
            When(status__in=(InvestorExitRequest.Status.REQUESTED, InvestorExitRequest.Status.CANCELLATION_PENDING), then=0),
            default=1,
            output_field=IntegerField(),
        )
    ).order_by("active_rank", "-created_at", "-id")
    results = []
    for row in qs:
        data = _exit_request_data(row)
        data["investor_id"] = str(row.investor_id)
        data["investor_name"] = row.investor.name
        closure = getattr(row, "settlement_closure", None)
        data["closure_reason"] = closure.reason if closure else None
        results.append(data)
    return results


def get_exit_settlement_history(*, actor, company_id, investor_id, exit_request_id):
    """Read-only history of Exit principal/loss/profit payments and overpayment lifecycle."""
    from apps.investment.models import (
        Investor,
        InvestorExitLossApplication,
        InvestorExitOverpaymentDisposition,
        InvestorPrincipalReturn,
        InvestorExitProfitPayment,
        InvestorExitRequest,
        InvestorExitSettlementClosure,
    )
    from apps.investment.services import read_scope

    company, _scope, _branch = read_scope(
        actor=actor, company_id=company_id, action="investment.exit.settlement.read",
    )
    investor = Investor.objects.filter(tenant=company, pk=investor_id).first()
    exit_request = InvestorExitRequest.objects.filter(
        tenant=company, investor=investor, pk=exit_request_id,
    ).first() if investor else None
    if exit_request is None:
        raise NotFound("Investor Exit request not found.")
    principal_payments = []
    for p in InvestorPrincipalReturn.objects.filter(
        tenant=company, exit_request=exit_request,
    ).select_related("branch", "accounting_source_link__event").prefetch_related(
        "accounting_source_link__event__movements__account"
    ).order_by("-effective_at", "-id"):
        acct_label = ""
        link = getattr(p, "accounting_source_link", None)
        if link is not None and link.event_id:
            for mv in link.event.movements.all():
                acct_label = mv.account.label
                break
        principal_payments.append({
            "id": str(p.pk),
            "branch_id": str(p.branch_id),
            "branch_name": p.branch.name,
            "account_label": acct_label or p.reference,
            "amount": format(p.amount, ".2f"),
            "reference": p.reference,
            "effective_at": p.effective_at.isoformat(),
            "reason": p.reference,
            "created_at": p.created_at.isoformat(),
        })
    loss_applications = [
        {
            "id": str(l.pk),
            "loss_result_id": str(l.loss_result_id),
            "vehicle_label": l.loss_result.vehicle.registration,
            "branch_id": str(l.branch_id),
            "branch_name": l.branch.name,
            "account_id": str(l.account_id) if l.account_id else None,
            "account_label": l.account.label if l.account_id else None,
            "source": l.source,
            "amount": format(l.amount, ".2f"),
            "effective_at": l.effective_at.isoformat(),
            "reason": l.reason,
            "created_at": l.created_at.isoformat(),
        }
        for l in InvestorExitLossApplication.objects.filter(
            tenant=company, exit_request=exit_request,
        ).select_related("loss_result__vehicle", "branch", "account").order_by("-effective_at", "-id")
    ]
    profit_payments = [
        {
            "id": str(pp.pk),
            "position_id": str(pp.position_id),
            "branch_id": str(pp.branch_id),
            "branch_name": pp.branch.name,
            "account_id": str(pp.account_id),
            "account_label": pp.account.label,
            "amount": format(pp.amount, ".2f"),
            "effective_at": pp.effective_at.isoformat(),
            "reason": pp.reason,
            "created_at": pp.created_at.isoformat(),
        }
        for pp in InvestorExitProfitPayment.objects.filter(
            tenant=company, exit_request=exit_request,
        ).select_related("branch", "account").order_by("-effective_at", "-id")
    ]
    dispositions = [
        _overpayment_disposition_data(d)
        for d in InvestorExitOverpaymentDisposition.objects.filter(
            tenant=company, exit_request=exit_request,
        ).prefetch_related(
            "repayments__corrections",
            "repayments__branch",
            "repayments__account",
            "excess_choices",
            "refunds__branch",
            "refunds__account",
        ).order_by("created_at", "id")
    ]
    closure = InvestorExitSettlementClosure.objects.filter(tenant=company, exit_request=exit_request).first()
    return {
        "exit_request_id": str(exit_request.pk),
        "investor_id": str(investor.pk),
        "settlement_status": exit_request.status,
        "principal_payments": principal_payments,
        "loss_applications": loss_applications,
        "profit_payments": profit_payments,
        "overpayment_dispositions": dispositions,
        "closure": {
            "id": str(closure.pk),
            "closed_at": closure.closed_at.isoformat(),
            "is_early_closure": closure.is_early_closure,
            "reason": closure.reason,
            "source_version": closure.source_version,
        } if closure else None,
    }


def record_exit_overpayment_disposition(*, actor, company_id, investor_id, exit_request_id,
                                        position_id, disposition, reason, key, path, branch_id=None):
    """Q73-Q75: Explicitly KEEP_OPEN or WAIVE an unoffset Fund Credit restatement overpayment at Exit."""
    from apps.accounts.audit import record_event
    from apps.accounts.models import CompanyRoleGrant
    from apps.accounts.policy import is_platform_actor
    from apps.common.domain_mutations import DomainConflict, DomainMutationResult, execute_domain_mutation
    from apps.investment.models import (
        InvestmentIdempotencyRecord,
        Investor,
        InvestorExitOverpaymentDisposition,
        InvestorExitRequest,
        InvestorFundCreditCorrection,
        InvestorProfitPeriodPosition,
        InvestorProfitPeriodReconciliation,
    )
    from apps.investment.period_positions import position_data
    from apps.tenants.models import CompanyModuleCode
    from apps.tenants.selectors import current_interval

    reason = reason.strip()
    body = {
        "investor_id": str(investor_id),
        "exit_request_id": str(exit_request_id),
        "position_id": str(position_id),
        "branch_id": str(branch_id) if branch_id else None,
        "disposition": disposition,
        "reason": reason,
    }
    action = "investment.fund.credit.correct" if branch_id else "investment.exit.settlement.close"

    def operation(company, branch, revisions, locked_actor):
        investor = Investor.objects.select_for_update().filter(tenant=company, pk=investor_id, is_active=True).first()
        exit_request = InvestorExitRequest.objects.select_for_update().filter(
            tenant=company, pk=exit_request_id, investor=investor,
            status=InvestorExitRequest.Status.REQUESTED,
        ).first() if investor else None
        if exit_request is None:
            raise NotFound("Open Investor Exit request not found.")
        has_company_grant = is_platform_actor(locked_actor) or CompanyRoleGrant.objects.filter(
            membership__user=locked_actor,
            membership__tenant=company,
            branch__isnull=True,
            role=CompanyRoleGrant.Role.ACCOUNTANT,
        ).filter(current_interval()).exists()
        if branch is not None and not has_company_grant:
            in_branch = InvestorFundCreditCorrection.objects.filter(
                tenant=company, credit__branch=branch,
            ).filter(Q(from_investor=investor) | Q(to_investor=investor)).exists()
            if not in_branch:
                raise DomainConflict(
                    "Branch Accountant may dispose only overpayments caused at their authorized Branch.",
                    code="EXIT_OVERPAYMENT_BRANCH_SCOPE",
                )
        position_obj = InvestorProfitPeriodPosition.objects.select_for_update().filter(
            tenant=company, pk=position_id, reconciliation__investor=investor,
        ).select_related("reconciliation").first()
        if position_obj is None:
            raise NotFound("Confirmed Investor profit position not found.")
        if InvestorExitOverpaymentDisposition.objects.filter(
            tenant=company, exit_request=exit_request, position=position_obj,
        ).exists():
            raise DomainConflict("Overpayment disposition has already been recorded for this position.", code="EXIT_OVERPAYMENT_ALREADY_DISPOSED")
        rec = position_obj.reconciliation
        newer_rec_exists = InvestorProfitPeriodReconciliation.objects.filter(
            tenant=company,
            investor=investor,
            period_start=rec.period_start,
            period_end=rec.period_end,
            version__gt=rec.version,
        ).exists()
        from apps.investment.services import _compute_investor_profit_period_projection
        projection = _compute_investor_profit_period_projection(
            company=company,
            investor=investor,
            actor=locked_actor,
            authorized_investor_id=investor.pk,
        )
        matching_period = next(
            (
                p for p in projection["periods"]
                if p["period_start"] == rec.period_start.isoformat()
                and p["period_end"] == rec.period_end.isoformat()
            ),
            None,
        )
        source_stale = (
            matching_period is None
            or matching_period["source_version"] != rec.source_version
            or bool(projection["unassigned_result_count"])
        )
        has_credit_correction = InvestorFundCreditCorrection.objects.filter(
            tenant=company,
        ).filter(Q(from_investor=investor) | Q(to_investor=investor)).exists()
        pdata = position_data(position_obj, is_current=not newer_rec_exists and not source_stale)
        if (
            newer_rec_exists
            or source_stale
            or rec.previous_reconciliation_id is None
            or not has_credit_correction
            or pdata.get("kind") != "RECOVERABLE"
            or Decimal(pdata.get("amount", "0")) <= 0
        ):
            raise DomainConflict(
                "Only unoffset recoverable balances caused by Fund Credit ownership restatement can use Exit overpayment disposition.",
                code="EXIT_OVERPAYMENT_INELIGIBLE",
            )
        row = InvestorExitOverpaymentDisposition.objects.create(
            tenant=company,
            exit_request=exit_request,
            position=position_obj,
            branch=branch,
            disposition=disposition,
            original_amount=Decimal(pdata["amount"]),
            reason=reason,
            actor=locked_actor,
            investment_revision=revisions[CompanyModuleCode.INVESTMENT],
            accounting_revision=revisions[CompanyModuleCode.ACCOUNTING],
        )
        record_event(
            action="investment.exit.overpay.disposition",
            actor=locked_actor,
            subject=locked_actor,
            company=company,
            branch=branch,
            resource=row,
            resource_type="investment.exit_overpay_disposition",
            reason=reason,
            metadata={
                "investor_id": str(investor.pk),
                "exit_request_id": str(exit_request.pk),
                "disposition_id": str(row.pk),
                "amount": format(row.original_amount, ".2f"),
            },
        )
        return DomainMutationResult(201, _overpayment_disposition_data(row))

    return execute_domain_mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        action=action,
        branch_id=branch_id,
        module_codes=(CompanyModuleCode.INVESTMENT, CompanyModuleCode.ACCOUNTING),
        idempotency_model=InvestmentIdempotencyRecord,
        operation=operation,
    )


def record_exit_overpayment_repayment(*, actor, company_id, investor_id, exit_request_id,
                                      disposition_id, branch_id, account_id, amount,
                                      effective_at, note, key, path):
    """Q76-Q78: Record an actual post-Exit repayment Cash/Bank Receipt (NOT Company Income)."""
    from apps.accounts.audit import record_event
    from apps.accounting.models import AccountMovement, AccountingAccount, AccountingEvent
    from apps.accounting.services import _event_row
    from apps.common.domain_mutations import DomainConflict, DomainMutationResult, execute_domain_mutation
    from apps.investment.models import (
        InvestmentIdempotencyRecord,
        Investor,
        InvestorExitOverpaymentDisposition,
        InvestorExitOverpaymentRepayment,
        InvestorExitRequest,
    )
    from apps.tenants.models import Branch, CompanyModuleCode

    amount, note = Decimal(amount), note.strip()
    if amount <= 0 or effective_at > timezone.now() or len(note) < 3:
        raise DomainConflict("Enter a positive current overpayment repayment and note.", code="EXIT_OVERPAYMENT_REPAYMENT_INVALID")
    body = {
        "investor_id": str(investor_id),
        "exit_request_id": str(exit_request_id),
        "disposition_id": str(disposition_id),
        "branch_id": str(branch_id),
        "account_id": str(account_id),
        "amount": format(amount, ".2f"),
        "effective_at": effective_at.isoformat(),
        "note": note,
    }

    def operation(company, branch, revisions, locked_actor):
        investor = Investor.objects.select_for_update().filter(tenant=company, pk=investor_id).first()
        exit_request = InvestorExitRequest.objects.select_for_update().filter(
            tenant=company, pk=exit_request_id, investor=investor,
        ).first() if investor else None
        if exit_request is None or exit_request.status not in (
            InvestorExitRequest.Status.REQUESTED,
            InvestorExitRequest.Status.SETTLED,
        ):
            raise NotFound("Exit request not found for post-Exit overpayment repayment.")
        disposition = InvestorExitOverpaymentDisposition.objects.select_for_update().filter(
            tenant=company, pk=disposition_id, exit_request=exit_request,
        ).first()
        if disposition is None:
            raise NotFound("Exit overpayment disposition not found.")
        from apps.accounts.models import CompanyRoleGrant
        from apps.accounts.policy import is_platform_actor
        from apps.tenants.selectors import current_interval
        has_company_grant = is_platform_actor(locked_actor) or CompanyRoleGrant.objects.filter(
            membership__user=locked_actor,
            membership__tenant=company,
            branch__isnull=True,
            role=CompanyRoleGrant.Role.ACCOUNTANT,
        ).filter(current_interval()).exists()
        if not has_company_grant and (disposition.branch_id is None or branch.pk != disposition.branch_id):
            raise DomainConflict(
                "Branch Accountant may only record repayments at the disposition's authorized Branch.",
                code="EXIT_OVERPAYMENT_BRANCH_SCOPE",
            )
        if disposition.disposition != InvestorExitOverpaymentDisposition.Disposition.KEEP_OPEN:
            raise DomainConflict("Waived Exit overpayments do not accept post-Exit repayments.", code="EXIT_OVERPAYMENT_WAIVED")
        account = AccountingAccount.objects.select_for_update().filter(
            tenant=company, pk=account_id, is_active=True,
        ).first()
        if branch is None or account is None:
            raise NotFound("Payment Branch or Cash/Bank account not found.")
        revision = revisions[CompanyModuleCode.ACCOUNTING]
        event = _event_row(
            tenant=company,
            branch=branch,
            event_type=AccountingEvent.EventType.EXIT_OVERPAY_REPAY,
            amount=amount,
            actor=locked_actor,
            revision=revision,
            description=f"Post-Exit overpayment repayment: {note}"[:500],
            source_reference=f"EXIT-OVERPAY-REPAY-{disposition.pk}",
            effective_at=effective_at,
            category=None,
        )
        AccountMovement.objects.create(tenant=company, event=event, account=account, delta=amount)
        repayment = InvestorExitOverpaymentRepayment.objects.create(
            tenant=company,
            disposition=disposition,
            branch=branch,
            account=account,
            amount=amount,
            effective_at=effective_at,
            note=note,
            actor=locked_actor,
            accounting_event=event,
            accounting_revision=revision,
        )
        record_event(
            action="investment.exit.overpay.repayment",
            actor=locked_actor,
            subject=locked_actor,
            company=company,
            branch=branch,
            resource=repayment,
            resource_type="investment.exit_overpay_repayment",
            reason=note,
            metadata={
                "investor_id": str(investor.pk),
                "exit_request_id": str(exit_request.pk),
                "disposition_id": str(disposition.pk),
                "repayment_id": str(repayment.pk),
                "amount": format(amount, ".2f"),
            },
        )
        disposition = InvestorExitOverpaymentDisposition.objects.prefetch_related(
            "repayments__corrections", "repayments__branch", "repayments__account",
            "excess_choices", "refunds__branch", "refunds__account",
        ).get(pk=disposition.pk)
        return DomainMutationResult(201, _overpayment_disposition_data(disposition))

    return execute_domain_mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        action="accounting.receipt.create",
        branch_id=branch_id,
        module_codes=(CompanyModuleCode.ACCOUNTING,),
        idempotency_model=InvestmentIdempotencyRecord,
        operation=operation,
    )


def edit_exit_overpayment_repayment(*, actor, company_id, investor_id, exit_request_id,
                                    repayment_id, applied_amount, note, reason, key, path):
    """Q79: Append audited repayment entry correction; original Cash/Bank receipt stays immutable."""
    from apps.accounts.audit import record_event
    from apps.accounts.policy import require_action
    from apps.common.domain_mutations import DomainConflict, DomainMutationResult, execute_domain_mutation
    from apps.investment.models import (
        InvestmentIdempotencyRecord,
        Investor,
        InvestorExitOverpaymentDisposition,
        InvestorExitOverpaymentRepayment,
        InvestorExitOverpaymentRepaymentCorrection,
        InvestorExitRequest,
    )
    from apps.tenants.models import CompanyModuleCode

    applied_amount = Decimal(applied_amount)
    reason = reason.strip()
    note = (note or "").strip()
    if applied_amount < 0 or len(reason) < 3:
        raise DomainConflict("Enter a non-negative applied amount and reason.", code="EXIT_OVERPAYMENT_EDIT_INVALID")
    body = {
        "investor_id": str(investor_id),
        "exit_request_id": str(exit_request_id),
        "repayment_id": str(repayment_id),
        "applied_amount": format(applied_amount, ".2f"),
        "note": note,
        "reason": reason,
    }

    def operation(company, _branch, revisions, locked_actor):
        investor = Investor.objects.filter(tenant=company, pk=investor_id).first()
        exit_request = InvestorExitRequest.objects.filter(
            tenant=company, pk=exit_request_id, investor=investor,
        ).first() if investor else None
        disposition = InvestorExitOverpaymentDisposition.objects.select_for_update().filter(
            tenant=company, exit_request=exit_request, repayments__pk=repayment_id,
        ).prefetch_related(
            "repayments__corrections",
            "refunds",
        ).first() if exit_request else None
        repayment = InvestorExitOverpaymentRepayment.objects.select_for_update().filter(
            tenant=company, pk=repayment_id, disposition=disposition,
        ).select_related("branch").first() if disposition else None
        if repayment is None:
            raise NotFound("Exit overpayment repayment not found.")
        require_action(locked_actor, "accounting.event.correct", company=company, branch=repayment.branch)
        with localcontext() as context:
            context.prec = 80
            projected_total_repaid = Decimal("0.00")
            for row in disposition.repayments.all():
                if row.pk == repayment.pk:
                    projected_total_repaid += applied_amount
                else:
                    row_corrs = sorted(row.corrections.all(), key=lambda c: c.version)
                    row_latest = row_corrs[-1] if row_corrs else None
                    projected_total_repaid += Decimal(row_latest.applied_amount if row_latest else row.amount)
            if disposition.disposition == InvestorExitOverpaymentDisposition.Disposition.WAIVE:
                new_excess = projected_total_repaid
            else:
                new_excess = max(Decimal("0.00"), projected_total_repaid - Decimal(disposition.original_amount))
            total_refunded = sum((Decimal(ref.amount) for ref in disposition.refunds.all()), Decimal("0.00"))
        if new_excess < total_refunded:
            raise DomainConflict(
                "Cannot reduce applied repayment amount below already refunded excess.",
                code="EXIT_OVERPAYMENT_BELOW_REFUNDED",
            )
        latest = repayment.corrections.order_by("-version").first()
        next_version = (latest.version + 1) if latest else 1
        effective_note = note or (latest.note if latest else repayment.note)
        corr = InvestorExitOverpaymentRepaymentCorrection.objects.create(
            tenant=company,
            repayment=repayment,
            version=next_version,
            applied_amount=applied_amount,
            note=effective_note,
            reason=reason,
            actor=locked_actor,
            accounting_revision=revisions[CompanyModuleCode.ACCOUNTING],
        )
        record_event(
            action="investment.exit.overpay.repay_edit",
            actor=locked_actor,
            subject=locked_actor,
            company=company,
            branch=repayment.branch,
            resource=corr,
            resource_type="investment.exit_overpay_repay_edit",
            reason=reason,
            metadata={
                "investor_id": str(investor.pk),
                "exit_request_id": str(exit_request.pk),
                "disposition_id": str(repayment.disposition_id),
                "repayment_id": str(repayment.pk),
                "amount": format(applied_amount, ".2f"),
            },
        )
        disposition = InvestorExitOverpaymentDisposition.objects.prefetch_related(
            "repayments__corrections", "repayments__branch", "repayments__account",
            "excess_choices", "refunds__branch", "refunds__account",
        ).get(pk=repayment.disposition_id)
        return DomainMutationResult(201, _overpayment_disposition_data(disposition))

    return execute_domain_mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        action="accounting.event.correct",
        branch_id=None,
        module_codes=(CompanyModuleCode.ACCOUNTING,),
        idempotency_model=InvestmentIdempotencyRecord,
        operation=operation,
    )


def record_exit_overpayment_excess_choice(*, actor, company_id, investor_id, exit_request_id,
                                          disposition_id, choice, reason, key, path):
    """Q80: Choose KEEP_DUE_BACK or REFUND for excess overpayment repayment."""
    from apps.accounts.audit import record_event
    from apps.accounts.policy import require_action
    from apps.common.domain_mutations import DomainConflict, DomainMutationResult, execute_domain_mutation
    from apps.investment.models import (
        InvestmentIdempotencyRecord,
        Investor,
        InvestorExitOverpaymentDisposition,
        InvestorExitOverpaymentExcessChoice,
        InvestorExitRequest,
    )
    from apps.tenants.models import CompanyModuleCode

    reason = reason.strip()
    body = {
        "investor_id": str(investor_id),
        "exit_request_id": str(exit_request_id),
        "disposition_id": str(disposition_id),
        "choice": choice,
        "reason": reason,
    }

    def operation(company, _branch, revisions, locked_actor):
        investor = Investor.objects.filter(tenant=company, pk=investor_id).first()
        exit_request = InvestorExitRequest.objects.filter(
            tenant=company, pk=exit_request_id, investor=investor,
        ).first() if investor else None
        disposition = InvestorExitOverpaymentDisposition.objects.select_for_update().filter(
            tenant=company, pk=disposition_id, exit_request=exit_request,
        ).prefetch_related(
            "repayments__corrections", "repayments__branch", "repayments__account",
            "excess_choices", "refunds__branch", "refunds__account",
        ).first() if exit_request else None
        if disposition is None:
            raise NotFound("Exit overpayment disposition not found.")
        if disposition.branch_id:
            require_action(locked_actor, "accounting.payment.create", company=company, branch=disposition.branch)
        else:
            try:
                require_action(locked_actor, "investment.exit.settlement.close", company=company)
            except PermissionDenied as exc:
                raise NotFound("Exit overpayment disposition not found.") from exc
        snapshot = _overpayment_disposition_data(disposition)
        if Decimal(snapshot["excess_amount"]) <= 0:
            raise DomainConflict("No excess repayment exists to configure.", code="EXIT_OVERPAYMENT_NO_EXCESS")
        if choice == InvestorExitOverpaymentExcessChoice.Choice.KEEP_DUE_BACK and Decimal(snapshot["total_refunded"]) > 0:
            raise DomainConflict("Cannot mark excess as due back after refunds have been recorded.", code="EXIT_OVERPAYMENT_ALREADY_REFUNDED")
        latest = disposition.excess_choices.order_by("-version").first()
        next_version = (latest.version + 1) if latest else 1
        row = InvestorExitOverpaymentExcessChoice.objects.create(
            tenant=company,
            disposition=disposition,
            version=next_version,
            choice=choice,
            reason=reason,
            actor=locked_actor,
            accounting_revision=revisions[CompanyModuleCode.ACCOUNTING],
        )
        record_event(
            action="investment.exit.overpay.excess",
            actor=locked_actor,
            subject=locked_actor,
            company=company,
            branch=disposition.branch,
            resource=row,
            resource_type="investment.exit_overpay_excess",
            reason=reason,
            metadata={
                "investor_id": str(investor.pk),
                "exit_request_id": str(exit_request.pk),
                "disposition_id": str(disposition.pk),
                "choice": choice,
            },
        )
        disposition = InvestorExitOverpaymentDisposition.objects.prefetch_related(
            "repayments__corrections", "repayments__branch", "repayments__account",
            "excess_choices", "refunds__branch", "refunds__account",
        ).get(pk=disposition.pk)
        return DomainMutationResult(201, _overpayment_disposition_data(disposition))

    return execute_domain_mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        action="accounting.payment.create",
        branch_id=None,
        module_codes=(CompanyModuleCode.ACCOUNTING,),
        idempotency_model=InvestmentIdempotencyRecord,
        operation=operation,
    )


def record_exit_overpayment_refund(*, actor, company_id, investor_id, exit_request_id,
                                   disposition_id, branch_id, account_id, amount,
                                   effective_at, reason, key, path):
    """Q80-Q81: Record partial/full actual Cash/Bank refund of excess repayment (NOT Company Expense)."""
    from apps.accounts.audit import record_event
    from apps.accounting.models import AccountMovement, AccountingAccount, AccountingEvent
    from apps.accounting.services import _event_row
    from apps.common.domain_mutations import DomainConflict, DomainMutationResult, execute_domain_mutation
    from apps.investment.models import (
        InvestmentIdempotencyRecord,
        Investor,
        InvestorExitOverpaymentDisposition,
        InvestorExitOverpaymentExcessChoice,
        InvestorExitOverpaymentRefund,
        InvestorExitRequest,
    )
    from apps.tenants.models import CompanyModuleCode

    amount, reason = Decimal(amount), reason.strip()
    if amount <= 0 or effective_at > timezone.now() or len(reason) < 3:
        raise DomainConflict("Enter a positive current excess refund and reason.", code="EXIT_OVERPAYMENT_REFUND_INVALID")
    body = {
        "investor_id": str(investor_id),
        "exit_request_id": str(exit_request_id),
        "disposition_id": str(disposition_id),
        "branch_id": str(branch_id),
        "account_id": str(account_id),
        "amount": format(amount, ".2f"),
        "effective_at": effective_at.isoformat(),
        "reason": reason,
    }

    def operation(company, branch, revisions, locked_actor):
        investor = Investor.objects.filter(tenant=company, pk=investor_id).first()
        exit_request = InvestorExitRequest.objects.filter(
            tenant=company, pk=exit_request_id, investor=investor,
        ).first() if investor else None
        disposition = InvestorExitOverpaymentDisposition.objects.select_for_update().filter(
            tenant=company, pk=disposition_id, exit_request=exit_request,
        ).prefetch_related(
            "repayments__corrections", "repayments__branch", "repayments__account",
            "excess_choices", "refunds__branch", "refunds__account",
        ).first() if exit_request else None
        if disposition is None:
            raise NotFound("Exit overpayment disposition not found.")
        from apps.accounts.models import CompanyRoleGrant
        from apps.accounts.policy import is_platform_actor
        from apps.tenants.selectors import current_interval
        has_company_grant = is_platform_actor(locked_actor) or CompanyRoleGrant.objects.filter(
            membership__user=locked_actor,
            membership__tenant=company,
            branch__isnull=True,
            role=CompanyRoleGrant.Role.ACCOUNTANT,
        ).filter(current_interval()).exists()
        if not has_company_grant and (disposition.branch_id is None or branch.pk != disposition.branch_id):
            raise DomainConflict(
                "Branch Accountant may only record excess refunds at the disposition's authorized Branch.",
                code="EXIT_OVERPAYMENT_BRANCH_SCOPE",
            )
        snapshot = _overpayment_disposition_data(disposition)
        if snapshot["excess_choice"] != InvestorExitOverpaymentExcessChoice.Choice.REFUND:
            raise DomainConflict("Select REFUND disposition for excess repayment before recording a refund.", code="EXIT_OVERPAYMENT_REFUND_NOT_SELECTED")
        if amount > Decimal(snapshot["excess_due_back_remaining"]):
            raise DomainConflict("Refund exceeds remaining excess due back to the Investor.", code="EXIT_OVERPAYMENT_REFUND_EXCEEDS_BALANCE")
        account = AccountingAccount.objects.select_for_update().filter(
            tenant=company, pk=account_id, is_active=True,
        ).first()
        if branch is None or account is None:
            raise NotFound("Refund Branch or Cash/Bank account not found.")
        revision = revisions[CompanyModuleCode.ACCOUNTING]
        event = _event_row(
            tenant=company,
            branch=branch,
            event_type=AccountingEvent.EventType.EXIT_OVERPAY_REFUND,
            amount=amount,
            actor=locked_actor,
            revision=revision,
            description=f"Post-Exit excess overpayment refund: {reason}"[:500],
            source_reference=f"EXIT-OVERPAY-REFUND-{disposition.pk}",
            effective_at=effective_at,
            category=None,
        )
        AccountMovement.objects.create(tenant=company, event=event, account=account, delta=Decimal(amount).copy_negate())
        refund = InvestorExitOverpaymentRefund.objects.create(
            tenant=company,
            disposition=disposition,
            branch=branch,
            account=account,
            amount=amount,
            effective_at=effective_at,
            reason=reason,
            actor=locked_actor,
            accounting_event=event,
            accounting_revision=revision,
        )
        record_event(
            action="investment.exit.overpay.refund",
            actor=locked_actor,
            subject=locked_actor,
            company=company,
            branch=branch,
            resource=refund,
            resource_type="investment.exit_overpay_refund",
            reason=reason,
            metadata={
                "investor_id": str(investor.pk),
                "exit_request_id": str(exit_request.pk),
                "disposition_id": str(disposition.pk),
                "amount": format(amount, ".2f"),
            },
        )
        disposition = InvestorExitOverpaymentDisposition.objects.prefetch_related(
            "repayments__corrections", "repayments__branch", "repayments__account",
            "excess_choices", "refunds__branch", "refunds__account",
        ).get(pk=disposition.pk)
        return DomainMutationResult(201, _overpayment_disposition_data(disposition))

    return execute_domain_mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        action="accounting.payment.create",
        branch_id=branch_id,
        module_codes=(CompanyModuleCode.ACCOUNTING,),
        idempotency_model=InvestmentIdempotencyRecord,
        operation=operation,
    )


def close_exit_settlement(*, actor, company_id, investor_id, exit_request_id,
                          expected_source_version, reason, key, path,
                          early_closure=False, overpayment_disposition=None):
    """Close a fully paid Exit; waivers only allowed for eligible Fund Credit restatement overpayments."""
    from apps.accounts.audit import record_event
    from apps.common.domain_mutations import DomainConflict, DomainMutationResult, execute_domain_mutation
    from apps.investment.models import (
        InvestmentIdempotencyRecord,
        Investor,
        InvestorExitOverpaymentDisposition,
        InvestorExitRequest,
        InvestorExitRequestHistory,
        InvestorExitSettlementClosure,
        InvestorProfitPeriodPosition,
    )
    from apps.tenants.models import CompanyModuleCode
    reason = reason.strip()
    body = {
        "investor_id": str(investor_id),
        "exit_request_id": str(exit_request_id),
        "expected_source_version": expected_source_version,
        "reason": reason,
        "early_closure": bool(early_closure),
        "overpayment_disposition": overpayment_disposition,
    }

    def operation(company, _branch, revisions, locked_actor):
        investor = Investor.objects.select_for_update().filter(tenant=company, pk=investor_id, is_active=True).first()
        request = InvestorExitRequest.objects.select_for_update().filter(
            tenant=company, pk=exit_request_id, investor=investor,
            status=InvestorExitRequest.Status.REQUESTED,
        ).first() if investor else None
        if request is None:
            raise NotFound("Open Investor Exit request not found.")
        current = exit_settlement_position(actor=locked_actor, company_id=company.pk,
                                           investor_id=investor.pk, exit_request_id=request.pk)
        if current["source_version"] != expected_source_version:
            raise DomainConflict("Exit sources changed. Reload the settlement review.", code="EXIT_SETTLEMENT_SOURCE_STALE")
        early_flag = bool(early_closure and "EXIT_NOTICE_NOT_EXPIRED" in current["blockers"])
        blocking = [item for item in current["blockers"] if not (early_closure and item == "EXIT_NOTICE_NOT_EXPIRED")]
        if blocking or Decimal(current["principal_available"] or "0") != 0 or Decimal(current["residual_confirmed_loss"]) != 0:
            raise DomainConflict("Clear all confirmed Exit principal, loss and profit balances before closing.", code="EXIT_SETTLEMENT_BLOCKED")
        revision = revisions[CompanyModuleCode.ACCOUNTING]
        inv_revision = revisions[CompanyModuleCode.INVESTMENT]
        pending_overpayment_rows = []
        for row in current["confirmed_positions"]:
            if row.get("kind") in ("BALANCED", None) or Decimal(row.get("amount", "0")) == 0:
                continue
            if row.get("overpayment_disposition") is not None:
                continue
            if overpayment_disposition and row.get("eligible_for_overpayment_disposition"):
                pending_overpayment_rows.append(row)
                continue
            raise DomainConflict("Clear all confirmed Exit principal, loss and profit balances before closing.", code="EXIT_SETTLEMENT_BLOCKED")
        for row in pending_overpayment_rows:
            pos_obj = InvestorProfitPeriodPosition.objects.get(tenant=company, pk=row["id"])
            disp = InvestorExitOverpaymentDisposition.objects.create(
                tenant=company,
                exit_request=request,
                position=pos_obj,
                branch=None,
                disposition=overpayment_disposition,
                original_amount=Decimal(row["amount"]),
                reason=reason,
                actor=locked_actor,
                investment_revision=inv_revision,
                accounting_revision=revision,
            )
            record_event(
                action="investment.exit.overpay.disposition",
                actor=locked_actor,
                subject=locked_actor,
                company=company,
                resource=disp,
                resource_type="investment.exit_overpay_disposition",
                reason=reason,
                metadata={
                    "investor_id": str(investor.pk),
                    "exit_request_id": str(request.pk),
                    "disposition_id": str(disp.pk),
                    "amount": format(disp.original_amount, ".2f"),
                },
            )
        closure = InvestorExitSettlementClosure.objects.create(
            tenant=company, exit_request=request, source_version=expected_source_version,
            reason=reason, actor=locked_actor, accounting_revision=revision,
            is_early_closure=early_flag, closed_at=timezone.now(),
        )
        version = (request.history.order_by("-version").values_list("version", flat=True).first() or 0) + 1
        record_event(action="investment.exit.settlement.close", actor=locked_actor, subject=locked_actor,
                     company=company, resource=request, reason=reason,
                     metadata={"exit_request_id": str(request.pk), "status": "SETTLED",
                               "closure_id": str(closure.pk), "source_version": expected_source_version,
                               "is_early_closure": early_flag})
        previous_status = request.status
        InvestorExitRequest.objects.filter(pk=request.pk).update(
            status=InvestorExitRequest.Status.SETTLED,
            updated_at=timezone.now(),
        )
        request.status = InvestorExitRequest.Status.SETTLED
        InvestorExitRequestHistory.objects.create(
            tenant=company, exit_request=request, version=version,
            action=InvestorExitRequestHistory.Action.SETTLEMENT_CLOSED,
            previous_status=previous_status, new_status=InvestorExitRequest.Status.SETTLED,
            actor=locked_actor, reason=reason,
        )
        return DomainMutationResult(201, {
            "id": str(closure.pk),
            "status": "SETTLED",
            "is_early_closure": early_flag,
            "source_version": expected_source_version,
        })

    return execute_domain_mutation(actor=actor, company_id=company_id, method="POST", path=path, key=key,
        body=body, action="investment.exit.settlement.close",
        module_codes=(CompanyModuleCode.INVESTMENT, CompanyModuleCode.ACCOUNTING),
        idempotency_model=InvestmentIdempotencyRecord, operation=operation)
