"""Web Push subscription management and safe summary dispatch for Investor & Owner portals."""

import json
import logging
import os

from django.core.exceptions import PermissionDenied, ValidationError

from apps.tenants.models import TenantMembership

from .models import CompanyRoleGrant, PushSubscription

logger = logging.getLogger(__name__)


def vapid_public_key() -> str:
    return os.getenv("VIRMS_VAPID_PUBLIC_KEY", "").strip()


def vapid_private_key() -> str:
    return os.getenv("VIRMS_VAPID_PRIVATE_KEY", "").strip()


def vapid_claims_sub() -> str:
    return os.getenv("VIRMS_VAPID_CLAIMS_SUB", "mailto:support@virms.local").strip()


def _verify_role_scope(*, user, company_id, role_scope):
    if role_scope not in PushSubscription.RoleScope.values:
        raise ValidationError("Unsupported push role scope.")
    membership = TenantMembership.objects.filter(
        user=user, tenant_id=company_id, is_active=True
    ).first()
    if membership is None:
        raise PermissionDenied("Not authorized for this Company.")
    has_role = CompanyRoleGrant.objects.filter(
        membership=membership,
        role=role_scope,
        is_active=True,
    ).exists()
    if not has_role:
        raise PermissionDenied("Role scope is not active for this account.")
    return membership.tenant


def register_push_subscription(*, user, company_id, endpoint, p256dh, auth, role_scope):
    tenant = _verify_role_scope(user=user, company_id=company_id, role_scope=role_scope)
    if not endpoint or not p256dh or not auth:
        raise ValidationError("Push subscription endpoint and keys are required.")
    sub, _ = PushSubscription.objects.update_or_create(
        user=user,
        tenant=tenant,
        endpoint=endpoint,
        defaults={
            "role_scope": role_scope,
            "p256dh": p256dh,
            "auth": auth,
            "is_active": True,
        },
    )
    return sub


def remove_push_subscription(*, user, company_id, endpoint):
    PushSubscription.objects.filter(
        user=user,
        tenant_id=company_id,
        endpoint=endpoint,
    ).update(is_active=False)


def send_role_push_notification(*, company_id, role_scope, title, body, url="/"):
    """Best-effort Web Push dispatch; never breaks business transactions when unconfigured."""
    priv = vapid_private_key()
    pub = vapid_public_key()
    if not priv or not pub:
        return 0
    try:
        from pywebpush import WebPushException, webpush  # type: ignore
    except ImportError:
        logger.debug("pywebpush is not installed; skipping Web Push delivery.")
        return 0

    subs = PushSubscription.objects.filter(
        tenant_id=company_id,
        role_scope=role_scope,
        is_active=True,
    )
    payload = json.dumps({"title": title, "body": body, "url": url})
    sent = 0
    for sub in subs:
        try:
            webpush(
                subscription_info={
                    "endpoint": sub.endpoint,
                    "keys": {"p256dh": sub.p256dh, "auth": sub.auth},
                },
                data=payload,
                vapid_private_key=priv,
                vapid_claims={"sub": vapid_claims_sub()},
            )
            sent += 1
        except WebPushException as exc:
            if getattr(exc, "response", None) and exc.response.status_code in (404, 410):
                sub.is_active = False
                sub.save(update_fields=["is_active", "updated_at"])
            else:
                logger.warning("Web Push delivery failed for subscription %s: %s", sub.pk, exc)
    return sent
