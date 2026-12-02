import uuid

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Exists, OuterRef, Prefetch, Q
from django.http import Http404
from django.utils import timezone
from django.views.decorators.cache import never_cache

from apps.accounts.audit import record_event
from apps.accounts.lifecycle import (
    reset_account,
    revoke_account_sessions,
    set_account_status,
)
from apps.accounts.models import CompanyRoleGrant, PasswordResetRequest, User
from apps.accounts.provisioning import provision_company_account
from apps.accounts.serializers import ProvisionSerializer
from apps.tenants.models import BranchAssignment, TenantMembership
from apps.tenants.selectors import current_interval


def _actor_company(request, *, at=None):
    user = request.user
    if (
        not getattr(user, "is_authenticated", False)
        or not user.is_active
        or user.must_change_password
        or user.account_kind != User.AccountKind.COMPANY
    ):
        raise PermissionDenied("Not authorized")
    at = at or timezone.now()
    grant_qs = (
        CompanyRoleGrant.objects.select_related("membership__tenant")
        .filter(
            membership__user=user,
            membership__tenant__is_active=True,
            role=CompanyRoleGrant.Role.ACCOUNTANT,
            branch__isnull=True,
        )
        .filter(current_interval(at))
        .filter(
            Q(membership__effective_until__isnull=True)
            | Q(membership__effective_until__gt=at),
            membership__effective_from__lte=at,
        )
    )
    raw_tenant_id = request.query_params.get("tenant_id") or request.query_params.get(
        "company_id"
    )
    if raw_tenant_id is not None:
        try:
            tenant_uuid = uuid.UUID(str(raw_tenant_id))
        except ValueError as exc:
            raise PermissionDenied("Not authorized") from exc
        grant_qs = grant_qs.filter(membership__tenant_id=tenant_uuid)
    grants = list(grant_qs[:2])
    if len(grants) != 1:
        raise PermissionDenied("Not authorized")
    return grants[0].membership.tenant


@never_cache
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def list_company_accounts(request):
    at = timezone.now()
    try:
        company = _actor_company(request, at=at)
    except PermissionDenied:
        return Response({"detail": "Not authorized"}, status=403)

    memberships = (
        TenantMembership.objects.filter(
            tenant=company,
            user__account_kind=User.AccountKind.COMPANY,
        )
        .filter(current_interval(at))
        .select_related("user")
        .prefetch_related(
            Prefetch(
                "role_grants",
                queryset=CompanyRoleGrant.objects.filter(current_interval(at))
                .select_related("branch")
                .order_by("role", "branch__name", "id"),
                to_attr="_active_grants",
            ),
            Prefetch(
                "branch_assignments",
                queryset=BranchAssignment.objects.filter(
                    current_interval(at), branch__is_active=True
                )
                .select_related("branch")
                .order_by("branch__name", "id"),
                to_attr="_active_assignments",
            ),
        )
        .order_by("-user__created_at", "user__login_id", "user__id")
    )

    results = []
    for membership in memberships:
        account = membership.user
        active_grants = getattr(membership, "_active_grants", [])
        active_assignments = getattr(membership, "_active_assignments", [])
        roles = sorted({grant.role for grant in active_grants})
        company_wide_roles = sorted(
            {grant.role for grant in active_grants if grant.branch_id is None}
        )
        branch_map = {
            str(assignment.branch_id): {
                "id": str(assignment.branch_id),
                "name": assignment.branch.name,
                "roles": set(),
            }
            for assignment in active_assignments
        }
        for grant in active_grants:
            if grant.branch_id is not None:
                key = str(grant.branch_id)
                if key in branch_map:
                    branch_map[key]["roles"].add(grant.role)
        branches = [
            {
                "id": entry["id"],
                "name": entry["name"],
                "roles": sorted(entry["roles"]),
            }
            for entry in branch_map.values()
        ]
        results.append(
            {
                "id": str(account.pk),
                "login_id": account.login_id,
                "email": account.email,
                "first_name": account.first_name,
                "last_name": account.last_name,
                "roles": roles,
                "company_wide_roles": company_wide_roles,
                "branches": branches,
                "is_active": account.is_active,
                "must_change_password": account.must_change_password,
                "created_at": account.created_at.isoformat(),
            }
        )
    return Response({"results": results})


@never_cache
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def list_password_reset_requests(request):
    at = timezone.now()
    try:
        company = _actor_company(request, at=at)
    except PermissionDenied:
        return Response({"detail": "Not authorized"}, status=403)

    company_accountant_grants = CompanyRoleGrant.objects.filter(
        membership__user_id=OuterRef("user_id"),
        membership__tenant=company,
        role=CompanyRoleGrant.Role.ACCOUNTANT,
        branch__isnull=True,
    ).filter(current_interval(at))
    active_company_membership = TenantMembership.objects.filter(
        user_id=OuterRef("user_id"),
        tenant=company,
    ).filter(current_interval(at))

    rows = (
        PasswordResetRequest.objects.filter(
            tenant=company,
            status=PasswordResetRequest.Status.PENDING,
            user__account_kind=User.AccountKind.COMPANY,
        )
        .annotate(
            _is_member=Exists(active_company_membership),
            _is_company_accountant=Exists(company_accountant_grants),
        )
        .filter(_is_member=True, _is_company_accountant=False)
        .select_related("user")
        .order_by("-created_at", "id")
    )

    results = [
        {
            "id": str(row.pk),
            "user_id": str(row.user_id),
            "login_id": row.user.login_id,
            "requested_login_id": row.requested_login_id,
            "email": row.user.email,
            "first_name": row.user.first_name,
            "last_name": row.user.last_name,
            "note": row.note,
            "status": row.status,
            "created_at": row.created_at.isoformat(),
        }
        for row in rows
    ]
    return Response({"results": results})


