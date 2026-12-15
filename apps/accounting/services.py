import hashlib
import json
from dataclasses import dataclass
from decimal import Decimal, localcontext

from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, connection
from django.db.models import Exists, OuterRef, Sum
from django.utils import timezone
from rest_framework.exceptions import APIException, NotFound, ValidationError

from apps.accounts.locks import locked_users
from apps.accounts.models import User
from apps.accounting.models import (
    AccountMovement,
    AccountingAccount,
    AccountingApplication,
    AccountingCategory,
    AccountingEvent,
    AccountingIdempotencyRecord,
    AccountingSourceLink,
    normalize_label,
)
from apps.tenants.models import Branch, CompanyModuleCode, CompanyModuleState, Tenant

from .policies import (
    AccountingAction,
    accounting_scope,
    lock_accounting_module_revision,
)


class AccountingConflict(APIException):
    status_code = 409
    default_code = "accounting_conflict"

    def __init__(self, detail, *, code="accounting_conflict"):
        super().__init__({"detail": detail, "code": code}, code=code)


@dataclass(frozen=True)
class MutationResult:
    status: int
    body: dict


def _latest_revision(company_id):
    return (
        CompanyModuleState.objects.filter(
            tenant_id=company_id,
            module_code=CompanyModuleCode.ACCOUNTING,
        )
        .order_by("-version", "-id")
        .first()
    )


def _revision_version(revision):
    return revision.version if revision else 0


def _raise_module_state_changed():
    raise AccountingConflict(
        "Accounting module state changed while this request was being prepared. Reload and retry.",
        code="ACCOUNTING_MODULE_STATE_CHANGED",
    )


def _raise_module_disabled():
    raise PermissionDenied("Accounting module is not enabled.")


def _mutation(
    *,
    actor,
    company_id,
    method,
    path,
    key,
    body,
    permission_action,
    role_action,
    operation,
    branch_id=None,
    resource=None,
    allow_off=False,
):
    if not key or len(key) > 128:
        raise ValidationError({"Idempotency-Key": "A key of 1 to 128 characters is required."})
    canonical_body = json.dumps(
        body,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )
    request_hash = hashlib.sha256(canonical_body.encode("utf-8")).hexdigest()

    try:
        with locked_users(actor.pk) as users:
            locked_actor = users[actor.pk]
            if (
                actor.auth_epoch != locked_actor.auth_epoch
                or actor.password != locked_actor.password
            ):
                raise PermissionDenied("Authentication changed.")
            observed_revision = _latest_revision(company_id)
            company = Tenant.objects.select_for_update().filter(pk=company_id).first()
            if company is None or not company.is_active:
                raise NotFound("Company not found.")
            current_revision = _latest_revision(company.pk)
            if _revision_version(observed_revision) != _revision_version(current_revision):
                _raise_module_state_changed()

            scope = accounting_scope(
                locked_actor,
                company.pk,
                role_action,
                branch_id=branch_id,
                permission_action=permission_action,
                resource=resource,
            )
            idem = AccountingIdempotencyRecord.objects.filter(
                tenant=company,
                actor=locked_actor,
                key=key,
            ).first()
            if idem is not None:
                if (
                    idem.method != method
                    or idem.path != path
                    or idem.request_hash != request_hash
                ):
                    raise AccountingConflict(
                        "Idempotency-Key was already used for a different request.",
                        code="IDEMPOTENCY_KEY_REUSED",
                    )
                return MutationResult(idem.response_status, idem.response_body)

            if (current_revision is None or current_revision.state != CompanyModuleState.State.ENABLED) and not allow_off:
                _raise_module_disabled()
            revision = lock_accounting_module_revision(scope)
            if _revision_version(revision) != _revision_version(current_revision):
                _raise_module_state_changed()
            result = operation(scope, revision, locked_actor)
            AccountingIdempotencyRecord.objects.create(
                tenant=company,
                actor=locked_actor,
                key=key,
                method=method,
                path=path,
                request_hash=request_hash,
                response_status=result.status,
                response_body=result.body,
            )
            return result
    except IntegrityError as exc:
        constraint = getattr(
            getattr(getattr(exc, "__cause__", None), "diag", None),
            "constraint_name",
            None,
        )
        if constraint == "acct_idem_scope_key_uq":
            idem = AccountingIdempotencyRecord.objects.filter(
                tenant_id=company_id,
                actor_id=actor.pk,
                key=key,
            ).first()
            if idem and idem.method == method and idem.path == path and idem.request_hash == request_hash:
                return MutationResult(idem.response_status, idem.response_body)
            raise AccountingConflict(
                "Idempotency-Key was already used for a different request.",
                code="IDEMPOTENCY_KEY_REUSED",
            ) from exc
        raise


def _require_enabled(revision):
    if revision is None or revision.state != CompanyModuleState.State.ENABLED:
        _raise_module_disabled()


def _require_off_target(event, revision):
    if (
        revision is None
        or revision.state != CompanyModuleState.State.DISABLED
        or event.module_revision_id is None
        or event.module_revision.module_code != CompanyModuleCode.ACCOUNTING
        or event.module_revision.tenant_id != event.tenant_id
        or event.module_revision.version >= revision.version
        or event.recorded_at >= revision.effective_from
    ):
        raise PermissionDenied(
            "Accounting is OFF; this action is limited to records entered before the OFF transition."
        )


def _ensure_current_event(event):
    if event.effect_sign != 1 or event.reversal_of_id is not None:
        raise AccountingConflict("Only the current event can be corrected.", code="ACCOUNTING_EVENT_NOT_CURRENT")
    if AccountingEvent.objects.filter(reversal_of=event).exists() or AccountingEvent.objects.filter(
        replaces_event=event
    ).exists():
        raise AccountingConflict("Only the current event can be corrected.", code="ACCOUNTING_EVENT_NOT_CURRENT")


def _event_row(
    *,
    tenant,
    branch,
    event_type,
    amount,
    actor,
    revision,
    description,
    source_reference,
    effective_at=None,
    category=None,
    effect_sign=1,
    reversal_of=None,
    replaces_event=None,
    correction_reason="",
):
    return AccountingEvent.objects.create(
        tenant=tenant,
        branch=branch,
        event_type=event_type,
        amount=amount,
        currency="INR",
        effect_sign=effect_sign,
        reversal_of=reversal_of,
        replaces_event=replaces_event,
        correction_reason=correction_reason,
        effective_at=effective_at or timezone.now(),
        actor=actor,
        module_revision=revision,
        category=category,
        description=(description or "").strip() or (category.label if category else event_type.replace("_", " ").title()),
        source_reference=source_reference.strip(),
    )


def record_capital_movement(
    *,
    tenant,
    branch,
    account_id,
    amount,
    actor,
    accounting_revision,
    event_type,
    source_record,
    description,
    source_reference,
    effective_at,
):
    """Append one real cash movement for an Investment capital source.

    The caller owns the outer transaction and has already locked/rechecked the
    Company and all required module revisions. PostgreSQL deferred triggers
    verify that the source, event and single signed movement agree at commit.
    """
    from apps.investment.models import InvestorFundCredit, InvestorPrincipalReturn

    if not connection.in_atomic_block:
        raise RuntimeError("Capital movements must be part of an outer transaction.")
    expected_source = {
        AccountingEvent.EventType.CAPITAL_INFLOW: InvestorFundCredit,
        AccountingEvent.EventType.CAPITAL_OUTFLOW: InvestorPrincipalReturn,
    }.get(event_type)
    if expected_source is None or not isinstance(source_record, expected_source):
        raise ValidationError("Capital event type does not match its typed source record.")
    if (
        source_record.tenant_id != tenant.pk
        or source_record.branch_id != getattr(branch, "pk", None)
        or source_record.amount != Decimal(amount)
    ):
        raise ValidationError("Capital source scope or amount does not match.")
    if (
        accounting_revision is None
        or accounting_revision.tenant_id != tenant.pk
        or accounting_revision.module_code != CompanyModuleCode.ACCOUNTING
        or accounting_revision.state != CompanyModuleState.State.ENABLED
    ):
        _raise_module_disabled()
    if branch is None or branch.tenant_id != tenant.pk:
        raise ValidationError({"branch_id": "A same-Company source Branch is required."})
    account = _get_account(tenant, account_id)
    event = _event_row(
        tenant=tenant,
        branch=branch,
        event_type=event_type,
        amount=Decimal(amount),
        actor=actor,
        revision=accounting_revision,
        description=description,
        source_reference=source_reference,
        effective_at=effective_at,
    )
    delta = Decimal(amount) if event_type == AccountingEvent.EventType.CAPITAL_INFLOW else -Decimal(amount)
    movement = AccountMovement.objects.create(
        tenant=tenant,
        event=event,
        account=account,
        delta=delta,
    )
    source_fields = (
        {"investor_fund_credit": source_record}
        if event_type == AccountingEvent.EventType.CAPITAL_INFLOW
        else {"investor_principal_return": source_record}
    )
    AccountingSourceLink.objects.create(
        tenant=tenant,
        event=event,
        **source_fields,
    )
    data = event_data(event)
    data.update({"account_id": str(account.pk), "movement_id": str(movement.pk)})
    return event, movement, data


