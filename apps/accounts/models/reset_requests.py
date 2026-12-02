from django.db import models

from apps.common.models import TimestampedUUIDModel


class PasswordResetRequest(TimestampedUUIDModel):
    """Account recovery request routed to Company Accountant or Platform Admin."""

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        FULFILLED = "FULFILLED", "Fulfilled"
        DISMISSED = "DISMISSED", "Dismissed"

    user = models.ForeignKey(
        "accounts.User",
        on_delete=models.PROTECT,
        related_name="password_reset_requests",
    )
    tenant = models.ForeignKey(
        "tenants.Tenant",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="password_reset_requests",
    )
    requested_login_id = models.CharField(max_length=150)
    note = models.CharField(max_length=200, blank=True)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
    )
    resolved_by = models.ForeignKey(
        "accounts.User",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="resolved_password_reset_requests",
    )
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(
                fields=["tenant", "status", "created_at"],
                name="pw_reset_tenant_status_idx",
            ),
            models.Index(
                fields=["user", "status"],
                name="pw_reset_user_status_idx",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(status__in=["PENDING", "FULFILLED", "DISMISSED"]),
                name="pw_reset_status_known",
            ),
            models.UniqueConstraint(
                fields=["user"],
                condition=models.Q(status="PENDING"),
                name="one_pending_pw_reset_per_user",
            ),
        ]

    def __str__(self):
        return f"{self.requested_login_id} ({self.status})"
