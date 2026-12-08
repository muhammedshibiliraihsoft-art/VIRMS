import json
import logging

from django.contrib.auth import authenticate, login, logout
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST

from apps.tenants.models import TenantMembership
from apps.tenants.selectors import company_context, current_interval

from .audit import record_event
from .login_admission import admit_password_reset_request, login_attempt
from .login_id import canonical_login_id
from .models import PasswordResetRequest, RoleAssignment, User
from .platform_identity import is_platform_actor

logger = logging.getLogger(__name__)

RESET_REQUEST_CONFIRMATION = (
    "If this login ID exists, your reset request has been sent to your Company Accountant or Support."
)


def body_data(request, *, max_bytes=None):
    try:
        body = request.body
        if max_bytes is not None and len(body) > max_bytes:
            return None
        value = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def login_content_length_is_bounded(request):
    try:
        length = int(request.META.get("CONTENT_LENGTH", ""))
    except (TypeError, ValueError):
        return False
    return 0 < length <= 8192


@never_cache
@ensure_csrf_cookie
@require_GET
def csrf(request):
    return JsonResponse({"detail": "CSRF cookie set"})


def _auth_me_payload(user):
    companies, truncated = company_context(user)
    roles = {role for company in companies for role in company["roles"]}
    if is_platform_actor(user):
        roles.add(RoleAssignment.Role.BACK_OFFICE)
    return {
        "id": str(user.pk),
        "login_id": user.login_id,
        "must_change_password": user.must_change_password,
        "roles": sorted(roles),
        "tenant_ids": sorted(company["id"] for company in companies),
        "companies": companies,
        "company_context_truncated": truncated,
    }


@never_cache
@csrf_protect
@require_POST
def login_view(request):
    if not login_content_length_is_bounded(request):
        return JsonResponse({"detail": "Invalid request"}, status=400)
    data = body_data(request, max_bytes=8192)
    if data is None:
        return JsonResponse({"detail": "Invalid request"}, status=400)
    login_id = data.get("login_id")
    password = data.get("password")
    if not isinstance(login_id, str) or not isinstance(password, str):
        return JsonResponse({"detail": "Invalid credentials"}, status=401)
    with login_attempt(request, login_id) as outcome:
        if not outcome.allowed:
            response = JsonResponse(
                {"detail": "Too many attempts. Try later"}, status=429
            )
            response["Retry-After"] = str(outcome.retry_after)
            return response
        try:
            identity = canonical_login_id(login_id, allow_empty=True)
        except ValidationError:
            identity = ""
        user = (
            authenticate(request, username=identity, password=password)
            if identity
            else None
        )
        outcome.authenticated = user is not None and user.is_active
    if not outcome.authenticated:
        logger.warning("Login failed")
        return JsonResponse({"detail": "Invalid credentials"}, status=401)
    login(request, user)
    return JsonResponse(
        {
            "must_change_password": user.must_change_password,
            "user": _auth_me_payload(user),
        }
    )


@never_cache
@csrf_protect
@require_POST
def logout_view(request):
    logout(request)
    return JsonResponse({"detail": "Signed out"})


@never_cache
@ensure_csrf_cookie
@require_GET
def me_view(request):
    user = request.user
    if not user.is_authenticated or not user.is_active:
        return JsonResponse({"detail": "Authentication required"}, status=401)
    return JsonResponse(_auth_me_payload(user))


@never_cache
@csrf_protect
@require_POST
def change_password_view(request):
    user = request.user
    if not user.is_authenticated or not user.is_active:
        return JsonResponse({"detail": "Authentication required"}, status=401)
    data = body_data(request)
    if data is None:
        return JsonResponse({"detail": "Invalid request"}, status=400)
    from django.core.exceptions import PermissionDenied

    from .passwords import change_private_password

    try:
        change_private_password(
            request,
            current_password=data.get("current_password"),
            new_password=data.get("new_password"),
            confirmation=data.get("confirm_password"),
        )
    except PermissionDenied:
        return JsonResponse({"detail": "Authentication required"}, status=401)
    except ValidationError as error:
        return JsonResponse({"errors": error.messages}, status=400)
    return JsonResponse({"detail": "Password changed"})


@never_cache
@csrf_protect
@require_POST
def password_reset_request_view(request):
    if not login_content_length_is_bounded(request):
        return JsonResponse({"detail": "Invalid request"}, status=400)
    data = body_data(request, max_bytes=8192)
    if data is None:
        return JsonResponse({"detail": "Invalid request"}, status=400)
    login_id = data.get("login_id")
    note = data.get("note", "")
    if not isinstance(login_id, str) or not login_id.strip():
        return JsonResponse({"detail": "Login ID is required."}, status=400)
    if note is None:
        note = ""
    if not isinstance(note, str) or any(ord(c) < 32 for c in note):
        return JsonResponse({"detail": "Note contains invalid characters."}, status=400)
    cleaned_note = note.strip()
    if len(cleaned_note) > 200:
        return JsonResponse(
            {"detail": "Note must be 200 characters or fewer."}, status=400
        )

    allowed, retry_after = admit_password_reset_request(request, login_id)
    if not allowed:
        response = JsonResponse({"detail": "Too many attempts. Try later"}, status=429)
        response["Retry-After"] = str(retry_after)
        return response

    try:
        identity = canonical_login_id(login_id, allow_empty=True)
    except ValidationError:
        identity = ""

    if identity:
        with transaction.atomic():
            user = (
                User.objects.select_for_update()
                .filter(login_id=identity, is_active=True)
                .first()
            )
            if user is not None:
                tenant = None
                if user.account_kind == User.AccountKind.COMPANY:
                    membership = (
                        TenantMembership.objects.filter(
                            user=user, tenant__is_active=True
                        )
                        .filter(current_interval())
                        .select_related("tenant")
                        .order_by("created_at", "id")
                        .first()
                    )
                    tenant = membership.tenant if membership is not None else None
                existing = (
                    PasswordResetRequest.objects.select_for_update()
                    .filter(
                        user=user,
                        status=PasswordResetRequest.Status.PENDING,
                    )
                    .first()
                )
                if existing is not None:
                    update_fields = []
                    if existing.requested_login_id != identity[:150]:
                        existing.requested_login_id = identity[:150]
                        update_fields.append("requested_login_id")
                    if cleaned_note and existing.note != cleaned_note:
                        existing.note = cleaned_note
                        update_fields.append("note")
                    if update_fields:
                        update_fields.append("updated_at")
                        existing.save(update_fields=update_fields)
                else:
                    reset_req = PasswordResetRequest.objects.create(
                        user=user,
                        tenant=tenant,
                        requested_login_id=identity[:150],
                        note=cleaned_note,
                        status=PasswordResetRequest.Status.PENDING,
                    )
                    record_event(
                        action="password_reset_request",
                        actor=None,
                        subject=user,
                        company=tenant,
                        resource=reset_req,
                        metadata={
                            "reset_request_id": str(reset_req.pk),
                            "status": reset_req.status,
                        },
                    )
    return JsonResponse({"detail": RESET_REQUEST_CONFIRMATION}, status=200)