def record_investor_vehicle_profit_payment(
    *, tenant, payment, actor, accounting_revision,
):
    """Post one actual Investor Vehicle Profit payment as a linked cash outflow."""
    if not connection.in_atomic_block:
        raise RuntimeError("Investor Profit payments must be part of an outer transaction.")
    if (
        payment.tenant_id != tenant.pk
        or payment.actor_id != actor.pk
        or payment.result_confirmation.tenant_id != tenant.pk
        or payment.investor_id != payment.result_confirmation.investor_id
        or payment.branch_id != payment.result_confirmation.sale.branch_id
        or payment.vehicle_module_revision.tenant_id != tenant.pk
        or payment.vehicle_module_revision.module_code != CompanyModuleCode.VEHICLE_MANAGEMENT
        or payment.vehicle_module_revision.state != CompanyModuleState.State.ENABLED
        or payment.investment_module_revision.tenant_id != tenant.pk
        or payment.investment_module_revision.module_code != CompanyModuleCode.INVESTMENT
        or payment.investment_module_revision.state != CompanyModuleState.State.ENABLED
        or accounting_revision is None
        or accounting_revision.tenant_id != tenant.pk
        or accounting_revision.module_code != CompanyModuleCode.ACCOUNTING
        or accounting_revision.state != CompanyModuleState.State.ENABLED
    ):
        raise ValidationError("Investor Profit payment source, Branch, or Accounting scope does not match.")
    if payment.account.tenant_id != tenant.pk or not payment.account.is_active:
        raise ValidationError({"account_id": "Choose an active Cash/Bank account from this Company."})

    event = _event_row(
        tenant=tenant,
        branch=payment.branch,
        event_type=AccountingEvent.EventType.INVESTOR_PROFIT_PAYMENT,
        amount=Decimal(payment.amount),
        actor=actor,
        revision=accounting_revision,
        description=payment.description,
        source_reference=payment.source_reference,
        effective_at=payment.effective_at,
    )
    movement = AccountMovement.objects.create(
        tenant=tenant,
        event=event,
        account=payment.account,
        delta=Decimal(payment.amount).copy_negate(),
    )
    AccountingSourceLink.objects.create(
        tenant=tenant,
        event=event,
        investor_vehicle_profit_payment=payment,
    )
    data = event_data(event)
    data.update({"account_id": str(payment.account_id), "movement_id": str(movement.pk)})
    return event, movement, data


def record_investor_profit_recovery(*, tenant, receipt, actor, accounting_revision):
    """Receive an Investor repayment once; this is not Company Income."""
    if not connection.in_atomic_block:
        raise RuntimeError("Investor repayments require an outer transaction.")
    if (
        receipt.tenant_id != tenant.pk or receipt.actor_id != actor.pk
        or receipt.position.tenant_id != tenant.pk or receipt.branch.tenant_id != tenant.pk
        or receipt.account.tenant_id != tenant.pk or not receipt.account.is_active
        or receipt.accounting_revision_id != accounting_revision.pk
        or accounting_revision.tenant_id != tenant.pk
        or accounting_revision.module_code != CompanyModuleCode.ACCOUNTING
        or accounting_revision.state != CompanyModuleState.State.ENABLED
    ):
        raise ValidationError("Investor repayment source and Accounting scope do not match.")
    event = _event_row(
        tenant=tenant, branch=receipt.branch, event_type=AccountingEvent.EventType.INVESTOR_PROFIT_RECOVERY,
        amount=receipt.amount, actor=actor, revision=accounting_revision, description=receipt.reason,
        source_reference=f"INVESTOR-PROFIT-RECOVERY-{receipt.pk}", effective_at=receipt.effective_at,
    )
    movement = AccountMovement.objects.create(
        tenant=tenant, event=event, account=receipt.account, delta=receipt.amount,
    )
    AccountingSourceLink.objects.create(tenant=tenant, event=event, investor_profit_recovery_receipt=receipt)
    return event, movement


def record_investor_exit_loss_recovery(*, tenant, application, actor, accounting_revision):
    """Receive a confirmed Exit Loss repayment without recognizing Company Income."""
    if not connection.in_atomic_block:
        raise RuntimeError("Exit Loss receipts require an outer transaction.")
    if (application.tenant_id != tenant.pk or application.actor_id != actor.pk
        or application.source != "DIRECT_RECEIPT" or application.account is None
        or application.branch.tenant_id != tenant.pk or application.account.tenant_id != tenant.pk
        or not application.account.is_active or application.accounting_revision_id != accounting_revision.pk
        or accounting_revision.tenant_id != tenant.pk or accounting_revision.module_code != CompanyModuleCode.ACCOUNTING
        or accounting_revision.state != CompanyModuleState.State.ENABLED):
        raise ValidationError("Exit Loss receipt and Accounting scope do not match.")
    event = _event_row(
        tenant=tenant, branch=application.branch, event_type=AccountingEvent.EventType.INVESTOR_EXIT_LOSS_RECOVERY,
        amount=application.amount, actor=actor, revision=accounting_revision, description=application.reason,
        source_reference=f"INVESTOR-EXIT-LOSS-{application.pk}", effective_at=application.effective_at,
    )
    movement = AccountMovement.objects.create(tenant=tenant, event=event, account=application.account, delta=application.amount)
    AccountingSourceLink.objects.create(tenant=tenant, event=event, investor_exit_loss_application=application)
    return event, movement


def record_investor_exit_overdraft_recovery(*, tenant, settlement, actor, accounting_revision):
    """Receive a direct Cash/Bank repayment of negative Exit Fund overdraft without Company Income."""
    if not connection.in_atomic_block:
        raise RuntimeError("Exit Overdraft receipts require an outer transaction.")
    if (settlement.tenant_id != tenant.pk or settlement.actor_id != actor.pk
        or settlement.source != "DIRECT_RECEIPT" or settlement.account is None
        or settlement.branch.tenant_id != tenant.pk or settlement.account.tenant_id != tenant.pk
        or not settlement.account.is_active or settlement.accounting_revision_id != accounting_revision.pk
        or accounting_revision.tenant_id != tenant.pk or accounting_revision.module_code != CompanyModuleCode.ACCOUNTING
        or accounting_revision.state != CompanyModuleState.State.ENABLED):
        raise ValidationError("Exit Overdraft receipt and Accounting scope do not match.")
    event = _event_row(
        tenant=tenant, branch=settlement.branch,
        event_type=AccountingEvent.EventType.INVESTOR_EXIT_OVERDRAFT_RECOVERY,
        amount=settlement.amount, actor=actor, revision=accounting_revision,
        description=settlement.reason,
        source_reference=f"INVESTOR-EXIT-OD-{settlement.pk}", effective_at=settlement.effective_at,
    )
    movement = AccountMovement.objects.create(
        tenant=tenant, event=event, account=settlement.account, delta=settlement.amount,
    )
    AccountingSourceLink.objects.create(
        tenant=tenant, event=event, investor_exit_overdraft_settlement=settlement,
    )
    return event, movement


def record_investor_exit_profit_payment(*, tenant, payment, actor, accounting_revision):
    """Pay confirmed Exit Profit once as a typed Cash/Bank outflow."""
    if not connection.in_atomic_block:
        raise RuntimeError("Exit Profit payments require an outer transaction.")
    if (payment.tenant_id != tenant.pk or payment.actor_id != actor.pk
        or payment.position.tenant_id != tenant.pk or payment.branch.tenant_id != tenant.pk
        or payment.account.tenant_id != tenant.pk or not payment.account.is_active
        or payment.accounting_revision_id != accounting_revision.pk or accounting_revision.tenant_id != tenant.pk
        or accounting_revision.module_code != CompanyModuleCode.ACCOUNTING
        or accounting_revision.state != CompanyModuleState.State.ENABLED):
        raise ValidationError("Exit Profit payment and Accounting scope do not match.")
    event = _event_row(
        tenant=tenant, branch=payment.branch, event_type=AccountingEvent.EventType.INVESTOR_EXIT_PROFIT_PAYMENT,
        amount=payment.amount, actor=actor, revision=accounting_revision, description=payment.reason,
        source_reference=f"INVESTOR-EXIT-PROFIT-{payment.pk}", effective_at=payment.effective_at,
    )
    movement = AccountMovement.objects.create(tenant=tenant, event=event, account=payment.account, delta=Decimal(payment.amount).copy_negate())
    AccountingSourceLink.objects.create(tenant=tenant, event=event, investor_exit_profit_payment=payment)
    return event, movement


