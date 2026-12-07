import json
import logging
import time
from urllib.parse import urlparse

from django.conf import settings
from django.contrib.auth import login
from django.core.exceptions import ValidationError
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_GET, require_http_methods, require_POST
from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url
from webauthn.helpers.structs import (
    AuthenticatorAttachment,
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from .login_admission import login_attempt
from .login_id import canonical_login_id
from .models import User, WebAuthnCredential

logger = logging.getLogger(__name__)

_CHALLENGE_TTL_SECONDS = 300
_REG_SESSION_KEY = "webauthn_reg_challenge"
_AUTH_SESSION_KEY = "webauthn_auth_challenge"


def _json_body(request):
    try:
        if not request.body:
            return {}
        data = json.loads(request.body)
        return data if isinstance(data, dict) else None
    except (ValueError, UnicodeDecodeError):
        return None


def _resolve_rp_context(request):
    """Resolve (rp_id, expected_origin) safely from trusted origins or validated Host."""
    origin = (request.META.get("HTTP_ORIGIN") or "").strip().rstrip("/")
    trusted = {o.strip().rstrip("/") for o in getattr(settings, "CSRF_TRUSTED_ORIGINS", []) if o}
    if origin:
        parsed = urlparse(origin)
        host = parsed.hostname or ""
        is_local = host in {"localhost", "127.0.0.1"} and parsed.scheme in {"http", "https"}
        if origin in trusted or is_local or host in getattr(settings, "ALLOWED_HOSTS", []):
            return host, origin

    host = request.get_host().split(":")[0]
    scheme = "https" if request.is_secure() else request.scheme
    return host, f"{scheme}://{request.get_host()}"


def _store_challenge(request, session_key: str, challenge: bytes):
    request.session[session_key] = {
        "c": bytes_to_base64url(challenge),
        "ts": time.time(),
    }


def _pop_challenge(request, session_key: str) -> bytes | None:
    payload = request.session.pop(session_key, None)
    if not isinstance(payload, dict):
        return None
    ts = payload.get("ts")
    c = payload.get("c")
    if not isinstance(ts, (int, float)) or not isinstance(c, str):
        return None
    if time.time() - ts > _CHALLENGE_TTL_SECONDS:
        return None
    try:
        return base64url_to_bytes(c)
    except Exception:
        return None


@never_cache
@csrf_protect
@require_POST
def webauthn_register_options_view(request):
    user = request.user
    if not user.is_authenticated or not user.is_active:
        return JsonResponse({"detail": "Authentication required"}, status=401)
    if user.must_change_password:
        return JsonResponse(
            {"detail": "Set your permanent password before enabling biometrics."},
            status=403,
        )

    rp_id, _ = _resolve_rp_context(request)
    existing = WebAuthnCredential.objects.filter(user=user, is_active=True)
    exclude = [
        PublicKeyCredentialDescriptor(id=base64url_to_bytes(c.credential_id))
        for c in existing
    ]

    options = generate_registration_options(
        rp_id=rp_id,
        rp_name="VIRMS",
        user_id=str(user.pk).encode("utf-8"),
        user_name=user.login_id,
        user_display_name=getattr(user, "display_name", None) or user.login_id,
        exclude_credentials=exclude,
        authenticator_selection=AuthenticatorSelectionCriteria(
            authenticator_attachment=AuthenticatorAttachment.PLATFORM,
            resident_key=ResidentKeyRequirement.DISCOURAGED,
            user_verification=UserVerificationRequirement.REQUIRED,
        ),
    )
    _store_challenge(request, _REG_SESSION_KEY, options.challenge)
    return JsonResponse(json.loads(options_to_json(options)))


@never_cache
@csrf_protect
@require_POST
def webauthn_register_verify_view(request):
    user = request.user
    if not user.is_authenticated or not user.is_active:
        return JsonResponse({"detail": "Authentication required"}, status=401)
    if user.must_change_password:
        return JsonResponse(
            {"detail": "Set your permanent password before enabling biometrics."},
            status=403,
        )

    data = _json_body(request)
    if data is None or not isinstance(data.get("credential"), dict):
        return JsonResponse({"detail": "Invalid credential payload."}, status=400)

    expected_challenge = _pop_challenge(request, _REG_SESSION_KEY)
    if expected_challenge is None:
        return JsonResponse({"detail": "Biometric registration session expired. Try again."}, status=400)

    rp_id, expected_origin = _resolve_rp_context(request)
    try:
        verification = verify_registration_response(
            credential=data["credential"],
            expected_challenge=expected_challenge,
            expected_rp_id=rp_id,
            expected_origin=expected_origin,
            require_user_verification=True,
        )
    except Exception as exc:
        logger.warning("WebAuthn registration verification failed: %s", exc)
        return JsonResponse({"detail": "Biometric verification failed."}, status=400)

    cred_id_b64 = bytes_to_base64url(verification.credential_id)
    device_name = str(data.get("device_name") or "Biometric Passkey").strip()[:120] or "Biometric Passkey"
    transports = data["credential"].get("response", {}).get("transports") or []
    if not isinstance(transports, list):
        transports = []

    cred, _ = WebAuthnCredential.objects.update_or_create(
        credential_id=cred_id_b64,
        defaults={
            "user": user,
            "public_key": verification.credential_public_key,
            "sign_count": verification.sign_count,
            "transports": transports,
            "device_name": device_name,
            "is_active": True,
        },
    )
    return JsonResponse(
        {
            "registered": True,
            "credential": {
                "id": str(cred.pk),
                "credential_id": cred.credential_id,
                "device_name": cred.device_name,
                "created_at": cred.created_at.isoformat(),
            },
        },
        status=201,
    )


@never_cache
@csrf_protect
@require_POST
def webauthn_login_options_view(request):
    data = _json_body(request)
    if data is None:
        return JsonResponse({"detail": "Invalid request."}, status=400)

    rp_id, _ = _resolve_rp_context(request)
    allow_credentials = None
    raw_cred_id = data.get("credential_id")
    raw_login_id = data.get("login_id")
    if isinstance(raw_cred_id, str) and raw_cred_id.strip():
        try:
            allow_credentials = [
                PublicKeyCredentialDescriptor(id=base64url_to_bytes(raw_cred_id.strip()))
            ]
        except Exception:
            allow_credentials = None
    elif isinstance(raw_login_id, str) and raw_login_id.strip():
        try:
            identity = canonical_login_id(raw_login_id, allow_empty=True)
        except ValidationError:
            identity = ""
        if identity:
            user = User.objects.filter(login_id=identity, is_active=True).first()
            if user is not None:
                creds = WebAuthnCredential.objects.filter(user=user, is_active=True)
                if creds.exists():
                    allow_credentials = [
                        PublicKeyCredentialDescriptor(id=base64url_to_bytes(c.credential_id))
                        for c in creds
                    ]

    options = generate_authentication_options(
        rp_id=rp_id,
        allow_credentials=allow_credentials,
        user_verification=UserVerificationRequirement.REQUIRED,
    )
    _store_challenge(request, _AUTH_SESSION_KEY, options.challenge)
    return JsonResponse(json.loads(options_to_json(options)))


@never_cache
@csrf_protect
@require_POST
def webauthn_login_verify_view(request):
    data = _json_body(request)
    if data is None or not isinstance(data.get("credential"), dict):
        return JsonResponse({"detail": "Invalid credential payload."}, status=400)

    credential_payload = data["credential"]
    raw_id = str(credential_payload.get("id") or "").strip()
    if not raw_id:
        return JsonResponse({"detail": "Missing credential id."}, status=400)

    expected_challenge = _pop_challenge(request, _AUTH_SESSION_KEY)
    if expected_challenge is None:
        return JsonResponse({"detail": "Biometric sign-in expired. Try again."}, status=400)

    with login_attempt(request, f"webauthn:{raw_id[:48]}") as outcome:
        if not outcome.allowed:
            response = JsonResponse({"detail": "Too many attempts. Try later"}, status=429)
            response["Retry-After"] = str(outcome.retry_after)
            return response

        cred = (
            WebAuthnCredential.objects.select_related("user")
            .filter(credential_id=raw_id, is_active=True)
            .first()
        )
        if cred is None or not cred.user.is_active or cred.user.must_change_password:
            outcome.authenticated = False
            return JsonResponse({"detail": "Biometric passkey not recognized."}, status=401)

        rp_id, expected_origin = _resolve_rp_context(request)
        try:
            verification = verify_authentication_response(
                credential=credential_payload,
                expected_challenge=expected_challenge,
                expected_rp_id=rp_id,
                expected_origin=expected_origin,
                credential_public_key=bytes(cred.public_key),
                credential_current_sign_count=cred.sign_count,
                require_user_verification=True,
            )
        except Exception as exc:
            logger.warning("WebAuthn login verification failed: %s", exc)
            outcome.authenticated = False
            return JsonResponse({"detail": "Biometric authentication failed."}, status=401)

        outcome.authenticated = True

    cred.sign_count = verification.new_sign_count
    cred.last_used_at = timezone.now()
    cred.save(update_fields=["sign_count", "last_used_at"])
    login(request, cred.user)
    return JsonResponse({"must_change_password": cred.user.must_change_password})


@never_cache
@require_GET
def webauthn_credentials_view(request):
    user = request.user
    if not user.is_authenticated or not user.is_active:
        return JsonResponse({"detail": "Authentication required"}, status=401)
    creds = WebAuthnCredential.objects.filter(user=user, is_active=True).order_by("-created_at")
    return JsonResponse(
        {
            "credentials": [
                {
                    "id": str(c.pk),
                    "device_name": c.device_name,
                    "created_at": c.created_at.isoformat(),
                    "last_used_at": c.last_used_at.isoformat() if c.last_used_at else None,
                }
                for c in creds
            ]
        }
    )


@never_cache
@csrf_protect
@require_http_methods(["DELETE"])
def webauthn_credential_delete_view(request, credential_pk):
    user = request.user
    if not user.is_authenticated or not user.is_active:
        return JsonResponse({"detail": "Authentication required"}, status=401)
    updated = WebAuthnCredential.objects.filter(
        pk=credential_pk,
        user=user,
        is_active=True,
    ).update(is_active=False)
    if not updated:
        return JsonResponse({"detail": "Credential not found."}, status=404)
    return JsonResponse({"deleted": True})
