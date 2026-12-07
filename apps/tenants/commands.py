"""Protected internal commands. No generic CRUD or new public adapters."""

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.utils import timezone

from apps.accounts.audit import record_event
from apps.accounts.locks import locked_users
from apps.accounts.models import CompanyRoleGrant, User
from apps.accounts.policy import require_action

from . import primitives
from .exceptions import CompanyModuleStateConflict
from .models import (
    Branch,
    BranchAssignment,
    CompanyModuleCode,
    CompanyModuleState,
    Tenant,
    TenantMembership,
)
from .selectors import current_interval


def create_company(*, actor, name, slug):
    with locked_users(actor.pk) as users:
        if (
            actor.auth_epoch != users[actor.pk].auth_epoch
            or actor.password != users[actor.pk].password
        ):
            raise PermissionDenied("Authentication changed")
        actor = require_action(users[actor.pk], "company.create")
        return primitives._create_company(actor=actor, name=name, slug=slug)


def set_company(*, actor, company, name=None, is_active=None):
    with locked_users(actor.pk) as users:
        if (
            actor.auth_epoch != users[actor.pk].auth_epoch
            or actor.password != users[actor.pk].password
        ):
            raise PermissionDenied("Authentication changed")
        company = Tenant.objects.select_for_update().get(pk=company.pk)
        action = (
            "company.rename"
            if is_active is None
            else "company.activate" if is_active else "company.suspend"
        )
        actor = require_action(users[actor.pk], action, company=company)
        return primitives._set_company(
            actor=actor, company=company, name=name, is_active=is_active
        )


def add_membership(*, actor, company, user):
    with locked_users(actor.pk, user.pk) as users:
        if (
            actor.auth_epoch != users[actor.pk].auth_epoch
            or actor.password != users[actor.pk].password
        ):
            raise PermissionDenied("Authentication changed")
        company = Tenant.objects.select_for_update().get(pk=company.pk)
        actor = require_action(users[actor.pk], "membership.add", company=company)
        return primitives._add_membership(
            actor=actor, company=company, user=users[user.pk]
        )


def end_membership(*, actor, membership):
    with locked_users(actor.pk, membership.user_id) as users:
        if (
            actor.auth_epoch != users[actor.pk].auth_epoch
            or actor.password != users[actor.pk].password
        ):
            raise PermissionDenied("Authentication changed")
        company = Tenant.objects.select_for_update().get(pk=membership.tenant_id)
        actor = require_action(users[actor.pk], "membership.end", company=company)
        membership = TenantMembership.objects.select_for_update().get(
            pk=membership.pk, tenant=company
        )
        return primitives._end_membership(actor=actor, membership=membership)


def create_branch(*, actor, company, name):
    with locked_users(actor.pk) as users:
        if (
            actor.auth_epoch != users[actor.pk].auth_epoch
            or actor.password != users[actor.pk].password
        ):
            raise PermissionDenied("Authentication changed")
        company = Tenant.objects.select_for_update().get(pk=company.pk)
        actor = require_action(users[actor.pk], "branch.create", company=company)
        cleaned_name = name.strip() if isinstance(name, str) else name
        if Branch.objects.filter(
            tenant=company, is_active=True, name__iexact=cleaned_name
        ).exists():
            raise ValidationError(
                {"name": "A Branch with this name already exists in this Company."}
            )
        return primitives._create_branch(actor=actor, company=company, name=cleaned_name)