def record_investor_interim_payment(
    *, tenant, payment, actor, accounting_revision,
):
    """Post one actual Monthly Interim payment as one linked Cash/Bank outflow."""
    if not connection.in_atomic_block:
        raise RuntimeError("Investor Interim payments require an outer transaction.")
    investment_revision = payment.investment_module_revision
    if (
        payment.tenant_id != tenant.pk
        or payment.actor_id != actor.pk
        or payment.investor.tenant_id != tenant.pk
        or payment.configuration.tenant_id != tenant.pk
        or payment.configuration.investor_id != payment.investor_id
        or payment.configuration.effective_date > payment.period_month
        or payment.branch.tenant_id != tenant.pk
        or payment.account.tenant_id != tenant.pk
        or not payment.account.is_active
        or payment.amount <= 0
        or payment.period_month.day != 1
        or investment_revision.tenant_id != tenant.pk
        or investment_revision.module_code != CompanyModuleCode.INVESTMENT
        or investment_revision.state != CompanyModuleState.State.ENABLED
        or accounting_revision is None
        or accounting_revision.tenant_id != tenant.pk
        or accounting_revision.module_code != CompanyModuleCode.ACCOUNTING
        or accounting_revision.state != CompanyModuleState.State.ENABLED
    ):
        raise ValidationError("Investor Interim payment source, Branch, or module scope does not match.")

    event = _event_row(
        tenant=tenant,
        branch=payment.branch,
        event_type=AccountingEvent.EventType.INVESTOR_INTERIM_PAYMENT,
        amount=Decimal(payment.amount),
        actor=actor,
        revision=accounting_revision,
        description=payment.description,
        source_reference=payment.source_reference,
        effective_at=payment.effective_at,
    )
    movement = AccountMovement.objects.create(
        tenant=tenant,
        event=event,
        account=payment.account,
        delta=Decimal(payment.amount).copy_negate(),
    )
    AccountingSourceLink.objects.create(
        tenant=tenant,
        event=event,
        investor_interim_payment=payment,
    )
    data = event_data(event)
    data.update({"account_id": str(payment.account_id), "movement_id": str(movement.pk)})
    return event, movement, data


def record_investor_interim_payment_reversal(
    *, tenant, payment, branch, account, amount, effective_at, reason, actor, accounting_revision,
):
    """Post an audited reversal of an erroneous Monthly Interim payment as a Cash/Bank inflow."""
    if not connection.in_atomic_block:
        raise RuntimeError("Investor Interim payment reversals require an outer transaction.")
    if (
        payment.tenant_id != tenant.pk
        or branch.tenant_id != tenant.pk
        or account.tenant_id != tenant.pk
        or not account.is_active
        or Decimal(amount) != Decimal(payment.amount)
        or Decimal(amount) <= 0
        or accounting_revision is None
        or accounting_revision.tenant_id != tenant.pk
        or accounting_revision.module_code != CompanyModuleCode.ACCOUNTING
        or accounting_revision.state != CompanyModuleState.State.ENABLED
    ):
        raise ValidationError("Investor Interim reversal source, Branch, or module scope does not match.")

    event = _event_row(
        tenant=tenant,
        branch=branch,
        event_type=AccountingEvent.EventType.INVESTOR_INTERIM_REVERSAL,
        amount=Decimal(amount),
        actor=actor,
        revision=accounting_revision,
        description=f"Monthly Interim reversal ({payment.period_month:%Y-%m}): {reason[:200]}",
        source_reference=f"INVESTOR-INTERIM-REVERSAL-{payment.pk}",
        effective_at=effective_at,
    )
    movement = AccountMovement.objects.create(
        tenant=tenant,
        event=event,
        account=account,
        delta=Decimal(amount),
    )
    data = event_data(event)
    data.update({"account_id": str(account.pk), "movement_id": str(movement.pk)})
    return event, movement, data


def _account_balance(*, tenant, account):
    return (
        AccountMovement.objects.filter(tenant=tenant, account=account).aggregate(
            total=Sum("delta")
        )["total"]
        or Decimal("0.00")
    )


def record_investor_fund_credit_reversal(
    *, tenant, credit, branch, account_id, amount, effective_at, reason, actor, accounting_revision,
):
    """Post an audited Cash/Bank outflow reversing an erroneous Fund Credit."""
    if not connection.in_atomic_block:
        raise RuntimeError("Investor Fund Credit reversals require an outer transaction.")
    if (
        credit.tenant_id != tenant.pk
        or branch.tenant_id != tenant.pk
        or credit.branch_id != branch.pk
        or Decimal(amount) <= 0
        or accounting_revision is None
        or accounting_revision.tenant_id != tenant.pk
        or accounting_revision.module_code != CompanyModuleCode.ACCOUNTING
        or accounting_revision.state != CompanyModuleState.State.ENABLED
    ):
        raise ValidationError("Investor Fund Credit reversal source, Branch, or module scope does not match.")

    account = _get_account(tenant, account_id, active=False)
    current_balance = _account_balance(tenant=tenant, account=account)
    if current_balance < Decimal(amount):
        raise AccountingConflict(
            f"Account '{account.label}' does not have enough balance to reverse this Fund Credit.",
            code="ACCOUNTING_INSUFFICIENT_BALANCE",
        )

    event = _event_row(
        tenant=tenant,
        branch=branch,
        event_type=AccountingEvent.EventType.CAPITAL_INFLOW_REVERSAL,
        amount=Decimal(amount),
        actor=actor,
        revision=accounting_revision,
        description=f"Investor Fund credit reversal: {reason[:200]}",
        source_reference=f"FUND-CREDIT-REVERSAL-{credit.pk}",
        effective_at=effective_at,
    )
    movement = AccountMovement.objects.create(
        tenant=tenant,
        event=event,
        account=account,
        delta=-Decimal(amount),
    )
    data = event_data(event)
    data.update({"account_id": str(account.pk), "movement_id": str(movement.pk)})
    return event, movement, account, data


def record_investor_fund_credit_amendment(
    *,
    tenant,
    credit,
    branch,
    old_account_id,
    new_account_id,
    old_amount,
    new_amount,
    old_effective_at,
    new_effective_at,
    new_reference,
    version,
    reason,
    actor,
    accounting_revision,
):
    """Post an audited Cash/Bank reversal and replacement inflow for a Fund Credit edit."""
    if not connection.in_atomic_block:
        raise RuntimeError("Investor Fund Credit amendments require an outer transaction.")
    if (
        credit.tenant_id != tenant.pk
        or branch.tenant_id != tenant.pk
        or credit.branch_id != branch.pk
        or Decimal(old_amount) <= 0
        or Decimal(new_amount) <= 0
        or accounting_revision is None
        or accounting_revision.tenant_id != tenant.pk
        or accounting_revision.module_code != CompanyModuleCode.ACCOUNTING
        or accounting_revision.state != CompanyModuleState.State.ENABLED
    ):
        raise ValidationError("Investor Fund Credit amendment source, Branch, or module scope does not match.")

    lock_ids = sorted({old_account_id, new_account_id})
    locked_accounts = {
        row.pk: row
        for row in AccountingAccount.objects.select_for_update()
        .filter(tenant=tenant, pk__in=lock_ids)
        .order_by("pk")
    }
    old_account = locked_accounts.get(old_account_id)
    new_account = locked_accounts.get(new_account_id)
    if old_account is None:
        raise NotFound("Original Cash/Bank account not found.")
    if new_account is None or not new_account.is_active:
        raise NotFound("Cash/Bank account not found.")

    old_balance = _account_balance(tenant=tenant, account=old_account)
    if old_account.pk == new_account.pk:
        if old_balance - Decimal(old_amount) + Decimal(new_amount) < 0:
            raise AccountingConflict(
                f"Account '{old_account.label}' balance would become negative after reducing this Fund Credit.",
                code="ACCOUNTING_INSUFFICIENT_BALANCE",
            )
    elif old_balance - Decimal(old_amount) < 0:
        raise AccountingConflict(
            f"Account '{old_account.label}' does not have enough balance to move this Fund Credit to another account.",
            code="ACCOUNTING_INSUFFICIENT_BALANCE",
        )

    reversal_event = _event_row(
        tenant=tenant,
        branch=branch,
        event_type=AccountingEvent.EventType.CAPITAL_INFLOW_REVERSAL,
        amount=Decimal(old_amount),
        actor=actor,
        revision=accounting_revision,
        description=f"Investor Fund credit edit reversal (v{version}): {reason[:200]}",
        source_reference=f"FUND-CREDIT-AMEND-REV-{credit.pk}-v{version}",
        effective_at=old_effective_at,
    )
    AccountMovement.objects.create(
        tenant=tenant,
        event=reversal_event,
        account=old_account,
        delta=-Decimal(old_amount),
    )
    replacement_event = _event_row(
        tenant=tenant,
        branch=branch,
        event_type=AccountingEvent.EventType.CAPITAL_INFLOW_AMENDMENT,
        amount=Decimal(new_amount),
        actor=actor,
        revision=accounting_revision,
        description=f"Investor Fund credit edit replacement (v{version}): {reason[:200]}",
        source_reference=new_reference.strip(),
        effective_at=new_effective_at,
    )
    AccountMovement.objects.create(
        tenant=tenant,
        event=replacement_event,
        account=new_account,
        delta=Decimal(new_amount),
    )
    return reversal_event, replacement_event, old_account, new_account


