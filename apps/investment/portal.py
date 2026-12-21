"""Company-scoped account binding and default-deny Investor self resolution."""

from decimal import Decimal, ROUND_HALF_UP, localcontext
from datetime import timezone as datetime_timezone
from zoneinfo import ZoneInfo

from django.core.exceptions import ObjectDoesNotExist
from django.utils import timezone
from rest_framework.exceptions import NotFound
from django.db.models import (
    Case, CharField, Count, DecimalField, Exists, ExpressionWrapper, F, Max, OuterRef, Q, Subquery, Sum, UUIDField, Value, When,
)
from django.db.models.functions import Coalesce, NullIf

from apps.accounts.audit import record_event
from apps.accounts.locks import locked_users
from apps.accounts.models import CompanyRoleGrant, User
from apps.accounts.login_id import canonical_login_id
from apps.accounts.policy import require_action
from apps.common.domain_mutations import (
    DomainConflict, DomainMutationResult, execute_domain_mutation,
)
from apps.investment.models import (
    InvestmentIdempotencyRecord, Investor, InvestorAccountBinding,
    InvestorExitLossAllocation, InvestorExitLossApplication, InvestorExitOverdraftAllocation,
    InvestorExitOverdraftSettlement,
    InvestorExitOverpaymentDisposition,
    InvestorExitProfitPayment, InvestorExitRequest, InvestorExitRequestHistory,
    InvestorExitNoticeExtension, InvestorExitSettlementClosure, InvestorFundCredit,
    InvestorFundCreditAmendment, InvestorFundCreditCorrection, InvestorFundCreditCorrectionReconciliation,
    InvestorFundCreditReversal,
    InvestorFundUseAllocation,
    InvestorFundUse, InvestorFundUseAdjustment, InvestorInterimConfiguration,
    InvestorPrincipalReturn, InvestorPrincipalReturnAllocation,
    InvestorProfitCalendarConfiguration,
    InvestorProfitFutureAdjustment,
    InvestorProfitLossOffset,
    InvestorProfitOverdraftRefill,
    InvestorInterimPayment,
    InvestorProfitPeriodPosition,
    InvestorProfitPeriodReconciliation,
    InvestorProfitRecoveryReceipt,
    InvestorInterimScheduleAction,
    InvestorVehicleProfitPayment,
    VehicleCapitalRecoveryCreditAllocation,
    VehicleCompanyLossFundAllocation,
    VehiclePrincipalRefundDebit,
    VehicleResultConfirmation,
)
from apps.investment.selectors import (
    exclude_reversed_fund_credits,
    with_current_fund_credit_owner,
    with_effective_fund_credit_state,
    with_fund_credit_available,
)
from apps.tenants.models import CompanyModuleCode, CompanyModuleState, Tenant, TenantMembership
from apps.tenants.selectors import current_interval


EXIT_TERMS_VERSION = "investor-exit-request-v1"
INVESTOR_PROFIT_TIME_ZONE = ZoneInfo("Asia/Kolkata")


def _binding_data(binding):
    return {
        "id": str(binding.pk),
        "investor_id": str(binding.investor_id),
        "account_id": str(binding.account_id),
        "login_id": binding.account.login_id,
        "effective_from": binding.effective_from.isoformat(),
        "effective_until": binding.effective_until.isoformat() if binding.effective_until else None,
    }


def _eligible_investor_account(*, account_id, company, allow_temp_password=False):
    qs = User.objects.filter(
        pk=account_id, is_active=True,
        account_kind=User.AccountKind.COMPANY,
    )
    if not allow_temp_password:
        qs = qs.filter(must_change_password=False)
    account = qs.first()
    if account is None:
        raise NotFound("Investor account not found.")
    membership = TenantMembership.objects.filter(
        user=account, tenant=company,
    ).filter(current_interval()).first()
    if membership is None or not CompanyRoleGrant.objects.filter(
        membership=membership, role=CompanyRoleGrant.Role.INVESTOR,
        branch__isnull=True,
    ).filter(current_interval()).exists():
        raise NotFound("Investor account not found.")
    return account


def bind_account(*, actor, company_id, investor_id, key, path, account_id=None, login_id=None):
    if bool(account_id) == bool(login_id):
        from rest_framework.exceptions import ValidationError
        raise ValidationError({"account_id": "Provide exactly one account_id or login_id."})
    if login_id:
        login_id = canonical_login_id(login_id)
        account_id = User.objects.filter(login_id=login_id).values_list("pk", flat=True).first()
        if account_id is None:
            raise NotFound("Investor account not found.")
    body = {"investor_id": str(investor_id), "account_id": str(account_id)}

    def operation(company, _branch, _revisions, locked_actor):
        investor = Investor.objects.select_for_update().filter(
            pk=investor_id, tenant=company, is_active=True,
        ).first()
        if investor is None:
            raise NotFound("Investor not found.")
        account = _eligible_investor_account(account_id=account_id, company=company, allow_temp_password=True)
        if InvestorAccountBinding.objects.filter(
            effective_until__isnull=True,
        ).filter(tenant=company, account=account).exists() or InvestorAccountBinding.objects.filter(
            investor=investor, effective_until__isnull=True,
        ).exists():
            raise DomainConflict("An active Investor account binding already exists.", code="BINDING_EXISTS")
        binding = InvestorAccountBinding.objects.create(
            tenant=company, investor=investor, account=account, bound_by=locked_actor,
        )
        record_event(
            action="investor.portal.binding.create", actor=locked_actor, subject=account,
            company=company, resource=binding,
            metadata={"binding_id": str(binding.pk), "investor_id": str(investor.pk),
                      "account_id": str(account.pk)},
        )
        return DomainMutationResult(201, _binding_data(binding))

    return execute_domain_mutation(
        actor=actor, company_id=company_id, method="POST", path=path, key=key,
        body=body, action="investment.portal.binding.manage",
        module_codes=(CompanyModuleCode.INVESTMENT, CompanyModuleCode.INVESTOR_PORTAL),
        idempotency_model=InvestmentIdempotencyRecord, operation=operation,
    )


def get_binding(*, actor, company_id, investor_id):
    company = Tenant.objects.filter(pk=company_id, is_active=True).first()
    if company is None:
        raise NotFound("Investor not found.")
    with locked_users(actor.pk) as users:
        locked_actor = users[actor.pk]
        if actor.auth_epoch != locked_actor.auth_epoch or actor.password != locked_actor.password:
            from django.core.exceptions import PermissionDenied
            raise PermissionDenied("Authentication changed.")
        require_action(locked_actor, "investment.portal.binding.manage", company=company)
        investor = Investor.objects.filter(pk=investor_id, tenant=company).first()
        if investor is None:
            raise NotFound("Investor not found.")
        binding = InvestorAccountBinding.objects.select_related("account").filter(
            tenant=company, investor=investor, effective_from__lte=timezone.now(),
            effective_until__isnull=True,
        ).first()
        return _binding_data(binding) if binding else None


def revoke_binding(*, actor, company_id, binding_id, reason, key, path):
    reason = reason.strip()
    body = {"binding_id": str(binding_id), "reason": reason}

    def operation(company, _branch, _revisions, locked_actor):
        binding = InvestorAccountBinding.objects.select_for_update().filter(
            pk=binding_id, tenant=company, effective_until__isnull=True,
        ).first()
        if binding is None:
            raise NotFound("Active Investor account binding not found.")
        binding.effective_until = timezone.now()
        binding.ended_by = locked_actor
        binding.end_reason = reason
        binding.save(update_fields=("effective_until", "ended_by", "end_reason", "updated_at"))
        record_event(
            action="investor.portal.binding.revoke", actor=locked_actor,
            subject=binding.account, company=company, resource=binding, reason=reason,
            metadata={"binding_id": str(binding.pk), "investor_id": str(binding.investor_id),
                      "account_id": str(binding.account_id)},
        )
        return DomainMutationResult(200, _binding_data(binding))

    return execute_domain_mutation(
        actor=actor, company_id=company_id, method="POST", path=path, key=key,
        body=body, action="investment.portal.binding.manage",
        module_codes=(CompanyModuleCode.INVESTMENT, CompanyModuleCode.INVESTOR_PORTAL),
        idempotency_model=InvestmentIdempotencyRecord, operation=operation,
    )


def replace_binding(*, actor, company_id, investor_id, reason, key, path, account_id=None, login_id=None):
    """Atomically revoke any conflicting active Portal bindings and bind the Investor/Account."""
    if bool(account_id) == bool(login_id):
        from rest_framework.exceptions import ValidationError
        raise ValidationError({"account_id": "Provide exactly one account_id or login_id."})
    reason = (reason or "").strip()
    if len(reason) < 3:
        from rest_framework.exceptions import ValidationError
        raise ValidationError({"reason": "A replacement reason of at least 3 characters is required."})
    if login_id:
        login_id = canonical_login_id(login_id)
        account_id = User.objects.filter(login_id=login_id).values_list("pk", flat=True).first()
        if account_id is None:
            raise NotFound("Investor account not found.")
    body = {"investor_id": str(investor_id), "account_id": str(account_id), "reason": reason}

    def operation(company, _branch, _revisions, locked_actor):
        investor = Investor.objects.select_for_update().filter(
            pk=investor_id, tenant=company, is_active=True,
        ).first()
        if investor is None:
            raise NotFound("Investor not found.")
        account = _eligible_investor_account(account_id=account_id, company=company, allow_temp_password=True)
        now = timezone.now()
        prior_bindings = list(
            InvestorAccountBinding.objects.select_for_update()
            .filter(effective_until__isnull=True)
            .filter(Q(investor=investor) | Q(tenant=company, account=account))
            .order_by("created_at", "id")
        )
        for old_b in prior_bindings:
            old_b.effective_until = now
            old_b.ended_by = locked_actor
            old_b.end_reason = reason
            old_b.save(update_fields=("effective_until", "ended_by", "end_reason", "updated_at"))
            record_event(
                action="investor.portal.binding.revoke",
                actor=locked_actor,
                subject=old_b.account,
                company=company,
                resource=old_b,
                reason=reason,
                metadata={
                    "binding_id": str(old_b.pk),
                    "investor_id": str(old_b.investor_id),
                    "account_id": str(old_b.account_id),
                },
            )
        binding = InvestorAccountBinding.objects.create(
            tenant=company, investor=investor, account=account, bound_by=locked_actor,
        )
        record_event(
            action="investor.portal.binding.create",
            actor=locked_actor,
            subject=account,
            company=company,
            resource=binding,
            reason="",
            metadata={
                "binding_id": str(binding.pk),
                "investor_id": str(investor.pk),
                "account_id": str(account.pk),
                "replaced_count": len(prior_bindings),
            },
        )
        return DomainMutationResult(201, _binding_data(binding))

    return execute_domain_mutation(
        actor=actor, company_id=company_id, method="POST", path=path, key=key,
        body=body, action="investment.portal.binding.manage",
        module_codes=(CompanyModuleCode.INVESTMENT, CompanyModuleCode.INVESTOR_PORTAL),
        idempotency_model=InvestmentIdempotencyRecord, operation=operation,
    )


def self_profile(*, actor, company_id):
    """Return only the bound profile; never accept a client-selected Investor ID."""
    company, binding = _self_portal_context(actor=actor, company_id=company_id)
    return _investor_portal_snapshot(company=company, binding=binding)


def owner_investor_portal_snapshot(*, actor, company_id, investor_id):
    """Return read-only Investor Portfolio snapshot for authorized Owner/Accountant."""
    from django.core.exceptions import PermissionDenied
    from apps.investment.services import read_scope

    company, scope, _ = read_scope(
        actor=actor, company_id=company_id, action="investment.fund.read",
    )
    require_action(actor, "vehicle.read", company=company)
    if not scope.is_company_reader:
        raise PermissionDenied("Company-wide Owner or Accountant access required.")

    investor = Investor.objects.filter(tenant=company, pk=investor_id).first()
    if investor is None:
        raise NotFound("Investor not found.")

    binding = InvestorAccountBinding.objects.filter(
        tenant=company,
        investor=investor,
        effective_from__lte=timezone.now(),
        effective_until__isnull=True,
    ).first()
    return _investor_portal_snapshot(
        company=company, binding=binding, investor=investor, actor=actor,
    )


