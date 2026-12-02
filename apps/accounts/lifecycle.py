"""Company-scoped account lifecycle operations on one immutable User UUID."""

from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from apps.tenants.models import Tenant, TenantMembership
from apps.tenants.selectors import current_interval

from .audit import record_event
from .locks import locked_users
from .models import CompanyRoleGrant, PasswordResetRequest, User
from .policy import require_action
from .temporary_password import generate_temporary_password


def _target_company(target):
    company_ids = set(
        TenantMembership.objects.filter(user=target)
        .values_list("tenant_id", flat=True)
        .distinct()
    )
    if target.account_kind != User.AccountKind.COMPANY or len(company_ids) != 1:
        raise PermissionDenied("Account scope unavailable")
    company = (
        Tenant.objects.select_for_update().filter(pk=next(iter(company_ids))).first()
    )
    membership = (
        TenantMembership.objects.select_for_update()
        .filter(user=target, tenant=company)
        .filter(current_interval())
        .first()
    )
    if company is None or membership is None:
        raise PermissionDenied("Account scope unavailable")
    roles = set(
        CompanyRoleGrant.objects.select_for_update()
        .filter(membership=membership)
        .filter(current_interval())
        .values_list("role", flat=True)
    )
    if not roles:
        raise PermissionDenied("Account scope unavailable")
    return company, membership, roles


def _authorize(actor, target, verb):
    if target.pk == actor.pk:
        raise PermissionDenied("Cannot manage own account lifecycle")
    company, membership, roles = _target_company(target)
    for role in roles:
        require_action(
            actor, f"account.{verb}.{role}", company=company, resource=membership
        )
    return company


def _safe_reason(reason):
    if (
        not isinstance(reason, str)
        or not reason.strip()
        or len(reason) > 500
        or any(ord(c) < 32 for c in reason)
    ):
        raise ValidationError(
            "A reason of 1-500 characters without control characters is required. Do not include credentials or secrets."
        )
    return reason.strip()


def reset_account(*, actor, user_id, reason=None):
    with locked_users(actor.pk, user_id) as users:
        current = users[actor.pk]
        if actor.auth_epoch != current.auth_epoch or actor.password != current.password:
            raise PermissionDenied("Authentication changed")
        target = users[user_id]
        company = _authorize(users[actor.pk], target, "reset")
        reason = _safe_reason(reason)
        temporary_password = generate_temporary_password()
        target.set_password(temporary_password)
        target.must_change_password = True
        target.auth_epoch += 1
        target.updated_by = users[actor.pk]
        target.save(
            update_fields=[
                "password",
                "must_change_password",
                "auth_epoch",
                "updated_by",
                "updated_at",
            ]
        )
        record_event(
            action="reset_password",
            actor=users[actor.pk],
            subject=target,
            company=company,
            reason=reason,
            resource=target,
        )
        now = timezone.now()
        PasswordResetRequest.objects.filter(
            user=target,
            status=PasswordResetRequest.Status.PENDING,
        ).update(
            status=PasswordResetRequest.Status.FULFILLED,
            resolved_by=users[actor.pk],
            resolved_at=now,
            updated_at=now,
        )
        return temporary_password


def set_account_status(*, actor, user_id, active, reason=None):
    if type(active) is not bool:
        raise ValidationError("is_active must be boolean")
    with locked_users(actor.pk, user_id) as users:
        current = users[actor.pk]
        if actor.auth_epoch != current.auth_epoch or actor.password != current.password:
            raise PermissionDenied("Authentication changed")
        target = users[user_id]
        company = _authorize(users[actor.pk], target, "status")
        reason = _safe_reason(reason)
        if target.is_active == active:
            return active
        target.is_active = active
        target.auth_epoch += 1
        target.updated_by = users[actor.pk]
        if not active:
            target.set_unusable_password()
            target.must_change_password = True
        target.save(
            update_fields=[
                "is_active",
                "password",
                "must_change_password",
                "auth_epoch",
                "updated_by",
                "updated_at",
            ]
        )
        record_event(
            action="activate" if active else "deactivate",
            actor=users[actor.pk],
            subject=target,
            company=company,
            reason=reason,
            resource=target,
        )
        return active


def revoke_account_sessions(*, actor, user_id, reason=None):
    with locked_users(actor.pk, user_id) as users:
        current = users[actor.pk]
        if actor.auth_epoch != current.auth_epoch or actor.password != current.password:
            raise PermissionDenied("Authentication changed")
        target = users[user_id]
        company = _authorize(users[actor.pk], target, "revoke")
        reason = _safe_reason(reason)
        target.auth_epoch += 1
        target.updated_by = users[actor.pk]
        target.save(update_fields=["auth_epoch", "updated_by", "updated_at"])
        record_event(
            action="session.revoke",
            actor=users[actor.pk],
            subject=target,
            company=company,
            reason=reason,
            resource=target,
        )
        return target.auth_epoch