def record_vehicle_expense_payment_reversal(
    *,
    tenant,
    reversal,
    expense,
    payments,
    actor,
    accounting_revision,
):
    """Post audited Cash/Bank inflows offsetting paid installments of a reversed Vehicle Expense."""
    if not connection.in_atomic_block:
        raise RuntimeError("Vehicle Expense payment reversals require an outer transaction.")
    if (
        reversal.tenant_id != tenant.pk
        or expense.tenant_id != tenant.pk
        or accounting_revision is None
        or accounting_revision.tenant_id != tenant.pk
        or accounting_revision.module_code != CompanyModuleCode.ACCOUNTING
        or accounting_revision.state != CompanyModuleState.State.ENABLED
    ):
        raise ValidationError("Vehicle Expense payment reversal scope or module state does not match.")

    account_ids = sorted({p.account_id for p in payments})
    locked_accounts = {
        row.pk: row
        for row in AccountingAccount.objects.select_for_update().filter(tenant=tenant, pk__in=account_ids).order_by("pk")
    }
    created_events = []
    for idx, payment in enumerate(payments, start=1):
        account = locked_accounts.get(payment.account_id)
        if account is None:
            raise NotFound("Original Cash/Bank account not found.")
        event = _event_row(
            tenant=tenant,
            branch=expense.branch,
            event_type=AccountingEvent.EventType.VEHICLE_PAYMENT_REVERSAL,
            amount=Decimal(payment.amount),
            actor=actor,
            revision=accounting_revision,
            description=f"Vehicle expense reversal ({expense.description or 'Vehicle Expense'}): {reversal.reason[:200]}",
            source_reference=f"VEHICLE-EXP-REV-{reversal.pk}-{idx}",
            effective_at=reversal.effective_at or payment.effective_at,
        )
        AccountMovement.objects.create(
            tenant=tenant,
            event=event,
            account=account,
            delta=Decimal(payment.amount),
        )
        AccountingSourceLink.objects.create(
            tenant=tenant,
            event=event,
            reversed_vehicle_expense_payment=payment,
        )
        created_events.append(event)
    return created_events


def record_vehicle_company_share_recognition(
    *, tenant, result_confirmation, actor, accounting_revision,
):
    """Recognize a verified Vehicle Company Share or Company Loss without cash movement.

    The Investment result-confirmation mutation owns the outer transaction and
    has already locked the Company and required module revisions. Each new
    verified source version reverses the previously recognized share or loss once,
    then recognizes its replacement, if non-zero.
    """
    if not connection.in_atomic_block:
        raise RuntimeError("Vehicle Company Share recognition requires an outer transaction.")
    if (
        result_confirmation.tenant_id != tenant.pk
        or accounting_revision is None
        or accounting_revision.tenant_id != tenant.pk
        or accounting_revision.module_code != CompanyModuleCode.ACCOUNTING
        or accounting_revision.state != CompanyModuleState.State.ENABLED
    ):
        raise ValidationError("Company Share recognition requires an enabled same-Company Accounting revision.")
    if AccountingSourceLink.objects.filter(
        vehicle_result_confirmation=result_confirmation
    ).exists():
        raise AccountingConflict(
            "This Vehicle result already has an Accounting source event.",
            code="VEHICLE_COMPANY_SHARE_ALREADY_RECOGNIZED",
        )

    from apps.investment.models import VehicleResultConfirmation

    if not isinstance(result_confirmation, VehicleResultConfirmation):
        raise ValidationError("Vehicle result confirmation is required.")

    has_reversal = AccountingEvent.objects.filter(reversal_of_id=OuterRef("pk"))
    active_events = list(
        AccountingEvent.objects.filter(
            tenant=tenant,
            event_type__in=(
                AccountingEvent.EventType.VEHICLE_COMPANY_SHARE,
                AccountingEvent.EventType.VEHICLE_COMPANY_LOSS,
            ),
            effect_sign=1,
            reversal_of__isnull=True,
            source_link__vehicle_result_confirmation__vehicle_id=result_confirmation.vehicle_id,
        ).annotate(_has_reversal=Exists(has_reversal))
        .filter(_has_reversal=False)
        .select_related("branch")
        .order_by("effective_at", "id")
    )
    if len(active_events) > 1:
        raise AccountingConflict(
            "More than one open Company Share/Loss recognition exists for this Vehicle; manual review is required.",
            code="VEHICLE_COMPANY_SHARE_POSITION_AMBIGUOUS",
        )

    reversed_ids = []
    for prior in active_events:
        reversal = _event_row(
            tenant=tenant,
            branch=prior.branch,
            event_type=prior.event_type,
            amount=prior.amount,
            actor=actor,
            revision=accounting_revision,
            description=prior.description,
            source_reference=prior.source_reference,
            effective_at=prior.effective_at,
            effect_sign=-1,
            reversal_of=prior,
            correction_reason=(
                f"Superseded by verified Vehicle result {result_confirmation.pk}"
            ),
        )
        reversed_ids.append(str(reversal.pk))

    recognition = None
    amount = Decimal(result_confirmation.company_share_amount)
    if (
        result_confirmation.result_kind == VehicleResultConfirmation.ResultKind.PROFIT and amount > 0
    ) or (
        result_confirmation.result_kind == VehicleResultConfirmation.ResultKind.LOSS and amount < 0
    ):
        from apps.vehicles.models import VehicleSaleCorrection

        sale = result_confirmation.sale
        effective_sold_at = (
            VehicleSaleCorrection.objects.filter(sale=sale, has_sold_at_override=True)
            .order_by("-version", "-id")
            .values_list("new_sold_at", flat=True)
            .first()
        ) or sale.sold_at
        is_profit = result_confirmation.result_kind == VehicleResultConfirmation.ResultKind.PROFIT
        recognition = _event_row(
            tenant=tenant,
            branch=sale.branch,
            event_type=(
                AccountingEvent.EventType.VEHICLE_COMPANY_SHARE
                if is_profit
                else AccountingEvent.EventType.VEHICLE_COMPANY_LOSS
            ),
            amount=amount if is_profit else amount.copy_abs(),
            actor=actor,
            revision=accounting_revision,
            description=(
                f"Verified Company Share for Vehicle {result_confirmation.vehicle_id}"
                if is_profit
                else f"Verified Company Loss for Vehicle {result_confirmation.vehicle_id}"
            ),
            source_reference=(
                f"vehicle-company-share:{result_confirmation.pk}"
                if is_profit
                else f"vehicle-company-loss:{result_confirmation.pk}"
            ),
            effective_at=effective_sold_at,
        )
        AccountingSourceLink.objects.create(
            tenant=tenant,
            event=recognition,
            vehicle_result_confirmation=result_confirmation,
        )

    return recognition, reversed_ids


def event_data(event):
    return {
        "id": str(event.pk),
        "company_id": str(event.tenant_id),
        "branch_id": str(event.branch_id) if event.branch_id else None,
        "event_type": event.event_type,
        "amount": format(event.amount, ".2f"),
        "currency": event.currency,
        "category_id": str(event.category_id) if event.category_id else None,
        "description": event.description,
        "source_reference": event.source_reference,
        "effective_at": event.effective_at.isoformat(),
        "recorded_at": event.recorded_at.isoformat(),
        "actor_id": str(event.actor_id),
        "effect_sign": event.effect_sign,
        "reversal_of_id": str(event.reversal_of_id) if event.reversal_of_id else None,
        "replaces_event_id": str(event.replaces_event_id) if event.replaces_event_id else None,
    }


