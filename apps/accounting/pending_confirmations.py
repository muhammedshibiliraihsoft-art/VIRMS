"""Unified read-only aggregation of pending confirmations and action-required items."""

from decimal import Decimal
from django.db.models import Exists, OuterRef, Q, Sum

from apps.accounts.policy import require_action
from apps.common.business_scope import business_scope
from apps.common.domain_mutations import DomainConflict
from apps.tenants.models import Branch, CompanyModuleCode, CompanyModuleState, Tenant


CATEGORY_LABELS = {
    "FUND_RECONCILIATION": "Fund Reconciliation",
    "REFUND_REVIEW": "Buyer Refund Review",
    "CAPITAL_RECOVERY": "Capital Recovery",
    "RESULT_CONFIRMATION": "Result Confirmation",
    "INVESTOR_EXIT": "Investor Exit",
    "INTERIM_DUE": "Monthly Interim Due",
    "PROFIT_PAYOUT": "Profit Payout",
    "GARAGE_BILLING": "Customer Bill / Unpaid",
}

CATEGORY_ORDER = (
    "FUND_RECONCILIATION",
    "REFUND_REVIEW",
    "CAPITAL_RECOVERY",
    "RESULT_CONFIRMATION",
    "INVESTOR_EXIT",
    "INTERIM_DUE",
    "PROFIT_PAYOUT",
    "GARAGE_BILLING",
)

PRIORITY_RANK = {
    "CRITICAL": 0,
    "HIGH": 1,
    "MEDIUM": 2,
    "LOW": 3,
}


def _money_str(value) -> str:
    return format(Decimal(value or "0.00").quantize(Decimal("0.01")), ".2f")


def _enabled_modules(company) -> set[str]:
    latest_versions = {}
    for row in (
        CompanyModuleState.objects.filter(tenant=company)
        .order_by("module_code", "-version", "-id")
        .values("module_code", "state")
    ):
        if row["module_code"] not in latest_versions:
            latest_versions[row["module_code"]] = row["state"]
    return {
        code for code, state in latest_versions.items()
        if state == CompanyModuleState.State.ENABLED
    }


def _add_item(
    items: list[dict],
    *,
    item_id: str,
    category: str,
    priority: str,
    title: str,
    subtitle: str,
    amount: str | None,
    branch_id: str | None,
    branch_name: str | None,
    target_route: str,
    target_vehicle_id: str | None = None,
    target_investor_id: str | None = None,
    created_at: str | None = None,
) -> None:
    items.append(
        {
            "id": item_id,
            "category": category,
            "category_label": CATEGORY_LABELS[category],
            "priority": priority,
            "title": title,
            "subtitle": subtitle,
            "amount": amount,
            "branch_id": branch_id,
            "branch_name": branch_name,
            "target_route": target_route,
            "target_vehicle_id": target_vehicle_id,
            "target_investor_id": target_investor_id,
            "created_at": created_at,
        }
    )