def delete_branch(*, actor, company, branch_id):
    with locked_users(actor.pk) as users:
        if (
            actor.auth_epoch != users[actor.pk].auth_epoch
            or actor.password != users[actor.pk].password
        ):
            raise PermissionDenied("Authentication changed")
        company = Tenant.objects.select_for_update().get(pk=company.pk)
        actor = require_action(users[actor.pk], "branch.delete", company=company)
        branch = Branch.objects.select_for_update().filter(
            pk=branch_id, tenant=company, is_active=True
        ).first()
        if branch is None:
            raise LookupError("Branch not found.")
        if (
            CompanyRoleGrant.objects.filter(branch=branch)
            .filter(current_interval())
            .exists()
        ):
            raise ValidationError(
                {"detail": "Cannot delete this Branch while active branch-scoped role grants exist."}
            )
        if branch.current_vehicles.filter(is_active=True).exists():
            raise ValidationError(
                {"detail": "Cannot delete this Branch while active vehicles are assigned to it."}
            )
        if branch.garage_jobs.filter(status="OPEN").exists():
            raise ValidationError(
                {"detail": "Cannot delete this Branch while open garage jobs exist on it."}
            )
        if BranchAssignment.objects.filter(branch=branch).filter(current_interval()).exists():
            raise ValidationError(
                {"detail": "Cannot delete this Branch while active Staff assignments exist on it."}
            )
        from apps.garage.models import LabourPerson
        from apps.inventory.models import InventoryProduct

        if LabourPerson.objects.filter(tenant=company, branch=branch, is_active=True).exists():
            raise ValidationError(
                {"detail": "Cannot delete this Branch while active Labour records exist on it."}
            )
        if InventoryProduct.objects.filter(company=company, branch=branch, stock_qty__gt=0).exists():
            raise ValidationError(
                {"detail": "Cannot delete this Branch while positive Inventory stock exists on it."}
            )
        branch.is_active = False
        branch.save(update_fields=["is_active", "updated_at"])
        record_event(
            action="branch.delete",
            actor=actor,
            company=company,
            branch=branch,
            resource=branch,
            metadata={"branch_id": str(branch.pk)},
        )
        return branch.pk


def set_company_module_state(
    *,
    actor,
    company,
    module_code,
    state,
    expected_version,
    reason,
    request_id=None,
):
    if module_code not in CompanyModuleCode.values:
        raise ValidationError({"module_code": "Unsupported module code."})
    if state not in CompanyModuleState.State.values:
        raise ValidationError({"state": "Unsupported module state."})
    if type(expected_version) is not int or expected_version < 0:
        raise ValidationError(
            {"expected_version": "A non-negative version is required."}
        )
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 500:
        raise ValidationError(
            {"reason": "A reason of 1 to 500 characters is required."}
        )

    try:
        with locked_users(actor.pk) as users:
            if (
                actor.auth_epoch != users[actor.pk].auth_epoch
                or actor.password != users[actor.pk].password
            ):
                raise PermissionDenied("Authentication changed")
            company = Tenant.objects.select_for_update().get(pk=company.pk)
            actor = require_action(
                users[actor.pk], "module.configure", company=company
            )
            return primitives._set_company_module_state(
                actor=actor,
                company=company,
                module_code=module_code,
                state=state,
                expected_version=expected_version,
                reason=reason,
                request_id=request_id,
            )
    except IntegrityError as error:
        constraint_name = getattr(
            getattr(getattr(error, "__cause__", None), "diag", None),
            "constraint_name",
            None,
        )
        if constraint_name == "company_module_rev_unique":
            raise CompanyModuleStateConflict(
                "Company module state changed concurrently; reload before retrying.",
                code="stale_version",
            ) from error
        raise


def assign_branch(*, actor, membership, branch):
    with locked_users(actor.pk, membership.user_id) as users:
        if (
            actor.auth_epoch != users[actor.pk].auth_epoch
            or actor.password != users[actor.pk].password
        ):
            raise PermissionDenied("Authentication changed")
        company = Tenant.objects.select_for_update().get(pk=membership.tenant_id)
        actor = require_action(users[actor.pk], "assignment.add", company=company)
        membership = TenantMembership.objects.select_for_update().get(
            pk=membership.pk, tenant=company
        )
        branch = Branch.objects.select_for_update().get(pk=branch.pk, tenant=company)
        return primitives._assign_branch(
            actor=actor, membership=membership, branch=branch
        )