def _get_branch(company, branch_id, *, allow_company_wide):
    if branch_id is None:
        if allow_company_wide:
            return None
        raise ValidationError({"branch_id": "A Branch is required."})
    branch = Branch.objects.filter(pk=branch_id, tenant=company).first()
    if branch is None:
        raise NotFound("Branch not found.")
    return branch


def _get_category(company, category_id, kind):
    category = AccountingCategory.objects.filter(
        pk=category_id,
        tenant=company,
        kind=kind,
        is_active=True,
    ).first()
    if category is None:
        raise NotFound("Accounting category not found.")
    return category


def _get_account(company, account_id, *, active=True):
    queryset = AccountingAccount.objects.filter(tenant=company, pk=account_id)
    if active:
        queryset = queryset.filter(is_active=True)
    account = queryset.select_for_update().first()
    if account is None:
        raise NotFound("Accounting account not found.")
    return account


def create_account(*, actor, company_id, key, path, account_type, label):
    body = {"account_type": account_type, "label": label}

    def operation(scope, revision, locked_actor):
        _require_enabled(revision)
        if account_type not in AccountingAccount.AccountType.values:
            raise ValidationError({"account_type": "Unsupported account type."})
        if not label.strip():
            raise ValidationError({"label": "A nonempty account label is required."})
        account = AccountingAccount.objects.create(
            tenant=scope.company,
            account_type=account_type,
            label=label.strip(),
            created_by=locked_actor,
        )
        return MutationResult(
            201,
            {
                "id": str(account.pk),
                "account_type": account.account_type,
                "label": account.label,
                "is_active": True,
                "current_balance": "0.00",
                "balance_as_of": timezone.now().isoformat(),
                "has_history": False,
            },
        )

    return _mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        permission_action="accounting.account.manage",
        role_action=AccountingAction.MANAGE,
        operation=operation,
    )


def archive_account(*, actor, company_id, account_id, key, path):
    body = {"is_active": False}

    def operation(scope, revision, locked_actor):
        _require_enabled(revision)
        account = _get_account(scope.company, account_id, active=True)
        movement_qs = AccountMovement.objects.filter(account=account)
        total = movement_qs.aggregate(total=Sum("delta"))["total"] or Decimal("0.00")
        if total != 0:
            raise AccountingConflict(
                "An account must have a zero balance before it can be archived.",
                code="ACCOUNT_BALANCE_NONZERO",
            )
        if movement_qs.exists():
            raise AccountingConflict(
                "An account with any historical movement cannot be archived, even at zero balance.",
                code="ACCOUNT_HISTORY_PRESENT",
            )
        account.is_active = False
        account.archived_at = timezone.now()
        account.archived_by = locked_actor
        account.save()
        return MutationResult(200, {"id": str(account.pk), "is_active": False})

    return _mutation(
        actor=actor,
        company_id=company_id,
        method="PATCH",
        path=path,
        key=key,
        body=body,
        permission_action="accounting.account.manage",
        role_action=AccountingAction.MANAGE,
        operation=operation,
    )


def create_category(*, actor, company_id, key, path, kind, label):
    body = {"kind": kind, "label": label}

    def operation(scope, revision, locked_actor):
        _require_enabled(revision)
        if kind not in AccountingCategory.Kind.values:
            raise ValidationError({"kind": "Unsupported category kind."})
        normalized = normalize_label(label)
        if not normalized:
            raise ValidationError({"label": "A nonempty category label is required."})
        if AccountingCategory.objects.filter(
            tenant=scope.company,
            kind=kind,
            normalized_label=normalized,
            is_active=True,
        ).exists():
            raise AccountingConflict(
                "An active category with this name already exists.",
                code="ACCOUNTING_CATEGORY_DUPLICATE",
            )
        category = AccountingCategory.objects.create(
            tenant=scope.company,
            kind=kind,
            label=" ".join(label.split()),
            created_by=locked_actor,
        )
        return MutationResult(
            201,
            {"id": str(category.pk), "kind": category.kind, "label": category.label, "is_active": True},
        )

    return _mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        permission_action="accounting.category.manage",
        role_action=AccountingAction.MANAGE,
        operation=operation,
    )


def archive_category(*, actor, company_id, category_id, key, path):
    body = {"is_active": False}

    def operation(scope, revision, locked_actor):
        _require_enabled(revision)
        category = AccountingCategory.objects.select_for_update().filter(
            tenant=scope.company,
            pk=category_id,
            is_active=True,
        ).first()
        if category is None:
            raise NotFound("Accounting category not found.")
        category.is_active = False
        category.archived_at = timezone.now()
        category.archived_by = locked_actor
        category.save()
        return MutationResult(200, {"id": str(category.pk), "is_active": False})

    return _mutation(
        actor=actor,
        company_id=company_id,
        method="PATCH",
        path=path,
        key=key,
        body=body,
        permission_action="accounting.category.manage",
        role_action=AccountingAction.MANAGE,
        operation=operation,
    )


def create_income_or_expense(
    *, actor, company_id, kind, branch_id, category_id, amount, description, source_reference, effective_at, key, path
):
    event_type = AccountingEvent.EventType.INCOME if kind == "INCOME" else AccountingEvent.EventType.EXPENSE
    permission_action = "accounting.income.create" if kind == "INCOME" else "accounting.expense.create"
    role_action = AccountingAction.POST
    body = {
        "event_type": event_type,
        "branch_id": str(branch_id) if branch_id else None,
        "category_id": str(category_id),
        "amount": format(Decimal(amount), ".2f"),
        "description": description,
        "source_reference": source_reference,
        "effective_at": effective_at.isoformat() if effective_at else None,
    }

    def operation(scope, revision, locked_actor):
        _require_enabled(revision)
        branch = _get_branch(scope.company, branch_id, allow_company_wide=True)
        scope.validate_write_branch(branch.pk if branch else None, allow_company_wide=True)
        category = _get_category(scope.company, category_id, kind)
        if not source_reference.strip():
            raise ValidationError("Source reference is required.")
        event = _event_row(
            tenant=scope.company,
            branch=branch,
            event_type=event_type,
            amount=Decimal(amount),
            actor=locked_actor,
            revision=revision,
            category=category,
            description=description,
            source_reference=source_reference,
            effective_at=effective_at,
        )
        return MutationResult(201, event_data(event))

    return _mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        permission_action=permission_action,
        role_action=role_action,
        branch_id=branch_id,
        operation=operation,
    )


def _application_total(target_event):
    rows = list(
        AccountingApplication.objects.filter(
            tenant_id=target_event.tenant_id,
            target_event=target_event,
            effect_sign=1,
        ).order_by("id")
    )
    reversed_ids = set(
        AccountingApplication.objects.filter(reversal_of__in=rows).values_list(
            "reversal_of_id", flat=True
        )
    )
    with localcontext() as context:
        context.prec = 80
        return sum(
            (Decimal(row.amount) for row in rows if row.pk not in reversed_ids),
            Decimal("0.00"),
        )


def _active_source_application(source_event):
    rows = list(
        AccountingApplication.objects.filter(
            tenant_id=source_event.tenant_id,
            source_event=source_event,
            effect_sign=1,
        ).order_by("id")
    )
    reversed_ids = set(
        AccountingApplication.objects.filter(reversal_of__in=rows).values_list(
            "reversal_of_id", flat=True
        )
    )
    active = [row for row in rows if row.pk not in reversed_ids]
    return active[0] if active else None


def _ensure_target_current(target):
    _ensure_current_event(target)
    if target.event_type not in (AccountingEvent.EventType.INCOME, AccountingEvent.EventType.EXPENSE):
        raise ValidationError({"target_event_id": "Target must be a current Income or Expense."})