def get_pending_confirmations(*, actor, company_id, branch_id=None) -> dict:
    """Return all pending confirmations and action-required items across enabled modules."""
    from rest_framework.exceptions import NotFound, PermissionDenied

    company = Tenant.objects.filter(pk=company_id, is_active=True).first()
    if company is None:
        raise NotFound("Company not found.")

    current = require_action(actor, "accounting.report.read", company=company)
    scope = business_scope(actor=current, company=company)
    if branch_id is not None:
        branch_exists = Branch.objects.filter(pk=branch_id, tenant=company).exists()
        if not branch_exists or (not scope.is_company_reader and branch_id not in scope.allowed_branch_ids):
            raise NotFound("Branch not found.")

    enabled = _enabled_modules(company)
    items: list[dict] = []

    def in_branch_scope(row_branch_id) -> bool:
        if branch_id is not None:
            return str(row_branch_id) == str(branch_id)
        if not scope.is_company_reader:
            return row_branch_id in scope.allowed_branch_ids
        return True

    # 1. Fund Credit Reconciliation (CRITICAL)
    if CompanyModuleCode.INVESTMENT in enabled:
        from apps.investment.models import InvestorFundCreditCorrection

        corr_qs = (
            InvestorFundCreditCorrection.objects.select_related(
                "credit", "credit__branch", "from_investor", "to_investor",
            )
            .filter(tenant=company, reconciliation__isnull=True)
            .filter(
                Q(credit__use_allocations__isnull=False)
                | Q(credit__return_allocations__isnull=False)
                | Q(credit__capital_recovery_allocations__isnull=False)
            )
            .distinct()
        )
        if branch_id is not None:
            corr_qs = corr_qs.filter(credit__branch_id=branch_id)
        elif not scope.is_company_reader:
            corr_qs = corr_qs.filter(credit__branch_id__in=scope.allowed_branch_ids)

        for corr in corr_qs:
            _add_item(
                items,
                item_id=f"fund-recon:{corr.pk}",
                category="FUND_RECONCILIATION",
                priority="CRITICAL",
                title=f"{corr.credit.reference} ({corr.to_investor.name})",
                subtitle=f"Investor changed from {corr.from_investor.name} — reconcile fund",
                amount=_money_str(corr.credit.amount),
                branch_id=str(corr.credit.branch_id),
                branch_name=corr.credit.branch.name,
                target_route="Investor Fund",
                target_investor_id=str(corr.to_investor_id),
                created_at=corr.created_at.isoformat(),
            )

    # 2, 3, 4, 7. Active Sales: Refund Review, Capital Recovery, Result Confirmation, Profit Payout
    if CompanyModuleCode.INVESTMENT in enabled and CompanyModuleCode.VEHICLE_MANAGEMENT in enabled:
        from apps.investment.models import (
            InvestorExitRequest,
            VehiclePrincipalRefundReview,
            VehicleResultConfirmation,
        )
        from apps.investment.services import _investor_sale_profit_remaining
        from apps.vehicles.models import VehicleSale
        from apps.vehicles.services import get_vehicle_financial_position

        sales_qs = (
            VehicleSale.objects.select_related("vehicle", "branch")
            .prefetch_related("corrections", "refunds")
            .filter(tenant=company, reversal__isnull=True)
            .order_by("-sold_at", "-id")
        )
        if branch_id is not None:
            sales_qs = sales_qs.filter(branch_id=branch_id)
        elif not scope.is_company_reader:
            sales_qs = sales_qs.filter(branch_id__in=scope.allowed_branch_ids)

        for sale in sales_qs:
            try:
                pos = get_vehicle_financial_position(
                    actor=current,
                    company_id=company.pk,
                    vehicle_id=sale.vehicle_id,
                    skip_branch_read_check=True,
                )
            except (PermissionDenied, DomainConflict, NotFound):
                continue

            investor_fund_cost = Decimal(pos.get("investor_fund_cost") or "0")
            running_capital_cost = Decimal(pos.get("running_capital_cost") or "0")
            if investor_fund_cost <= 0 and running_capital_cost <= 0:
                continue

            reg = sale.vehicle.registration
            model = sale.vehicle.model
            b_id = str(sale.branch_id)
            b_name = sale.branch.name
            v_id = str(sale.vehicle_id)

            buyer_receivable = Decimal(pos.get("buyer_receivable") or "0")
            buyer_refund_payable = Decimal(pos.get("buyer_refund_payable") or "0")
            net_collected = Decimal(pos.get("actual_net_collection") or "0")

            recovery = pos.get("capital_recovery") or {}
            rec_inv = Decimal(recovery.get("investor_principal") or "0")
            rec_rc = Decimal(recovery.get("running_capital") or "0")
            rec_total = rec_inv + rec_rc
            rec_complete = bool(recovery.get("is_complete"))

            # 2. Refund Review (CRITICAL)
            unclassified_refund = sale.refunds.filter(principal_classification__isnull=True).exists()
            missing_principal_review = False
            if running_capital_cost > 0 and buyer_refund_payable > 0:
                latest_corr = sale.corrections.order_by("-version", "-id").first()
                if latest_corr is not None:
                    missing_principal_review = not VehiclePrincipalRefundReview.objects.filter(
                        tenant=company,
                        recovery__sale=sale,
                        recovery__reversal__isnull=True,
                        sale_correction=latest_corr,
                    ).exists()
                else:
                    missing_principal_review = True

            if unclassified_refund or missing_principal_review:
                _add_item(
                    items,
                    item_id=f"refund-review:{sale.pk}",
                    category="REFUND_REVIEW",
                    priority="CRITICAL",
                    title=f"{reg} · {model}",
                    subtitle=(
                        "Buyer refund needs principal classification"
                        if unclassified_refund
                        else "Mixed-funded refund requires Principal Refund Review"
                    ),
                    amount=_money_str(buyer_refund_payable) if buyer_refund_payable > 0 else None,
                    branch_id=b_id,
                    branch_name=b_name,
                    target_route="Sold Vehicles",
                    target_vehicle_id=v_id,
                    created_at=sale.sold_at.isoformat(),
                )

            # 3. Capital Recovery Pending (HIGH)
            has_unrecovered = rec_inv < investor_fund_cost or rec_rc < running_capital_cost
            if investor_fund_cost > 0 and net_collected > rec_total and has_unrecovered:
                recoverable = min(
                    net_collected - rec_total,
                    (investor_fund_cost - rec_inv) + (running_capital_cost - rec_rc),
                )
                if recoverable > 0:
                    _add_item(
                        items,
                        item_id=f"cap-recovery:{sale.pk}",
                        category="CAPITAL_RECOVERY",
                        priority="HIGH",
                        title=f"{reg} · {model}",
                        subtitle="Collected cash pending Capital Recovery confirmation",
                        amount=_money_str(recoverable),
                        branch_id=b_id,
                        branch_name=b_name,
                        target_route="Sold Vehicles",
                        target_vehicle_id=v_id,
                        created_at=sale.sold_at.isoformat(),
                    )

            # 4. Result Confirmation Pending / Stale (HIGH)
            confirmed = pos.get("confirmed_result") or {}
            is_result_current = bool(confirmed.get("is_current"))
            if investor_fund_cost > 0 and buyer_receivable == 0 and buyer_refund_payable == 0 and not is_result_current:
                calc_res = Decimal(pos.get("calculated_result") or "0")
                _add_item(
                    items,
                    item_id=f"result-confirm:{sale.pk}",
                    category="RESULT_CONFIRMATION",
                    priority="HIGH",
                    title=f"{reg} · {model}",
                    subtitle=(
                        "Stale result — re-confirm Profit/Loss"
                        if confirmed
                        else "Fully paid sale — confirm Profit/Loss result"
                    ),
                    amount=_money_str(calc_res),
                    branch_id=b_id,
                    branch_name=b_name,
                    target_route="Sold Vehicles",
                    target_vehicle_id=v_id,
                    created_at=sale.sold_at.isoformat(),
                )

            # 7. Confirmed Investor Profit Unpaid (MEDIUM)
            if (
                is_result_current
                and confirmed.get("result_kind") == VehicleResultConfirmation.ResultKind.PROFIT
                and confirmed.get("id")
                and rec_complete
                and buyer_receivable == 0
                and buyer_refund_payable == 0
            ):
                result_obj = (
                    VehicleResultConfirmation.objects.select_related("investor")
                    .filter(tenant=company, pk=confirmed["id"], investor__isnull=False)
                    .first()
                )
                if result_obj is not None:
                    try:
                        remaining, *_ = _investor_sale_profit_remaining(
                            company=company,
                            investor_id=result_obj.investor_id,
                            result=result_obj,
                            sale=sale,
                        )
                    except (DomainConflict, PermissionDenied):
                        remaining = Decimal("0.00")
                    if remaining > 0:
                        _add_item(
                            items,
                            item_id=f"profit-payout:{result_obj.pk}",
                            category="PROFIT_PAYOUT",
                            priority="MEDIUM",
                            title=f"{reg} · {result_obj.investor.name}",
                            subtitle="Confirmed Investor Profit ready to pay",
                            amount=_money_str(remaining),
                            branch_id=b_id,
                            branch_name=b_name,
                            target_route="Investor Profit & Interim",
                            target_vehicle_id=v_id,
                            target_investor_id=str(result_obj.investor_id),
                            created_at=result_obj.created_at.isoformat(),
                        )

        # 5. Investor Exit Requests (HIGH)
        if scope.is_company_reader:
            exit_qs = (
                InvestorExitRequest.objects.select_related("investor")
                .filter(
                    tenant=company,
                    status__in=(
                        InvestorExitRequest.Status.REQUESTED,
                        InvestorExitRequest.Status.CANCELLATION_PENDING,
                    ),
                )
                .order_by("-created_at", "-id")
            )
            for ex in exit_qs:
                _add_item(
                    items,
                    item_id=f"investor-exit:{ex.pk}",
                    category="INVESTOR_EXIT",
                    priority="HIGH",
                    title=ex.investor.name,
                    subtitle=f"Investor Exit {ex.status.replace('_', ' ').title()}",
                    amount=None,
                    branch_id=None,
                    branch_name="All Branches",
                    target_route="Reconciliation & Settlement",
                    target_investor_id=str(ex.investor_id),
                    created_at=ex.created_at.isoformat(),
                )

    # 6. Monthly Interim Due (MEDIUM)
    if CompanyModuleCode.INVESTMENT in enabled:
        from apps.investment.services import interim_overview

        try:
            overview = interim_overview(
                actor=current,
                company_id=company.pk,
                branch_id=branch_id,
            )
        except (PermissionDenied, DomainConflict, NotFound):
            overview = None

        if overview:
            cur_month = overview.get("current_month") or ""
            for row in overview.get("due_items") or []:
                due_amt = Decimal(row.get("due_amount") or row.get("remaining_amount") or "0")
                if due_amt > 0:
                    _add_item(
                        items,
                        item_id=f"interim-due:{row.get('investor_id')}:{cur_month}",
                        category="INTERIM_DUE",
                        priority="MEDIUM",
                        title=row.get("investor_name") or "Investor",
                        subtitle=f"Monthly Interim due for {cur_month}",
                        amount=_money_str(due_amt),
                        branch_id=None,
                        branch_name="All Branches",
                        target_route="Investor Profit & Interim",
                        target_investor_id=str(row.get("investor_id")) if row.get("investor_id") else None,
                        created_at=None,
                    )

    # 8. Garage Customer Jobs Unbilled / Unpaid (LOW)
    if CompanyModuleCode.GARAGE in enabled:
        from apps.garage.models import GarageCustomerCharge, GarageCustomerCost, GarageCustomerReceipt, GarageJob
        from apps.inventory.models import StockMovement

        jobs_qs = (
            GarageJob.objects.select_related("vehicle", "branch")
            .filter(tenant=company, context=GarageJob.Context.EXTERNAL_CUSTOMER)
            .order_by("-created_at", "-id")
        )
        if branch_id is not None:
            jobs_qs = jobs_qs.filter(branch_id=branch_id)
        elif not scope.is_company_reader:
            jobs_qs = jobs_qs.filter(branch_id__in=scope.allowed_branch_ids)

        returned_cost_qs = StockMovement.objects.filter(
            garage_cost_id=OuterRef("pk"),
            movement_type=StockMovement.MovementType.RETURN_IN,
        )
        for job in jobs_qs:
            if not in_branch_scope(job.branch_id):
                continue
            latest_charge = (
                GarageCustomerCharge.objects.filter(job=job)
                .order_by("-version", "-id")
                .first()
            )
            active_costs_total = (
                GarageCustomerCost.objects.filter(job=job, cancellation__isnull=True)
                .filter(~Exists(returned_cost_qs))
                .aggregate(total=Sum("amount"))["total"]
                or Decimal("0.00")
            )
            if latest_charge is None and active_costs_total > 0:
                _add_item(
                    items,
                    item_id=f"garage-unbilled:{job.pk}",
                    category="GARAGE_BILLING",
                    priority="LOW",
                    title=f"{job.vehicle.registration} · {job.vehicle.model}",
                    subtitle="Customer job has costs — Bill Charge not set",
                    amount=_money_str(active_costs_total),
                    branch_id=str(job.branch_id),
                    branch_name=job.branch.name,
                    target_route="Customer Vehicles",
                    target_vehicle_id=str(job.vehicle_id),
                    created_at=job.created_at.isoformat(),
                )
            elif latest_charge is not None:
                received = (
                    GarageCustomerReceipt.objects.filter(job=job, reversal__isnull=True)
                    .aggregate(total=Sum("amount"))["total"]
                    or Decimal("0.00")
                )
                due = Decimal(latest_charge.amount) - Decimal(received)
                if due > 0:
                    _add_item(
                        items,
                        item_id=f"garage-unpaid:{job.pk}",
                        category="GARAGE_BILLING",
                        priority="LOW",
                        title=f"{job.vehicle.registration} · {job.vehicle.model}",
                        subtitle=f"Unpaid customer bill ({job.status.title()})",
                        amount=_money_str(due),
                        branch_id=str(job.branch_id),
                        branch_name=job.branch.name,
                        target_route="Customer Vehicles",
                        target_vehicle_id=str(job.vehicle_id),
                        created_at=job.created_at.isoformat(),
                    )

    items.sort(key=lambda row: (PRIORITY_RANK.get(row["priority"], 9), row.get("created_at") or ""), reverse=False)

    counts_by_cat: dict[str, int] = {code: 0 for code in CATEGORY_ORDER}
    for item in items:
        counts_by_cat[item["category"]] = counts_by_cat.get(item["category"], 0) + 1

    categories = [
        {"code": code, "label": CATEGORY_LABELS[code], "count": counts_by_cat[code]}
        for code in CATEGORY_ORDER
    ]

    return {
        "total_count": len(items),
        "critical_count": sum(1 for item in items if item["priority"] in ("CRITICAL", "HIGH")),
        "categories": categories,
        "items": items,
    }