@never_cache
@api_view(["POST"])
@permission_classes([IsAuthenticated])
@transaction.atomic
def dismiss_password_reset_request(request, request_id):
    at = timezone.now()
    try:
        company = _actor_company(request, at=at)
    except PermissionDenied:
        return Response({"detail": "Not authorized"}, status=403)

    company_accountant_grants = CompanyRoleGrant.objects.filter(
        membership__user_id=OuterRef("user_id"),
        membership__tenant=company,
        role=CompanyRoleGrant.Role.ACCOUNTANT,
        branch__isnull=True,
    ).filter(current_interval(at))
    active_company_membership = TenantMembership.objects.filter(
        user_id=OuterRef("user_id"),
        tenant=company,
    ).filter(current_interval(at))

    reset_req = (
        PasswordResetRequest.objects.select_for_update()
        .filter(
            pk=request_id,
            tenant=company,
            user__account_kind=User.AccountKind.COMPANY,
        )
        .exclude(user_id=request.user.pk)
        .annotate(
            _is_member=Exists(active_company_membership),
            _is_company_accountant=Exists(company_accountant_grants),
        )
        .filter(_is_member=True, _is_company_accountant=False)
        .select_related("user")
        .first()
    )
    if reset_req is None:
        raise Http404
    if reset_req.status != PasswordResetRequest.Status.PENDING:
        return Response(
            {"detail": "Reset request is already resolved."}, status=409
        )
    reset_req.status = PasswordResetRequest.Status.DISMISSED
    reset_req.resolved_by = request.user
    reset_req.resolved_at = at
    reset_req.save(
        update_fields=["status", "resolved_by", "resolved_at", "updated_at"]
    )
    record_event(
        action="password_reset_dismiss",
        actor=request.user,
        subject=reset_req.user,
        company=company,
        resource=reset_req,
        metadata={"reset_request_id": str(reset_req.pk), "status": reset_req.status},
    )
    return Response({"id": str(reset_req.pk), "status": reset_req.status})


@never_cache
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def provision_account(request):
    serializer = ProvisionSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    data = serializer.validated_data
    from django.core.exceptions import PermissionDenied, ValidationError
    from django.db import IntegrityError

    try:
        user, temporary_password = provision_company_account(
            actor=request.user,
            company_id=data["tenant_id"],
            branch_id=data.get("branch_id"),
            role=data["role"],
            login_id=data["login_id"],
            email=data["email"],
            first_name=data.get("first_name", ""),
            last_name=data.get("last_name", ""),
        )
    except PermissionDenied:
        return Response({"detail": "Not authorized"}, status=403)
    except (ValidationError, IntegrityError):
        return Response({"detail": "Account identifier unavailable"}, status=400)
    return Response(
        {"id": str(user.pk), "temporary_password": temporary_password},
        status=status.HTTP_201_CREATED,
    )


@never_cache
@api_view(["POST"])
@permission_classes([IsAuthenticated])
@transaction.atomic
def reset_account_password(request, user_id):
    from django.core.exceptions import PermissionDenied, ValidationError

    try:
        temporary_password = reset_account(
            actor=request.user, user_id=user_id, reason=request.data.get("reason")
        )
    except (User.DoesNotExist, PermissionDenied):
        raise Http404
    except ValidationError:
        return Response(
            {"detail": "A safe reason of 1-500 characters is required"}, status=400
        )
    return Response({"temporary_password": temporary_password})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
@transaction.atomic
@never_cache
def set_account_active(request, user_id):
    active = request.data.get("is_active")
    if not isinstance(active, bool):
        return Response({"detail": "is_active must be boolean"}, status=400)
    from django.core.exceptions import PermissionDenied, ValidationError

    try:
        set_account_status(
            actor=request.user,
            user_id=user_id,
            active=active,
            reason=request.data.get("reason"),
        )
    except (User.DoesNotExist, PermissionDenied):
        raise Http404
    except ValidationError:
        return Response(
            {"detail": "A safe reason of 1-500 characters is required"}, status=400
        )
    return Response({"is_active": active})


@never_cache
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def revoke_account_sessions_view(request, user_id):
    from django.core.exceptions import PermissionDenied, ValidationError

    try:
        epoch = revoke_account_sessions(
            actor=request.user, user_id=user_id, reason=request.data.get("reason")
        )
    except (User.DoesNotExist, PermissionDenied):
        raise Http404
    except ValidationError:
        return Response(
            {"detail": "A safe reason of 1-500 characters is required"}, status=400
        )
    return Response({"revoked": True, "auth_epoch": epoch})
