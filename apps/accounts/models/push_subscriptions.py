import uuid

from django.conf import settings
from django.db import models


class PushSubscription(models.Model):
    class RoleScope(models.TextChoices):
        INVESTOR = "investor", "Investor"
        OWNER = "owner", "Owner"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="push_subscriptions",
    )
    tenant = models.ForeignKey(
        "tenants.Tenant",
        on_delete=models.CASCADE,
        related_name="push_subscriptions",
    )
    role_scope = models.CharField(max_length=16, choices=RoleScope.choices)
    endpoint = models.URLField(max_length=1024)
    p256dh = models.CharField(max_length=255)
    auth = models.CharField(max_length=255)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user", "tenant", "endpoint"],
                name="accounts_push_sub_user_tenant_endpoint_uniq",
            ),
        ]
        indexes = [
            models.Index(
                fields=["tenant", "role_scope", "is_active"],
                name="accounts_push_sub_scope_idx",
            ),
        ]