def export_self_portal_xlsx(*, actor, company_id) -> tuple[str, bytes]:
    """Generate a private multi-sheet Excel (.xlsx) statement for the bound Investor."""
    from apps.common.excel_export import build_excel_workbook

    company, binding = _self_portal_context(actor=actor, company_id=company_id)
    snapshot = _investor_portal_snapshot(company=company, binding=binding)
    fund_rows = list(self_fund_history(actor=actor, company_id=company_id)[:1000])
    fund = snapshot["fund_position"]
    profit = snapshot["profit_summary"]

    overview_rows = [
        {"metric": "Total Fund Credited", "value": fund.get("credit_total") or "0.00"},
        {"metric": "Committed to Vehicles", "value": fund.get("committed_vehicle_total") or "0.00"},
        {"metric": "Principal Returned", "value": fund.get("principal_return_total") or "0.00"},
        {"metric": "Available Balance", "value": fund.get("ledger_available_amount") or "0.00"},
        {"metric": "Company Running Capital on Your Vehicles", "value": fund.get("company_running_capital_on_vehicles") or "0.00"},
        {"metric": "Total Profit (Gross Deals)", "value": (profit or {}).get("gross", {}).get("total_profit") or "Manual Review"},
        {"metric": "Investor Profit (Gross)", "value": (profit or {}).get("gross", {}).get("investor_profit") or "Manual Review"},
        {"metric": "Company Share from Your Investments (Gross)", "value": (profit or {}).get("gross", {}).get("company_profit") or "Manual Review"},
        {"metric": "Total Profit (Net Deals)", "value": (profit or {}).get("net", {}).get("total_profit") or "Manual Review"},
        {"metric": "Investor Profit (Net, Excl. Interim)", "value": (profit or {}).get("net", {}).get("investor_profit") or "Manual Review"},
        {"metric": "Company Share from Your Investments (Net)", "value": (profit or {}).get("net", {}).get("company_profit") or "Manual Review"},
    ]

    vehicle_rows = [
        {
            "registration": v["registration"],
            "model": v["model"],
            "branch_name": v["branch_name"],
            "display_status": v["display_status"],
            "handover_status": (
                "Handed Over" if v.get("is_handed_over")
                else ("Not Handed Over" if v["display_status"] in ("SOLD", "ADVANCED") else "—")
            ),
            "days_to_handover": v.get("days_to_handover") if v.get("days_to_handover") is not None else "",
            "acquisition_cost": v.get("acquisition_cost") or "0.00",
            "expenses_total": v.get("expenses_total") or "0.00",
            "collected_amount": v.get("collected_amount") or "",
            "pending_receivable": v.get("pending_receivable") or "",
            "gross_profit": v.get("gross_profit") or "",
            "net_profit": v.get("net_profit") or "",
            "investor_share": (v.get("confirmed_result") or {}).get("investor_share_amount") or "",
            "company_share": (v.get("confirmed_result") or {}).get("company_share_amount") or "",
        }
        for v in snapshot["vehicles"]
    ]

    expense_rows = [
        {
            "category": row["category"],
            "source_kind": row["source_kind"],
            "entry_count": row["entry_count"],
            "amount": row["amount"],
        }
        for row in snapshot.get("expense_breakdown", [])
    ]

    returns_rows = [
        {
            "period": row["period"],
            "committed_capital": row["committed_capital"],
            "absolute_net_profit": row["absolute_net_profit"],
            "actual_return_pct": row["actual_return_pct"],
            "interim_paid_total": row["interim_paid_total"],
            "vehicle_count": row["vehicle_count"],
            "sold_count": row["sold_count"],
        }
        for row in snapshot.get("returns_performance", [])
    ]

    history_rows = [
        {
            "effective_at": row["effective_at"].strftime("%Y-%m-%d") if hasattr(row["effective_at"], "strftime") else str(row["effective_at"])[:10],
            "branch_name": row["branch_name"],
            "activity_type": row["activity_type"].replace("_", " ").title(),
            "category_label": row.get("category_label") or "",
            "vehicle_registration": row.get("vehicle_registration") or "",
            "amount": format(row["amount"], ".2f"),
        }
        for row in fund_rows
    ]

    sections = [
        {
            "title": "Overview & Profit",
            "columns": [
                {"key": "metric", "label": "Metric", "align": "left", "format": "text"},
                {"key": "value", "label": "Amount (INR)", "align": "right", "format": "currency"},
            ],
            "rows": overview_rows,
        },
        {
            "title": "Vehicles",
            "columns": [
                {"key": "registration", "label": "Registration", "align": "left", "format": "text"},
                {"key": "model", "label": "Model", "align": "left", "format": "text"},
                {"key": "branch_name", "label": "Branch", "align": "left", "format": "text"},
                {"key": "display_status", "label": "Status", "align": "center", "format": "text"},
                {"key": "handover_status", "label": "Handover", "align": "center", "format": "text"},
                {"key": "days_to_handover", "label": "Days to Handover", "align": "right", "format": "number"},
                {"key": "acquisition_cost", "label": "Acquisition Cost", "align": "right", "format": "currency"},
                {"key": "expenses_total", "label": "Expenses", "align": "right", "format": "currency"},
                {"key": "collected_amount", "label": "Received", "align": "right", "format": "currency"},
                {"key": "pending_receivable", "label": "Pending", "align": "right", "format": "currency"},
                {"key": "gross_profit", "label": "Gross Profit", "align": "right", "format": "currency"},
                {"key": "net_profit", "label": "Net Profit", "align": "right", "format": "currency"},
                {"key": "investor_share", "label": "Investor Share", "align": "right", "format": "currency"},
                {"key": "company_share", "label": "Company Share", "align": "right", "format": "currency"},
            ],
            "rows": vehicle_rows,
        },
        {
            "title": "Expense Breakdown",
            "columns": [
                {"key": "category", "label": "Category", "align": "left", "format": "text"},
                {"key": "source_kind", "label": "Type", "align": "center", "format": "text"},
                {"key": "entry_count", "label": "Entries", "align": "right", "format": "number"},
                {"key": "amount", "label": "Amount", "align": "right", "format": "currency"},
            ],
            "rows": expense_rows,
        },
        {
            "title": "Returns Performance",
            "columns": [
                {"key": "period", "label": "Period", "align": "center", "format": "text"},
                {"key": "committed_capital", "label": "Committed Capital", "align": "right", "format": "currency"},
                {"key": "absolute_net_profit", "label": "Absolute Net Profit", "align": "right", "format": "currency"},
                {"key": "actual_return_pct", "label": "Actual Return (%)", "align": "right", "format": "percent"},
                {"key": "interim_paid_total", "label": "Interim Paid", "align": "right", "format": "currency"},
                {"key": "vehicle_count", "label": "Vehicles", "align": "right", "format": "number"},
                {"key": "sold_count", "label": "Sold", "align": "right", "format": "number"},
            ],
            "rows": returns_rows,
        },
        {
            "title": "Fund Activity",
            "columns": [
                {"key": "effective_at", "label": "Date", "align": "center", "format": "text"},
                {"key": "branch_name", "label": "Branch", "align": "left", "format": "text"},
                {"key": "activity_type", "label": "Activity", "align": "left", "format": "text"},
                {"key": "category_label", "label": "Category", "align": "left", "format": "text"},
                {"key": "vehicle_registration", "label": "Vehicle", "align": "left", "format": "text"},
                {"key": "amount", "label": "Amount", "align": "right", "format": "currency"},
            ],
            "rows": history_rows,
        },
    ]

    xlsx_bytes = build_excel_workbook(
        title=f"Investor Portfolio Statement — {snapshot['name']}",
        subtitle="Fund Position, Vehicles, Returns Performance & Activity",
        company_name=company.name,
        metadata=[
            {"label": "Investor", "value": snapshot["name"]},
            {"label": "Status", "value": fund.get("status", "ACTIVE")},
        ],
        sections=sections,
    )
    safe_name = "".join(ch if ch.isalnum() or ch in ("-", "_") else "-" for ch in snapshot["name"].lower()).strip("-") or "investor"
    return f"investor-statement-{safe_name}.xlsx", xlsx_bytes