def grant_role(*, actor, membership, role, branch=None):
    with locked_users(actor.pk, membership.user_id) as users:
        if (
            actor.auth_epoch != users[actor.pk].auth_epoch
            or actor.password != users[actor.pk].password
        ):
            raise PermissionDenied("Authentication changed")
        company = Tenant.objects.select_for_update().get(pk=membership.tenant_id)
        actor = require_action(users[actor.pk], "role.add", company=company)
        membership = (
            TenantMembership.objects.select_for_update()
            .filter(pk=membership.pk, user__is_active=True)
            .filter(current_interval())
            .first()
        )
        if membership is None or role not in CompanyRoleGrant.Role.values:
            raise ValidationError("Invalid membership or role")
        if users[membership.user_id].account_kind != User.AccountKind.COMPANY:
            raise ValidationError("Company role grants require a Company account")
        if branch is not None:
            branch = Branch.objects.select_for_update().get(
                pk=branch.pk, tenant=company
            )
            if (
                not BranchAssignment.objects.filter(
                    membership=membership, branch=branch
                )
                .filter(current_interval())
                .exists()
            ):
                raise ValidationError("Effective Branch assignment required")
        from django.db.models import Q

        if (
            CompanyRoleGrant.objects.filter(
                membership=membership, role=role, branch=branch
            )
            .filter(
                Q(effective_until__isnull=True) | Q(effective_until__gt=timezone.now())
            )
            .exists()
        ):
            raise ValidationError("Existing grant interval requires review")
        row = CompanyRoleGrant(
            membership=membership, role=role, branch=branch, assigned_by=actor
        )
        row.full_clean()
        row.save()
        record_event(
            action="role.add",
            actor=actor,
            subject=membership.user,
            company=company,
            branch=branch,
            resource=row,
            metadata={"role": role},
        )
        return row


def end_scope_row(*, actor, row):
    if not isinstance(row, (BranchAssignment, CompanyRoleGrant)):
        raise ValidationError("Unsupported scope record")
    with locked_users(actor.pk, row.membership.user_id) as users:
        if (
            actor.auth_epoch != users[actor.pk].auth_epoch
            or actor.password != users[actor.pk].password
        ):
            raise PermissionDenied("Authentication changed")
        company = Tenant.objects.select_for_update().get(pk=row.membership.tenant_id)
        action = "assignment.end" if isinstance(row, BranchAssignment) else "role.end"
        actor = require_action(users[actor.pk], action, company=company)
        TenantMembership.objects.select_for_update().get(pk=row.membership_id)
        if row.branch_id:
            Branch.objects.select_for_update().get(pk=row.branch_id, tenant=company)
        row = type(row).objects.select_for_update().get(pk=row.pk)
        now = timezone.now()
        if row.effective_until is not None and row.effective_until <= now:
            return row
        if now <= row.effective_from:
            raise ValidationError("Cannot end future scope")
        row.effective_until = now
        row.save(update_fields=["effective_until", "updated_at"])
        record_event(
            action=action,
            actor=actor,
            subject=row.membership.user,
            company=company,
            branch=row.branch,
            resource=row,
        )
        return row


def rename_branch(*, actor, branch, name):
    with locked_users(actor.pk) as users:
        if (
            actor.auth_epoch != users[actor.pk].auth_epoch
            or actor.password != users[actor.pk].password
        ):
            raise PermissionDenied("Authentication changed")
        company = Tenant.objects.select_for_update().get(pk=branch.tenant_id)
        actor = require_action(users[actor.pk], "branch.rename", company=company)
        branch = Branch.objects.select_for_update().get(pk=branch.pk, tenant=company)
        if branch.name == name:
            return branch
        branch.name = name
        branch.full_clean()
        branch.save(update_fields=["name", "updated_at"])
        record_event(
            action="branch.rename",
            actor=actor,
            company=company,
            branch=branch,
            resource=branch,
            metadata={"name": name},
        )
        return branch
