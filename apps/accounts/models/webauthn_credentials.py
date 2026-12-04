import uuid

from django.conf import settings
from django.db import models


class WebAuthnCredential(models.Model):
    """Stores a user's WebAuthn / Passkey credential (Fingerprint, Face ID, Windows Hello)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="webauthn_credentials",
    )
    credential_id = models.CharField(max_length=512, unique=True)
    public_key = models.BinaryField()
    sign_count = models.PositiveIntegerField(default=0)
    transports = models.JSONField(default=list, blank=True)
    device_name = models.CharField(max_length=120, blank=True, default="Biometric Passkey")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(
                fields=["user", "is_active"],
                name="accounts_webauthn_user_act_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.user} - {self.device_name}"