def create_receipt_or_payment(
    *, actor, company_id, kind, branch_id, account_id, target_event_id, amount, effective_at, description, source_reference, key, path
):
    event_type = AccountingEvent.EventType.RECEIPT if kind == "RECEIPT" else AccountingEvent.EventType.PAYMENT
    target_type = AccountingEvent.EventType.INCOME if kind == "RECEIPT" else AccountingEvent.EventType.EXPENSE
    permission_action = "accounting.receipt.create" if kind == "RECEIPT" else "accounting.payment.create"
    target_preview = AccountingEvent.objects.filter(
        tenant_id=company_id,
        pk=target_event_id,
    ).select_related("module_revision", "branch").first()
    if target_preview is None:
        raise NotFound("Accounting target not found.")
    body = {
        "event_type": event_type,
        "branch_id": str(branch_id) if branch_id else None,
        "account_id": str(account_id),
        "target_event_id": str(target_event_id),
        "amount": format(Decimal(amount), ".2f"),
        "effective_at": effective_at.isoformat(),
        "description": description,
        "source_reference": source_reference,
    }

    def operation(scope, revision, locked_actor):
        target = AccountingEvent.objects.select_for_update(of=("self",)).select_related(
            "module_revision", "branch"
        ).filter(tenant=scope.company, pk=target_event_id).first()
        if target is None:
            raise NotFound("Accounting target not found.")
        scope.validate_record(target)
        _ensure_target_current(target)
        if target.event_type != target_type:
            raise ValidationError({"target_event_id": "Receipt/Payment target kind does not match."})
        if revision.state == CompanyModuleState.State.DISABLED:
            _require_off_target(target, revision)
        else:
            _require_enabled(revision)
        if effective_at > timezone.now():
            raise ValidationError({"effective_at": "Actual Receipt/Payment cannot be future-dated."})
        branch = _get_branch(scope.company, branch_id, allow_company_wide=True)
        scope.validate_write_branch(branch.pk if branch else None, allow_company_wide=True)
        account = _get_account(scope.company, account_id)
        with localcontext() as context:
            context.prec = 80
            outstanding = Decimal(target.amount) - _application_total(target)
        if Decimal(amount) > outstanding:
            raise AccountingConflict(
                "Amount exceeds the current outstanding Income/Expense.",
                code="ACCOUNTING_TARGET_BALANCE_EXCEEDED",
            )
        if Decimal(amount) <= 0:
            raise ValidationError({"amount": "Amount must be greater than zero."})
        event = _event_row(
            tenant=scope.company,
            branch=branch,
            event_type=event_type,
            amount=Decimal(amount),
            actor=locked_actor,
            revision=revision,
            description=description,
            source_reference=source_reference,
            effective_at=effective_at,
        )
        delta = Decimal(amount) if kind == "RECEIPT" else -Decimal(amount)
        AccountMovement.objects.create(
            tenant=scope.company,
            event=event,
            account=account,
            delta=delta,
        )
        application = AccountingApplication.objects.create(
            tenant=scope.company,
            source_event=event,
            target_event=target,
            amount=Decimal(amount),
            actor=locked_actor,
            module_revision=revision,
        )
        data = event_data(event)
        data["account_id"] = str(account.pk)
        data["application_ids"] = [str(application.pk)]
        return MutationResult(201, data)

    return _mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        permission_action=permission_action,
        role_action=AccountingAction.POST,
        branch_id=branch_id,
        resource=target_preview,
        operation=operation,
        allow_off=True,
    )


def create_opening_balance(*, actor, company_id, account_id, branch_id, amount, effective_at, reason, source_reference, key, path):
    body = {
        "account_id": str(account_id),
        "branch_id": str(branch_id) if branch_id else None,
        "amount": format(Decimal(amount), ".2f"),
        "effective_at": effective_at.isoformat(),
        "reason": reason,
        "source_reference": source_reference,
    }

    def operation(scope, revision, locked_actor):
        _require_enabled(revision)
        if Decimal(amount) == 0:
            raise ValidationError({"amount": "Opening balance must be nonzero."})
        if effective_at > timezone.now():
            raise ValidationError({"effective_at": "Opening balance cannot be future-dated."})
        if not reason.strip() or not source_reference.strip():
            raise ValidationError("Reason and source reference are required.")
        account = _get_account(scope.company, account_id)
        if AccountMovement.objects.filter(account=account).exists():
            raise AccountingConflict(
                "Opening balance must be the first movement for the account.",
                code="OPENING_BALANCE_ALREADY_ESTABLISHED",
            )
        branch = _get_branch(scope.company, branch_id, allow_company_wide=True)
        scope.validate_write_branch(branch.pk if branch else None, allow_company_wide=True)
        event = _event_row(
            tenant=scope.company,
            branch=branch,
            event_type=AccountingEvent.EventType.OPENING_BALANCE,
            amount=abs(Decimal(amount)),
            actor=locked_actor,
            revision=revision,
            description=reason,
            source_reference=source_reference,
            effective_at=effective_at,
        )
        movement = AccountMovement.objects.create(
            tenant=scope.company,
            event=event,
            account=account,
            delta=Decimal(amount),
        )
        data = event_data(event)
        data.update({"account_id": str(account.pk), "movement_id": str(movement.pk), "opening_amount": format(Decimal(amount), ".2f")})
        return MutationResult(201, data)

    return _mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        permission_action="accounting.opening_balance.create",
        role_action=AccountingAction.MANAGE,
        branch_id=branch_id,
        operation=operation,
    )


def create_transfer(*, actor, company_id, branch_id, from_account_id, to_account_id, amount, effective_at, reason, source_reference, key, path):
    body = {
        "branch_id": str(branch_id) if branch_id else None,
        "from_account_id": str(from_account_id),
        "to_account_id": str(to_account_id),
        "amount": format(Decimal(amount), ".2f"),
        "effective_at": effective_at.isoformat(),
        "reason": reason,
        "source_reference": source_reference,
    }

    def operation(scope, revision, locked_actor):
        _require_enabled(revision)
        if Decimal(amount) <= 0:
            raise ValidationError({"amount": "Amount must be greater than zero."})
        if from_account_id == to_account_id:
            raise ValidationError({"to_account_id": "Transfer accounts must be different."})
        if effective_at > timezone.now():
            raise ValidationError({"effective_at": "Actual Transfer cannot be future-dated."})
        branch = _get_branch(scope.company, branch_id, allow_company_wide=True)
        scope.validate_write_branch(branch.pk if branch else None, allow_company_wide=True)
        accounts = list(
            AccountingAccount.objects.select_for_update()
            .filter(tenant=scope.company, pk__in=(from_account_id, to_account_id), is_active=True)
            .order_by("id")
        )
        if len(accounts) != 2:
            raise NotFound("Accounting account not found.")
        accounts_by_id = {str(account.pk): account for account in accounts}
        source = accounts_by_id.get(str(from_account_id))
        destination = accounts_by_id.get(str(to_account_id))
        if source is None or destination is None:
            raise NotFound("Accounting account not found.")
        event = _event_row(
            tenant=scope.company,
            branch=branch,
            event_type=AccountingEvent.EventType.TRANSFER,
            amount=Decimal(amount),
            actor=locked_actor,
            revision=revision,
            description=reason,
            source_reference=source_reference,
            effective_at=effective_at,
        )
        movements = [
            AccountMovement(tenant=scope.company, event=event, account=source, delta=Decimal(amount).copy_negate()),
            AccountMovement(tenant=scope.company, event=event, account=destination, delta=Decimal(amount)),
        ]
        AccountMovement.objects.bulk_create(movements)
        data = event_data(event)
        data.update({"from_account_id": str(source.pk), "to_account_id": str(destination.pk)})
        return MutationResult(201, data)

    return _mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        permission_action="accounting.transfer.create",
        role_action=AccountingAction.MANAGE,
        branch_id=branch_id,
        operation=operation,
    )


def _active_applications_for_target(target_event):
    rows = list(
        AccountingApplication.objects.select_for_update()
        .select_related("source_event")
        .filter(tenant_id=target_event.tenant_id, target_event=target_event, effect_sign=1)
        .order_by("id")
    )
    reversed_ids = set(
        AccountingApplication.objects.filter(reversal_of__in=rows).values_list(
            "reversal_of_id", flat=True
        )
    )
    return [row for row in rows if row.pk not in reversed_ids]


def _reverse_application(application, *, actor, revision, reason):
    return AccountingApplication.objects.create(
        tenant_id=application.tenant_id,
        source_event=application.source_event,
        target_event=application.target_event,
        amount=application.amount,
        effect_sign=-1,
        reversal_of=application,
        actor=actor,
        module_revision=revision,
        reason=reason,
    )


def _reverse_event(event, *, actor, revision, reason):
    reversal = _event_row(
        tenant=event.tenant,
        branch=event.branch,
        event_type=event.event_type,
        amount=event.amount,
        actor=actor,
        revision=revision,
        category=event.category,
        description=event.description,
        source_reference=event.source_reference,
        effective_at=event.effective_at,
        effect_sign=-1,
        reversal_of=event,
        correction_reason=reason,
    )
    old_movements = list(
        AccountMovement.objects.select_for_update()
        .filter(event=event)
        .select_related("account")
        .order_by("account_id", "id")
    )
    for movement in old_movements:
        AccountMovement.objects.create(
            tenant_id=event.tenant_id,
            event=reversal,
            account=movement.account,
            delta=Decimal(movement.delta).copy_negate(),
        )
    return reversal, old_movements