def self_fund_history(*, actor, company_id):
    """Return a paginatable, private activity query for the server-bound Investor."""
    from apps.vehicles.models import VehiclePurchasePayment

    company, binding = _self_portal_context(actor=actor, company_id=company_id)
    investor = binding.investor
    credit_ids = with_current_fund_credit_owner(
        InvestorFundCredit.objects.filter(tenant=company)
    ).filter(current_investor_id=investor.pk).values("id")
    use_payment_kind_sq = Subquery(
        VehiclePurchasePayment.objects.filter(purchase_id=OuterRef("purchase_id"))
        .order_by("-effective_at", "-id")
        .values("payment_kind")[:1],
        output_field=CharField(max_length=16, null=True),
    )
    corr_payment_kind_sq = Subquery(
        VehiclePurchasePayment.objects.filter(purchase_id=OuterRef("purchase_correction__purchase_id"))
        .order_by("-effective_at", "-id")
        .values("payment_kind")[:1],
        output_field=CharField(max_length=16, null=True),
    )

    credits = InvestorFundCredit.objects.filter(
        tenant=company, investor=investor,
    ).annotate(
        branch_name=F("branch__name"),
        activity_type=Value("FUND_CREDIT", output_field=CharField(max_length=32)),
        vehicle_registration=Value("", output_field=CharField()),
        source_kind=Value(None, output_field=CharField(max_length=16, null=True)),
        category_label=Value(None, output_field=CharField(max_length=255, null=True)),
    ).values(
        "id", "effective_at", "amount", "branch_name", "activity_type",
        "vehicle_registration", "source_kind", "category_label",
    )

    returns = InvestorPrincipalReturn.objects.filter(
        tenant=company, investor=investor,
    ).annotate(
        activity_amount=ExpressionWrapper(
            -F("amount"), output_field=DecimalField(max_digits=38, decimal_places=2),
        ),
        branch_name=F("branch__name"),
        activity_type=Value("PRINCIPAL_RETURN", output_field=CharField(max_length=32)),
        vehicle_registration=Value("", output_field=CharField()),
        source_kind=Value(None, output_field=CharField(max_length=16, null=True)),
        category_label=Value(None, output_field=CharField(max_length=255, null=True)),
    ).values(
        "id", "effective_at", "activity_amount", "branch_name", "activity_type",
        "vehicle_registration", "source_kind", "category_label",
    )

    uses = InvestorFundUse.objects.filter(
        tenant=company, investor=investor,
    ).annotate(
        _purchase_pay_kind=use_payment_kind_sq,
        activity_amount=ExpressionWrapper(
            -F("amount"), output_field=DecimalField(max_digits=38, decimal_places=2),
        ),
        branch_name=F("branch__name"),
        activity_type=Value("VEHICLE_COMMITMENT", output_field=CharField(max_length=32)),
        vehicle_registration=Coalesce(
            F("purchase__vehicle__registration"),
            F("expense__vehicle__registration"),
            Value("", output_field=CharField()),
        ),
        source_kind=Case(
            When(purchase_id__isnull=False, then=Value("PURCHASE")),
            When(expense_id__isnull=False, then=Value("EXPENSE")),
            default=Value(None),
            output_field=CharField(max_length=16, null=True),
        ),
        category_label=Case(
            When(
                purchase_id__isnull=False,
                then=Case(
                    When(_purchase_pay_kind="ADVANCE", then=Value("Advance paid for acquisition")),
                    When(_purchase_pay_kind__in=("FULL", "BALANCE"), then=Value("Full amount paid for acquisition")),
                    default=Value("Vehicle Purchase"),
                    output_field=CharField(max_length=255),
                ),
            ),
            When(
                expense_id__isnull=False,
                then=Coalesce(
                    NullIf(F("expense__category__label"), Value("")),
                    NullIf(F("expense__description"), Value("")),
                    Value("Vehicle Expense"),
                ),
            ),
            default=Value(None),
            output_field=CharField(max_length=255, null=True),
        ),
    ).values(
        "id", "effective_at", "activity_amount", "branch_name", "activity_type",
        "vehicle_registration", "source_kind", "category_label",
    )

    adjustments = InvestorFundUseAdjustment.objects.filter(
        tenant=company, credit_id__in=credit_ids,
    ).filter(
        Exists(
            InvestorFundUse.objects.filter(
                tenant=company, investor=investor, purchase_id=OuterRef("purchase_correction__purchase_id"),
            )
        )
        | Exists(
            InvestorFundUse.objects.filter(
                tenant=company, investor=investor, expense_id=OuterRef("expense_correction__expense_id"),
            )
        )
        | Exists(
            InvestorFundUse.objects.filter(
                tenant=company, investor=investor, expense_id=OuterRef("expense_reversal__expense_id"),
            )
        )
        | Exists(
            InvestorFundUse.objects.filter(
                tenant=company, investor=investor, expense_id=OuterRef("expense_refund__expense_id"),
            )
        )
        | Exists(
            InvestorFundUse.objects.filter(
                tenant=company, investor=investor, purchase_id=OuterRef("purchase_reversal__purchase_id"),
            )
        )
    ).annotate(
        _purchase_pay_kind=corr_payment_kind_sq,
        activity_amount=ExpressionWrapper(
            -F("amount_delta"), output_field=DecimalField(max_digits=38, decimal_places=2),
        ),
        branch_name=F("credit__branch__name"),
        activity_type=Value("COMMITMENT_ADJUSTMENT", output_field=CharField(max_length=32)),
        vehicle_registration=Coalesce(
            F("purchase_correction__purchase__vehicle__registration"),
            F("expense_correction__expense__vehicle__registration"),
            F("expense_reversal__expense__vehicle__registration"),
            F("expense_refund__expense__vehicle__registration"),
            F("purchase_reversal__purchase__vehicle__registration"),
            Value("", output_field=CharField()),
        ),
        source_kind=Case(
            When(purchase_correction_id__isnull=False, then=Value("PURCHASE")),
            When(purchase_reversal_id__isnull=False, then=Value("PURCHASE")),
            When(expense_correction_id__isnull=False, then=Value("EXPENSE")),
            When(expense_reversal_id__isnull=False, then=Value("EXPENSE")),
            When(expense_refund_id__isnull=False, then=Value("EXPENSE")),
            default=Value(None),
            output_field=CharField(max_length=16, null=True),
        ),
        category_label=Case(
            When(
                purchase_correction_id__isnull=False,
                then=Case(
                    When(_purchase_pay_kind="ADVANCE", then=Value("Advance paid for acquisition")),
                    When(_purchase_pay_kind__in=("FULL", "BALANCE"), then=Value("Full amount paid for acquisition")),
                    default=Value("Vehicle Purchase"),
                    output_field=CharField(max_length=255),
                ),
            ),
            When(
                expense_correction_id__isnull=False,
                then=Coalesce(
                    NullIf(F("expense_correction__category__label"), Value("")),
                    NullIf(F("expense_correction__expense__category__label"), Value("")),
                    NullIf(F("expense_correction__description"), Value("")),
                    NullIf(F("expense_correction__expense__description"), Value("")),
                    Value("Vehicle Expense"),
                ),
            ),
            When(
                expense_reversal_id__isnull=False,
                then=Coalesce(
                    NullIf(F("expense_reversal__expense__category__label"), Value("")),
                    NullIf(F("expense_reversal__expense__description"), Value("")),
                    Value("Vehicle Expense Reversal"),
                ),
            ),
            When(
                expense_refund_id__isnull=False,
                then=Coalesce(
                    NullIf(F("expense_refund__expense__category__label"), Value("")),
                    NullIf(F("expense_refund__expense__description"), Value("")),
                    Value("Vehicle Expense Stock Return"),
                ),
            ),
            When(
                purchase_reversal_id__isnull=False,
                then=Value("Vehicle Purchase Reversal"),
            ),
            default=Value(None),
            output_field=CharField(max_length=255, null=True),
        ),
    ).values(
        "id", "effective_at", "activity_amount", "branch_name", "activity_type",
        "vehicle_registration", "source_kind", "category_label",
    )

    recoveries = VehicleCapitalRecoveryCreditAllocation.objects.filter(
        tenant=company, credit_id__in=credit_ids, recovery__investor=investor,
        recovery__reversal__isnull=True,
    ).annotate(
        activity_effective_at=F("recovery__created_at"),
        activity_amount=F("amount"),
        branch_name=F("credit__branch__name"),
        activity_type=Value("CAPITAL_RECOVERY", output_field=CharField(max_length=32)),
        vehicle_registration=F("recovery__sale__vehicle__registration"),
        source_kind=Value(None, output_field=CharField(max_length=16, null=True)),
        category_label=Value(None, output_field=CharField(max_length=255, null=True)),
    ).values(
        "id", "activity_effective_at", "activity_amount", "branch_name", "activity_type",
        "vehicle_registration", "source_kind", "category_label",
    )

    principal_refunds = VehiclePrincipalRefundDebit.objects.filter(
        tenant=company, fund_credit_id__in=credit_ids, recovery_allocation__recovery__investor=investor,
    ).annotate(
        activity_effective_at=F("refund__effective_at"),
        activity_amount=ExpressionWrapper(
            -F("amount"), output_field=DecimalField(max_digits=38, decimal_places=2),
        ),
        branch_name=F("fund_credit__branch__name"),
        activity_type=Value("PRINCIPAL_REFUND_DEBIT", output_field=CharField(max_length=32)),
        vehicle_registration=F("refund__sale__vehicle__registration"),
        source_kind=Value(None, output_field=CharField(max_length=16, null=True)),
        category_label=Value(None, output_field=CharField(max_length=255, null=True)),
    ).values(
        "id", "activity_effective_at", "activity_amount", "branch_name", "activity_type",
        "vehicle_registration", "source_kind", "category_label",
    )

    exit_losses = InvestorExitLossAllocation.objects.filter(
        tenant=company, credit_id__in=credit_ids, application__loss_result__investor=investor,
    ).annotate(
        activity_effective_at=F("application__effective_at"),
        activity_amount=ExpressionWrapper(
            -F("amount"), output_field=DecimalField(max_digits=38, decimal_places=2),
        ),
        branch_name=F("application__branch__name"),
        activity_type=Value("EXIT_LOSS_ALLOCATION", output_field=CharField(max_length=32)),
        vehicle_registration=F("application__loss_result__vehicle__registration"),
        source_kind=Value(None, output_field=CharField(max_length=16, null=True)),
        category_label=Value(None, output_field=CharField(max_length=255, null=True)),
    ).values(
        "id", "activity_effective_at", "activity_amount", "branch_name", "activity_type",
        "vehicle_registration", "source_kind", "category_label",
    )

    credit_corrections_in = InvestorFundCreditCorrection.objects.filter(
        tenant=company, to_investor=investor,
    ).annotate(
        branch_name=F("credit__branch__name"),
        activity_type=Value("CREDIT_ATTRIBUTION_IN", output_field=CharField(max_length=32)),
        vehicle_registration=Value("", output_field=CharField()),
        source_kind=Value(None, output_field=CharField(max_length=16, null=True)),
        category_label=Value(None, output_field=CharField(max_length=255, null=True)),
    ).values(
        "id", "effective_at", "amount", "branch_name", "activity_type",
        "vehicle_registration", "source_kind", "category_label",
    )

    credit_corrections_out = InvestorFundCreditCorrection.objects.filter(
        tenant=company, from_investor=investor,
    ).annotate(
        activity_amount=ExpressionWrapper(
            -F("amount"), output_field=DecimalField(max_digits=38, decimal_places=2),
        ),
        branch_name=F("credit__branch__name"),
        activity_type=Value("CREDIT_ATTRIBUTION_OUT", output_field=CharField(max_length=32)),
        vehicle_registration=Value("", output_field=CharField()),
        source_kind=Value(None, output_field=CharField(max_length=16, null=True)),
        category_label=Value(None, output_field=CharField(max_length=255, null=True)),
    ).values(
        "id", "effective_at", "activity_amount", "branch_name", "activity_type",
        "vehicle_registration", "source_kind", "category_label",
    )

    credit_reversals = InvestorFundCreditReversal.objects.filter(
        tenant=company, investor=investor,
    ).annotate(
        activity_amount=ExpressionWrapper(
            -F("amount"), output_field=DecimalField(max_digits=38, decimal_places=2),
        ),
        branch_name=F("branch__name"),
        activity_type=Value("FUND_CREDIT_REVERSAL", output_field=CharField(max_length=32)),
        vehicle_registration=Value("", output_field=CharField()),
        source_kind=Value(None, output_field=CharField(max_length=16, null=True)),
        category_label=Value(None, output_field=CharField(max_length=255, null=True)),
    ).values(
        "id", "effective_at", "activity_amount", "branch_name", "activity_type",
        "vehicle_registration", "source_kind", "category_label",
    )

    owner_at_amendment_sq = Subquery(
        InvestorFundCreditCorrection.objects.filter(
            credit_id=OuterRef("credit_id"),
            created_at__lte=OuterRef("created_at"),
        )
        .order_by("-created_at", "-version", "-id")
        .values("to_investor_id")[:1]
    )
    credit_amendments = InvestorFundCreditAmendment.objects.filter(
        tenant=company,
    ).annotate(
        _owner_at_amendment=Coalesce(owner_at_amendment_sq, F("credit__investor_id"), output_field=UUIDField()),
    ).filter(
        _owner_at_amendment=investor.pk,
    ).exclude(new_amount=F("previous_amount")).annotate(
        activity_effective_at=F("new_effective_at"),
        activity_amount=ExpressionWrapper(
            F("new_amount") - F("previous_amount"),
            output_field=DecimalField(max_digits=38, decimal_places=2),
        ),
        branch_name=F("credit__branch__name"),
        activity_type=Value("FUND_CREDIT_AMENDMENT", output_field=CharField(max_length=32)),
        vehicle_registration=Value("", output_field=CharField()),
        source_kind=Value(None, output_field=CharField(max_length=16, null=True)),
        category_label=Value(None, output_field=CharField(max_length=255, null=True)),
    ).values(
        "id", "activity_effective_at", "activity_amount", "branch_name", "activity_type",
        "vehicle_registration", "source_kind", "category_label",
    )

    # The first queryset defines the common output column names. Values are
    # source-owned records; the union stays in PostgreSQL and is paginated there.
    overdraft_refills = InvestorProfitOverdraftRefill.objects.filter(
        tenant=company, credit_id__in=credit_ids, investor=investor,
    ).annotate(
        activity_amount=F("amount"),
        branch_name=F("credit__branch__name"),
        activity_type=Value("PROFIT_OVERDRAFT_REFILL", output_field=CharField(max_length=32)),
        vehicle_registration=F("sale__vehicle__registration"),
        source_kind=Value(None, output_field=CharField(max_length=16, null=True)),
        category_label=Value("Profit Applied to Overdraft", output_field=CharField(max_length=255, null=True)),
    ).values(
        "id", "effective_at", "activity_amount", "branch_name", "activity_type",
        "vehicle_registration", "source_kind", "category_label",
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
    company_loss_restorations = VehicleCompanyLossFundAllocation.objects.filter(
        tenant=company,
        credit_id__in=credit_ids,
        recovery__reversal__isnull=True,
        result_confirmation__sale__reversal__isnull=True,
    ).filter(~Exists(newer_loss_res)).annotate(
        activity_effective_at=F("created_at"),
        activity_amount=F("amount"),
        branch_name=F("credit__branch__name"),
        activity_type=Value("COMPANY_LOSS_RESTORATION", output_field=CharField(max_length=32)),
        vehicle_registration=F("result_confirmation__vehicle__registration"),
        source_kind=Value(None, output_field=CharField(max_length=16, null=True)),
        category_label=Value("Company Loss Principal Restoration", output_field=CharField(max_length=255, null=True)),
    ).values(
        "id", "activity_effective_at", "activity_amount", "branch_name", "activity_type",
        "vehicle_registration", "source_kind", "category_label",
    )

    corr_recon_credits = InvestorFundCreditCorrectionReconciliation.objects.filter(
        tenant=company, credit_id__in=credit_ids,
    ).exclude(credit_adjustment_amount=Decimal("0.00")).annotate(
        activity_amount=F("credit_adjustment_amount"),
        branch_name=F("credit__branch__name"),
        activity_type=Value("CREDIT_RECONCILIATION_IN", output_field=CharField(max_length=32)),
        vehicle_registration=Value("", output_field=CharField()),
        source_kind=Value(None, output_field=CharField(max_length=16, null=True)),
        category_label=Value("Credit Attribution Reconciliation", output_field=CharField(max_length=255, null=True)),
    ).values(
        "id", "effective_at", "activity_amount", "branch_name", "activity_type",
        "vehicle_registration", "source_kind", "category_label",
    )

    corr_recon_debits = InvestorFundCreditCorrectionReconciliation.objects.filter(
        tenant=company, compensating_credit_id__in=credit_ids,
    ).exclude(credit_adjustment_amount=Decimal("0.00")).annotate(
        activity_amount=ExpressionWrapper(
            -F("credit_adjustment_amount"), output_field=DecimalField(max_digits=38, decimal_places=2),
        ),
        branch_name=F("compensating_credit__branch__name"),
        activity_type=Value("CREDIT_RECONCILIATION_OUT", output_field=CharField(max_length=32)),
        vehicle_registration=Value("", output_field=CharField()),
        source_kind=Value(None, output_field=CharField(max_length=16, null=True)),
        category_label=Value("Credit Attribution Compensation", output_field=CharField(max_length=255, null=True)),
    ).values(
        "id", "effective_at", "activity_amount", "branch_name", "activity_type",
        "vehicle_registration", "source_kind", "category_label",
    )

    exit_overdraft_entries = InvestorExitOverdraftAllocation.objects.filter(
        tenant=company, credit_id__in=credit_ids,
    ).annotate(
        activity_effective_at=F("settlement__effective_at"),
        activity_amount=F("amount"),
        branch_name=F("settlement__branch__name"),
        activity_type=Value("EXIT_OVERDRAFT_SETTLEMENT", output_field=CharField(max_length=32)),
        vehicle_registration=Value("", output_field=CharField()),
        source_kind=Value(None, output_field=CharField(max_length=16, null=True)),
        category_label=Value("Exit Overdraft Settlement", output_field=CharField(max_length=255, null=True)),
    ).values(
        "id", "activity_effective_at", "activity_amount", "branch_name", "activity_type",
        "vehicle_registration", "source_kind", "category_label",
    )

    return credits.union(
        returns, uses, adjustments, recoveries, principal_refunds,
        exit_losses, credit_corrections_in, credit_corrections_out,
        credit_reversals, credit_amendments, overdraft_refills,
        company_loss_restorations, corr_recon_credits, corr_recon_debits,
        exit_overdraft_entries, all=True,
    ).order_by(
        "-effective_at", "-activity_type", "-id",
    )


def self_interim_payment_history(*, actor, company_id):
    """Return only the bound Investor's actual Interim payments."""
    company, binding = _self_portal_context(actor=actor, company_id=company_id)
    return InvestorInterimPayment.objects.filter(
        tenant=company, investor=binding.investor,
    ).select_related("reversal").order_by("-effective_at", "-id")


def interim_payment_activity_data(payment):
    reversal = getattr(payment, "reversal", None)
    return {
        "id": str(payment.pk),
        "period_month": payment.period_month.isoformat(),
        "effective_at": payment.effective_at.isoformat(),
        "amount": format(payment.amount, ".2f"),
        "is_reversed": reversal is not None,
    }


def _self_portal_context(*, actor, company_id):
    company = Tenant.objects.filter(pk=company_id, is_active=True).first()
    if company is None:
        raise NotFound("Investor profile not found.")
    for module_code in (CompanyModuleCode.INVESTMENT, CompanyModuleCode.INVESTOR_PORTAL):
        revision = CompanyModuleState.objects.filter(
            tenant=company, module_code=module_code,
        ).order_by("-version", "-id").first()
        if revision is None or revision.state != CompanyModuleState.State.ENABLED:
            raise NotFound("Investor profile not found.")
    return company, _self_binding(actor=actor, company=company)


def fund_history_activity_data(row):
    return {
        "id": str(row["id"]),
        "effective_at": row["effective_at"].isoformat(),
        "amount": format(row["amount"], ".2f"),
        "activity_type": row["activity_type"],
        "branch_name": row["branch_name"],
        "vehicle_registration": row["vehicle_registration"] or None,
        "source_kind": row.get("source_kind") or None,
        "category_label": row.get("category_label") or None,
    }


def _self_binding(*, actor, company):
    account = _eligible_investor_account(account_id=actor.pk, company=company)
    binding = InvestorAccountBinding.objects.select_related("investor").filter(
        tenant=company, account=account, effective_from__lte=timezone.now(),
        effective_until__isnull=True, investor__tenant=company, investor__is_active=True,
    ).first()
    if binding is None:
        raise NotFound("Investor profile not found.")
    return binding


def _purchase_acquisition_label(purchase_obj):
    if purchase_obj is None:
        return "Vehicle Purchase"
    payments = sorted(purchase_obj.payments.all(), key=lambda row: (row.effective_at, str(row.pk)))
    if not payments:
        return "Vehicle Purchase"
    if any(p.payment_kind in ("FULL", "BALANCE") for p in payments):
        return "Full amount paid for acquisition"
    if any(p.payment_kind == "ADVANCE" for p in payments):
        return "Advance paid for acquisition"
    return "Vehicle Purchase"


def _investor_portal_snapshot(*, company, binding=None, investor=None, actor=None):
    from apps.investment.finance import _add_months, exact_money_difference, summarize_investor_profit_periods
    from apps.vehicles.models import Vehicle
    from apps.vehicles.services import (
        _effective_expense_investor_ids_qs,
        _expense_effective_state,
        _is_expense_stock_returned,
        _purchase_effective_state,
        _sale_handover_state,
        _sale_payment_status,
        get_vehicle_financial_position,
        get_vehicle_image_url,
    )

    if investor is None:
        investor = binding.investor
    position_actor = actor or (binding.account if binding is not None else None)
    credit_rows = with_fund_credit_available(with_effective_fund_credit_state(
        exclude_reversed_fund_credits(InvestorFundCredit.objects.filter(tenant=company))
    )).filter(current_investor_id=investor.pk)
    credit_ids = credit_rows.values("id")
    credit_totals = credit_rows.aggregate(
        total=Sum("effective_amount"), available=Sum("fund_available"),
        review_count=Count("id", filter=Q(fund_available__isnull=True)),
    )
    credit_total = credit_totals["total"] or 0
    first_credit_at = credit_rows.order_by("effective_effective_at", "id").values_list(
        "effective_effective_at", flat=True
    ).first()
    return_total = InvestorPrincipalReturn.objects.filter(
        tenant=company, investor=investor,
    ).aggregate(total=Sum("amount"))["total"] or 0
    use_allocations = InvestorFundUseAllocation.objects.filter(
        tenant=company, credit_id__in=credit_ids,
    )
    use_adjustments = InvestorFundUseAdjustment.objects.filter(
        tenant=company, credit_id__in=credit_ids,
    )
    used_total = use_allocations.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    use_adjustment_total = use_adjustments.aggregate(total=Sum("amount_delta"))["total"] or Decimal("0.00")
    recovered_total = VehicleCapitalRecoveryCreditAllocation.objects.filter(
        tenant=company, credit_id__in=credit_ids, recovery__reversal__isnull=True,
    ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    principal_refund_debit_total = VehiclePrincipalRefundDebit.objects.filter(
        tenant=company, fund_credit_id__in=credit_ids,
    ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    exit_loss_alloc_total = InvestorExitLossAllocation.objects.filter(
        tenant=company, credit_id__in=credit_ids,
    ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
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
    company_loss_restored_total = (
        VehicleCompanyLossFundAllocation.objects.filter(
            tenant=company,
            credit_id__in=credit_ids,
            recovery__reversal__isnull=True,
            result_confirmation__sale__reversal__isnull=True,
        )
        .filter(~Exists(newer_loss_res))
        .aggregate(total=Sum("amount"))["total"]
        or Decimal("0.00")
    )
    corr_recon_plus_total = (
        InvestorFundCreditCorrectionReconciliation.objects.filter(
            tenant=company, credit_id__in=credit_ids,
        ).aggregate(total=Sum("credit_adjustment_amount"))["total"]
        or Decimal("0.00")
    )
    corr_recon_minus_total = (
        InvestorFundCreditCorrectionReconciliation.objects.filter(
            tenant=company, compensating_credit_id__in=credit_ids,
        ).aggregate(total=Sum("credit_adjustment_amount"))["total"]
        or Decimal("0.00")
    )
    exit_overdraft_total = (
        InvestorExitOverdraftAllocation.objects.filter(
            tenant=company, credit_id__in=credit_ids,
        ).aggregate(total=Sum("amount"))["total"]
        or Decimal("0.00")
    )
    overdraft_refill_snap_total = (
        InvestorProfitOverdraftRefill.objects.filter(
            tenant=company, credit_id__in=credit_ids,
        ).aggregate(total=Sum("amount"))["total"]
        or Decimal("0.00")
    )
    with localcontext() as context:
        context.prec = 80
        committed_vehicle_total = (
            Decimal(used_total)
            + Decimal(use_adjustment_total)
            - Decimal(recovered_total)
            - Decimal(company_loss_restored_total)
            - Decimal(corr_recon_plus_total)
            + Decimal(corr_recon_minus_total)
            - Decimal(overdraft_refill_snap_total)
            - Decimal(exit_overdraft_total)
            + Decimal(principal_refund_debit_total)
            + Decimal(exit_loss_alloc_total)
        )
    has_manual_review = InvestorFundCreditCorrection.objects.filter(
        tenant=company, reconciliation__isnull=True,
    ).filter(
        Q(from_investor=investor) | Q(to_investor=investor),
    ).filter(
        # Q133-Q134: never silently move historical use/return rows with a corrected credit.
        Q(credit__use_allocations__isnull=False)
        | Q(credit__return_allocations__isnull=False)
        | Q(credit__capital_recovery_allocations__isnull=False)
    ).exists() or bool(credit_totals["review_count"])

    vehicle_fund_entries = {}
    for use_row in (
        InvestorFundUse.objects.filter(tenant=company, investor=investor)
        .select_related("branch", "purchase", "expense", "expense__category")
        .prefetch_related("purchase__payments")
    ):
        if use_row.purchase_id:
            v_id = use_row.purchase.vehicle_id
            src_kind = "PURCHASE"
            cat_label = _purchase_acquisition_label(use_row.purchase)
        elif use_row.expense_id:
            v_id = use_row.expense.vehicle_id
            src_kind = "EXPENSE"
            cat_label = (
                use_row.expense.category.label
                if use_row.expense.category_id and use_row.expense.category.label
                else (use_row.expense.description or "Vehicle Expense")
            )
        else:
            continue
        vehicle_fund_entries.setdefault(v_id, []).append({
            "_sort": (use_row.effective_at, str(use_row.pk)),
            "id": str(use_row.pk),
            "effective_at": use_row.effective_at.isoformat(),
            "amount": format(-use_row.amount, ".2f"),
            "activity_type": "VEHICLE_COMMITMENT",
            "source_kind": src_kind,
            "category_label": cat_label,
            "branch_name": use_row.branch.name,
        })
    for adj_row in (
        InvestorFundUseAdjustment.objects.filter(tenant=company, credit_id__in=credit_ids)
        .filter(
            Exists(
                InvestorFundUse.objects.filter(
                    tenant=company, investor=investor, purchase_id=OuterRef("purchase_correction__purchase_id"),
                )
            )
            | Exists(
                InvestorFundUse.objects.filter(
                    tenant=company, investor=investor, expense_id=OuterRef("expense_correction__expense_id"),
                )
            )
            | Exists(
                InvestorFundUse.objects.filter(
                    tenant=company, investor=investor, expense_id=OuterRef("expense_reversal__expense_id"),
                )
            )
            | Exists(
                InvestorFundUse.objects.filter(
                    tenant=company, investor=investor, expense_id=OuterRef("expense_refund__expense_id"),
                )
            )
            | Exists(
                InvestorFundUse.objects.filter(
                    tenant=company, investor=investor, purchase_id=OuterRef("purchase_reversal__purchase_id"),
                )
            )
        )
        .select_related(
            "credit__branch",
            "purchase_correction__purchase",
            "purchase_reversal__purchase",
            "expense_correction__expense",
            "expense_correction__category",
            "expense_correction__expense__category",
            "expense_reversal__expense",
            "expense_reversal__expense__category",
            "expense_refund__expense",
            "expense_refund__expense__category",
        )
        .prefetch_related("purchase_correction__purchase__payments", "purchase_reversal__purchase__payments")
    ):
        if adj_row.purchase_correction_id:
            v_id = adj_row.purchase_correction.purchase.vehicle_id
            src_kind = "PURCHASE"
            cat_label = _purchase_acquisition_label(adj_row.purchase_correction.purchase)
        elif adj_row.purchase_reversal_id:
            v_id = adj_row.purchase_reversal.purchase.vehicle_id
            src_kind = "PURCHASE"
            cat_label = "Vehicle Purchase Reversal"
        elif adj_row.expense_correction_id:
            v_id = adj_row.expense_correction.expense.vehicle_id
            src_kind = "EXPENSE"
            cat_label = (
                (adj_row.expense_correction.category.label if adj_row.expense_correction.category_id else None)
                or (
                    adj_row.expense_correction.expense.category.label
                    if adj_row.expense_correction.expense.category_id
                    else None
                )
                or adj_row.expense_correction.description
                or adj_row.expense_correction.expense.description
                or "Vehicle Expense"
            )
        elif adj_row.expense_reversal_id:
            v_id = adj_row.expense_reversal.expense.vehicle_id
            src_kind = "EXPENSE"
            cat_label = (
                (
                    adj_row.expense_reversal.expense.category.label
                    if adj_row.expense_reversal.expense.category_id
                    else None
                )
                or adj_row.expense_reversal.expense.description
                or "Vehicle Expense Reversal"
            )
        elif adj_row.expense_refund_id:
            v_id = adj_row.expense_refund.expense.vehicle_id
            src_kind = "EXPENSE"
            cat_label = (
                (
                    adj_row.expense_refund.expense.category.label
                    if adj_row.expense_refund.expense.category_id
                    else None
                )
                or adj_row.expense_refund.expense.description
                or "Vehicle Expense Stock Return"
            )
        else:
            continue
        vehicle_fund_entries.setdefault(v_id, []).append({
            "_sort": (adj_row.effective_at, str(adj_row.pk)),
            "id": str(adj_row.pk),
            "effective_at": adj_row.effective_at.isoformat(),
            "amount": format(-adj_row.amount_delta, ".2f"),
            "activity_type": "COMMITMENT_ADJUSTMENT",
            "source_kind": src_kind,
            "category_label": cat_label,
            "branch_name": adj_row.credit.branch.name,
        })

    vehicles = []
    latest_results = []
    has_incomplete_capital_recovery = False
    company_running_capital_on_vehicles = Decimal("0.00")
    total_profit_sum = Decimal("0.00")
    investor_profit_sum = Decimal("0.00")
    company_profit_sum = Decimal("0.00")
    gross_total_margin_sum = Decimal("0.00")
    gross_investor_margin_sum = Decimal("0.00")
    gross_company_margin_sum = Decimal("0.00")
    investor_loss_offset_sum = Decimal("0.00")
    confirmed_loss_investor_sum = Decimal("0.00")
    confirmed_loss_company_sum = Decimal("0.00")
    company_profit_deals = []
    provisional_advanced_count = 0
    provisional_collected_total = Decimal("0.00")
    provisional_pending_total = Decimal("0.00")
    confirmed_profit_vehicle_count = 0
    confirmed_vehicle_ids = set(
        VehicleResultConfirmation.objects.filter(
            tenant=company, investor=investor,
        ).values_list("vehicle_id", flat=True)
    )
    portal_vehicles = Vehicle.objects.filter(
        Q(purchase__investor=investor)
        | Q(purchase__corrections__has_investor_override=True, purchase__corrections__investor=investor)
        | Q(direct_expenses__pk__in=_effective_expense_investor_ids_qs(investor.pk))
        | Q(result_confirmations__investor=investor),
        tenant=company,
        is_active=True,
    ).select_related("current_branch", "confirmed_sale", "confirmed_sale__handover_record", "purchase", "purchase__reversal").prefetch_related(
        "purchase__corrections",
        "purchase__payments",
        "confirmed_sale__receipts",
        "confirmed_sale__refunds",
        "confirmed_sale__corrections",
        "direct_expenses__reversal",
        "direct_expenses__corrections",
        "direct_expenses__corrections__investor",
        "direct_expenses__stock_movements",
    ).distinct().order_by("created_at", "id")
    seen_vehicle_ids = set()
    for vehicle_obj in portal_vehicles:
        if vehicle_obj.pk in seen_vehicle_ids:
            continue
        seen_vehicle_ids.add(vehicle_obj.pk)
        purchase_obj = getattr(vehicle_obj, "purchase", None)
        if purchase_obj is not None:
            try:
                purchase_reversed = purchase_obj.reversal is not None
            except (ObjectDoesNotExist, AttributeError):
                purchase_reversed = False
            if purchase_reversed:
                purchase_obj = None
        purchase_state = _purchase_effective_state(purchase_obj) if purchase_obj else None
        owns_effective_purchase = bool(
            purchase_state
            and purchase_state["investor_id"] == investor.pk
            and Decimal(purchase_state["investor_fund_amount"] or "0") > 0
        )
        owns_active_expense = any(
            not _is_expense_stock_returned(row)
            and getattr(row, "reversal", None) is None
            and _expense_effective_state(row)["investor_id"] == investor.pk
            and Decimal(_expense_effective_state(row)["investor_fund_amount"] or "0") > 0
            for row in vehicle_obj.direct_expenses.all()
        )
        if not owns_effective_purchase and not owns_active_expense and vehicle_obj.pk not in confirmed_vehicle_ids:
            continue
        position = get_vehicle_financial_position(
            actor=position_actor, company_id=company.pk,
            vehicle_id=vehicle_obj.pk, authorized_investor_id=investor.pk,
        )
        with localcontext() as context:
            context.prec = 80
            company_running_capital_on_vehicles += Decimal(position["running_capital_cost"] or "0.00")
        confirmed = position["confirmed_result"]
        if (
            confirmed
            and confirmed["is_current"]
            and confirmed["result_kind"] != VehicleResultConfirmation.ResultKind.LOSS
            and Decimal(position["investor_fund_cost"] or "0") > 0
            and not (position.get("capital_recovery") or {}).get("is_complete")
        ):
            has_incomplete_capital_recovery = True

        raw_entries = sorted(
            vehicle_fund_entries.get(vehicle_obj.pk, []),
            key=lambda item: item["_sort"],
            reverse=True,
        )
        fund_entries = [
            {k: v for k, v in item.items() if k != "_sort"}
            for item in raw_entries
        ]
        with localcontext() as context:
            context.prec = 80
            net_committed = sum(
                (-Decimal(item["amount"]) for item in fund_entries),
                Decimal("0.00"),
            )

        sale_obj = getattr(vehicle_obj, "confirmed_sale", None)
        sale_pay_status = _sale_payment_status(sale_obj)
        handover = _sale_handover_state(sale_obj)
        display_status = (
            "SOLD" if sale_pay_status == "PAID"
            else "ADVANCED" if sale_obj is not None
            else "IN_STOCK"
        )
        days_to_handover = None
        if (
            purchase_state is not None
            and handover["is_handed_over"]
            and handover["handover_at"] is not None
        ):
            p_date = timezone.localdate(purchase_state["purchased_at"], INVESTOR_PROFIT_TIME_ZONE)
            h_date = timezone.localdate(handover["handover_at"], INVESTOR_PROFIT_TIME_ZONE)
            days_to_handover = max(0, (h_date - p_date).days)
        acq_cost_dec = Decimal(position["purchase_cost"] or "0.00")
        exp_cost_dec = Decimal(position["vehicle_expense_cost"] or "0.00")
        total_cost_dec = Decimal(position["total_vehicle_cost"] or "0.00")
        sale_price_str = position["sale_price"]
        gross_profit_str = None
        net_profit_str = None
        if sale_price_str is not None:
            with localcontext() as context:
                context.prec = 80
                sp_dec = Decimal(sale_price_str)
                gross_margin_dec = sp_dec - acq_cost_dec
                gross_profit_str = format(gross_margin_dec, ".2f")
                net_profit_str = format(sp_dec - total_cost_dec, ".2f")
                if display_status == "SOLD" or (confirmed and confirmed["is_current"]):
                    pct_raw = position.get("investor_share_percentage_snapshot")
                    if pct_raw is not None:
                        inv_pct = Decimal(pct_raw) / Decimal("100")
                        g_inv = (gross_margin_dec * inv_pct).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                        g_comp = gross_margin_dec - g_inv
                    else:
                        g_inv = Decimal("0.00")
                        g_comp = gross_margin_dec
                    gross_total_margin_sum += gross_margin_dec
                    gross_investor_margin_sum += g_inv
                    gross_company_margin_sum += g_comp
        if sale_obj is not None and display_status == "ADVANCED":
            provisional_advanced_count += 1
            with localcontext() as context:
                context.prec = 80
                provisional_collected_total += Decimal(position["actual_net_collection"] or "0.00")
                provisional_pending_total += Decimal(position["buyer_receivable"] or "0.00")

        portal_vehicle = {
            "vehicle_id": str(vehicle_obj.pk),
            "registration": vehicle_obj.registration,
            "model": vehicle_obj.model,
            "branch_name": vehicle_obj.current_branch.name,
            "image_url": get_vehicle_image_url(vehicle_obj),
            "expected_selling_price": (
                format(vehicle_obj.expected_selling_price, ".2f")
                if vehicle_obj.expected_selling_price is not None
                else None
            ),
            "investor_fund_used": position["investor_fund_cost"],
            "company_running_capital_used": position["running_capital_cost"],
            "acquisition_cost": position["purchase_cost"],
            "sale_price": sale_price_str,
            "expenses_total": position["vehicle_expense_cost"],
            "collected_amount": position["actual_net_collection"] if sale_obj is not None else None,
            "pending_receivable": position["buyer_receivable"] if sale_obj is not None else None,
            "buyer_refund_payable": position["buyer_refund_payable"] if sale_obj is not None else None,
            "gross_profit": gross_profit_str,
            "net_profit": net_profit_str,
            "purchased_at": purchase_state["purchased_at"].isoformat() if purchase_state else None,
            "sold_at": sale_obj.sold_at.isoformat() if sale_obj is not None else None,
            "sale_payment_status": sale_pay_status,
            "display_status": display_status,
            "is_handed_over": handover["is_handed_over"],
            "handover_at": handover["handover_at"].isoformat() if handover["handover_at"] else None,
            "days_to_handover": days_to_handover,
            "fund_entries": fund_entries,
            "fund_entry_count": len(fund_entries),
            "net_committed_amount": format(net_committed, ".2f"),
            "sale_status": position["status"],
            "confirmed_result_status": (
                "CURRENT" if confirmed and confirmed["is_current"]
                else "STALE_REVIEW_REQUIRED" if confirmed else "NOT_CONFIRMED"
            ),
        }
        if confirmed:
            if (
                confirmed["is_current"]
                and confirmed["result_kind"] == VehicleResultConfirmation.ResultKind.PROFIT
            ):
                with localcontext() as context:
                    context.prec = 80
                    total_profit_sum += Decimal(confirmed["result_amount"])
                    investor_profit_sum += Decimal(confirmed["investor_share_amount"])
                    company_profit_sum += Decimal(confirmed["company_share_amount"])
                    investor_loss_offset_sum += Decimal(confirmed["investor_loss_offset_applied"] or "0.00")
                    confirmed_profit_vehicle_count += 1
                    company_profit_deals.append({
                        "vehicle_id": str(vehicle_obj.pk),
                        "registration": vehicle_obj.registration,
                        "model": vehicle_obj.model,
                        "sold_at": position["sale_effective_date"],
                        "gross_profit": gross_profit_str or confirmed["result_amount"],
                        "net_profit": confirmed["result_amount"],
                        "investor_share_amount": confirmed["investor_share_amount"],
                        "company_share_amount": confirmed["company_share_amount"],
                    })
            elif (
                confirmed["is_current"]
                and confirmed["result_kind"] == VehicleResultConfirmation.ResultKind.LOSS
            ):
                with localcontext() as context:
                    context.prec = 80
                    confirmed_loss_investor_sum += Decimal(confirmed["investor_share_amount"])
                    confirmed_loss_company_sum += Decimal(confirmed["company_share_amount"])
            portal_vehicle["confirmed_result"] = {
                "result_kind": confirmed["result_kind"],
                "total_result_amount": confirmed["result_amount"],
                "investor_share_amount": confirmed["investor_share_amount"],
                "company_share_amount": confirmed["company_share_amount"],
                "deal_profit_paid": confirmed["investor_profit_paid"],
                "loss_offset_applied": confirmed["investor_loss_offset_applied"],
                "confirmed_at": confirmed["confirmed_at"],
                "current": confirmed["is_current"],
            }
            latest_results.append({
                "id": str(confirmed["id"]),
                "vehicle_id": str(vehicle_obj.pk),
                "source_version": confirmed["source_version"],
                "sale_id": position["sale_id"],
                "investor_id": str(investor.pk),
                "effective_sale_date": position["sale_effective_date"],
                "status": "CURRENT" if confirmed["is_current"] else "STALE_REVIEW_REQUIRED",
                "deal_profit_paid": confirmed["investor_profit_paid"],
                "loss_offset_applied": confirmed["investor_loss_offset_applied"],
                **portal_vehicle["confirmed_result"],
            })
        vehicles.append(portal_vehicle)

    configurations = list(InvestorInterimConfiguration.objects.filter(
        tenant=company, investor=investor,
    ).order_by("effective_date", "id"))
    today = timezone.localdate(timezone=INVESTOR_PROFIT_TIME_ZONE)
    current_month_start = today.replace(day=1)
    active_interim = next((row for row in reversed(configurations)
                           if row.effective_date <= current_month_start), None)
    exit_requests = InvestorExitRequest.objects.filter(
        tenant=company, investor=investor,
    ).order_by("-created_at", "-id")[:20]

    available_ledger = credit_totals["available"] or Decimal("0.00")
    configured_calendars = list(
        InvestorProfitCalendarConfiguration.objects.filter(
            tenant=company, investor=investor,
        ).order_by("effective_start", "version", "id")
    )
    today = timezone.localdate(timezone=INVESTOR_PROFIT_TIME_ZONE)
    active_calendars = [row for row in configured_calendars if row.effective_start <= today]
    if configured_calendars:
        calendar_versions = [
            {"effective_start": row.effective_start.isoformat(),
             "duration_months": row.duration_months, "version": row.version}
            for row in configured_calendars
        ]
        active_calendar = active_calendars[-1] if active_calendars else configured_calendars[0]
        calendar_start = active_calendar.effective_start.isoformat()
        calendar_duration = active_calendar.duration_months
        calendar_status = "CONFIGURED" if active_calendars else "SCHEDULED"
        calendar_source = "ACCOUNTANT_CONFIGURED"
    else:
        calendar_start = (
            timezone.localdate(first_credit_at, INVESTOR_PROFIT_TIME_ZONE).isoformat()
            if first_credit_at else None
        )
        calendar_versions = (
            [{"effective_start": calendar_start, "duration_months": 6, "version": 1}]
            if calendar_start else []
        )
        calendar_duration = 6 if calendar_start else None
        calendar_status = "DEFAULT_FROM_FIRST_FUND_CREDIT" if calendar_start else "NOT_AVAILABLE"
        calendar_source = "DEFAULT_SIX_MONTHS" if calendar_start else None
    current_results_by_sale = {
        row["sale_id"]: row for row in latest_results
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
            "vehicle_result_id": (
                current["id"] if matching_current_result
                else str(payment.result_confirmation_id)
            ),
            "effective_sale_date": (
                current["effective_sale_date"] if matching_current_result else None
            ),
            "amount": format(payment.amount, ".2f"),
            "effective_at": payment.effective_at.isoformat(),
        })
    interim_payments = [
        {
            "id": str(row.pk),
            "effective_payment_date": timezone.localdate(
                row.effective_at, INVESTOR_PROFIT_TIME_ZONE
            ).isoformat(),
            "amount": format(row.amount, ".2f"),
        }
        for row in InvestorInterimPayment.objects.filter(
            tenant=company, investor=investor, reversal__isnull=True,
        ).order_by("effective_at", "id")
    ]
    current_results_by_sale = {
        row["sale_id"]: row for row in latest_results
        if row.get("sale_id") and row.get("id")
    }
    loss_offsets = []
    for offset in InvestorProfitLossOffset.objects.filter(
        tenant=company, investor=investor, reversal__isnull=True,
    ).select_related("loss_result__sale", "profit_result__sale").order_by("effective_at", "id"):
        loss_result = current_results_by_sale.get(str(offset.loss_result.sale_id))
        profit_result = current_results_by_sale.get(str(offset.profit_result.sale_id))
        valid_link = bool(
            loss_result and profit_result
            and loss_result["status"] == "CURRENT"
            and profit_result["status"] == "CURRENT"
            and loss_result["id"] == str(offset.loss_result_id)
            and profit_result["id"] == str(offset.profit_result_id)
            and loss_result["result_kind"] == VehicleResultConfirmation.ResultKind.LOSS
            and profit_result["result_kind"] == VehicleResultConfirmation.ResultKind.PROFIT
        )
        loss_offsets.append({
            "id": str(offset.pk),
            "loss_result_id": str(offset.loss_result_id),
            "profit_result_id": str(offset.profit_result_id),
            "valid_link": valid_link,
            "effective_sale_date": profit_result["effective_sale_date"] if valid_link else None,
            "amount": format(offset.amount, ".2f"),
        })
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
            "result_confirmation_id": (
                current["id"] if matching_current_result else str(refill.result_confirmation_id)
            ),
            "credit_id": str(refill.credit_id),
            "effective_sale_date": (
                current["effective_sale_date"] if matching_current_result else None
            ),
            "amount": format(refill.amount, ".2f"),
            "effective_at": refill.effective_at.isoformat(),
        })
    profit_periods, unassigned_result_count = summarize_investor_profit_periods(
        latest_results, calendar_versions,
        deal_profit_payments=deal_profit_payments,
        interim_payments=interim_payments,
        loss_offsets=loss_offsets,
        overdraft_refills=overdraft_refills,
    )
    if has_manual_review:
        profit_periods = []
        unassigned_result_count = len(latest_results)
        profit_period_status = "MANUAL_REVIEW_REQUIRED"
    elif not calendar_start:
        profit_period_status = "CALENDAR_NOT_AVAILABLE"
    elif not active_calendars and configured_calendars:
        profit_period_status = "CALENDAR_NOT_ACTIVE"
    elif unassigned_result_count:
        profit_period_status = "REVIEW_REQUIRED"
    else:
        profit_period_status = "CALCULATED_NOT_RECONCILED"
    reconciliations = list(
        InvestorProfitPeriodReconciliation.objects.filter(
            tenant=company, investor=investor,
        ).order_by("period_start", "period_end", "version", "id")
    ) if not has_manual_review else []
    latest_by_period = {}
    for reconciliation in reconciliations:
        latest_by_period[(
            reconciliation.period_start.isoformat(),
            reconciliation.period_end.isoformat(),
        )] = reconciliation

    def confirmed_snapshot(reconciliation, *, current_position=None):
        pending_adjustment = None
        if current_position is not None:
            pending_adjustment = format(
                exact_money_difference(current_position, reconciliation.net_position), ".2f",
            )
        return {
            "version": reconciliation.version,
            "confirmed_at": reconciliation.confirmed_at.isoformat(),
            "gross_investor_profit": format(reconciliation.gross_investor_profit, ".2f"),
            "investor_loss_share": format(reconciliation.investor_loss_share, ".2f"),
            "deal_profit_paid": format(reconciliation.deal_profit_paid, ".2f"),
            "interim_paid": format(reconciliation.interim_paid, ".2f"),
            "loss_offset_applied": format(reconciliation.loss_offset_applied, ".2f"),
            "net_position": format(reconciliation.net_position, ".2f"),
            "restatement_adjustment": format(reconciliation.restatement_adjustment, ".2f"),
            "pending_restatement_adjustment": pending_adjustment,
            "notice": "Confirmed calculation snapshot only; not a payable, payment, or final settlement.",
        }

    display_profit_periods = []
    for row in profit_periods:
        key = (row["period_start"], row["period_end"])
        current_position = exact_money_difference(
            row["gross_investor_profit"], row["deal_profit_paid"],
            row["interim_paid"], row["loss_offset_applied"],
        )
        latest = latest_by_period.get(key)
        source_matches = bool(latest and latest.source_version == row["source_version"])
        display_profit_periods.append({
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
            "status": "CALCULATED_NOT_RECONCILED",
            "paid_status": "NOT_RECONCILED",
            "reconciliation_status": (
                "RECONCILED" if source_matches
                else "RESTATEMENT_REQUIRED" if latest
                else "NOT_RECONCILED"
            ),
            "confirmed_snapshot": (
                confirmed_snapshot(
                    latest,
                    current_position=current_position if not source_matches else None,
                ) if latest else None
            ),
        })
    current_period_keys = {
        (row["period_start"], row["period_end"]) for row in display_profit_periods
    }
    for key, latest in latest_by_period.items():
        if key in current_period_keys:
            continue
        display_profit_periods.append({
            "period_start": key[0],
            "period_end": key[1],
            "duration_months": latest.duration_months,
            "gross_investor_profit": format(latest.gross_investor_profit, ".2f"),
            "investor_loss_share": format(latest.investor_loss_share, ".2f"),
            "deal_profit_paid": format(latest.deal_profit_paid, ".2f"),
            "interim_paid": format(latest.interim_paid, ".2f"),
            "loss_offset_applied": format(latest.loss_offset_applied, ".2f"),
            "overdraft_refill_applied": "0.00",
            "result_count": latest.result_count,
            "status": "SOURCE_REVIEW_REQUIRED",
            "paid_status": "NOT_RECONCILED",
            "reconciliation_status": "SOURCE_REVIEW_REQUIRED",
            "confirmed_snapshot": confirmed_snapshot(latest),
        })
    display_profit_periods.sort(key=lambda row: (row["period_start"], row["period_end"]))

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
    exit_od_profit_offset_by_period = {}
    future_recovered, future_applied = {}, {}
    with localcontext() as context:
        context.prec = 80
        for row in InvestorExitProfitPayment.objects.filter(
            tenant=company, exit_request__investor=investor,
        ).values("position__reconciliation__period_start", "position__reconciliation__period_end").annotate(total=Sum("amount")):
            pkey = (row["position__reconciliation__period_start"].isoformat(), row["position__reconciliation__period_end"].isoformat())
            profit_paid_by_period[pkey] = profit_paid_by_period.get(pkey, Decimal("0.00")) + Decimal(row["total"])
        for row in InvestorExitOverdraftSettlement.objects.filter(
            tenant=company,
            source=InvestorExitOverdraftSettlement.Source.PROFIT_OFFSET,
            position__reconciliation__investor=investor,
        ).values("position__reconciliation__period_start", "position__reconciliation__period_end").annotate(total=Sum("amount")):
            pkey = (row["position__reconciliation__period_start"].isoformat(), row["position__reconciliation__period_end"].isoformat())
            exit_od_profit_offset_by_period[pkey] = exit_od_profit_offset_by_period.get(pkey, Decimal("0.00")) + Decimal(row["total"])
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
    if not has_manual_review:
        for confirmed_position in InvestorProfitPeriodPosition.objects.filter(
            tenant=company, reconciliation__investor=investor,
        ).select_related("reconciliation").order_by("reconciliation__version"):
            calculation = confirmed_position.reconciliation
            confirmed_positions[(calculation.period_start.isoformat(), calculation.period_end.isoformat())] = confirmed_position
    for period in display_profit_periods:
        pkey = (period["period_start"], period["period_end"])
        confirmed_position = confirmed_positions.get(pkey)
        latest = latest_by_period.get(pkey)
        if confirmed_position and latest:
            exit_settled = exit_overpayment_settled_by_period.get(pkey, Decimal("0"))
            pos_raw = position_data(
                confirmed_position,
                is_current=bool(
                    not unassigned_result_count
                    and period["reconciliation_status"] == "RECONCILED"
                    and str(latest.pk) == str(confirmed_position.reconciliation_id)
                ),
                recovery_received=recovery_received_by_period.get(pkey, Decimal("0")),
                profit_paid=profit_paid_by_period.get(pkey, Decimal("0")),
                future_recovered=future_recovered.get(pkey, Decimal("0")),
                future_applied=future_applied.get(pkey, Decimal("0")),
                exit_overpayment_settled=exit_settled,
                overdraft_refill_applied=Decimal(period.get("overdraft_refill_applied") or "0"),
                exit_overdraft_profit_offset=exit_od_profit_offset_by_period.get(pkey, Decimal("0")),
            )
            period["confirmed_position"] = {
                "id": pos_raw["id"],
                "kind": pos_raw["kind"],
                "amount": pos_raw["amount"],
                "repaid": pos_raw["repaid"],
                "profit_paid": pos_raw["profit_paid"],
                "recovery_received": pos_raw["recovery_received"],
                "future_profit_recovered": pos_raw["future_profit_recovered"],
                "future_profit_applied": pos_raw["future_profit_applied"],
                "exit_overpayment_settled": format(exit_settled, ".2f"),
                "overdraft_refill_applied": pos_raw["overdraft_refill_applied"],
                "exit_overdraft_profit_offset": pos_raw["exit_overdraft_profit_offset"],
                "is_current": pos_raw["is_current"],
                "confirmed_at": pos_raw["confirmed_at"],
            }
            if pos_raw["kind"] == "BALANCED":
                period["paid_status"] = "PAID"
            elif pos_raw["kind"] == "PAYABLE":
                settled_after = (
                    Decimal(pos_raw["profit_paid"])
                    + Decimal(pos_raw["future_profit_applied"])
                    + Decimal(pos_raw["exit_overdraft_profit_offset"])
                )
                prior_paid = (
                    Decimal(period["deal_profit_paid"])
                    + Decimal(period["interim_paid"])
                    + Decimal(period["loss_offset_applied"])
                    + Decimal(period.get("overdraft_refill_applied") or "0")
                )
                period["paid_status"] = "PARTIALLY_PAID" if (settled_after + prior_paid) > 0 else "NO_PAYMENT"
            else:
                recovered_after = (
                    Decimal(pos_raw["recovery_received"])
                    + Decimal(pos_raw["future_profit_recovered"])
                    + exit_settled
                )
                period["paid_status"] = (
                    "PARTIALLY_RECOVERED" if recovered_after > 0 else "OVERPAID_RECOVERY_PENDING"
                )
        else:
            period["confirmed_position"] = None

    if has_manual_review:
        profit_period_status = "MANUAL_REVIEW_REQUIRED"
    elif not calendar_start:
        profit_period_status = "CALENDAR_NOT_AVAILABLE"
    elif not active_calendars and configured_calendars:
        profit_period_status = "CALENDAR_NOT_ACTIVE"
    elif unassigned_result_count or any(
        row["reconciliation_status"] == "SOURCE_REVIEW_REQUIRED"
        for row in display_profit_periods
    ):
        profit_period_status = "REVIEW_REQUIRED"
    elif any(row["reconciliation_status"] == "RESTATEMENT_REQUIRED" for row in display_profit_periods):
        profit_period_status = "RESTATEMENT_REQUIRED"
    elif display_profit_periods and all(
        row["reconciliation_status"] == "RECONCILED" for row in display_profit_periods
    ):
        profit_period_status = "RECONCILED"
    else:
        profit_period_status = "CALCULATED_NOT_RECONCILED"

    exit_list = list(exit_requests)
    active_exit = next((r for r in exit_list if r.status in (InvestorExitRequest.Status.REQUESTED, InvestorExitRequest.Status.CANCELLATION_PENDING)), None)
    latest_settled = next((r for r in exit_list if r.status == InvestorExitRequest.Status.SETTLED), None)
    if latest_settled is None:
        latest_settled_closure = InvestorExitSettlementClosure.objects.filter(
            tenant=company, exit_request__investor=investor,
        ).select_related("exit_request").first()
        if latest_settled_closure is not None:
            latest_settled = latest_settled_closure.exit_request
    has_stale_result = any(row.get("status") == "STALE_REVIEW_REQUIRED" for row in latest_results)

    # Compute Investor Interim due summary (IST monthly schedule)
    interim_due_items = []
    interim_due_total = Decimal("0.00")
    interim_accrual_blocked = bool(active_exit or latest_settled or has_stale_result)
    if configurations and not interim_accrual_blocked:
        paid_month_map = {
            row["period_month"]: row["total"] or Decimal("0.00")
            for row in InvestorInterimPayment.objects.filter(
                tenant=company, investor=investor, reversal__isnull=True,
            ).values("period_month").annotate(total=Sum("amount"))
        }
        latest_schedule_actions = {}
        for act in InvestorInterimScheduleAction.objects.filter(
            tenant=company, investor=investor,
        ).order_by("-created_at", "-id"):
            if act.period_month not in latest_schedule_actions:
                latest_schedule_actions[act.period_month] = act
        current_month_idx = current_month_start.year * 12 + (current_month_start.month - 1)
        first_month = configurations[0].effective_date.replace(day=1)
        start_idx = max(
            first_month.year * 12 + (first_month.month - 1),
            current_month_idx - 23,
        )
        for idx in range(start_idx, current_month_idx + 1):
            yr, m_zero = divmod(idx, 12)
            month_date = first_month.replace(year=yr, month=m_zero + 1, day=1)
            latest_act = latest_schedule_actions.get(month_date)
            if latest_act and latest_act.action_type == InvestorInterimScheduleAction.ActionType.SKIP:
                continue
            active_cfg = None
            for cfg in configurations:
                if cfg.effective_date <= month_date:
                    active_cfg = cfg
                else:
                    break
            if active_cfg is None or active_cfg.amount <= 0:
                continue
            paid_m = paid_month_map.get(month_date, Decimal("0.00"))
            remaining_m = exact_money_difference(active_cfg.amount, paid_m)
            if remaining_m > 0:
                interim_due_total += remaining_m
                interim_due_items.append({
                    "period_month": month_date.isoformat(),
                    "period_label": month_date.strftime("%b %Y"),
                    "configured_amount": format(active_cfg.amount, ".2f"),
                    "paid_amount": format(paid_m, ".2f"),
                    "remaining_amount": format(remaining_m, ".2f"),
                })
        interim_due_items.sort(key=lambda item: item["period_month"], reverse=True)
    if not active_interim:
        interim_payout_status = "NOT_CONFIGURED"
    elif interim_accrual_blocked:
        interim_payout_status = "NOT_RECONCILED"
    elif not interim_due_items:
        interim_payout_status = "UP_TO_DATE"
    elif any(Decimal(item["paid_amount"]) > 0 for item in interim_due_items):
        interim_payout_status = "PARTIALLY_PAID"
    else:
        interim_payout_status = "DUE"

    exit_focus = active_exit or latest_settled
    exit_settlement_summary = None
    exit_sources_ready = False
    if exit_focus is not None and not has_manual_review:
        offsets_by_loss = {
            row["loss_result_id"]: row["total"]
            for row in InvestorProfitLossOffset.objects.filter(
                tenant=company, investor=investor, reversal__isnull=True,
            ).values("loss_result_id").annotate(total=Sum("amount"))
        }
        applied_by_loss = {
            row["loss_result_id"]: row["total"]
            for row in InvestorExitLossApplication.objects.filter(
                tenant=company, exit_request__investor=investor,
            ).values("loss_result_id").annotate(total=Sum("amount"))
        }
        residual_loss = Decimal("0.00")
        has_vehicle_blocker = False
        for v_row in vehicles:
            if v_row["sale_status"] in ("NOT_PURCHASED", "NOT_SOLD", "PROVISIONAL_COLLECTION", "REFUND_PENDING"):
                has_vehicle_blocker = True
            if v_row["confirmed_result_status"] != "CURRENT":
                has_vehicle_blocker = True
        from apps.investment.services import _effective_offsetable_investor_loss

        loss_result_objs = {
            str(r.pk): r for r in VehicleResultConfirmation.objects.filter(
                tenant=company, investor=investor, result_kind="LOSS",
            )
        }
        for res_row in latest_results:
            if res_row["status"] == "CURRENT" and res_row["result_kind"] == "LOSS":
                from uuid import UUID
                rid = UUID(res_row["id"])
                loss_obj = loss_result_objs.get(res_row["id"])
                offsetable_loss, _ = (
                    _effective_offsetable_investor_loss(company=company, loss_result=loss_obj)
                    if loss_obj is not None
                    else (abs(Decimal(res_row["investor_share_amount"])), Decimal("0.00"))
                )
                outstanding = max(
                    Decimal("0.00"),
                    exact_money_difference(
                        offsetable_loss,
                        offsets_by_loss.get(rid, Decimal("0.00")),
                        applied_by_loss.get(rid, Decimal("0.00")),
                    ),
                )
                residual_loss += outstanding
        positions_ready = bool(
            not unassigned_result_count
            and all(p.get("confirmed_position") and p["confirmed_position"]["is_current"] for p in display_profit_periods)
        )
        exit_sources_ready = bool(
            active_exit
            and not has_vehicle_blocker
            and not has_incomplete_capital_recovery
            and positions_ready
            and residual_loss == 0
        )
        try:
            closure_obj = exit_focus.settlement_closure
        except ObjectDoesNotExist:
            closure_obj = None
        overpayment_summaries = []
        for disp in exit_focus.overpayment_dispositions.prefetch_related(
            "repayments__corrections",
            "refunds",
            "excess_choices",
        ).order_by("created_at", "id"):
            repaid_sum = Decimal("0.00")
            for rep in disp.repayments.all():
                corrs = sorted(rep.corrections.all(), key=lambda c: (c.version, str(c.id)))
                latest_corr = corrs[-1] if corrs else None
                repaid_sum += Decimal(latest_corr.applied_amount if latest_corr else rep.amount)
            if disp.disposition == "WAIVE":
                remaining_open = Decimal("0.00")
                excess_amt = repaid_sum
            else:
                remaining_open = max(Decimal("0.00"), disp.original_amount - repaid_sum)
                excess_amt = max(Decimal("0.00"), repaid_sum - disp.original_amount)
            refunded_sum = sum((Decimal(ref.amount) for ref in disp.refunds.all()), Decimal("0.00"))
            choices = sorted(disp.excess_choices.all(), key=lambda c: (c.version, str(c.id)))
            latest_choice = choices[-1] if choices else None
            overpayment_summaries.append({
                "id": str(disp.pk),
                "disposition": disp.disposition,
                "original_amount": format(disp.original_amount, ".2f"),
                "repaid_total": format(repaid_sum, ".2f"),
                "remaining_balance": format(remaining_open, ".2f"),
                "excess_amount": format(excess_amt, ".2f"),
                "excess_choice": latest_choice.choice if latest_choice else None,
                "refunded_total": format(refunded_sum, ".2f"),
                "due_back_remaining": format(max(Decimal("0.00"), excess_amt - refunded_sum), ".2f"),
            })
        exit_settlement_summary = {
            "exit_request_id": str(exit_focus.pk),
            "status": exit_focus.status,
            "principal_available": format(available_ledger, ".2f"),
            "residual_confirmed_loss": format(residual_loss, ".2f"),
            "closure": {
                "closed_at": closure_obj.closed_at.isoformat(),
                "is_early_closure": closure_obj.is_early_closure,
            } if closure_obj else None,
            "overpayment_dispositions": overpayment_summaries,
        }

    if has_manual_review:
        fund_status = "MANUAL_REVIEW_REQUIRED"
        withdrawal_eligible = False
    elif latest_settled and not active_exit:
        fund_status = "EXIT_SETTLED"
        withdrawal_eligible = False
    elif active_exit:
        fund_status = "EXIT_IN_PROGRESS"
        withdrawal_eligible = bool(available_ledger > 0 and exit_sources_ready)
    elif display_profit_periods and profit_period_status == "RECONCILED" and all(
        p.get("confirmed_position") and p["confirmed_position"]["is_current"] for p in display_profit_periods
    ):
        fund_status = "RECONCILED"
        withdrawal_eligible = False
    else:
        fund_status = "ACTIVE"
        withdrawal_eligible = False

    # 1. Granular Expense & Acquisition Breakdown across Investor-funded entries
    breakdown_map = {}
    for v_entries in vehicle_fund_entries.values():
        for entry in v_entries:
            cat_name = entry.get("category_label") or "Vehicle Expense"
            src_kind = entry.get("source_kind") or "EXPENSE"
            key = (src_kind, cat_name)
            bucket = breakdown_map.setdefault(
                key, {"category": cat_name, "source_kind": src_kind, "amount": Decimal("0.00"), "entry_count": 0}
            )
            with localcontext() as context:
                context.prec = 80
                bucket["amount"] += -Decimal(entry["amount"])
            bucket["entry_count"] += 1
    expense_breakdown = sorted(
        (
            {
                "category": item["category"],
                "source_kind": item["source_kind"],
                "amount": format(item["amount"], ".2f"),
                "entry_count": item["entry_count"],
            }
            for item in breakdown_map.values()
            if item["amount"] > 0
        ),
        key=lambda item: Decimal(item["amount"]),
        reverse=True,
    )

    # 2. 12-Month Sales & Net Profit Tracker (IST trailing 12 calendar months)
    current_ym_idx = today.year * 12 + (today.month - 1)
    months_12 = []
    month_lookup = {}
    for offset in range(11, -1, -1):
        idx = current_ym_idx - offset
        yr, m_zero = divmod(idx, 12)
        m_num = m_zero + 1
        ym_key = f"{yr:04d}-{m_num:02d}"
        label = today.replace(year=yr, month=m_num, day=1).strftime("%b").upper()
        bucket = {
            "key": ym_key,
            "label": label,
            "year": yr,
            "sold_count": 0,
            "advanced_count": 0,
            "net_profit": Decimal("0.00"),
            "company_profit": Decimal("0.00"),
            "total_net_profit": Decimal("0.00"),
        }
        months_12.append(bucket)
        month_lookup[ym_key] = bucket

    for v_row in vehicles:
        if v_row["sold_at"]:
            sold_ym = timezone.localdate(
                timezone.datetime.fromisoformat(v_row["sold_at"]), INVESTOR_PROFIT_TIME_ZONE
            ).strftime("%Y-%m")
            bucket = month_lookup.get(sold_ym)
            if bucket is not None:
                if v_row["display_status"] == "SOLD":
                    bucket["sold_count"] += 1
                elif v_row["display_status"] == "ADVANCED":
                    bucket["advanced_count"] += 1
                conf = v_row.get("confirmed_result")
                if conf and conf.get("current"):
                    with localcontext() as context:
                        context.prec = 80
                        if conf["result_kind"] == VehicleResultConfirmation.ResultKind.PROFIT:
                            inv_net = Decimal(conf["investor_share_amount"])
                            comp_net = Decimal(conf.get("company_share_amount") or "0.00")
                            bucket["net_profit"] += inv_net
                            bucket["company_profit"] += comp_net
                            bucket["total_net_profit"] += inv_net + comp_net
                        elif conf["result_kind"] == VehicleResultConfirmation.ResultKind.LOSS:
                            inv_loss = Decimal(conf["investor_share_amount"])
                            comp_loss = Decimal(conf.get("company_share_amount") or "0.00")
                            bucket["net_profit"] += inv_loss
                            bucket["company_profit"] += comp_loss
                            bucket["total_net_profit"] += inv_loss + comp_loss

    monthly_performance_12m = [
        {
            "key": b["key"],
            "label": b["label"],
            "year": b["year"],
            "sold_count": b["sold_count"],
            "advanced_count": b["advanced_count"],
            "net_profit": format(b["net_profit"], ".2f"),
            "company_profit": format(b["company_profit"], ".2f"),
            "total_net_profit": format(b["total_net_profit"], ".2f"),
        }
        for b in months_12
    ]

    # 3. Gross vs Net Profit Summary (excluding Monthly Interim)
    with localcontext() as context:
        context.prec = 80
        net_investor_profit_sum = investor_profit_sum + confirmed_loss_investor_sum
        net_company_profit_sum = company_profit_sum + confirmed_loss_company_sum
        net_total_profit_sum = net_investor_profit_sum + net_company_profit_sum

    # 4. Returns Performance consolidation windows (3M, 6M, 1Y, 2Y, 3Y)
    returns_performance = []
    for period_key, period_months in (("3M", 3), ("6M", 6), ("1Y", 12), ("2Y", 24), ("3Y", 36)):
        cutoff_idx = current_ym_idx - period_months + 1
        c_yr, c_m_zero = divmod(cutoff_idx, 12)
        cutoff_date = today.replace(year=c_yr, month=c_m_zero + 1, day=1)
        window_committed = Decimal("0.00")
        window_net_profit = Decimal("0.00")
        window_vehicle_count = 0
        window_sold_count = 0
        for v_row in vehicles:
            s_date = (
                timezone.localdate(timezone.datetime.fromisoformat(v_row["sold_at"]), INVESTOR_PROFIT_TIME_ZONE)
                if v_row["sold_at"] else None
            )
            conf = v_row.get("confirmed_result")
            is_settled_or_sold = bool(
                v_row["display_status"] == "SOLD"
                or (conf and conf.get("current"))
            )
            if not is_settled_or_sold:
                continue
            if s_date is not None and s_date < cutoff_date:
                continue
            window_vehicle_count += 1
            if v_row["display_status"] == "SOLD":
                window_sold_count += 1
            with localcontext() as context:
                context.prec = 80
                window_committed += Decimal(v_row["investor_fund_used"] or "0.00")
            if conf and conf.get("current"):
                with localcontext() as context:
                    context.prec = 80
                    if conf["result_kind"] == VehicleResultConfirmation.ResultKind.PROFIT:
                        window_net_profit += Decimal(conf["investor_share_amount"])
                    elif conf["result_kind"] == VehicleResultConfirmation.ResultKind.LOSS:
                        window_net_profit += Decimal(conf["investor_share_amount"])
        window_interim = Decimal("0.00")
        for ip in interim_payments:
            ip_date = timezone.datetime.fromisoformat(ip["effective_payment_date"]).date()
            if ip_date >= cutoff_date:
                window_interim += Decimal(ip["amount"])
        if window_committed > 0:
            with localcontext() as context:
                context.prec = 80
                raw_pct = (window_net_profit / window_committed) * Decimal("100")
                actual_return_pct = raw_pct.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        else:
            actual_return_pct = Decimal("0.00")
        returns_performance.append({
            "period": period_key,
            "months": period_months,
            "committed_capital": format(window_committed, ".2f"),
            "absolute_net_profit": format(window_net_profit, ".2f"),
            "actual_return_pct": format(actual_return_pct, ".2f"),
            "interim_paid_total": format(window_interim, ".2f"),
            "vehicle_count": window_vehicle_count,
            "sold_count": window_sold_count,
        })

    return {
        "investor_id": str(investor.pk),
        "name": investor.name,
        "binding_id": str(binding.pk) if binding is not None else None,
        "fund_position": {
            "credit_total": None if has_manual_review else format(credit_total, ".2f"),
            "principal_return_total": None if has_manual_review else format(return_total, ".2f"),
            "committed_vehicle_total": None if has_manual_review else format(committed_vehicle_total, ".2f"),
            "use_adjustment_total": None if has_manual_review else format(use_adjustment_total, ".2f"),
            "ledger_available_amount": None if has_manual_review else format(available_ledger, ".2f"),
            "company_capital_overdraft": (
                "0.00" if (has_manual_review or available_ledger >= 0) else format(abs(available_ledger), ".2f")
            ),
            "company_running_capital_on_vehicles": format(company_running_capital_on_vehicles, ".2f"),
            "withdrawal_eligible": withdrawal_eligible,
            "status": fund_status,
        },
        "expense_breakdown": expense_breakdown,
        "vehicles": vehicles,
        "interim": {
            "status": "CONFIGURED" if active_interim else "NOT_CONFIGURED",
            "monthly_amount": format(active_interim.amount, ".2f") if active_interim else None,
            "effective_date": active_interim.effective_date.isoformat() if active_interim else None,
            "payout_status": interim_payout_status,
            "due_count": len(interim_due_items),
            "due_total": format(interim_due_total, ".2f"),
            "due_items": interim_due_items,
        },
        "vehicle_results": latest_results,
        "profit_calendar": {
            "status": calendar_status,
            "start_date": calendar_start,
            "duration_months": calendar_duration,
            "source": calendar_source,
        },
        "profit_period_status": profit_period_status,
        "profit_periods": display_profit_periods,
        "profit_summary": None if has_manual_review else {
            "total_profit": format(total_profit_sum, ".2f"),
            "investor_profit": format(investor_profit_sum, ".2f"),
            "company_profit": format(company_profit_sum, ".2f"),
            "confirmed_profit_vehicle_count": confirmed_profit_vehicle_count,
            "gross": {
                "total_profit": format(gross_total_margin_sum, ".2f"),
                "investor_profit": format(gross_investor_margin_sum, ".2f"),
                "company_profit": format(gross_company_margin_sum, ".2f"),
            },
            "net": {
                "total_profit": format(net_total_profit_sum, ".2f"),
                "investor_profit": format(net_investor_profit_sum, ".2f"),
                "company_profit": format(net_company_profit_sum, ".2f"),
            },
            "company_profit_deals": company_profit_deals,
            "provisional_advanced_count": provisional_advanced_count,
            "provisional_collected_total": format(provisional_collected_total, ".2f"),
            "provisional_pending_total": format(provisional_pending_total, ".2f"),
        },
        "monthly_performance_12m": monthly_performance_12m,
        "returns_performance": returns_performance,
        "unassigned_result_count": unassigned_result_count,
        "exit_requests": [_exit_request_data(row) for row in exit_list],
        "exit_settlement": exit_settlement_summary,
    }


def _exit_request_data(row):
    from apps.investment.finance import _add_months

    # Exit requests are recorded in UTC; calendar-month arithmetic preserves
    # the original UTC time and clamps an unavailable month-end date.
    request_time = row.created_at.astimezone(datetime_timezone.utc)
    initial_date = _add_months(request_time.date(), 3)
    initial_deadline = request_time.replace(year=initial_date.year, month=initial_date.month, day=initial_date.day)
    extensions = list(row.notice_extensions.order_by("version", "id"))
    try:
        closure = row.settlement_closure
    except ObjectDoesNotExist:
        closure = None
    cancellation_reason = None
    if row.status == InvestorExitRequest.Status.CANCELLATION_PENDING:
        latest_cancel = (
            row.history.filter(action=InvestorExitRequestHistory.Action.CANCELLATION_REQUESTED)
            .order_by("-version", "-id")
            .first()
        )
        if latest_cancel is not None:
            cancellation_reason = latest_cancel.reason
    return {
        "id": str(row.pk),
        "status": row.status,
        "cancellation_reason": cancellation_reason,
        "terms_version": row.terms_version,
        "terms_accepted_at": row.terms_accepted_at.isoformat(),
        "requested_at": row.created_at.isoformat(),
        "initial_notice_deadline": initial_deadline.isoformat(),
        "notice_deadline": (extensions[-1].deadline if extensions else initial_deadline).isoformat(),
        "notice_extensions": [{"id": str(item.pk), "version": item.version,
                               "previous_deadline": item.previous_deadline.isoformat(),
                               "deadline": item.deadline.isoformat(), "reason": item.reason,
                               "recorded_at": item.created_at.isoformat()} for item in extensions],
        "closure": {
            "closed_at": closure.closed_at.isoformat(),
            "is_early_closure": closure.is_early_closure,
        } if closure else None,
        "history": [
            {
                "version": event.version,
                "action": event.action,
                "previous_status": event.previous_status or None,
                "new_status": event.new_status,
                "reason": event.reason,
                "recorded_at": event.created_at.isoformat(),
            }
            for event in row.history.order_by("version", "id")
        ],
    }


def extend_exit_notice(*, actor, company_id, investor_id, exit_request_id, deadline, reason, key, path):
    reason = reason.strip()
    body = {"investor_id": str(investor_id), "exit_request_id": str(exit_request_id),
            "deadline": deadline.isoformat(), "reason": reason}

    def operation(company, _branch, revisions, locked_actor):
        investor = Investor.objects.select_for_update().filter(tenant=company, pk=investor_id, is_active=True).first()
        if investor is None:
            raise NotFound("Investor Exit request not found.")
        request = InvestorExitRequest.objects.select_for_update().filter(
            tenant=company, investor=investor, pk=exit_request_id,
            status__in=(InvestorExitRequest.Status.REQUESTED, InvestorExitRequest.Status.CANCELLATION_PENDING),
        ).first()
        if request is None:
            raise NotFound("Open Investor Exit request not found.")
        current = _exit_request_data(request)
        from django.utils.dateparse import parse_datetime
        previous = parse_datetime(current["notice_deadline"])
        if deadline <= previous:
            raise DomainConflict("The new deadline must be later than the current notice deadline.", code="EXIT_NOTICE_NOT_EXTENDED")
        extension = InvestorExitNoticeExtension.objects.create(
            tenant=company, exit_request=request, version=len(current["notice_extensions"]) + 1,
            previous_deadline=previous, deadline=deadline, reason=reason, actor=locked_actor,
            investment_module_revision=revisions[CompanyModuleCode.INVESTMENT],
        )
        record_event(action="investment.exit.notice.extend", actor=locked_actor, subject=locked_actor,
                     company=company, resource=extension, reason=reason,
                     metadata={"exit_request_id": str(request.pk), "investor_id": str(investor.pk),
                               "extension_id": str(extension.pk), "version": extension.version,
                               "previous_deadline": previous.isoformat(), "deadline": deadline.isoformat()})
        return DomainMutationResult(201, {"id": str(extension.pk), "version": extension.version,
                                          "previous_deadline": previous.isoformat(),
                                          "deadline": extension.deadline.isoformat(), "reason": reason})

    return execute_domain_mutation(
        actor=actor, company_id=company_id, method="POST", path=path, key=key,
        body=body, action="investment.exit.notice.extend", module_codes=(CompanyModuleCode.INVESTMENT,),
        idempotency_model=InvestmentIdempotencyRecord, operation=operation,
    )


def _assert_exit_cancellable(*, company, exit_request):
    if InvestorExitSettlementClosure.objects.filter(tenant=company, exit_request=exit_request).exists():
        raise DomainConflict(
            "Exit cancellation is unavailable once Exit settlement has been closed.",
            code="EXIT_SETTLEMENT_ALREADY_STARTED",
        )


def submit_exit_request(*, actor, company_id, key, path):
    body = {"terms_accepted": True, "terms_version": EXIT_TERMS_VERSION}

    def operation(company, _branch, _revisions, locked_actor):
        binding = _self_binding(actor=locked_actor, company=company)
        investor = Investor.objects.select_for_update().get(
            tenant=company, pk=binding.investor_id, is_active=True,
        )
        if InvestorExitRequest.objects.filter(
            tenant=company, investor=investor,
            status=InvestorExitRequest.Status.SETTLED,
        ).exists() or InvestorExitSettlementClosure.objects.filter(
            tenant=company, exit_request__investor=investor,
        ).exists():
            raise DomainConflict(
                "Exit settlement has already been completed for this Investor.",
                code="INVESTOR_EXIT_SETTLED",
            )
        if InvestorExitRequest.objects.filter(
            tenant=company, investor=investor,
            status__in=(InvestorExitRequest.Status.REQUESTED,
                        InvestorExitRequest.Status.CANCELLATION_PENDING),
        ).exists():
            raise DomainConflict(
                "An open Exit request already exists for this Investor.",
                code="INVESTOR_EXIT_REQUEST_OPEN",
            )
        request = InvestorExitRequest.objects.create(
            tenant=company, investor=investor,
            status=InvestorExitRequest.Status.REQUESTED,
            terms_version=EXIT_TERMS_VERSION, requested_by=locked_actor,
            investment_module_revision=_revisions[CompanyModuleCode.INVESTMENT],
            portal_module_revision=_revisions[CompanyModuleCode.INVESTOR_PORTAL],
        )
        InvestorExitRequestHistory.objects.create(
            tenant=company, exit_request=request, version=1,
            action=InvestorExitRequestHistory.Action.SUBMITTED,
            new_status=request.status, actor=locked_actor,
        )
        record_event(
            action="investor.portal.exit.request", actor=locked_actor,
            subject=locked_actor, company=company, resource=request,
            metadata={"exit_request_id": str(request.pk),
                      "investor_id": str(investor.pk), "terms_version": EXIT_TERMS_VERSION,
                      "status": request.status},
        )
        return DomainMutationResult(201, _exit_request_data(request))

    return execute_domain_mutation(
        actor=actor, company_id=company_id, method="POST", path=path, key=key,
        body=body, action="investment.portal.exit.request",
        module_codes=(CompanyModuleCode.INVESTMENT, CompanyModuleCode.INVESTOR_PORTAL),
        idempotency_model=InvestmentIdempotencyRecord, operation=operation,
    )


def request_exit_cancellation(*, actor, company_id, exit_request_id, reason="", key, path):
    reason = reason.strip()
    body = {"exit_request_id": str(exit_request_id), "reason": reason}

    def operation(company, _branch, _revisions, locked_actor):
        binding = _self_binding(actor=locked_actor, company=company)
        investor = Investor.objects.select_for_update().get(
            tenant=company, pk=binding.investor_id, is_active=True,
        )
        request = InvestorExitRequest.objects.select_for_update().filter(
            tenant=company, pk=exit_request_id, investor=investor,
            status=InvestorExitRequest.Status.REQUESTED,
        ).first()
        if request is None:
            raise NotFound("Open Exit request not found.")
        _assert_exit_cancellable(company=company, exit_request=request)
        version = request.history.aggregate(max_version=Max("version"))["max_version"] or 0
        InvestorExitRequest.objects.filter(pk=request.pk, tenant=company).update(
            status=InvestorExitRequest.Status.CANCELLATION_PENDING,
            updated_at=timezone.now(),
        )
        InvestorExitRequestHistory.objects.create(
            tenant=company, exit_request=request, version=version + 1,
            action=InvestorExitRequestHistory.Action.CANCELLATION_REQUESTED,
            previous_status=request.status,
            new_status=InvestorExitRequest.Status.CANCELLATION_PENDING,
            actor=locked_actor, reason=reason,
        )
        request.status = InvestorExitRequest.Status.CANCELLATION_PENDING
        record_event(
            action="investor.portal.exit.cancel_request", actor=locked_actor,
            subject=locked_actor, company=company, resource=request, reason=reason,
            metadata={"exit_request_id": str(request.pk),
                      "investor_id": str(investor.pk), "status": request.status},
        )
        return DomainMutationResult(200, _exit_request_data(request))

    return execute_domain_mutation(
        actor=actor, company_id=company_id, method="POST", path=path, key=key,
        body=body, action="investment.portal.exit.request",
        module_codes=(CompanyModuleCode.INVESTMENT, CompanyModuleCode.INVESTOR_PORTAL),
        idempotency_model=InvestmentIdempotencyRecord, operation=operation,
    )


def review_exit_cancellation(
    *, actor, company_id, investor_id, exit_request_id, approve, reason="", key, path
):
    reason = reason.strip()
    body = {"investor_id": str(investor_id), "exit_request_id": str(exit_request_id),
            "approve": bool(approve), "reason": reason}

    def operation(company, _branch, _revisions, locked_actor):
        investor = Investor.objects.select_for_update().filter(
            tenant=company, pk=investor_id, is_active=True,
        ).first()
        if investor is None:
            raise NotFound("Investor Exit request not found.")
        request = InvestorExitRequest.objects.select_for_update().filter(
            tenant=company, pk=exit_request_id, investor=investor,
            status=InvestorExitRequest.Status.CANCELLATION_PENDING,
        ).first()
        if request is None:
            raise NotFound("Pending cancellation request not found.")
        _assert_exit_cancellable(company=company, exit_request=request)
        previous = request.status
        new_status = (
            InvestorExitRequest.Status.CANCELLED if approve
            else InvestorExitRequest.Status.REQUESTED
        )
        version = request.history.aggregate(max_version=Max("version"))["max_version"] or 0
        InvestorExitRequest.objects.filter(pk=request.pk, tenant=company).update(
            status=new_status, updated_at=timezone.now(),
        )
        InvestorExitRequestHistory.objects.create(
            tenant=company, exit_request=request, version=version + 1,
            action=(InvestorExitRequestHistory.Action.CANCELLATION_APPROVED if approve
                    else InvestorExitRequestHistory.Action.CANCELLATION_REJECTED),
            previous_status=previous, new_status=new_status,
            actor=locked_actor, reason=reason,
        )
        request.status = new_status
        record_event(
            action="investor.portal.exit.cancel_review", actor=locked_actor,
            subject=locked_actor, company=company, resource=request, reason=reason,
            metadata={"exit_request_id": str(request.pk),
                      "investor_id": str(investor.pk), "status": request.status},
        )
        return DomainMutationResult(200, _exit_request_data(request))

    return execute_domain_mutation(
        actor=actor, company_id=company_id, method="POST", path=path, key=key,
        body=body, action="investment.exit.cancel.review",
        module_codes=(CompanyModuleCode.INVESTMENT, CompanyModuleCode.INVESTOR_PORTAL),
        idempotency_model=InvestmentIdempotencyRecord, operation=operation,
    )