def _replacement_event(event, *, actor, revision, reason, branch, values):
    values = values or {}
    replacement_type = event.event_type
    replacement = None
    created_movements = []
    target_application = None

    if replacement_type in (AccountingEvent.EventType.INCOME, AccountingEvent.EventType.EXPENSE):
        kind = replacement_type
        category = _get_category(event.tenant, values["category_id"], kind)
        amount = Decimal(values["amount"])
        if amount <= 0:
            raise ValidationError({"replacement.amount": "Amount must be greater than zero."})
        applications = _active_applications_for_target(event)
        if any(
            application.source_event.event_type == AccountingEvent.EventType.GARAGE_COST_REFUND
            for application in applications
        ):
            raise AccountingConflict(
                "Income created from a Garage cost refund excess cannot be corrected here.",
                code="ACCOUNTING_GARAGE_REFUND_EXCESS_LOCKED",
            )
        with localcontext() as context:
            context.prec = 80
            applied = sum((Decimal(row.amount) for row in applications), Decimal("0.00"))
        if amount < applied:
            raise AccountingConflict(
                "Replacement Income/Expense cannot cover its existing actual applications.",
                code="ACCOUNTING_TARGET_BALANCE_EXCEEDED",
            )
        replacement = _event_row(
            tenant=event.tenant,
            branch=branch,
            event_type=event.event_type,
            amount=amount,
            actor=actor,
            revision=revision,
            category=category,
            description=values["description"],
            source_reference=values["source_reference"],
            effective_at=event.effective_at,
            replaces_event=event,
            correction_reason=reason,
        )
        for application in applications:
            _reverse_application(application, actor=actor, revision=revision, reason=reason)
            AccountingApplication.objects.create(
                tenant_id=event.tenant_id,
                source_event=application.source_event,
                target_event=replacement,
                amount=application.amount,
                actor=actor,
                module_revision=revision,
                reason=reason,
            )
    elif replacement_type in (AccountingEvent.EventType.RECEIPT, AccountingEvent.EventType.PAYMENT):
        amount = Decimal(values["amount"])
        effective_at = values["effective_at"]
        if amount <= 0:
            raise ValidationError({"replacement.amount": "Amount must be greater than zero."})
        if effective_at > timezone.now():
            raise ValidationError({"replacement.effective_at": "Actual Receipt/Payment cannot be future-dated."})
        account = _get_account(event.tenant, values["account_id"])
        active = _active_applications_for_source(event)
        if len(active) != 1:
            raise AccountingConflict(
                "Cash-event correction requires exactly one active Income/Expense application.",
                code="ACCOUNTING_APPLICATION_STATE_INVALID",
            )
        target_application = active[0]
        target = target_application.target_event
        with localcontext() as context:
            context.prec = 80
            available = Decimal(target.amount) - _application_total(target) + Decimal(target_application.amount)
        if amount > available:
            raise AccountingConflict(
                "Replacement amount exceeds the current outstanding Income/Expense.",
                code="ACCOUNTING_TARGET_BALANCE_EXCEEDED",
            )
        replacement = _event_row(
            tenant=event.tenant,
            branch=branch,
            event_type=event.event_type,
            amount=amount,
            actor=actor,
            revision=revision,
            description=values["description"],
            source_reference=values["source_reference"],
            effective_at=effective_at,
            replaces_event=event,
            correction_reason=reason,
        )
        old_movements = list(
            AccountMovement.objects.select_for_update()
            .filter(event=event)
            .select_related("account")
            .order_by("account_id", "id")
        )
        if len(old_movements) != 1:
            raise AccountingConflict(
                "Cash event movement history is incomplete.",
                code="ACCOUNTING_MOVEMENT_STATE_INVALID",
            )
        movement_delta = amount if event.event_type == AccountingEvent.EventType.RECEIPT else -amount
        _reverse_application(target_application, actor=actor, revision=revision, reason=reason)
        AccountMovement.objects.create(
            tenant_id=event.tenant_id,
            event=replacement,
            account=account,
            delta=movement_delta,
        )
        AccountingApplication.objects.create(
            tenant_id=event.tenant_id,
            source_event=replacement,
            target_event=target,
            amount=amount,
            actor=actor,
            module_revision=revision,
            reason=reason,
        )
    elif replacement_type == AccountingEvent.EventType.OPENING_BALANCE:
        signed_amount = Decimal(values["amount"])
        if signed_amount == 0:
            return None, created_movements
        movements = list(
            AccountMovement.objects.select_for_update()
            .filter(event=event)
            .select_related("account")
            .order_by("account_id", "id")
        )
        if len(movements) != 1:
            raise AccountingConflict(
                "Opening Balance movement history is incomplete.",
                code="ACCOUNTING_MOVEMENT_STATE_INVALID",
            )
        account = movements[0].account
        replacement = _event_row(
            tenant=event.tenant,
            branch=event.branch,
            event_type=event.event_type,
            amount=abs(signed_amount),
            actor=actor,
            revision=revision,
            description=values.get("description") or reason,
            source_reference=values.get("source_reference") or event.source_reference,
            effective_at=event.effective_at,
            replaces_event=event,
            correction_reason=reason,
        )
        created_movements.append(
            AccountMovement.objects.create(
                tenant_id=event.tenant_id,
                event=replacement,
                account=account,
                delta=signed_amount,
            )
        )
    elif replacement_type == AccountingEvent.EventType.TRANSFER:
        amount = Decimal(values["amount"])
        effective_at = values["effective_at"]
        if amount <= 0:
            raise ValidationError({"replacement.amount": "Amount must be greater than zero."})
        if effective_at > timezone.now():
            raise ValidationError({"replacement.effective_at": "Transfer cannot be future-dated."})
        if values["from_account_id"] == values["to_account_id"]:
            raise ValidationError({"replacement.to_account_id": "Transfer accounts must be different."})
        accounts = list(
            AccountingAccount.objects.select_for_update()
            .filter(
                tenant=event.tenant,
                pk__in=(values["from_account_id"], values["to_account_id"]),
                is_active=True,
            )
            .order_by("id")
        )
        if len(accounts) != 2:
            raise NotFound("Accounting account not found.")
        by_id = {str(row.pk): row for row in accounts}
        source = by_id.get(str(values["from_account_id"]))
        destination = by_id.get(str(values["to_account_id"]))
        if source is None or destination is None:
            raise NotFound("Accounting account not found.")
        replacement = _event_row(
            tenant=event.tenant,
            branch=branch,
            event_type=event.event_type,
            amount=amount,
            actor=actor,
            revision=revision,
            description=values["description"],
            source_reference=values["source_reference"],
            effective_at=effective_at,
            replaces_event=event,
            correction_reason=reason,
        )
        created_movements = [
            AccountMovement.objects.create(
                tenant_id=event.tenant_id,
                event=replacement,
                account=source,
                delta=Decimal(amount).copy_negate(),
            ),
            AccountMovement.objects.create(
                tenant_id=event.tenant_id,
                event=replacement,
                account=destination,
                delta=amount,
            ),
        ]
    return replacement, created_movements


def _active_applications_for_source(source_event):
    rows = list(
        AccountingApplication.objects.select_for_update()
        .filter(tenant_id=source_event.tenant_id, source_event=source_event, effect_sign=1)
        .select_related("target_event", "target_event__module_revision")
        .order_by("id")
    )
    reversed_ids = set(
        AccountingApplication.objects.filter(reversal_of__in=rows).values_list(
            "reversal_of_id", flat=True
        )
    )
    return [row for row in rows if row.pk not in reversed_ids]


def correct_event(
    *, actor, company_id, event_id, allowed_event_types, outcome, event_occurred, reason, replacement, key, path
):
    preview = AccountingEvent.objects.filter(
        tenant_id=company_id,
        pk=event_id,
    ).select_related("branch", "category", "module_revision").first()
    if preview is None:
        raise NotFound("Accounting event not found.")
    body = {
        "outcome": outcome,
        "event_occurred": event_occurred,
        "reason": reason,
        "replacement": replacement,
    }
    branch_id = preview.branch_id

    def operation(scope, revision, locked_actor):
        event = AccountingEvent.objects.select_for_update(of=("self",)).select_related(
            "branch", "category", "module_revision", "tenant"
        ).filter(tenant=scope.company, pk=event_id).first()
        if event is None:
            raise NotFound("Accounting event not found.")
        scope.validate_record(event)
        if event.event_type not in allowed_event_types:
            raise NotFound("Accounting event not found for this correction resource.")
        _ensure_current_event(event)
        if revision.state == CompanyModuleState.State.DISABLED:
            _require_off_target(event, revision)
        else:
            _require_enabled(revision)
        if not reason.strip():
            raise ValidationError({"reason": "A correction reason is required."})
        if outcome not in {"REVERSE_ONLY", "REVERSE_AND_REPLACE"}:
            raise ValidationError({"outcome": "Unsupported correction outcome."})
        if event_occurred and outcome != "REVERSE_AND_REPLACE":
            raise AccountingConflict(
                "A real event must be corrected with a same-kind replacement.",
                code="REVERSAL_REPLACEMENT_REQUIRED",
            )
        if not event_occurred and outcome != "REVERSE_ONLY":
            raise AccountingConflict(
                "A false or duplicate event must be reversed without a replacement.",
                code="REPLACEMENT_NOT_ALLOWED",
            )

        active_target_apps = []
        active_source_apps = []
        if event.event_type in (AccountingEvent.EventType.INCOME, AccountingEvent.EventType.EXPENSE):
            active_target_apps = _active_applications_for_target(event)
            for application in active_target_apps:
                scope.validate_record(application.source_event)
            if revision.state == CompanyModuleState.State.DISABLED:
                for application in active_target_apps:
                    _require_off_target(application.source_event, revision)
        elif event.event_type in (AccountingEvent.EventType.RECEIPT, AccountingEvent.EventType.PAYMENT):
            active_source_apps = _active_applications_for_source(event)
            for application in active_source_apps:
                scope.validate_record(application.target_event)
            if revision.state == CompanyModuleState.State.DISABLED:
                for application in active_source_apps:
                    _require_off_target(application.target_event, revision)

        if outcome == "REVERSE_ONLY" and active_target_apps:
            raise AccountingConflict(
                "Reallocate active Receipt/Payment applications before reversing this Income/Expense only.",
                code="ACCOUNTING_APPLICATIONS_MUST_BE_RESOLVED",
            )
        if outcome == "REVERSE_ONLY" and event.event_type in (
            AccountingEvent.EventType.RECEIPT,
            AccountingEvent.EventType.PAYMENT,
        ):
            if len(active_source_apps) != 1:
                raise AccountingConflict(
                    "Cash-event correction requires exactly one active Income/Expense application.",
                    code="ACCOUNTING_APPLICATION_STATE_INVALID",
                )
            for application in active_source_apps:
                _reverse_application(
                    application,
                    actor=locked_actor,
                    revision=revision,
                    reason=reason.strip(),
                )
        if replacement is None and outcome == "REVERSE_AND_REPLACE":
            raise ValidationError({"replacement": "A same-kind replacement is required."})
        opening_reverse_zero = (
            event.event_type == AccountingEvent.EventType.OPENING_BALANCE
            and outcome == "REVERSE_ONLY"
            and replacement is not None
            and Decimal(replacement.get("amount", "-1")) == 0
        )
        if replacement is not None and outcome == "REVERSE_ONLY" and not opening_reverse_zero:
            raise ValidationError({"replacement": "Replacement fields are not allowed for reverse-only."})

        new_branch = event.branch
        if replacement is not None and event.event_type in (
            AccountingEvent.EventType.INCOME,
            AccountingEvent.EventType.EXPENSE,
            AccountingEvent.EventType.TRANSFER,
        ):
            new_branch = _get_branch(
                scope.company,
                replacement.get("branch_id", event.branch_id),
                allow_company_wide=True,
            )
            scope.validate_replacement_branch(
                new_branch.pk if new_branch else None,
                original_record=event,
                allow_company_wide=True,
            )
        elif replacement is not None and event.event_type in (
            AccountingEvent.EventType.RECEIPT,
            AccountingEvent.EventType.PAYMENT,
        ):
            new_branch = _get_branch(
                scope.company,
                replacement.get("branch_id", event.branch_id),
                allow_company_wide=True,
            )
            scope.validate_replacement_branch(
                new_branch.pk if new_branch else None,
                original_record=event,
                allow_company_wide=True,
            )

        reversal, old_movements = _reverse_event(
            event,
            actor=locked_actor,
            revision=revision,
            reason=reason.strip(),
        )
        replacement_event = None
        if outcome == "REVERSE_AND_REPLACE":
            replacement_event, _ = _replacement_event(
                event,
                actor=locked_actor,
                revision=revision,
                reason=reason.strip(),
                branch=new_branch,
                values=replacement,
            )
            if replacement_event is None:
                raise ValidationError({"replacement.amount": "Replacement amount must be nonzero."})
        result = {
            "original_event_id": str(event.pk),
            "reversal_event_id": str(reversal.pk),
            "replacement_event_id": str(replacement_event.pk) if replacement_event else None,
        }
        return MutationResult(201, result)

    return _mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        permission_action="accounting.event.correct",
        role_action=AccountingAction.CORRECT,
        branch_id=branch_id,
        resource=preview,
        operation=operation,
        allow_off=True,
    )


def reallocate_application(*, actor, company_id, application_id, target_event_id, reason, key, path):
    preview = AccountingApplication.objects.filter(
        tenant_id=company_id,
        pk=application_id,
    ).select_related("source_event", "target_event", "target_event__module_revision").first()
    if preview is None:
        raise NotFound("Accounting application not found.")
    body = {"target_event_id": str(target_event_id), "reason": reason}

    def operation(scope, revision, locked_actor):
        application = AccountingApplication.objects.select_for_update().select_related(
            "source_event__module_revision",
            "target_event__module_revision",
        ).filter(tenant=scope.company, pk=application_id).first()
        if application is None or application.effect_sign != 1:
            raise NotFound("Accounting application not found.")
        scope.validate_record(application.source_event)
        scope.validate_record(application.target_event)
        active = _active_applications_for_source(application.source_event)
        if application.pk not in {row.pk for row in active}:
            raise AccountingConflict(
                "Only an active application can be reallocated.",
                code="ACCOUNTING_APPLICATION_NOT_CURRENT",
            )
        target = AccountingEvent.objects.select_for_update().select_related(
            "module_revision"
        ).filter(tenant=scope.company, pk=target_event_id).first()
        if target is None:
            raise NotFound("Accounting target not found.")
        scope.validate_record(target)
        if (
            not scope.is_company_accountant
            and target.branch_id != application.target_event.branch_id
        ):
            raise PermissionDenied("Branch Accountant cannot reassign a cash application to another Branch.")
        _ensure_target_current(target)
        if application.source_event.event_type == AccountingEvent.EventType.GARAGE_COST_REFUND:
            raise AccountingConflict(
                "Applications from a Garage cost refund cannot be reallocated.",
                code="ACCOUNTING_GARAGE_REFUND_APPLICATION_LOCKED",
            )
        expected_type = (
            AccountingEvent.EventType.INCOME
            if application.source_event.event_type == AccountingEvent.EventType.RECEIPT
            else AccountingEvent.EventType.EXPENSE
        )
        if target.event_type != expected_type:
            raise ValidationError({"target_event_id": "Target kind does not match the actual cash event."})
        if target.pk == application.target_event_id:
            raise ValidationError({"target_event_id": "Select a different target."})
        if revision.state == CompanyModuleState.State.DISABLED:
            _require_off_target(application.source_event, revision)
            _require_off_target(application.target_event, revision)
            _require_off_target(target, revision)
        else:
            _require_enabled(revision)
        if not reason.strip():
            raise ValidationError({"reason": "A reallocation reason is required."})
        with localcontext() as context:
            context.prec = 80
            outstanding = Decimal(target.amount) - _application_total(target)
        if application.amount > outstanding:
            raise AccountingConflict(
                "Amount exceeds the new target's current outstanding balance.",
                code="ACCOUNTING_TARGET_BALANCE_EXCEEDED",
            )
        _reverse_application(application, actor=locked_actor, revision=revision, reason=reason.strip())
        replacement = AccountingApplication.objects.create(
            tenant=scope.company,
            source_event=application.source_event,
            target_event=target,
            amount=application.amount,
            actor=locked_actor,
            module_revision=revision,
            reason=reason.strip(),
        )
        return MutationResult(
            201,
            {
                "original_application_id": str(application.pk),
                "reversal_application_id": str(
                    AccountingApplication.objects.get(reversal_of=application).pk
                ),
                "replacement_application_id": str(replacement.pk),
            },
        )

    return _mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        permission_action="accounting.event.correct",
        role_action=AccountingAction.CORRECT,
        branch_id=preview.source_event.branch_id,
        resource=preview.source_event,
        operation=operation,
        allow_off=True,
    )
