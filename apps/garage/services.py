from datetime import date, datetime, time, timedelta
from decimal import Decimal, ROUND_HALF_UP, localcontext
from uuid import uuid4
from zoneinfo import ZoneInfo
import hashlib
import json

from django.core.exceptions import ObjectDoesNotExist, PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Case, Count, DecimalField, Exists, ExpressionWrapper, F, OuterRef, Prefetch, Q, Subquery, Sum, Value, When
from django.db.models.functions import Coalesce
from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError

from apps.accounts.audit import record_event
from apps.accounts.policy import require_action
from apps.common.business_scope import business_scope
from apps.common.domain_mutations import DomainConflict, DomainMutationResult, execute_domain_mutation
from apps.garage.models import GarageCustomerCharge, GarageCustomerCost, GarageCustomerCostCancellation, GarageCustomerCostCorrection, GarageCustomerCostPayment, GarageCustomerCostPaymentCorrection, GarageCustomerCostRefund, GarageCustomerReceipt, GarageReceiptCorrection, GarageJob, GarageJobStatusChange, GarageStockCostLink, GarageWorkEntry, LabourAttendance, LabourAttendanceRevision, LabourOvertime, LabourOvertimeRevision, LabourPayment, LabourPaymentCorrection, LabourPerson, LabourSalaryCreditChoice, LabourStatusChange, LabourWageChange, VehicleWorkDay, VehicleWorkMember, VehicleWorkRevision, normalize_voucher_reference
from apps.garage.salary_credit import absence_credit_preview, attendance_salary_preview
from apps.accounting.models import AccountingAccount, AccountingApplication, AccountingCategory, AccountingEvent, AccountMovement
from apps.accounting.services import _event_row, _reverse_event
from apps.tenants.models import Branch, BranchAssignment, CompanyModuleCode, CompanyModuleState, Tenant
from apps.tenants.selectors import current_interval
from apps.vehicles.models import Vehicle, VehicleExpense, VehicleIdempotencyRecord, VehiclePurchase, VehicleSale
from apps.vehicles.services import (
    _ensure_expense_inventory_not_returned,
    _ensure_expense_not_reversed,
    _expense_effective_state,
    _expense_reversal,
    _expense_totals,
    _is_expense_stock_returned,
    _sale_handover_state,
    _vehicle_financial_review_flags,
    _vehicle_has_active_investor_responsibility,
    _vehicle_investor_responsibility_data,
    create_vehicle_expense,
)


def _stock_job_vehicle_closed(*, company, vehicle):
    """Allow Stock Garage Jobs while Unsold or Advanced (not handed over & unconfirmed)."""
    review_flags = _vehicle_financial_review_flags(company=company, vehicle=vehicle)
    if review_flags["restatement_review_triggered"]:
        return True
    if not review_flags["is_sold"]:
        return False
    sale = (
        VehicleSale.objects.filter(tenant=company, vehicle=vehicle, reversal__isnull=True)
        .select_related("handover_record")
        .prefetch_related("corrections")
        .first()
    )
    if sale is None:
        return False
    return bool(_sale_handover_state(sale)["is_handed_over"])


def _preview_scoped_labour_person(*, actor, company_id, person_id, action, extra_actions=()):
    company = Tenant.objects.filter(pk=company_id, is_active=True).first()
    if company is None:
        raise NotFound("Company not found.")
    current = require_action(actor, action, company=company)
    for extra in extra_actions:
        require_action(current, extra, company=company)
    scope = business_scope(actor=current, company=company)
    rows = LabourPerson.objects.filter(tenant=company, pk=person_id)
    if not scope.is_company_accountant:
        rows = rows.filter(branch_id__in=scope.allowed_branch_ids)
    person = rows.first()
    if person is None:
        raise NotFound("Labour person not found.")
    return person


def _preview_scoped_job(*, actor, company_id, job_id, action, extra_actions=()):
    company = Tenant.objects.filter(pk=company_id, is_active=True).first()
    if company is None:
        raise NotFound("Company not found.")
    current = require_action(actor, action, company=company)
    for extra in extra_actions:
        require_action(current, extra, company=company)
    scope = business_scope(actor=current, company=company)
    rows = GarageJob.objects.select_related("vehicle", "vehicle__current_branch").filter(tenant=company, pk=job_id)
    if not scope.is_company_accountant:
        rows = rows.filter(
            Q(branch_id__in=scope.allowed_branch_ids)
            | Q(
                status=GarageJob.Status.OPEN,
                context=GarageJob.Context.EXTERNAL_CUSTOMER,
                vehicle__current_branch_id__in=scope.allowed_branch_ids,
            )
        )
    job = rows.first()
    if job is None:
        raise NotFound("Job not found.")
    return job


def _job_actor_branch_id(*, actor, company_id, job):
    company = Tenant.objects.filter(pk=company_id, is_active=True).first()
    if company is None:
        return job.branch_id
    scope = business_scope(actor=actor, company=company)
    if (
        not scope.is_company_accountant
        and job.status == GarageJob.Status.OPEN
        and job.context == GarageJob.Context.EXTERNAL_CUSTOMER
        and job.branch_id not in scope.allowed_branch_ids
        and job.vehicle.current_branch_id in scope.allowed_branch_ids
    ):
        return job.vehicle.current_branch_id
    return job.branch_id


def _job_matches_actor_branch(job, branch) -> bool:
    return (
        job.branch_id == branch.pk
        or (
            job.status == GarageJob.Status.OPEN
            and job.context == GarageJob.Context.EXTERNAL_CUSTOMER
            and job.vehicle.current_branch_id == branch.pk
        )
    )


def _preview_scoped_vehicle_expense(*, actor, company_id, expense_id):
    company = Tenant.objects.filter(pk=company_id, is_active=True).first()
    if company is None:
        raise NotFound("Company not found.")
    current = require_action(actor, "vehicle.expense.create", company=company)
    scope = business_scope(actor=current, company=company)
    rows = VehicleExpense.objects.filter(tenant=company, pk=expense_id)
    if not scope.is_company_accountant:
        rows = rows.filter(branch_id__in=scope.allowed_branch_ids)
    expense = rows.first()
    if expense is None:
        raise NotFound("Vehicle Expense not found.")
    return expense


def _pre_off_garage_obligation_is_settleable(*, company, record, revisions):
    latest = CompanyModuleState.objects.filter(
        tenant=company, module_code=CompanyModuleCode.GARAGE
    ).order_by("-version", "-id").first()
    if latest is not None and latest.state == CompanyModuleState.State.ENABLED:
        return True, (revisions.get(CompanyModuleCode.GARAGE) or latest)
    source_revision_id = getattr(record, "module_revision_id", None)
    if latest is None or source_revision_id is None or record.created_at >= latest.effective_from:
        return False, None
    source_revision = CompanyModuleState.objects.filter(
        pk=source_revision_id,
        tenant=company,
        module_code=CompanyModuleCode.GARAGE,
        state=CompanyModuleState.State.ENABLED,
        version__lt=latest.version,
    ).first()
    return (source_revision is not None), source_revision


def _is_customer_cost_stock_returned(cost):
    if not getattr(cost, "inventory_product_id", None):
        return False
    from apps.inventory.models import StockMovement

    cache = getattr(cost, "_prefetched_objects_cache", {})
    if "stock_movements" in cache:
        return any(
            row.movement_type == StockMovement.MovementType.RETURN_IN
            for row in cache["stock_movements"]
        )
    return StockMovement.objects.filter(
        garage_cost=cost,
        movement_type=StockMovement.MovementType.RETURN_IN,
    ).exists()


def _constraint_name(exc):
    return getattr(
        getattr(getattr(exc, "__cause__", None), "diag", None),
        "constraint_name",
        None,
    )


def _require_job_action(actor, action, company, branch, resource=None):
    scope = business_scope(actor=actor, company=company)
    effective_branch = branch
    if (
        not scope.is_company_accountant
        and isinstance(resource, GarageJob)
        and resource.tenant_id == company.pk
        and resource.status == GarageJob.Status.OPEN
        and resource.context == GarageJob.Context.EXTERNAL_CUSTOMER
        and branch.pk not in scope.allowed_branch_ids
        and resource.vehicle.current_branch_id in scope.allowed_branch_ids
    ):
        effective_branch = resource.vehicle.current_branch
    effective_resource = (
        None
        if (
            isinstance(resource, GarageJob)
            and resource.tenant_id == company.pk
            and resource.status == GarageJob.Status.OPEN
            and resource.context == GarageJob.Context.EXTERNAL_CUSTOMER
            and resource.branch_id != effective_branch.pk
            and resource.vehicle.current_branch_id == effective_branch.pk
        )
        else resource
    )
    current = require_action(
        actor, action, company=company, branch=effective_branch, resource=effective_resource
    )
    if scope.is_company_accountant:
        return
    if not BranchAssignment.objects.filter(
        membership__user=current, membership__tenant=company, branch=effective_branch
    ).filter(
        current_interval(),
        membership__in=current.tenant_memberships.filter(current_interval()),
    ).exists():
        raise PermissionDenied("An active Branch assignment is required.")


def _lock_voucher_scope(company):
    """Serialize voucher allocation per Company.

    Charge and cost rows do not store their own Company column, so the
    company-wide voucher uniqueness check is protected by locking the Company
    row for the rest of the mutation transaction.
    """
    Tenant.objects.select_for_update().filter(pk=company.pk).first()


def _movement_account(event):
    if event is None:
        return None
    movements = getattr(event, "prefetched_movements", None)
    if movements is not None:
        return movements[0].account if movements else None
    movement = event.movements.select_related("account").first()
    return movement.account if movement else None


def job_data(job):
    data = {
        "id": str(job.pk),
        "vehicle_id": str(job.vehicle_id),
        "branch_id": str(job.branch_id),
        "vehicle_registration": job.vehicle.registration,
        "vehicle_model": job.vehicle.model,
        "branch_name": job.branch.name,
        "vehicle_current_branch_id": str(job.vehicle.current_branch_id),
        "vehicle_current_branch_name": (
            job.vehicle.current_branch.name
            if getattr(job.vehicle, "current_branch", None) is not None
            else job.branch.name
        ),
        "context": job.context,
        "contact_name": job.contact_name,
        "contact_phone": job.contact_phone,
        "status": job.status,
        "status_version": job.status_version,
        "created_at": job.created_at.isoformat(),
    }
    if job.context == GarageJob.Context.EXTERNAL_CUSTOMER:
        if hasattr(job, "annotated_charge_amount"):
            charge_amount = job.annotated_charge_amount
            charge_discount = getattr(job, "annotated_charge_discount", None) or Decimal("0.00")
            charge_discount_reason = getattr(job, "annotated_charge_discount_reason", None) or ""
            charge_version = job.annotated_charge_version or 0
            received = job.annotated_received or Decimal("0.00")
        else:
            charge = job.customer_charges.order_by("-version").first()
            charge_amount = charge.amount if charge else None
            charge_discount = charge.discount_amount if charge else Decimal("0.00")
            charge_discount_reason = charge.discount_reason if charge else ""
            charge_version = charge.version if charge else 0
            received = _garage_received(job)
        with localcontext() as context:
            context.prec = 80
            outstanding = (
                Decimal(charge_amount) - Decimal(received)
                if charge_amount is not None
                else None
            )
            gross_amount = (
                Decimal(charge_amount) + Decimal(charge_discount)
                if charge_amount is not None
                else None
            )
        data.update(
            {
                "customer_charge": format(charge_amount, ".2f") if charge_amount is not None else None,
                "customer_charge_discount": format(charge_discount, ".2f") if charge_amount is not None else None,
                "customer_charge_discount_reason": charge_discount_reason if charge_amount is not None else "",
                "customer_charge_gross": format(gross_amount, ".2f") if gross_amount is not None else None,
                "charge_version": charge_version,
                "received": format(received, ".2f"),
                "outstanding": format(outstanding, ".2f") if outstanding is not None else None,
            }
        )
    else:
        data.update(
            {
                "customer_charge": None,
                "customer_charge_discount": None,
                "customer_charge_discount_reason": "",
                "customer_charge_gross": None,
                "charge_version": 0,
                "received": None,
                "outstanding": None,
            }
        )
    return data


BUSINESS_TIME_ZONE = ZoneInfo("Asia/Kolkata")


def _parse_month_window(month_str):
    if not month_str:
        today = timezone.localdate(timezone=BUSINESS_TIME_ZONE)
        start = today.replace(day=1)
    else:
        try:
            year_s, mon_s = month_str.split("-", 1)
            start = date(int(year_s), int(mon_s), 1)
        except Exception:
            raise ValidationError({"month": "Month must use YYYY-MM format."})
    if start.month == 12:
        end = date(start.year + 1, 1, 1) - timedelta(days=1)
    else:
        end = date(start.year, start.month + 1, 1) - timedelta(days=1)
    start_dt = timezone.make_aware(datetime.combine(start, time.min), BUSINESS_TIME_ZONE)
    end_dt = timezone.make_aware(datetime.combine(end, time.max), BUSINESS_TIME_ZONE)
    return start, end, start_dt, end_dt


def _labour_salary_totals_map(*, person_ids, start_date=None, end_date=None, start_dt=None, end_dt=None):
    person_ids = list(person_ids)
    result = {
        pid: {
            "opening_balance": Decimal("0.00"),
            "earned_total": Decimal("0.00"),
            "paid_total": Decimal("0.00"),
            "balance_due": Decimal("0.00"),
            "period_earned": Decimal("0.00"),
            "period_paid": Decimal("0.00"),
            "period_days_present": 0,
            "period_half_days": 0,
            "period_absent": 0,
            "period_hours": Decimal("0.00"),
            "overtime_earned": Decimal("0.00"),
            "period_overtime_earned": Decimal("0.00"),
            "open_salary_credit": Decimal("0.00"),
        }
        for pid in person_ids
    }
    if not person_ids:
        return result

    for pid, opening in LabourPerson.objects.filter(pk__in=person_ids).values_list("pk", "opening_balance"):
        with localcontext() as ctx:
            ctx.prec = 80
            result[pid]["opening_balance"] = Decimal(opening or "0.00")

    all_att = (
        LabourAttendance.objects.filter(person_id__in=person_ids)
        .values("person_id")
        .annotate(earned=Coalesce(Sum("earned_amount"), Decimal("0.00")))
    )
    for row in all_att:
        with localcontext() as ctx:
            ctx.prec = 80
            result[row["person_id"]]["earned_total"] = Decimal(row["earned"] or "0.00")

    if start_date is not None and end_date is not None:
        period_att = (
            LabourAttendance.objects.filter(
                person_id__in=person_ids,
                attendance_date__gte=start_date,
                attendance_date__lte=end_date,
            )
            .values("person_id")
            .annotate(
                earned=Coalesce(Sum("earned_amount"), Decimal("0.00")),
                hours=Coalesce(Sum("worked_hours"), Decimal("0.00")),
                present_cnt=Count("id", filter=Q(status=LabourAttendance.Status.PRESENT)),
                half_cnt=Count("id", filter=Q(status=LabourAttendance.Status.HALF_DAY)),
                absent_cnt=Count("id", filter=Q(status=LabourAttendance.Status.ABSENT)),
            )
        )
        for row in period_att:
            entry = result[row["person_id"]]
            with localcontext() as ctx:
                ctx.prec = 80
                entry["period_earned"] = Decimal(row["earned"] or "0.00")
                entry["period_hours"] = Decimal(row["hours"] or "0.00")
            entry["period_days_present"] = int(row["present_cnt"] or 0)
            entry["period_half_days"] = int(row["half_cnt"] or 0)
            entry["period_absent"] = int(row["absent_cnt"] or 0)

    overtime = LabourOvertime.objects.filter(person_id__in=person_ids, is_void=False)
    for row in overtime.values("person_id").annotate(total=Coalesce(Sum("earned_amount"), Decimal("0.00"))):
        entry = result[row["person_id"]]
        entry["overtime_earned"] = Decimal(row["total"])
        entry["earned_total"] += entry["overtime_earned"]
    if start_date is not None and end_date is not None:
        for row in overtime.filter(work_date__gte=start_date, work_date__lte=end_date).values("person_id").annotate(total=Coalesce(Sum("earned_amount"), Decimal("0.00"))):
            entry = result[row["person_id"]]
            entry["period_overtime_earned"] = Decimal(row["total"])
            entry["period_earned"] += entry["period_overtime_earned"]

    payments = (
        LabourPayment.objects.filter(person_id__in=person_ids)
        .select_related("event")
        .prefetch_related(
            Prefetch(
                "corrections",
                queryset=LabourPaymentCorrection.objects.select_related("replacement_event").order_by("-version"),
                to_attr="ordered_corrections",
            )
        )
    )
    for pay in payments:
        corr = pay.ordered_corrections[0] if pay.ordered_corrections else None
        active_event = corr.replacement_event if corr else pay.event
        if active_event is None:
            continue
        entry = result[pay.person_id]
        with localcontext() as ctx:
            ctx.prec = 80
            amt = Decimal(active_event.amount)
            entry["paid_total"] += amt
            if start_dt is not None and end_dt is not None and start_dt <= active_event.effective_at <= end_dt:
                entry["period_paid"] += amt

    held_credits = (
        LabourSalaryCreditChoice.objects.filter(
            person_id__in=person_ids, choice=LabourSalaryCreditChoice.Choice.OPEN, application__isnull=True,
        )
        .values("person_id").annotate(total=Coalesce(Sum("amount"), Decimal("0.00")))
    )
    for row in held_credits:
        result[row["person_id"]]["open_salary_credit"] = Decimal(row["total"])

    for entry in result.values():
        with localcontext() as ctx:
            ctx.prec = 80
            entry["balance_due"] = (
                entry["opening_balance"]
                + entry["earned_total"]
                - entry["paid_total"]
                + entry["open_salary_credit"]
            )
    return result


def labour_person_data(person, *, totals=None, include_period=False):
    if totals is None:
        totals = _labour_salary_totals_map(person_ids=[person.pk])[person.pk]
    data = {
        "id": str(person.pk),
        "branch_id": str(person.branch_id),
        "branch_name": person.branch.name,
        "name": person.name,
        "phone": person.phone,
        "role_label": person.role_label,
        "wage_type": person.wage_type,
        "wage_rate": format(person.wage_rate, ".2f"),
        "opening_balance": format(Decimal(person.opening_balance or "0.00"), ".2f"),
        "opening_balance_note": person.opening_balance_note,
        "face_enrolled": person.face_enrolled,
        "face_subject_ref": person.face_subject_ref,
        "earned_total": format(totals["earned_total"], ".2f"),
        "overtime_earned": format(totals["overtime_earned"], ".2f"),
        "open_salary_credit": format(totals["open_salary_credit"], ".2f"),
        "paid_total": format(totals["paid_total"], ".2f"),
        "balance_due": format(totals["balance_due"], ".2f"),
        "is_active": person.is_active,
        "status_version": person.status_version,
        "created_at": person.created_at.isoformat(),
        "updated_at": person.updated_at.isoformat(),
    }
    if include_period:
        data.update(
            {
                "period_earned": format(totals["period_earned"], ".2f"),
                "period_overtime_earned": format(totals["period_overtime_earned"], ".2f"),
                "period_paid": format(totals["period_paid"], ".2f"),
                "period_days_present": totals["period_days_present"],
                "period_half_days": totals["period_half_days"],
                "period_absent": totals["period_absent"],
                "period_hours": format(totals["period_hours"], ".2f"),
            }
        )
    return data


def _validate_wage_fields(*, wage_type, wage_rate):
    if wage_type not in {LabourPerson.WageType.NONE, LabourPerson.WageType.DAILY, LabourPerson.WageType.HOURLY}:
        raise ValidationError({"wage_type": "Invalid wage type."})
    rate = Decimal(wage_rate or "0.00").quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if rate < 0:
        raise ValidationError({"wage_rate": "Wage rate cannot be negative."})
    if wage_type == LabourPerson.WageType.NONE:
        return wage_type, Decimal("0.00")
    if rate <= 0:
        raise ValidationError({"wage_rate": "Provide a wage rate greater than zero for Daily or Hourly pay."})
    return wage_type, rate


def list_labour_people(*, actor, company_id, branch_id=None, is_active=None, search=None):
    company = Tenant.objects.filter(pk=company_id, is_active=True).first()
    if company is None:
        raise NotFound("Company not found.")
    current = require_action(actor, "labour.person.read", company=company)
    scope = business_scope(actor=current, company=company)
    rows = LabourPerson.objects.filter(tenant=company).select_related("branch")
    if not scope.is_company_reader:
        rows = rows.filter(branch_id__in=scope.allowed_branch_ids)
    if branch_id:
        rows = rows.filter(branch_id=branch_id)
    if is_active is not None:
        rows = rows.filter(is_active=is_active)
    if search:
        term = search.strip()
        if term:
            rows = rows.filter(Q(name__icontains=term) | Q(phone__icontains=term) | Q(role_label__icontains=term))
    return rows.order_by("-created_at", "-id")


def create_labour_person(
    *,
    actor,
    company_id,
    branch_id,
    name,
    phone="",
    role_label="",
    wage_type=LabourPerson.WageType.NONE,
    wage_rate=Decimal("0.00"),
    opening_balance=Decimal("0.00"),
    opening_balance_note="",
    face_enrolled=False,
    face_subject_ref="",
    key,
    path,
):
    clean_wage_type, clean_wage_rate = _validate_wage_fields(wage_type=wage_type, wage_rate=wage_rate)
    clean_opening = Decimal(opening_balance or "0.00").quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    clean_opening_note = (opening_balance_note or "").strip()
    clean_role = (role_label or "").strip()
    clean_face_ref = (face_subject_ref or "").strip()
    body = {
        "branch_id": str(branch_id),
        "name": name,
        "phone": phone,
        "role_label": clean_role,
        "wage_type": clean_wage_type,
        "wage_rate": format(clean_wage_rate, ".2f"),
        "opening_balance": format(clean_opening, ".2f"),
        "opening_balance_note": clean_opening_note,
        "face_enrolled": bool(face_enrolled),
        "face_subject_ref": clean_face_ref,
    }

    def operation(company, branch, revisions, current):
        _require_job_action(current, "labour.person.create", company, branch)
        if not branch.is_active:
            raise DomainConflict("Selected Branch is inactive.", code="GARAGE_BRANCH_INACTIVE")
        person = LabourPerson.objects.create(
            tenant=company,
            branch=branch,
            name=name.strip(),
            phone=phone.strip(),
            role_label=clean_role,
            wage_type=clean_wage_type,
            wage_rate=clean_wage_rate,
            opening_balance=clean_opening,
            opening_balance_note=clean_opening_note,
            face_enrolled=bool(face_enrolled),
            face_subject_ref=clean_face_ref,
            created_by=current,
            module_revision=revisions[CompanyModuleCode.LABOUR],
        )
        if clean_wage_type != LabourPerson.WageType.NONE or clean_wage_rate > 0:
            LabourWageChange.objects.create(
                person=person,
                version=1,
                wage_type=clean_wage_type,
                wage_rate=clean_wage_rate,
                note="Initial wage rate",
                actor=current,
                module_revision=revisions[CompanyModuleCode.LABOUR],
            )
        metadata = {
            "labour_person_id": str(person.pk),
            "role_label": clean_role,
            "wage_type": clean_wage_type,
            "wage_rate": format(clean_wage_rate, ".2f"),
            "opening_balance": format(clean_opening, ".2f"),
        }
        if clean_opening_note:
            metadata["opening_balance_note"] = clean_opening_note
        record_event(
            action="labour.person.create",
            actor=current,
            subject=current,
            company=company,
            branch=branch,
            resource=person,
            metadata=metadata,
        )
        return DomainMutationResult(201, labour_person_data(person))

    return execute_domain_mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        action="labour.person.create",
        module_codes=(CompanyModuleCode.LABOUR,),
        idempotency_model=VehicleIdempotencyRecord,
        operation=operation,
        branch_id=branch_id,
        require_active_branch=False,
        authorize_replay=lambda current, company, branch: _require_job_action(current, "labour.person.create", company, branch),
    )


def update_labour_person(
    *,
    actor,
    company_id,
    person_id,
    name,
    expected_updated_at,
    key,
    path,
    phone=None,
    role_label=None,
    wage_type=None,
    wage_rate=None,
    wage_note="",
    opening_balance=None,
    opening_balance_note=None,
    face_enrolled=None,
    face_subject_ref=None,
):
    preview = _preview_scoped_labour_person(actor=actor, company_id=company_id, person_id=person_id, action="labour.person.update")
    clean_phone = None if phone is None else phone.strip()
    clean_role = None if role_label is None else role_label.strip()
    clean_face_ref = None if face_subject_ref is None else face_subject_ref.strip()
    clean_wage_note = (wage_note or "").strip()
    clean_opening = None if opening_balance is None else Decimal(opening_balance).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    clean_opening_note = None if opening_balance_note is None else opening_balance_note.strip()
    validated_wage = None
    if wage_type is not None or wage_rate is not None:
        eff_type = wage_type if wage_type is not None else preview.wage_type
        eff_rate = wage_rate if wage_rate is not None else preview.wage_rate
        validated_wage = _validate_wage_fields(wage_type=eff_type, wage_rate=eff_rate)
    body = {
        "name": name.strip(),
        "phone": clean_phone,
        "role_label": clean_role,
        "wage_type": validated_wage[0] if validated_wage else None,
        "wage_rate": format(validated_wage[1], ".2f") if validated_wage else None,
        "wage_note": clean_wage_note,
        "opening_balance": format(clean_opening, ".2f") if clean_opening is not None else None,
        "opening_balance_note": clean_opening_note,
        "face_enrolled": face_enrolled,
        "face_subject_ref": clean_face_ref,
        "expected_updated_at": expected_updated_at.isoformat(),
    }

    def operation(company, branch, revisions, current):
        person = LabourPerson.objects.select_for_update().filter(tenant=company, branch=branch, pk=person_id).first()
        if person is None:
            raise NotFound("Labour person not found.")
        _require_job_action(current, "labour.person.update", company, branch, person)
        if person.updated_at != expected_updated_at:
            raise DomainConflict("Labour details changed; reload and retry.", code="LABOUR_DETAILS_CONFLICT")
        old_name = person.name
        previous_opening = Decimal(person.opening_balance or "0.00").quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        new_phone = person.phone if clean_phone is None else clean_phone
        phone_changed = person.phone != new_phone
        person.name = body["name"]
        person.phone = new_phone
        update_fields = ["name", "phone", "updated_at"]
        if clean_role is not None:
            person.role_label = clean_role
            update_fields.append("role_label")
        if clean_opening is not None:
            person.opening_balance = clean_opening
            update_fields.append("opening_balance")
        if clean_opening_note is not None:
            person.opening_balance_note = clean_opening_note
            update_fields.append("opening_balance_note")
        if face_enrolled is not None:
            person.face_enrolled = bool(face_enrolled)
            update_fields.append("face_enrolled")
        if clean_face_ref is not None:
            person.face_subject_ref = clean_face_ref
            update_fields.append("face_subject_ref")
        wage_changed = False
        if validated_wage is not None:
            new_wt, new_wr = validated_wage
            if person.wage_type != new_wt or person.wage_rate != new_wr:
                wage_changed = True
                person.wage_type = new_wt
                person.wage_rate = new_wr
                update_fields.extend(["wage_type", "wage_rate"])
                last_ver = LabourWageChange.objects.filter(person=person).order_by("-version").values_list("version", flat=True).first() or 0
                LabourWageChange.objects.create(
                    person=person,
                    version=last_ver + 1,
                    wage_type=new_wt,
                    wage_rate=new_wr,
                    note=clean_wage_note or "Wage rate updated",
                    actor=current,
                    module_revision=revisions[CompanyModuleCode.LABOUR],
                )
        person.save(update_fields=tuple(update_fields))
        metadata = {
            "labour_person_id": str(person.pk),
            "old_name": old_name,
            "new_name": person.name,
            "phone_changed": phone_changed,
            "role_label": person.role_label,
            "wage_type": person.wage_type,
            "wage_rate": format(person.wage_rate, ".2f"),
            "previous_opening_balance": format(previous_opening, ".2f"),
            "opening_balance": format(Decimal(person.opening_balance or "0.00"), ".2f"),
            "face_enrolled": person.face_enrolled,
        }
        if person.opening_balance_note:
            metadata["opening_balance_note"] = person.opening_balance_note
        record_event(
            action="labour.person.update",
            actor=current,
            subject=current,
            company=company,
            branch=branch,
            resource=person,
            metadata=metadata,
        )
        if wage_changed:
            record_event(
                action="labour.person.wage_update",
                actor=current,
                subject=current,
                company=company,
                branch=branch,
                resource=person,
                reason=clean_wage_note or "Wage rate updated",
                metadata={
                    "labour_person_id": str(person.pk),
                    "wage_type": person.wage_type,
                    "wage_rate": format(person.wage_rate, ".2f"),
                },
            )
        return DomainMutationResult(200, labour_person_data(person))

    return execute_domain_mutation(
        actor=actor,
        company_id=company_id,
        method="PATCH",
        path=path,
        key=key,
        body=body,
        action="labour.person.update",
        module_codes=(CompanyModuleCode.LABOUR,),
        idempotency_model=VehicleIdempotencyRecord,
        operation=operation,
        branch_id=preview.branch_id,
        authorize_replay=lambda current, company, branch: _require_job_action(current, "labour.person.update", company, branch),
    )


def _compute_attendance_metrics(*, wage_type, wage_rate, status, worked_hours=None, check_in_at=None, check_out_at=None, allow_open_checkin=False):
    if status == LabourAttendance.Status.ABSENT:
        return Decimal("0.00"), Decimal("0.00")
    hours = Decimal("0.00")
    if worked_hours is not None:
        hours = Decimal(worked_hours).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if hours < 0 or hours > Decimal("24.00"):
            raise ValidationError({"worked_hours": "Worked hours must be between 0.00 and 24.00."})
    elif check_in_at is not None and check_out_at is not None:
        if check_out_at < check_in_at:
            raise ValidationError({"check_out_at": "Check-out cannot be earlier than check-in."})
        seconds = Decimal(str((check_out_at - check_in_at).total_seconds()))
        hours = min(Decimal("24.00"), (seconds / Decimal("3600")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))

    with localcontext() as ctx:
        ctx.prec = 80
        rate = Decimal(wage_rate or "0.00")
        if wage_type == LabourPerson.WageType.NONE:
            return hours, Decimal("0.00")
        if wage_type == LabourPerson.WageType.DAILY:
            factor = Decimal("1.0") if status == LabourAttendance.Status.PRESENT else Decimal("0.5")
            earned = (rate * factor).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            return hours, earned
        if wage_type == LabourPerson.WageType.HOURLY:
            if hours <= 0 and not allow_open_checkin:
                raise ValidationError({"worked_hours": "Worked hours (> 0) are required for Hourly wage attendance."})
            earned = (rate * hours).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            return hours, earned
    raise ValidationError({"wage_type": "Unsupported wage type."})


def labour_attendance_data(att):
    return {
        "id": str(att.pk),
        "person_id": str(att.person_id),
        "person_name": att.person.name,
        "branch_id": str(att.branch_id),
        "branch_name": att.branch.name,
        "attendance_date": att.attendance_date.isoformat(),
        "status": att.status,
        "worked_hours": format(att.worked_hours, ".2f"),
        "check_in_at": att.check_in_at.isoformat() if att.check_in_at else None,
        "check_out_at": att.check_out_at.isoformat() if att.check_out_at else None,
        "source": att.source,
        "external_capture_ref": att.external_capture_ref,
        "wage_type_snapshot": att.wage_type_snapshot,
        "wage_rate_snapshot": format(att.wage_rate_snapshot, ".2f"),
        "earned_amount": format(att.earned_amount, ".2f"),
        "note": att.note,
        "revision_version": att.revision_version,
        "updated_at": att.updated_at.isoformat(),
    }


def _apply_attendance_upsert(
    *,
    company,
    branch,
    person,
    attendance_date,
    status,
    worked_hours=None,
    check_in_at=None,
    check_out_at=None,
    source=LabourAttendance.Source.MANUAL,
    external_capture_ref="",
    note="",
    reason="",
    expected_revision_version=None,
    allow_open_checkin=False,
    salary_reviewed=False,
    actor,
    revision,
):
    today_ist = timezone.localdate(timezone=BUSINESS_TIME_ZONE)
    if attendance_date > today_ist:
        raise ValidationError({"attendance_date": "Attendance date cannot be in the future."})
    if not branch.is_active:
        raise DomainConflict("Selected Branch is inactive.", code="GARAGE_BRANCH_INACTIVE")

    if status == LabourAttendance.Status.ABSENT and VehicleWorkMember.objects.filter(
        work_day__tenant=company,
        work_day__work_date=attendance_date,
        person=person,
        is_active=True,
    ).exists():
        raise DomainConflict(
            "Remove this worker from vehicle work before marking them absent.",
            code="LABOUR_VEHICLE_WORK_EXISTS",
        )

    if status == LabourAttendance.Status.ABSENT and LabourOvertime.objects.filter(
        tenant=company, person=person, work_date=attendance_date, is_void=False,
    ).exists():
        raise DomainConflict(
            "Remove overtime before marking this worker absent.",
            code="LABOUR_OVERTIME_EXISTS",
        )

    existing = (
        LabourAttendance.objects.select_for_update()
        .filter(tenant=company, person=person, attendance_date=attendance_date)
        .first()
    )
    if existing is None:
        if not person.is_active:
            raise DomainConflict("Labour person is inactive.", code="LABOUR_PERSON_INACTIVE")
        if expected_revision_version not in (None, 0):
            raise DomainConflict("Attendance record changed; reload and retry.", code="LABOUR_ATTENDANCE_CONFLICT")
        wt = person.wage_type
        wr = person.wage_rate
        hours, earned = _compute_attendance_metrics(
            wage_type=wt,
            wage_rate=wr,
            status=status,
            worked_hours=worked_hours,
            check_in_at=check_in_at,
            check_out_at=check_out_at,
            allow_open_checkin=allow_open_checkin,
        )
        att = LabourAttendance.objects.create(
            tenant=company,
            branch=branch,
            person=person,
            attendance_date=attendance_date,
            status=status,
            worked_hours=hours,
            check_in_at=check_in_at,
            check_out_at=check_out_at,
            source=source,
            external_capture_ref=(external_capture_ref or "").strip(),
            wage_type_snapshot=wt,
            wage_rate_snapshot=wr,
            earned_amount=earned,
            note=(note or "").strip(),
            revision_version=1,
            created_by=actor,
            updated_by=actor,
            module_revision=revision,
        )
        LabourAttendanceRevision.objects.create(
            attendance=att,
            version=1,
            status=att.status,
            worked_hours=att.worked_hours,
            earned_amount=att.earned_amount,
            source=att.source,
            reason=(reason or note or "Initial attendance mark").strip(),
            actor=actor,
            module_revision=revision,
        )
        return att

    if expected_revision_version is not None and existing.revision_version != expected_revision_version:
        raise DomainConflict("Attendance record changed; reload and retry.", code="LABOUR_ATTENDANCE_CONFLICT")
    eff_in = check_in_at if check_in_at is not None else existing.check_in_at
    eff_out = check_out_at if check_out_at is not None else existing.check_out_at
    if status == LabourAttendance.Status.ABSENT:
        eff_in = None
        eff_out = None
    hours, earned = _compute_attendance_metrics(
        wage_type=existing.wage_type_snapshot,
        wage_rate=existing.wage_rate_snapshot,
        status=status,
        worked_hours=worked_hours,
        check_in_at=eff_in,
        check_out_at=eff_out,
        allow_open_checkin=allow_open_checkin,
    )
    if earned != existing.earned_amount and not salary_reviewed:
        totals = _labour_salary_totals_map(person_ids=[person.pk])[person.pk]
        if totals["paid_total"] > 0:
            raise DomainConflict("Review previous payments before changing attendance.", code="LABOUR_ATTENDANCE_CREDIT_REVIEW")
    existing.status = status
    existing.worked_hours = hours
    existing.check_in_at = eff_in
    existing.check_out_at = eff_out
    existing.source = source
    if external_capture_ref:
        existing.external_capture_ref = external_capture_ref.strip()
    if note is not None:
        existing.note = note.strip()
    existing.earned_amount = earned
    existing.revision_version += 1
    existing.updated_by = actor
    existing.save(
        update_fields=(
            "status",
            "worked_hours",
            "check_in_at",
            "check_out_at",
            "source",
            "external_capture_ref",
            "note",
            "earned_amount",
            "revision_version",
            "updated_by",
            "updated_at",
        )
    )
    LabourAttendanceRevision.objects.create(
        attendance=existing,
        version=existing.revision_version,
        status=existing.status,
        worked_hours=existing.worked_hours,
        earned_amount=existing.earned_amount,
        source=existing.source,
        reason=(reason or note or "Attendance updated").strip(),
        actor=actor,
        module_revision=revision,
    )
    return existing


def list_labour_daily_attendance(*, actor, company_id, attendance_date=None, branch_id=None, is_active=None):
    company = Tenant.objects.filter(pk=company_id, is_active=True).first()
    if company is None:
        raise NotFound("Company not found.")
    current = require_action(actor, "labour.attendance.read", company=company)
    require_action(current, "labour.person.read", company=company)
    target_date = attendance_date or timezone.localdate(timezone=BUSINESS_TIME_ZONE)
    people = list(list_labour_people(actor=current, company_id=company_id, branch_id=branch_id, is_active=is_active))
    totals_by_person = _labour_salary_totals_map(person_ids=[person.pk for person in people])
    att_by_person = {
        row.person_id: row
        for row in LabourAttendance.objects.filter(
            tenant=company,
            person_id__in=[p.pk for p in people],
            attendance_date=target_date,
        ).select_related("person", "branch")
    }
    return {
        "attendance_date": target_date.isoformat(),
        "results": [
            {
                "person": labour_person_data(p, totals=totals_by_person[p.pk]),
                "attendance": labour_attendance_data(att_by_person[p.pk]) if p.pk in att_by_person else None,
            }
            for p in people
        ],
    }


def list_labour_recent_activity(
    *, actor, company_id, from_date=None, to_date=None, branch_id=None, search=""
):
    """Read-only recent Attendance and Vehicle Work history, strictly separated."""
    from datetime import timedelta

    company = Tenant.objects.filter(pk=company_id, is_active=True).first()
    if company is None:
        raise NotFound("Company not found.")
    current = require_action(actor, "labour.attendance.read", company=company)
    require_action(current, "labour.person.read", company=company)

    today = timezone.localdate(timezone=BUSINESS_TIME_ZONE)
    end_date = to_date or today
    start_date = from_date or (end_date - timedelta(days=6))
    if start_date > end_date:
        raise ValidationError({"from_date": "From date cannot be after To date."})
    if (end_date - start_date).days > 62:
        raise ValidationError({"from_date": "Date range cannot exceed 62 days."})

    search_term = (search or "").strip().lower()
    people = list(
        list_labour_people(
            actor=current, company_id=company_id, branch_id=branch_id, is_active=None
        )
    )
    allowed_person_ids = [p.pk for p in people]

    att_qs = (
        LabourAttendance.objects.filter(
            tenant=company,
            person_id__in=allowed_person_ids,
            attendance_date__gte=start_date,
            attendance_date__lte=end_date,
        )
        .select_related("person", "branch")
        .order_by("-attendance_date", "person__name", "id")
    )
    att_by_date = {}
    present_total = half_day_total = absent_total = 0
    for row in att_qs:
        if search_term and search_term not in (row.person.name or "").lower():
            continue
        dkey = row.attendance_date.isoformat()
        bucket = att_by_date.setdefault(
            dkey,
            {
                "date": dkey,
                "present_count": 0,
                "half_day_count": 0,
                "absent_count": 0,
                "present_workers": [],
                "half_day_workers": [],
                "absent_workers": [],
            },
        )
        worker_item = {
            "id": str(row.person_id),
            "name": row.person.name,
            "branch_name": row.branch.name if row.branch else "",
        }
        if row.status == LabourAttendance.Status.PRESENT:
            bucket["present_count"] += 1
            bucket["present_workers"].append(worker_item)
            present_total += 1
        elif row.status == LabourAttendance.Status.HALF_DAY:
            bucket["half_day_count"] += 1
            bucket["half_day_workers"].append(worker_item)
            half_day_total += 1
        elif row.status == LabourAttendance.Status.ABSENT:
            bucket["absent_count"] += 1
            bucket["absent_workers"].append(worker_item)
            absent_total += 1
    attendance_days = sorted(att_by_date.values(), key=lambda x: x["date"], reverse=True)

    # Vehicle work days (strictly separate list, respecting branch & vehicle.read scope)
    scope = business_scope(actor=current, company=company)
    active_members = (
        VehicleWorkMember.objects.filter(is_active=True)
        .select_related("person", "person__branch")
        .order_by("person__name", "person_id")
    )
    work_qs = (
        VehicleWorkDay.objects.filter(
            tenant=company,
            work_date__gte=start_date,
            work_date__lte=end_date,
            members__is_active=True,
        )
        .distinct()
        .select_related("vehicle", "branch")
        .prefetch_related(Prefetch("members", queryset=active_members, to_attr="active_members"))
        .order_by("-work_date", "vehicle__registration", "id")
    )
    if branch_id is not None:
        work_qs = work_qs.filter(branch_id=branch_id)
    elif not scope.is_company_reader:
        work_qs = work_qs.filter(branch_id__in=scope.allowed_branch_ids)

    work_by_date = {}
    vehicle_work_entries = 0
    for wd in work_qs:
        members = [
            {
                "id": str(m.person_id),
                "name": m.person.name,
                "branch_name": m.person.branch.name if m.person.branch else "",
            }
            for m in getattr(wd, "active_members", [])
            if m.person_id in allowed_person_ids
        ]
        if not members:
            continue
        if search_term:
            veh_hit = (
                search_term in (wd.vehicle.registration or "").lower()
                or search_term in (wd.vehicle.model or "").lower()
            )
            worker_hit = any(search_term in (m["name"] or "").lower() for m in members)
            if not veh_hit and not worker_hit:
                continue
        dkey = wd.work_date.isoformat()
        bucket = work_by_date.setdefault(dkey, {"date": dkey, "vehicles": []})
        bucket["vehicles"].append(
            {
                "vehicle_id": str(wd.vehicle_id),
                "registration": wd.vehicle.registration,
                "model": wd.vehicle.model,
                "branch_name": wd.branch.name if wd.branch else "",
                "worker_count": len(members),
                "workers": members,
            }
        )
        vehicle_work_entries += 1
    vehicle_work_days = sorted(work_by_date.values(), key=lambda x: x["date"], reverse=True)

    return {
        "range": {"from_date": start_date.isoformat(), "to_date": end_date.isoformat()},
        "summary": {
            "attendance_days_count": len(attendance_days),
            "present_total": present_total,
            "half_day_total": half_day_total,
            "absent_total": absent_total,
            "vehicle_work_days_count": len(vehicle_work_days),
            "vehicle_work_entries": vehicle_work_entries,
        },
        "attendance_days": attendance_days,
        "vehicle_work_days": vehicle_work_days,
    }


def list_person_attendance(*, actor, company_id, person_id, date_from=None, date_to=None):
    company = Tenant.objects.filter(pk=company_id, is_active=True).first()
    if company is None:
        raise NotFound("Company not found.")
    current = require_action(actor, "labour.attendance.read", company=company)
    person = list_labour_people(actor=current, company_id=company_id).filter(pk=person_id).first()
    if person is None:
        raise NotFound("Labour person not found.")
    qs = LabourAttendance.objects.filter(tenant=company, person=person).select_related("person", "branch")
    if date_from is not None:
        qs = qs.filter(attendance_date__gte=date_from)
    if date_to is not None:
        qs = qs.filter(attendance_date__lte=date_to)
    return qs.order_by("-attendance_date", "-id")


def _absence_token(*, person_id, attendance_date, attendance, salary, members, overtime_rows):
    content = {
        "person_id": str(person_id),
        "attendance_date": attendance_date.isoformat(),
        "attendance_version": attendance.revision_version if attendance else 0,
        "salary": salary,
        "vehicle_work": sorted((str(row.pk), row.work_day.version) for row in members),
        "overtime": sorted((str(row.pk), row.version) for row in overtime_rows),
    }
    return hashlib.sha256(json.dumps(content, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def preview_attendance_salary(*, actor, company_id, attendance_date, entries, branch_id=None):
    company = Tenant.objects.filter(pk=company_id, is_active=True).first()
    if company is None:
        raise NotFound("Company not found.")
    current = require_action(actor, "labour.attendance.mark", company=company)
    if attendance_date > timezone.localdate(timezone=BUSINESS_TIME_ZONE):
        raise ValidationError({"attendance_date": "Attendance date cannot be in the future."})
    by_id = {}
    for item in entries:
        person_id = str(item["person_id"])
        if person_id in by_id:
            raise ValidationError({"entries": "Duplicate person_id in attendance batch."})
        if item["status"] == LabourAttendance.Status.ABSENT:
            raise ValidationError({"entries": "Review Absent attendance separately."})
        by_id[person_id] = item
    if not by_id:
        raise ValidationError({"entries": "Choose workers to review."})
    people = list(LabourPerson.objects.filter(tenant=company, pk__in=by_id).select_related("branch"))
    if len(people) != len(by_id):
        raise NotFound("One or more workers were not found.")
    attendance_rows = {
        str(row.person_id): row for row in LabourAttendance.objects.filter(
            tenant=company, person_id__in=by_id, attendance_date=attendance_date,
        )
    }
    totals = _labour_salary_totals_map(person_ids=[person.pk for person in people])
    results = []
    for person in people:
        if branch_id is not None and person.branch_id != branch_id:
            raise NotFound("One or more workers were not found.")
        _require_job_action(current, "labour.attendance.mark", company, person.branch, person)
        item = by_id[str(person.pk)]
        attendance = attendance_rows.get(str(person.pk))
        expected = item.get("expected_revision_version")
        if expected is not None and expected != (attendance.revision_version if attendance else 0):
            raise DomainConflict("Attendance changed. Reload and try again.", code="LABOUR_ATTENDANCE_CONFLICT")
        hours = Decimal(item["worked_hours"]) if item.get("worked_hours") is not None else None
        _, earned = _compute_attendance_metrics(
            wage_type=attendance.wage_type_snapshot if attendance else person.wage_type,
            wage_rate=attendance.wage_rate_snapshot if attendance else person.wage_rate,
            status=item["status"], worked_hours=hours,
            check_in_at=attendance.check_in_at if attendance else None,
            check_out_at=attendance.check_out_at if attendance else None,
        )
        preview = attendance_salary_preview(
            person_id=person.pk, attendance_date=attendance_date, attendance=attendance,
            status=item["status"], worked_hours=hours, earned=earned, totals=totals[person.pk],
        )
        results.append({
            "person_id": str(person.pk), "name": person.name, "kind": "SALARY",
            "token": preview["token"], "requires_review": preview["requires_review"],
            "vehicles": [], "overtime": [],
            "salary": {field: preview[field] for field in (
                "paid_total", "earned_total", "open_credit", "before_balance", "after_balance", "additional_credit",
            )},
        })
    return {"attendance_date": attendance_date.isoformat(), "results": results}


def preview_absence_links(*, actor, company_id, attendance_date, person_ids):
    company = Tenant.objects.filter(pk=company_id, is_active=True).first()
    if company is None:
        raise NotFound("Company not found.")
    current = require_action(actor, "labour.attendance.mark", company=company)
    ids = sorted(set(str(person_id) for person_id in person_ids))
    people = list(LabourPerson.objects.filter(tenant=company, pk__in=ids).select_related("branch"))
    if len(people) != len(ids):
        raise NotFound("One or more workers were not found.")
    for person in people:
        _require_job_action(current, "labour.attendance.mark", company, person.branch, person)
    members = list(VehicleWorkMember.objects.filter(
        work_day__tenant=company, work_day__work_date=attendance_date,
        person_id__in=ids, is_active=True,
    ).select_related("work_day__vehicle", "work_day__branch").order_by("work_day_id", "pk"))
    overtime_rows = list(LabourOvertime.objects.filter(
        tenant=company, person_id__in=ids, work_date=attendance_date, is_void=False,
    ).select_related("branch").order_by("pk"))
    attendance_by_person = {
        row.person_id: row for row in LabourAttendance.objects.filter(
            tenant=company, person_id__in=ids, attendance_date=attendance_date,
        )
    }
    totals_by_person = _labour_salary_totals_map(person_ids=[person.pk for person in people])
    checked_branches = set()
    for member in members:
        branch = member.work_day.branch
        if branch.pk not in checked_branches:
            _require_job_action(current, "labour.vehicle_work.manage", company, branch)
            require_action(current, "vehicle.read", company=company, branch=branch)
            checked_branches.add(branch.pk)
    for row in overtime_rows:
        require_action(current, "labour.overtime.manage", company=company, branch=row.branch)
    result = []
    for person in people:
        person_members = [row for row in members if row.person_id == person.pk]
        person_overtime = [row for row in overtime_rows if row.person_id == person.pk]
        attendance = attendance_by_person.get(person.pk)
        salary = absence_credit_preview(
            totals=totals_by_person[person.pk],
            attendance_amount=attendance.earned_amount if attendance else Decimal("0.00"),
            overtime_amount=sum((row.earned_amount for row in person_overtime), Decimal("0.00")),
        )
        result.append({
            "person_id": str(person.pk),
            "name": person.name,
            "kind": "ABSENCE",
            "requires_review": bool(totals_by_person[person.pk]["paid_total"] > 0 and
                                    ((attendance.earned_amount if attendance else Decimal("0.00")) +
                                     sum((row.earned_amount for row in person_overtime), Decimal("0.00"))) > 0),
            "token": _absence_token(person_id=person.pk, attendance_date=attendance_date, attendance=attendance,
                                    salary=salary, members=person_members, overtime_rows=person_overtime),
            "salary": salary,
            "vehicles": [
                {"vehicle_id": str(row.work_day.vehicle_id), "registration": row.work_day.vehicle.registration,
                 "branch": row.work_day.branch.name}
                for row in person_members
            ],
            "overtime": [
                {"id": str(row.pk), "hours": format(row.hours, ".2f"), "earned_amount": format(row.earned_amount, ".2f")}
                for row in person_overtime
            ],
        })
    return {"attendance_date": attendance_date.isoformat(), "results": result}


def _remove_absence_links(*, actor, company, person, attendance_date, revision):
    members = list(VehicleWorkMember.objects.select_for_update().filter(
        work_day__tenant=company, work_day__work_date=attendance_date, person=person, is_active=True,
    ).select_related("work_day__branch").order_by("work_day_id", "pk"))
    overtime_rows = list(LabourOvertime.objects.select_for_update().filter(
        tenant=company, person=person, work_date=attendance_date, is_void=False,
    ).select_related("branch").order_by("pk"))
    for member in members:
        _require_job_action(actor, "labour.vehicle_work.manage", company, member.work_day.branch)
    for row in overtime_rows:
        require_action(actor, "labour.overtime.manage", company=company, branch=row.branch, resource=person)
    for member in members:
        day = VehicleWorkDay.objects.select_for_update().get(pk=member.work_day_id)
        day.version += 1
        day.save(update_fields=("version", "updated_at"))
        member.is_active = False
        member.version = day.version
        member.save(update_fields=("is_active", "version", "updated_at"))
        VehicleWorkRevision.objects.create(
            work_day=day, version=day.version, person=person, is_active=False,
            actor=actor, module_revision=revision,
        )
        record_event(
            action="labour.vehicle_work.manage", actor=actor, subject=actor, company=company, branch=day.branch,
            metadata={"vehicle_id": str(day.vehicle_id), "work_date": attendance_date.isoformat(), "worker_count": day.members.filter(is_active=True).count()},
        )
    for row in overtime_rows:
        row.is_void = True
        row.version += 1
        row.updated_by = actor
        row.save(update_fields=("is_void", "version", "updated_by", "updated_at"))
        LabourOvertimeRevision.objects.create(
            overtime=row, version=row.version, hours=row.hours, hourly_rate=row.hourly_rate,
            earned_amount=row.earned_amount, is_void=True, reason="Attendance changed to Absent",
            actor=actor, module_revision=revision,
        )
        record_event(
            action="labour.overtime.manage", actor=actor, subject=actor, company=company, branch=row.branch,
            resource=person, metadata={"labour_person_id": str(person.pk), "overtime_id": str(row.pk),
            "work_date": attendance_date.isoformat(), "overtime_hours": format(row.hours, ".2f"),
            "overtime_rate": format(row.hourly_rate, ".2f"), "earned_amount": format(row.earned_amount, ".2f")},
        )


def get_vehicle_work_day(*, actor, company_id, vehicle_id, work_date):
    company = Tenant.objects.filter(pk=company_id, is_active=True).first()
    if company is None:
        raise NotFound("Company not found.")
    vehicle = Vehicle.objects.select_related("current_branch").filter(
        tenant=company, pk=vehicle_id,
    ).first()
    if vehicle is None:
        raise NotFound("Vehicle not found.")
    current = require_action(actor, "vehicle.read", company=company, branch=vehicle.current_branch)
    require_action(current, "labour.person.read", company=company)
    day = VehicleWorkDay.objects.filter(tenant=company, vehicle=vehicle, work_date=work_date).first()
    if day is None:
        return {"vehicle_id": str(vehicle.pk), "work_date": work_date.isoformat(), "version": 0, "workers": []}
    require_action(current, "vehicle.read", company=company, branch=day.branch)
    members = list(day.members.filter(is_active=True).select_related("person__branch").order_by("person__name", "person_id"))
    for member in members:
        _require_job_action(current, "labour.person.read", company, member.person.branch, member.person)
    return {
        "vehicle_id": str(vehicle.pk),
        "work_date": work_date.isoformat(),
        "version": day.version,
        "workers": [{"id": str(member.person_id), "name": member.person.name} for member in members],
    }


def get_vehicle_work_summary(*, actor, company_id, vehicle_id):
    company = Tenant.objects.filter(pk=company_id, is_active=True).first()
    if company is None:
        raise NotFound("Company not found.")
    vehicle = Vehicle.objects.select_related("current_branch").filter(tenant=company, pk=vehicle_id).first()
    if vehicle is None:
        raise NotFound("Vehicle not found.")
    current = require_action(actor, "vehicle.read", company=company, branch=vehicle.current_branch)
    require_action(current, "labour.person.read", company=company)
    members = VehicleWorkMember.objects.filter(
        work_day__tenant=company, work_day__vehicle=vehicle, is_active=True,
    )
    work_branch_ids = members.values_list("work_day__branch_id", flat=True).distinct()
    worker_branch_ids = members.values_list("person__branch_id", flat=True).distinct()
    branches = {branch.pk: branch for branch in Branch.objects.filter(
        tenant=company, pk__in=set(work_branch_ids) | set(worker_branch_ids),
    )}
    for branch_id in work_branch_ids:
        require_action(current, "vehicle.read", company=company, branch=branches[branch_id])
    for branch_id in worker_branch_ids:
        require_action(current, "labour.person.read", company=company, branch=branches[branch_id])
    totals = members.aggregate(
        workers=Count("person_id", distinct=True),
        days=Count("work_day__work_date", distinct=True),
        worker_days=Count("id"),
    )
    return {
        "vehicle_id": str(vehicle.pk),
        "worker_count": totals["workers"],
        "work_days": totals["days"],
        "worker_days": totals["worker_days"],
    }


def set_vehicle_work_day(*, actor, company_id, vehicle_id, work_date, person_ids, expected_version, key, path):
    company = Tenant.objects.filter(pk=company_id, is_active=True).first()
    if company is None:
        raise NotFound("Company not found.")
    vehicle = Vehicle.objects.select_related("current_branch").filter(tenant=company, pk=vehicle_id).first()
    if vehicle is None:
        raise NotFound("Vehicle not found.")
    if work_date > timezone.localdate(timezone=BUSINESS_TIME_ZONE):
        raise ValidationError({"work_date": "Work date cannot be in the future."})
    ids = sorted(str(person_id) for person_id in person_ids)
    if len(set(ids)) != len(ids):
        raise ValidationError({"person_ids": "Each worker can be selected once."})

    def authorize(current, scoped_company, branch):
        require_action(current, "vehicle.read", company=scoped_company, branch=branch)
        people = list(LabourPerson.objects.filter(tenant=scoped_company, pk__in=ids).select_related("branch"))
        if len(people) != len(ids):
            raise NotFound("One or more workers were not found.")
        for person in people:
            _require_job_action(current, "labour.person.read", scoped_company, person.branch, person)

    def operation(scoped_company, branch, revisions, current):
        locked_vehicle = Vehicle.objects.select_for_update().filter(tenant=scoped_company, pk=vehicle_id).first()
        if locked_vehicle is None or locked_vehicle.current_branch_id != branch.pk:
            raise DomainConflict("Vehicle location changed. Reload and try again.", code="VEHICLE_BRANCH_CHANGED")
        day = VehicleWorkDay.objects.select_for_update().filter(
            tenant=scoped_company, vehicle=locked_vehicle, work_date=work_date,
        ).first()
        if day is not None and day.branch_id != branch.pk:
            _require_job_action(current, "labour.vehicle_work.manage", scoped_company, day.branch)
        actual_version = day.version if day else 0
        if expected_version != actual_version:
            raise DomainConflict("The worker list changed. Reload and try again.", code="VEHICLE_WORK_CONFLICT")
        people = list(LabourPerson.objects.select_for_update().filter(tenant=scoped_company, pk__in=ids).order_by("pk"))
        eligible = set(str(value) for value in LabourAttendance.objects.filter(
            tenant=scoped_company, person__in=people, attendance_date=work_date,
            status__in=(LabourAttendance.Status.PRESENT, LabourAttendance.Status.HALF_DAY),
        ).values_list("person_id", flat=True))
        if any(not person.is_active or str(person.pk) not in eligible for person in people):
            raise ValidationError({"person_ids": "Choose workers with attendance for this date."})
        if day is None:
            day = VehicleWorkDay.objects.create(
                tenant=scoped_company, branch=branch, vehicle=locked_vehicle, work_date=work_date,
                created_by=current, module_revision=revisions[CompanyModuleCode.LABOUR],
            )
        existing = {
            str(row.person_id): row
            for row in day.members.select_for_update().select_related("person__branch")
        }
        for member in existing.values():
            if member.is_active:
                _require_job_action(current, "labour.person.read", scoped_company, member.person.branch, member.person)
        desired = set(ids)
        changes = [(person_id, row, person_id in desired) for person_id, row in existing.items() if row.is_active != (person_id in desired)]
        changes.extend((person_id, None, True) for person_id in ids if person_id not in existing)
        if changes:
            day.version += 1
            day.save(update_fields=("version", "updated_at"))
            for person_id, member, active in changes:
                if member is None:
                    VehicleWorkMember.objects.create(work_day=day, person_id=person_id, is_active=True, version=day.version)
                else:
                    member.is_active = active
                    member.version = day.version
                    member.save(update_fields=("is_active", "version", "updated_at"))
                VehicleWorkRevision.objects.create(
                    work_day=day, version=day.version, person_id=person_id, is_active=active,
                    actor=current, module_revision=revisions[CompanyModuleCode.LABOUR],
                )
            record_event(
                action="labour.vehicle_work.manage", actor=current, subject=current,
                company=scoped_company, branch=branch,
                metadata={"vehicle_id": str(vehicle_id), "work_date": work_date.isoformat(), "worker_count": len(ids)},
            )
        return DomainMutationResult(200, {
            "vehicle_id": str(vehicle_id), "work_date": work_date.isoformat(),
            "version": day.version, "person_ids": ids,
        })

    return execute_domain_mutation(
        actor=actor, company_id=company_id, method="POST", path=path, key=key,
        body={"vehicle_id": str(vehicle_id), "work_date": work_date.isoformat(), "person_ids": ids, "expected_version": expected_version},
        action="labour.vehicle_work.manage",
        module_codes=(CompanyModuleCode.LABOUR, CompanyModuleCode.VEHICLE_MANAGEMENT),
        idempotency_model=VehicleIdempotencyRecord, operation=operation,
        branch_id=vehicle.current_branch_id, authorize_replay=authorize,
    )


def bulk_mark_labour_attendance(*, actor, company_id, attendance_date, entries, source=LabourAttendance.Source.MANUAL, branch_id=None, key, path):
    if not entries:
        raise ValidationError({"entries": "Provide at least one worker attendance entry."})
    today_ist = timezone.localdate(timezone=BUSINESS_TIME_ZONE)
    if attendance_date > today_ist:
        raise ValidationError({"attendance_date": "Attendance date cannot be in the future."})

    # Deduplicate/validate deterministic ordering by person_id
    seen = set()
    normalized_entries = []
    for item in entries:
        pid = str(item["person_id"])
        if pid in seen:
            raise ValidationError({"entries": "Duplicate person_id in attendance batch."})
        seen.add(pid)
        normalized = {
            "person_id": pid,
            "status": item["status"],
            "worked_hours": format(Decimal(item.get("worked_hours") or "0.00"), ".2f") if item.get("worked_hours") is not None else None,
            "note": (item.get("note") or "").strip(),
            "reason": (item.get("reason") or "").strip(),
            "expected_revision_version": item.get("expected_revision_version"),
        }
        if item.get("remove_linked_work_token"):
            normalized["remove_linked_work_token"] = item["remove_linked_work_token"]
        if item.get("salary_review_token"):
            normalized["salary_review_token"] = item["salary_review_token"]
        if item.get("salary_credit_choice"):
            normalized["salary_credit_choice"] = item["salary_credit_choice"]
        normalized_entries.append(normalized)
        if item.get("remove_linked_work_token") and item["status"] != LabourAttendance.Status.ABSENT:
            raise ValidationError({"entries": "Work can only be removed when marking Absent."})
        if item.get("salary_review_token") and item["status"] == LabourAttendance.Status.ABSENT:
            raise ValidationError({"entries": "Review Absent attendance separately."})
        if item.get("salary_credit_choice") and not (item.get("remove_linked_work_token") or item.get("salary_review_token")):
            raise ValidationError({"entries": "Review previous payments before choosing a credit."})
    normalized_entries.sort(key=lambda row: row["person_id"])

    body = {
        "attendance_date": attendance_date.isoformat(),
        "branch_id": str(branch_id) if branch_id else None,
        "source": source,
        "entries": normalized_entries,
    }

    def authorize(current, company, branch):
        if branch is not None:
            _require_job_action(current, "labour.attendance.mark", company, branch)
        else:
            require_action(current, "labour.attendance.mark", company=company)
        scoped_people = list(LabourPerson.objects.filter(
            tenant=company, pk__in=[item["person_id"] for item in normalized_entries],
        ).select_related("branch"))
        if len(scoped_people) != len(normalized_entries):
            raise NotFound("One or more workers were not found in scope.")
        for person in scoped_people:
            if branch is not None and person.branch_id != branch.pk:
                raise NotFound("One or more workers were not found in scope.")
            _require_job_action(current, "labour.attendance.mark", company, person.branch, person)

    def operation(company, branch, revisions, current):
        ordered_ids = [item["person_id"] for item in normalized_entries]
        people_qs = LabourPerson.objects.select_for_update().select_related("branch").filter(tenant=company, pk__in=ordered_ids).order_by("pk")
        if branch is not None:
            people_qs = people_qs.filter(branch=branch)
        people_map = {str(p.pk): p for p in people_qs}
        if len(people_map) != len(ordered_ids):
            raise NotFound("One or more Labour people were not found in scope.")

        confirmed_absence = [item for item in normalized_entries if item.get("remove_linked_work_token")]
        confirmed_salary = [item for item in normalized_entries if item.get("salary_review_token")]
        confirmed = confirmed_absence + confirmed_salary
        preview_by_person = {}
        if confirmed_absence:
            previews = preview_absence_links(
                actor=current, company_id=company.pk, attendance_date=attendance_date,
                person_ids=[item["person_id"] for item in confirmed_absence],
            )
            preview_by_person.update({row["person_id"]: row for row in previews["results"]})
            if any(preview_by_person.get(item["person_id"], {}).get("token") != item["remove_linked_work_token"] for item in confirmed_absence):
                raise DomainConflict("Work changed. Review it again before saving.", code="LABOUR_ABSENCE_LINKS_CHANGED")
        if confirmed_salary:
            previews = preview_attendance_salary(
                actor=current, company_id=company.pk, attendance_date=attendance_date,
                branch_id=branch_id, entries=confirmed_salary,
            )
            preview_by_person.update({row["person_id"]: row for row in previews["results"]})
            if any(preview_by_person.get(item["person_id"], {}).get("token") != item["salary_review_token"] for item in confirmed_salary):
                raise DomainConflict("Salary changed. Review it again before saving.", code="LABOUR_ATTENDANCE_REVIEW_CHANGED")
        if confirmed:
            for item in confirmed:
                person = people_map[item["person_id"]]
                credit_amount = Decimal(preview_by_person[item["person_id"]]["salary"]["additional_credit"])
                choice = item.get("salary_credit_choice")
                if credit_amount > 0:
                    if choice not in LabourSalaryCreditChoice.Choice.values:
                        raise ValidationError({"salary_credit_choice": "Choose how to handle the extra payment."})
                    require_action(current, "labour.salary_credit.manage", company=company, branch=person.branch, resource=person)
                elif choice:
                    raise ValidationError({"salary_credit_choice": "There is no new extra payment to choose."})

        marked = []
        for item in normalized_entries:
            person = people_map[item["person_id"]]
            _require_job_action(current, "labour.attendance.mark", company, person.branch, person)
            if item.get("remove_linked_work_token"):
                _remove_absence_links(
                    actor=current, company=company, person=person, attendance_date=attendance_date,
                    revision=revisions[CompanyModuleCode.LABOUR],
                )
            att = _apply_attendance_upsert(
                company=company,
                branch=person.branch,
                person=person,
                attendance_date=attendance_date,
                status=item["status"],
                worked_hours=Decimal(item["worked_hours"]) if item["worked_hours"] is not None else None,
                source=source,
                note=item["note"],
                reason=item["reason"],
                expected_revision_version=item["expected_revision_version"],
                salary_reviewed=bool(item.get("remove_linked_work_token") or item.get("salary_review_token")),
                actor=current,
                revision=revisions[CompanyModuleCode.LABOUR],
            )
            if item.get("salary_credit_choice"):
                credit_amount = Decimal(preview_by_person[item["person_id"]]["salary"]["additional_credit"])
                attendance_revision = att.revisions.get(version=att.revision_version)
                LabourSalaryCreditChoice.objects.create(
                    tenant=company, branch=person.branch, person=person, attendance_revision=attendance_revision,
                    choice=item["salary_credit_choice"], amount=credit_amount, actor=current,
                    module_revision=revisions[CompanyModuleCode.LABOUR],
                )
                record_event(
                    action="labour.salary_credit.manage", actor=current, subject=current, company=company,
                    branch=person.branch, resource=person,
                    metadata={"labour_person_id": str(person.pk), "attendance_date": attendance_date.isoformat(),
                              "salary_credit_choice": item["salary_credit_choice"], "salary_credit_amount": format(credit_amount, ".2f")},
                )
            marked.append(labour_attendance_data(att))

        record_event(
            action="labour.attendance.mark",
            actor=current,
            subject=current,
            company=company,
            branch=branch,
            metadata={
                "attendance_date": attendance_date.isoformat(),
                "marked_count": len(marked),
                "source": source,
            },
        )
        return DomainMutationResult(200, {"attendance_date": attendance_date.isoformat(), "marked_count": len(marked), "results": marked})

    confirmed_ids = [item["person_id"] for item in normalized_entries if item.get("remove_linked_work_token")]
    needs_vehicle_module = bool(confirmed_ids) and VehicleWorkMember.objects.filter(
        work_day__tenant_id=company_id, work_day__work_date=attendance_date,
        person_id__in=confirmed_ids, is_active=True,
    ).exists()
    return execute_domain_mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        action="labour.attendance.mark",
        module_codes=(CompanyModuleCode.LABOUR, CompanyModuleCode.VEHICLE_MANAGEMENT) if needs_vehicle_module else (CompanyModuleCode.LABOUR,),
        idempotency_model=VehicleIdempotencyRecord,
        operation=operation,
        branch_id=branch_id,
        require_active_branch=False,
        authorize_replay=authorize,
    )


def _checkin_person(*, actor, company, person_id, face_subject_ref):
    if person_id is not None:
        return _preview_scoped_labour_person(actor=actor, company_id=company.pk, person_id=person_id, action="labour.attendance.mark")
    if not face_subject_ref:
        raise ValidationError({"person_id": "Provide person_id or face_subject_ref."})
    scope = business_scope(actor=actor, company=company)
    qs = LabourPerson.objects.filter(tenant=company, face_subject_ref=face_subject_ref.strip())
    if not scope.is_company_accountant:
        qs = qs.filter(branch_id__in=scope.allowed_branch_ids)
    matches = list(qs[:2])
    if not matches:
        raise NotFound("No Labour person matched that face reference.")
    if len(matches) > 1:
        raise DomainConflict("Multiple workers matched this face reference.", code="LABOUR_FACE_REF_AMBIGUOUS")
    return matches[0]


def _checkin_effective_values(*, action, status, check_in_at, check_out_at, now):
    if action == "CHECK_IN":
        return status or LabourAttendance.Status.PRESENT, check_in_at or now, check_out_at, True
    if action == "CHECK_OUT":
        return status or LabourAttendance.Status.PRESENT, check_in_at, check_out_at or now, False
    if not status:
        raise ValidationError({"status": "Attendance status is required."})
    return status, check_in_at, check_out_at, False


def _checkin_salary_review(*, person, attendance_date, action, status, worked_hours,
                           check_in_at, check_out_at, allow_open, expected_revision_version):
    if status == LabourAttendance.Status.ABSENT:
        raise ValidationError({"status": "Review Absent attendance on the attendance page."})
    attendance = LabourAttendance.objects.filter(tenant=person.tenant, person=person, attendance_date=attendance_date).first()
    if expected_revision_version is not None and expected_revision_version != (attendance.revision_version if attendance else 0):
        raise DomainConflict("Attendance changed. Reload and try again.", code="LABOUR_ATTENDANCE_CONFLICT")
    effective_in = check_in_at if check_in_at is not None else (attendance.check_in_at if attendance else None)
    effective_out = check_out_at if check_out_at is not None else (attendance.check_out_at if attendance else None)
    _, earned = _compute_attendance_metrics(
        wage_type=attendance.wage_type_snapshot if attendance else person.wage_type,
        wage_rate=attendance.wage_rate_snapshot if attendance else person.wage_rate,
        status=status, worked_hours=worked_hours, check_in_at=effective_in,
        check_out_at=effective_out, allow_open_checkin=allow_open,
    )
    totals = _labour_salary_totals_map(person_ids=[person.pk])[person.pk]
    preview = attendance_salary_preview(
        person_id=person.pk, attendance_date=attendance_date, attendance=attendance,
        status=status, worked_hours=worked_hours, earned=earned, totals=totals,
    )
    # Bind the review to timestamps and action as well as its salary calculation.
    content = {
        "salary_token": preview["token"], "action": action,
        "check_in_at": check_in_at.astimezone(ZoneInfo("UTC")).isoformat() if check_in_at else None,
        "check_out_at": check_out_at.astimezone(ZoneInfo("UTC")).isoformat() if check_out_at else None,
    }
    preview["token"] = hashlib.sha256(json.dumps(content, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return preview


def preview_checkin_salary(*, actor, company_id, person_id=None, face_subject_ref=None,
                           attendance_date=None, action="MARK", status=None, worked_hours=None,
                           check_in_at=None, check_out_at=None, expected_revision_version=None, **_unused):
    company = Tenant.objects.filter(pk=company_id, is_active=True).first()
    if company is None:
        raise NotFound("Company not found.")
    current = require_action(actor, "labour.attendance.mark", company=company)
    person = _checkin_person(actor=current, company=company, person_id=person_id, face_subject_ref=face_subject_ref)
    _require_job_action(current, "labour.attendance.mark", company, person.branch, person)
    now = timezone.now()
    status, effective_in, effective_out, allow_open = _checkin_effective_values(
        action=action, status=status, check_in_at=check_in_at, check_out_at=check_out_at, now=now,
    )
    date = attendance_date or timezone.localdate(effective_in or effective_out or now, BUSINESS_TIME_ZONE)
    if date > timezone.localdate(timezone=BUSINESS_TIME_ZONE):
        raise ValidationError({"attendance_date": "Attendance date cannot be in the future."})
    preview = _checkin_salary_review(
        person=person, attendance_date=date, action=action, status=status, worked_hours=worked_hours,
        check_in_at=effective_in, check_out_at=effective_out, allow_open=allow_open,
        expected_revision_version=expected_revision_version,
    )
    return {**preview, "attendance_date": date.isoformat(),
            "check_in_at": effective_in.isoformat() if effective_in else None,
            "check_out_at": effective_out.isoformat() if effective_out else None}


def check_in_labour_attendance(
    *,
    actor,
    company_id,
    person_id=None,
    face_subject_ref=None,
    attendance_date=None,
    action="MARK",
    status=None,
    worked_hours=None,
    check_in_at=None,
    check_out_at=None,
    source=LabourAttendance.Source.MANUAL,
    external_capture_ref="",
    note="",
    reason="",
    expected_revision_version=None,
    salary_review_token=None,
    salary_credit_choice=None,
    key,
    path,
):
    company = Tenant.objects.filter(pk=company_id, is_active=True).first()
    if company is None:
        raise NotFound("Company not found.")
    current = require_action(actor, "labour.attendance.mark", company=company)
    person_preview = _checkin_person(actor=current, company=company, person_id=person_id, face_subject_ref=face_subject_ref)
    if salary_credit_choice and not salary_review_token:
        raise ValidationError({"salary_credit_choice": "Review previous payments before choosing a credit."})
    if salary_review_token and ((action == "CHECK_IN" and not check_in_at) or (action == "CHECK_OUT" and not check_out_at)):
        raise ValidationError({"salary_review_token": "Use the time returned by the salary review."})

    eff_date = attendance_date or timezone.localdate(check_in_at or check_out_at or timezone.now(), BUSINESS_TIME_ZONE)
    if eff_date > timezone.localdate(timezone=BUSINESS_TIME_ZONE):
        raise ValidationError({"attendance_date": "Attendance date cannot be in the future."})

    body = {
        "person_id": str(person_preview.pk),
        "attendance_date": eff_date.isoformat(),
        "action": action,
        "status": status,
        "worked_hours": format(Decimal(worked_hours), ".2f") if worked_hours is not None else None,
        "check_in_at": check_in_at.isoformat() if check_in_at else None,
        "check_out_at": check_out_at.isoformat() if check_out_at else None,
        "source": source,
        "external_capture_ref": (external_capture_ref or "").strip(),
        "note": (note or "").strip(),
        "reason": (reason or "").strip(),
        "expected_revision_version": expected_revision_version,
    }
    if salary_review_token:
        body["salary_review_token"] = salary_review_token
    if salary_credit_choice:
        body["salary_credit_choice"] = salary_credit_choice

    def operation(company, branch, revisions, locked_actor):
        person = LabourPerson.objects.select_for_update().select_related("branch").filter(tenant=company, branch=branch, pk=person_preview.pk).first()
        if person is None:
            raise NotFound("Labour person not found.")
        _require_job_action(locked_actor, "labour.attendance.mark", company, branch, person)
        eff_status, eff_in, eff_out, allow_open = _checkin_effective_values(
            action=action, status=status, check_in_at=check_in_at, check_out_at=check_out_at, now=timezone.now(),
        )
        credit_amount = Decimal("0.00")
        if salary_review_token:
            preview = _checkin_salary_review(
                person=person, attendance_date=eff_date, action=action, status=eff_status,
                worked_hours=worked_hours, check_in_at=eff_in, check_out_at=eff_out,
                allow_open=allow_open, expected_revision_version=expected_revision_version,
            )
            if preview["token"] != salary_review_token:
                raise DomainConflict("Salary changed. Review it again before saving.", code="LABOUR_ATTENDANCE_REVIEW_CHANGED")
            credit_amount = Decimal(preview["additional_credit"])
            if credit_amount > 0:
                if salary_credit_choice not in LabourSalaryCreditChoice.Choice.values:
                    raise ValidationError({"salary_credit_choice": "Choose how to handle the extra payment."})
                require_action(locked_actor, "labour.salary_credit.manage", company=company, branch=branch, resource=person)
            elif salary_credit_choice:
                raise ValidationError({"salary_credit_choice": "There is no new extra payment to choose."})
        att = _apply_attendance_upsert(
            company=company,
            branch=branch,
            person=person,
            attendance_date=eff_date,
            status=eff_status,
            worked_hours=worked_hours,
            check_in_at=eff_in,
            check_out_at=eff_out,
            source=source,
            external_capture_ref=external_capture_ref,
            note=note,
            reason=reason,
            expected_revision_version=expected_revision_version,
            allow_open_checkin=allow_open,
            salary_reviewed=bool(salary_review_token),
            actor=locked_actor,
            revision=revisions[CompanyModuleCode.LABOUR],
        )
        if salary_credit_choice:
            LabourSalaryCreditChoice.objects.create(
                tenant=company, branch=branch, person=person,
                attendance_revision=att.revisions.get(version=att.revision_version),
                choice=salary_credit_choice, amount=credit_amount, actor=locked_actor,
                module_revision=revisions[CompanyModuleCode.LABOUR],
            )
            record_event(
                action="labour.salary_credit.manage", actor=locked_actor, subject=locked_actor,
                company=company, branch=branch, resource=person,
                metadata={"labour_person_id": str(person.pk), "attendance_date": eff_date.isoformat(),
                          "salary_credit_choice": salary_credit_choice, "salary_credit_amount": format(credit_amount, ".2f")},
            )
        record_event(
            action="labour.attendance.mark",
            actor=locked_actor,
            subject=locked_actor,
            company=company,
            branch=branch,
            resource=person,
            reason=(reason or "").strip(),
            metadata={
                "labour_person_id": str(person.pk),
                "attendance_id": str(att.pk),
                "attendance_date": att.attendance_date.isoformat(),
                "status": att.status,
                "worked_hours": format(att.worked_hours, ".2f"),
                "earned_amount": format(att.earned_amount, ".2f"),
                "source": att.source,
            },
        )
        return DomainMutationResult(200, labour_attendance_data(att))

    return execute_domain_mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        action="labour.attendance.mark",
        module_codes=(CompanyModuleCode.LABOUR,),
        idempotency_model=VehicleIdempotencyRecord,
        operation=operation,
        branch_id=person_preview.branch_id,
        require_active_branch=False,
        authorize_replay=lambda locked_actor, company, branch: _require_job_action(locked_actor, "labour.attendance.mark", company, branch),
    )


def get_labour_salary_summary(*, actor, company_id, month=None, branch_id=None):
    company = Tenant.objects.filter(pk=company_id, is_active=True).first()
    if company is None:
        raise NotFound("Company not found.")
    current = require_action(actor, "labour.attendance.read", company=company)
    require_action(current, "labour.person.read", company=company)
    start_date, end_date, start_dt, end_dt = _parse_month_window(month)
    people = list(list_labour_people(actor=current, company_id=company_id, branch_id=branch_id))
    totals_map = _labour_salary_totals_map(
        person_ids=[p.pk for p in people],
        start_date=start_date,
        end_date=end_date,
        start_dt=start_dt,
        end_dt=end_dt,
    )
    today_ist = timezone.localdate(timezone=BUSINESS_TIME_ZONE)
    today_rows = LabourAttendance.objects.filter(
        tenant=company,
        person_id__in=[p.pk for p in people],
        attendance_date=today_ist,
    ).values_list("person_id", "status")
    today_status_map = dict(today_rows)

    active_workers = sum(1 for p in people if p.is_active)
    today_present = sum(1 for p in people if p.is_active and today_status_map.get(p.pk) == LabourAttendance.Status.PRESENT)
    today_half_day = sum(1 for p in people if p.is_active and today_status_map.get(p.pk) == LabourAttendance.Status.HALF_DAY)
    today_absent = sum(1 for p in people if p.is_active and today_status_map.get(p.pk) == LabourAttendance.Status.ABSENT)
    today_unmarked = max(0, active_workers - (today_present + today_half_day + today_absent))

    with localcontext() as ctx:
        ctx.prec = 80
        period_earned_total = sum((totals_map[p.pk]["period_earned"] for p in people), Decimal("0.00"))
        period_paid_total = sum((totals_map[p.pk]["period_paid"] for p in people), Decimal("0.00"))
        total_balance_due = sum((max(Decimal("0.00"), totals_map[p.pk]["balance_due"]) for p in people), Decimal("0.00"))
        total_advance_balance = sum((max(Decimal("0.00"), -totals_map[p.pk]["balance_due"]) for p in people), Decimal("0.00"))

    return {
        "month": start_date.strftime("%Y-%m"),
        "period_start": start_date.isoformat(),
        "period_end": end_date.isoformat(),
        "today_date": today_ist.isoformat(),
        "active_workers": active_workers,
        "total_workers": len(people),
        "today_present_count": today_present,
        "today_half_day_count": today_half_day,
        "today_absent_count": today_absent,
        "today_unmarked_count": today_unmarked,
        "period_earned_total": format(period_earned_total, ".2f"),
        "period_paid_total": format(period_paid_total, ".2f"),
        "total_balance_due": format(total_balance_due, ".2f"),
        "total_advance_balance": format(total_advance_balance, ".2f"),
        "workers": [
            labour_person_data(p, totals=totals_map[p.pk], include_period=True)
            for p in people
        ],
    }


def change_labour_status(*, actor, company_id, person_id, is_active, expected_version, key, path):
    preview = _preview_scoped_labour_person(actor=actor, company_id=company_id, person_id=person_id, action="labour.person.status")
    def operation(company, branch, revisions, current):
        person = LabourPerson.objects.select_for_update().filter(tenant=company, branch=branch, pk=person_id).first()
        if person is None:
            raise NotFound("Labour person not found.")
        _require_job_action(current, "labour.person.status", company, branch, person)
        if not branch.is_active:
            raise DomainConflict("Selected Branch is inactive.", code="GARAGE_BRANCH_INACTIVE")
        if person.status_version != expected_version or person.is_active == is_active:
            raise DomainConflict("Labour status changed; reload and retry.", code="LABOUR_STATUS_CONFLICT")
        previous = person.is_active
        LabourStatusChange.objects.create(person=person, version=person.status_version + 1, is_active=is_active, actor=current, module_revision=revisions[CompanyModuleCode.LABOUR])
        person.is_active = is_active
        person.status_version += 1
        person.save(update_fields=("is_active", "status_version", "updated_at"))
        record_event(action="labour.person.status", actor=current, subject=current, company=company, branch=branch, resource=person,
                     metadata={"labour_person_id": str(person.pk), "previous_state": str(previous), "new_state": str(is_active)})
        return DomainMutationResult(200, labour_person_data(person))
    return execute_domain_mutation(actor=actor, company_id=company_id, method="POST", path=path, key=key,
        body={"is_active": is_active, "expected_version": expected_version}, action="labour.person.status",
        module_codes=(CompanyModuleCode.LABOUR,), idempotency_model=VehicleIdempotencyRecord, operation=operation,
        branch_id=preview.branch_id, require_active_branch=False, authorize_replay=lambda current, company, branch: _require_job_action(current, "labour.person.status", company, branch))


def delete_labour_person(*, actor, company_id, person_id, expected_version, key, path):
    from apps.garage.models import LabourOvertimeRate

    preview = _preview_scoped_labour_person(actor=actor, company_id=company_id, person_id=person_id, action="labour.person.delete")

    def operation(company, branch, revisions, current):
        person = LabourPerson.objects.select_for_update().filter(tenant=company, branch=branch, pk=person_id).first()
        if person is None:
            raise NotFound("Labour person not found.")
        _require_job_action(current, "labour.person.delete", company, branch, person)
        if not branch.is_active:
            raise DomainConflict("Selected Branch is inactive.", code="GARAGE_BRANCH_INACTIVE")
        if person.status_version != expected_version:
            raise DomainConflict("Labour status changed; reload and retry.", code="LABOUR_STATUS_CONFLICT")

        has_non_wage_refs = (
            LabourPayment.objects.filter(person=person).exists()
            or LabourAttendance.objects.filter(person=person).exists()
            or LabourOvertime.objects.filter(person=person).exists()
            or LabourOvertimeRate.objects.filter(person=person).exists()
            or LabourSalaryCreditChoice.objects.filter(person=person).exists()
            or VehicleWorkMember.objects.filter(person=person).exists()
            or VehicleWorkRevision.objects.filter(person=person).exists()
            or LabourStatusChange.objects.filter(person=person).exists()
        )
        wage_rows = list(LabourWageChange.objects.filter(person=person).order_by("version").values("id", "version", "note"))
        only_initial_wage = (
            len(wage_rows) == 1
            and wage_rows[0]["version"] == 1
            and wage_rows[0]["note"] == "Initial wage rate"
        )
        has_wage_refs = bool(wage_rows) and not only_initial_wage

        if has_non_wage_refs or has_wage_refs or person.opening_balance != Decimal("0.00"):
            totals_map = _labour_salary_totals_map(person_ids=[person.pk])
            totals = totals_map.get(person.pk)
            was_active = person.is_active
            if was_active:
                LabourStatusChange.objects.create(
                    person=person,
                    version=person.status_version + 1,
                    is_active=False,
                    actor=current,
                    module_revision=revisions[CompanyModuleCode.LABOUR],
                )
                person.is_active = False
                person.status_version += 1
                person.save(update_fields=("is_active", "status_version", "updated_at"))
            record_event(
                action="labour.person.delete",
                actor=current,
                subject=current,
                company=company,
                branch=branch,
                resource=person,
                metadata={
                    "labour_person_id": str(person.pk),
                    "name": person.name,
                    "mode": "deactivated",
                    "was_active": str(was_active),
                },
            )
            due = totals.get("balance_due", Decimal("0.00")) if totals else Decimal("0.00")
            if due > 0:
                message = f"Worker deactivated because history exists — balance due is still ₹{format(due, '.2f')}."
            elif due < 0:
                message = f"Worker deactivated because history exists — advance balance is still ₹{format(-due, '.2f')}."
            elif was_active:
                message = "Worker deactivated because attendance, work, wage, or payment history exists."
            else:
                message = "Worker is already inactive and cannot be permanently deleted because history exists."
            return DomainMutationResult(
                200,
                {
                    "deleted": True,
                    "mode": "deactivated",
                    "person_id": str(person.pk),
                    "person": labour_person_data(person, totals=totals),
                    "message": message,
                },
            )

        pid = str(person.pk)
        pname = person.name
        record_event(
            action="labour.person.delete",
            actor=current,
            subject=current,
            company=company,
            branch=branch,
            resource=person,
            metadata={
                "labour_person_id": pid,
                "name": pname,
                "mode": "deleted",
            },
        )
        if only_initial_wage:
            LabourWageChange.objects.filter(pk=wage_rows[0]["id"]).delete()
        LabourPerson.objects.filter(pk=person.pk).delete()
        return DomainMutationResult(
            200,
            {
                "deleted": True,
                "mode": "deleted",
                "person_id": pid,
                "message": "Worker permanently deleted.",
            },
        )

    return execute_domain_mutation(
        actor=actor,
        company_id=company_id,
        method="DELETE",
        path=path,
        key=key,
        body={"expected_version": expected_version},
        action="labour.person.delete",
        module_codes=(CompanyModuleCode.LABOUR,),
        idempotency_model=VehicleIdempotencyRecord,
        operation=operation,
        branch_id=preview.branch_id,
        require_active_branch=False,
        authorize_replay=lambda current, company, branch: _require_job_action(current, "labour.person.delete", company, branch),
    )


def labour_payment_data(payment):
    corrections = getattr(payment, "ordered_corrections", None)
    correction = (corrections[0] if corrections else None) if corrections is not None else payment.corrections.select_related("replacement_event", "previous_event").order_by("-version").first()
    event = correction.replacement_event if correction and correction.replacement_event_id else (None if correction else payment.event)
    account = _movement_account(event)
    return {
        "id": str(payment.pk),
        "event_id": str(event.pk) if event else str(correction.previous_event_id),
        "amount": format(event.amount if event else Decimal("0.00"), ".2f"),
        "effective_at": (event.effective_at if event else correction.previous_event.effective_at).isoformat(),
        "account_id": str(account.pk) if account else None,
        "account_label": account.label if account else "",
        "note": payment.note,
        "actor_id": str(payment.actor_id),
        "is_void": event is None,
    }


def correct_labour_payment(*, actor, company_id, person_id, payment_id, expected_event_id, outcome, reason, replacement, key, path):
    preview = _preview_scoped_labour_person(
        actor=actor,
        company_id=company_id,
        person_id=person_id,
        action="labour.payment.correct",
        extra_actions=("accounting.event.correct",),
    )
    body = {"expected_event_id": str(expected_event_id), "outcome": outcome, "reason": reason.strip(), "replacement": replacement}

    def authorize(current, company, branch):
        _require_job_action(current, "labour.payment.correct", company, branch)
        require_action(current, "accounting.event.correct", company=company, branch=branch)

    def operation(company, branch, revisions, current):
        person = LabourPerson.objects.select_for_update().filter(tenant=company, branch=branch, pk=person_id).first()
        if person is None:
            raise NotFound("Labour person not found.")
        authorize(current, company, branch)
        payment = LabourPayment.objects.select_for_update().select_related("event").filter(person=person, pk=payment_id).first()
        if payment is None:
            raise NotFound("Labour payment not found.")
        previous_correction = payment.corrections.select_related("replacement_event").order_by("-version").first()
        current_event = previous_correction.replacement_event if previous_correction else payment.event
        if current_event is None or current_event.pk != expected_event_id:
            raise DomainConflict("Labour payment changed; reload and retry.", code="LABOUR_PAYMENT_CONFLICT")
        reversal, old_movements = _reverse_event(current_event, actor=current, revision=revisions[CompanyModuleCode.ACCOUNTING], reason=reason.strip())
        if len(old_movements) != 1:
            raise DomainConflict("Labour payment movement is invalid.", code="LABOUR_PAYMENT_MOVEMENT_INVALID")
        replacement_event = None
        if outcome == "REVERSE_AND_REPLACE":
            account = AccountingAccount.objects.select_for_update().filter(tenant=company, pk=replacement["account_id"], is_active=True).first()
            if account is None:
                raise NotFound("Cash/Bank account not found.")
            when = replacement["effective_at"]
            if when > timezone.now():
                from rest_framework.exceptions import ValidationError
                raise ValidationError({"effective_at": "Payment date cannot be in the future."})
            replacement_event = _event_row(tenant=company, branch=branch, event_type=AccountingEvent.EventType.LABOUR_PAYMENT,
                amount=replacement["amount"], actor=current, revision=revisions[CompanyModuleCode.ACCOUNTING],
                description=current_event.description, source_reference=current_event.source_reference, effective_at=when,
                replaces_event=current_event, correction_reason=reason.strip())
            AccountMovement.objects.create(tenant=company, event=replacement_event, account=account, delta=Decimal(replacement["amount"]).copy_negate())
        correction = LabourPaymentCorrection.objects.create(payment=payment, version=(previous_correction.version + 1 if previous_correction else 1), previous_event=current_event, reversal_event=reversal,
            replacement_event=replacement_event, reason=reason.strip(), actor=current, module_revision=revisions[CompanyModuleCode.LABOUR])
        record_event(action="labour.payment.correct", actor=current, subject=current, company=company, branch=branch, resource=payment,
            reason=reason.strip(), metadata={"labour_person_id": str(person.pk), "payment_id": str(payment.pk), "correction_id": str(correction.pk),
            "previous_amount": format(current_event.amount, ".2f"), "amount": format(replacement_event.amount if replacement_event else Decimal("0.00"), ".2f")})
        return DomainMutationResult(201, {"id": str(correction.pk), "reversal_event_id": str(reversal.pk), "replacement_event_id": str(replacement_event.pk) if replacement_event else None})

    return execute_domain_mutation(actor=actor, company_id=company_id, method="POST", path=path, key=key, body=body,
        action="labour.payment.correct", module_codes=(CompanyModuleCode.LABOUR, CompanyModuleCode.ACCOUNTING), idempotency_model=VehicleIdempotencyRecord,
        operation=operation, branch_id=preview.branch_id, authorize_replay=authorize)


def create_labour_payment(*, actor, company_id, person_id, account_id, amount, note, effective_at, key, path):
    preview = _preview_scoped_labour_person(
        actor=actor,
        company_id=company_id,
        person_id=person_id,
        action="labour.payment.create",
        extra_actions=("accounting.payment.create",),
    )
    body = {"account_id": str(account_id), "amount": str(amount), "note": note, "effective_at": effective_at.isoformat()}

    def authorize(current, company, branch):
        _require_job_action(current, "labour.payment.create", company, branch)
        require_action(current, "accounting.payment.create", company=company, branch=branch)

    def operation(company, branch, revisions, current):
        person = LabourPerson.objects.select_for_update().filter(tenant=company, branch=branch, pk=person_id).first()
        if person is None:
            raise NotFound("Labour person not found.")
        _require_job_action(current, "labour.payment.create", company, branch, person)
        require_action(current, "accounting.payment.create", company=company, branch=branch, resource=person)
        if not branch.is_active:
            raise DomainConflict("Selected Branch is inactive.", code="GARAGE_BRANCH_INACTIVE")
        if not person.is_active:
            raise DomainConflict("Labour person is inactive.", code="LABOUR_PERSON_INACTIVE")
        if effective_at > timezone.now():
            from rest_framework.exceptions import ValidationError
            raise ValidationError({"effective_at": "Payment date cannot be in the future."})
        account = AccountingAccount.objects.select_for_update().filter(tenant=company, pk=account_id, is_active=True).first()
        if account is None:
            raise NotFound("Cash/Bank account not found.")
        event = _event_row(tenant=company, branch=branch, event_type=AccountingEvent.EventType.LABOUR_PAYMENT,
            amount=amount, actor=current, revision=revisions[CompanyModuleCode.ACCOUNTING],
            description="Labour payment", source_reference=f"LABOUR-{uuid4()}", effective_at=effective_at)
        AccountMovement.objects.create(tenant=company, event=event, account=account, delta=Decimal(amount).copy_negate())
        payment = LabourPayment.objects.create(person=person, event=event, note=note, actor=current, module_revision=revisions[CompanyModuleCode.LABOUR])
        record_event(action="labour.payment.create", actor=current, subject=current, company=company, branch=branch, resource=person,
            metadata={"labour_person_id": str(person.pk), "payment_id": str(payment.pk), "accounting_event_id": str(event.pk), "amount": format(amount, ".2f")})
        return DomainMutationResult(201, labour_payment_data(payment))

    return execute_domain_mutation(actor=actor, company_id=company_id, method="POST", path=path, key=key, body=body,
        action="labour.payment.create", module_codes=(CompanyModuleCode.LABOUR, CompanyModuleCode.ACCOUNTING),
        idempotency_model=VehicleIdempotencyRecord, operation=operation, branch_id=preview.branch_id, require_active_branch=False, authorize_replay=authorize)


def _garage_received(job):
    original = job.customer_receipts.aggregate(total=Sum("event__amount"))["total"] or Decimal("0.00")
    changes = GarageReceiptCorrection.objects.filter(receipt__job=job).aggregate(previous=Sum("previous_event__amount"), replacement=Sum("replacement_event__amount"))
    with localcontext() as context:
        context.prec = 80
        return Decimal(original) - Decimal(changes["previous"] or Decimal("0.00")) + Decimal(changes["replacement"] or Decimal("0.00"))


def job_detail(job):
    data = job_data(job)
    if job.context == GarageJob.Context.EXTERNAL_CUSTOMER:
        from apps.inventory.models import StockMovement

        returned_qs = StockMovement.objects.filter(
            garage_cost_id=OuterRef("pk"),
            movement_type=StockMovement.MovementType.RETURN_IN,
        )
        latest = GarageCustomerCostCorrection.objects.filter(cost_id=OuterRef("pk")).order_by("-version").values("amount")[:1]
        cost_total = (
            job.customer_costs.filter(cancellation__isnull=True)
            .filter(~Exists(returned_qs))
            .annotate(current_amount=Coalesce(Subquery(latest), "amount"))
            .aggregate(total=Sum("current_amount"))["total"]
            or Decimal("0.00")
        )
        data["customer_cost_total"] = format(cost_total, ".2f")
    else:
        resp = _vehicle_investor_responsibility_data(company=job.tenant, vehicle=job.vehicle)
        data["vehicle_investor_id"] = resp["investor_id"] if resp["status"] == "ACTIVE" else None
        data["vehicle_investor_name"] = resp["investor_name"] if resp["status"] == "ACTIVE" else None
    return data


def job_print_data(job, actor=None):
    """Read-only projection for printed Garage documents.

    Printing must never create or change a financial record; every value here is
    derived from the already-approved Job charge, cost and Accounting receipt rows.
    """
    from apps.inventory.models import StockMovement

    returned_qs = StockMovement.objects.filter(
        garage_cost_id=OuterRef("pk"),
        movement_type=StockMovement.MovementType.RETURN_IN,
    )
    data = job_detail(job)
    charges = list(job.customer_charges.order_by("version"))
    costs = list(
        job.customer_costs.filter(cancellation__isnull=True)
        .filter(~Exists(returned_qs))
        .select_related("inventory_product", "category", "cancellation")
        .prefetch_related("corrections", "corrections__category", "stock_movements")
        .order_by("created_at", "id")
    )
    receipts = list(job.customer_receipts.select_related("event").prefetch_related(
        Prefetch("event__movements", queryset=AccountMovement.objects.select_related("account"), to_attr="prefetched_movements"),
        Prefetch(
            "corrections",
            queryset=GarageReceiptCorrection.objects.select_related("replacement_event", "previous_event").prefetch_related(
                Prefetch("replacement_event__movements", queryset=AccountMovement.objects.select_related("account"), to_attr="prefetched_movements"),
            ).order_by("-version"),
            to_attr="ordered_corrections",
        ),
    ).order_by("created_at", "id"))
    data["company_name"] = job.tenant.name
    data["branch_name"] = job.branch.name
    data["work_entries"] = [work_data(entry) for entry in job.work_entries.order_by("created_at", "id")]
    data["charges"] = [charge_data(charge) for charge in charges]
    data["costs"] = [customer_cost_data(cost) for cost in costs]
    data["receipts"] = []
    for receipt in receipts:
        row = receipt_data(receipt)
        corrections = getattr(receipt, "ordered_corrections", None)
        correction = corrections[0] if corrections else None
        active_event = correction.replacement_event if correction and correction.replacement_event_id else (None if correction else receipt.event)
        account = _movement_account(active_event)
        row["account_label"] = account.label if account else ""
        row["account_type"] = account.account_type if account else ""
        data["receipts"].append(row)
    work_summary = None
    if actor is not None:
        from django.core.exceptions import PermissionDenied as _DjangoPermissionDenied
        from django.http import Http404 as _Http404
        from rest_framework.exceptions import NotFound as _NotFound, PermissionDenied as _DRFPermissionDenied
        try:
            work_summary = get_vehicle_work_summary(
                actor=actor,
                company_id=job.tenant_id,
                vehicle_id=job.vehicle_id,
            )
        except (_DjangoPermissionDenied, _DRFPermissionDenied, _Http404, _NotFound):
            work_summary = None
    data["work_summary"] = work_summary
    return data


def list_jobs(*, actor, company_id, branch_id=None, context=None, status=None, payment_status=None, search=""):
    company = Tenant.objects.filter(pk=company_id, is_active=True).first()
    if not company:
        raise NotFound("Company not found.")
    current = require_action(actor, "garage.job.read", company=company)
    scope = business_scope(actor=current, company=company)
    money = DecimalField(max_digits=38, decimal_places=2)
    zero = Value(Decimal("0.00"), output_field=money)
    latest_charge_amount = GarageCustomerCharge.objects.filter(
        job_id=OuterRef("pk")
    ).order_by("-version").values("amount")[:1]
    latest_charge_discount = GarageCustomerCharge.objects.filter(
        job_id=OuterRef("pk")
    ).order_by("-version").values("discount_amount")[:1]
    latest_charge_discount_reason = GarageCustomerCharge.objects.filter(
        job_id=OuterRef("pk")
    ).order_by("-version").values("discount_reason")[:1]
    latest_charge_version = GarageCustomerCharge.objects.filter(
        job_id=OuterRef("pk")
    ).order_by("-version").values("version")[:1]
    receipts_original = GarageCustomerReceipt.objects.filter(
        job_id=OuterRef("pk")
    ).order_by().values("job_id").annotate(total=Sum("event__amount")).values("total")[:1]
    receipts_adjustments = GarageReceiptCorrection.objects.filter(
        receipt__job_id=OuterRef("pk")
    ).order_by().values("receipt__job_id").annotate(
        total=Sum(
            Coalesce(F("replacement_event__amount"), zero, output_field=money)
            - F("previous_event__amount")
        )
    ).values("total")[:1]
    rows = GarageJob.objects.filter(tenant=company).select_related("branch", "vehicle", "vehicle__current_branch").annotate(
        annotated_charge_amount=Subquery(latest_charge_amount, output_field=money),
        annotated_charge_discount=Coalesce(Subquery(latest_charge_discount, output_field=money), zero, output_field=money),
        annotated_charge_discount_reason=Subquery(latest_charge_discount_reason),
        annotated_charge_version=Coalesce(Subquery(latest_charge_version), Value(0)),
        annotated_received=ExpressionWrapper(
            Coalesce(Subquery(receipts_original, output_field=money), zero, output_field=money)
            + Coalesce(Subquery(receipts_adjustments, output_field=money), zero, output_field=money),
            output_field=money,
        ),
    )
    if not scope.is_company_reader:
        rows = rows.filter(
            Q(branch_id__in=scope.allowed_branch_ids)
            | Q(
                status=GarageJob.Status.OPEN,
                context=GarageJob.Context.EXTERNAL_CUSTOMER,
                vehicle__current_branch_id__in=scope.allowed_branch_ids,
            )
        )
    if branch_id is not None:
        from uuid import UUID
        branch_uuid = UUID(str(branch_id))
        branch_exists = Branch.objects.filter(pk=branch_uuid, tenant=company).exists()
        allowed_strs = {str(item) for item in scope.allowed_branch_ids}
        if not branch_exists or (not scope.is_company_reader and str(branch_uuid) not in allowed_strs):
            raise NotFound("Branch not found.")
        rows = rows.filter(
            Q(branch_id=branch_uuid)
            | Q(
                status=GarageJob.Status.OPEN,
                context=GarageJob.Context.EXTERNAL_CUSTOMER,
                vehicle__current_branch_id=branch_uuid,
            )
        )
    if context is not None:
        rows = rows.filter(context=context)
    if status is not None:
        rows = rows.filter(status=status)
    if payment_status == "unpaid":
        rows = rows.filter(
            context=GarageJob.Context.EXTERNAL_CUSTOMER,
            annotated_charge_amount__isnull=False,
            annotated_charge_amount__gt=F("annotated_received"),
        )
    elif payment_status == "paid":
        rows = rows.filter(
            context=GarageJob.Context.EXTERNAL_CUSTOMER,
            annotated_charge_amount__isnull=False,
            annotated_charge_amount__lte=F("annotated_received"),
        )
    if search:
        from apps.vehicles.models import normalize_registration
        cleaned = search.strip()
        rows = rows.filter(
            Q(vehicle__normalized_registration__icontains=normalize_registration(cleaned))
            | Q(vehicle__model__icontains=cleaned)
            | Q(contact_name__icontains=cleaned)
            | Q(contact_phone__icontains=cleaned)
        )
    return rows.order_by("-created_at", "-id")


def job_summary(*, actor, company_id, branch_id=None):
    """Return full, permission-scoped Garage Job counts without paging rows."""
    company = Tenant.objects.filter(pk=company_id, is_active=True).first()
    if company is None:
        raise NotFound("Company not found.")
    current = require_action(actor, "garage.job.read", company=company)
    scope = business_scope(actor=current, company=company)
    rows = GarageJob.objects.filter(tenant=company)
    if not scope.is_company_reader:
        rows = rows.filter(branch_id__in=scope.allowed_branch_ids)
    branch_uuid = None
    if branch_id is not None:
        from uuid import UUID

        branch_uuid = UUID(str(branch_id))
        branch_exists = Branch.objects.filter(pk=branch_uuid, tenant=company).exists()
        if not branch_exists or (not scope.is_company_reader and branch_uuid not in scope.allowed_branch_ids):
            # Do not turn an unauthorized or cross-Company Branch into a successful zero.
            raise NotFound("Branch not found.")
        rows = rows.filter(branch_id=branch_uuid)
    totals = rows.aggregate(
        total=Count("id"),
        open=Count("id", filter=Q(status=GarageJob.Status.OPEN)),
        completed=Count("id", filter=Q(status=GarageJob.Status.COMPLETED)),
        external_customer=Count("id", filter=Q(context=GarageJob.Context.EXTERNAL_CUSTOMER)),
    )
    return {
        "company_id": str(company.pk),
        "branch_id": str(branch_uuid) if branch_uuid else None,
        "total_jobs": totals["total"] or 0,
        "open_jobs": totals["open"] or 0,
        "completed_jobs": totals["completed"] or 0,
        "external_customer_jobs": totals["external_customer"] or 0,
    }


def revenue_summary(*, actor, company_id, branch_id=None):
    """Return full, permission-scoped Garage Revenue and Receivable totals without paging."""
    company = Tenant.objects.filter(pk=company_id, is_active=True).first()
    if company is None:
        raise NotFound("Company not found.")
    current = require_action(actor, "garage.job.read", company=company)
    require_action(current, "accounting.report.read", company=company)
    scope = business_scope(actor=current, company=company)
    branch_uuid = None
    if branch_id is not None:
        from uuid import UUID

        branch_uuid = UUID(str(branch_id))
        branch_exists = Branch.objects.filter(pk=branch_uuid, tenant=company).exists()
        if not branch_exists or (not scope.is_company_reader and branch_uuid not in scope.allowed_branch_ids):
            raise NotFound("Branch not found.")

    money = DecimalField(max_digits=38, decimal_places=2)
    zero = Value(Decimal("0.00"), output_field=money)
    events = AccountingEvent.objects.filter(
        tenant=company,
        event_type=AccountingEvent.EventType.GARAGE_RECEIPT,
    )
    jobs = GarageJob.objects.filter(tenant=company, context=GarageJob.Context.EXTERNAL_CUSTOMER)
    if not scope.is_company_reader:
        events = events.filter(branch_id__in=scope.allowed_branch_ids)
        jobs = jobs.filter(branch_id__in=scope.allowed_branch_ids)
    if branch_uuid is not None:
        events = events.filter(branch_id=branch_uuid)
        jobs = jobs.filter(branch_id=branch_uuid)

    actual_receipts = events.aggregate(
        total=Coalesce(Sum(ExpressionWrapper(F("amount") * F("effect_sign"), output_field=money)), zero, output_field=money)
    )["total"] or Decimal("0.00")

    latest_charge_amount = GarageCustomerCharge.objects.filter(
        job_id=OuterRef("pk")
    ).order_by("-version").values("amount")[:1]
    receipts_original = GarageCustomerReceipt.objects.filter(
        job_id=OuterRef("pk")
    ).order_by().values("job_id").annotate(total=Sum("event__amount")).values("total")[:1]
    receipts_adjustments = GarageReceiptCorrection.objects.filter(
        receipt__job_id=OuterRef("pk")
    ).order_by().values("receipt__job_id").annotate(
        total=Sum(
            Coalesce(F("replacement_event__amount"), zero, output_field=money)
            - F("previous_event__amount")
        )
    ).values("total")[:1]
    job_totals = jobs.annotate(
        annotated_charge=Coalesce(Subquery(latest_charge_amount, output_field=money), zero, output_field=money),
        annotated_received=ExpressionWrapper(
            Coalesce(Subquery(receipts_original, output_field=money), zero, output_field=money)
            + Coalesce(Subquery(receipts_adjustments, output_field=money), zero, output_field=money),
            output_field=money,
        ),
    ).aggregate(
        billed=Coalesce(Sum("annotated_charge"), zero, output_field=money),
        received=Coalesce(Sum("annotated_received"), zero, output_field=money),
    )
    billed = job_totals["billed"] or Decimal("0.00")
    received = job_totals["received"] or Decimal("0.00")
    with localcontext() as context:
        context.prec = 80
        outstanding = max(Decimal("0.00"), Decimal(billed) - Decimal(received))
    return {
        "company_id": str(company.pk),
        "branch_id": str(branch_uuid) if branch_uuid else None,
        "actual_receipts_total": format(actual_receipts, ".2f"),
        "billed_charges_total": format(billed, ".2f"),
        "outstanding_total": format(outstanding, ".2f"),
        "receipt_event_count": events.count(),
    }


def company_pool_summary(*, actor, company_id, branch_id=None):
    """Return Company & Garage Pool summary metrics without mixing in Investor Pool."""
    from uuid import UUID
    from apps.accounting.company_periods import profit_event_expressions
    from apps.inventory.models import InventoryProduct, StockBatch, StockMovement
    from apps.vehicles.services import operational_summary

    company = Tenant.objects.filter(pk=company_id, is_active=True).first()
    if company is None:
        raise NotFound("Company not found.")
    current = require_action(actor, "garage.job.read", company=company)
    require_action(current, "accounting.report.read", company=company)
    require_action(current, "vehicle.read", company=company)
    scope = business_scope(actor=current, company=company)

    branch_uuid = None
    if branch_id is not None:
        branch_uuid = UUID(str(branch_id))
        branch_exists = Branch.objects.filter(pk=branch_uuid, tenant=company).exists()
        if not branch_exists or (not scope.is_company_reader and branch_uuid not in scope.allowed_branch_ids):
            raise NotFound("Branch not found.")

    ops = operational_summary(actor=actor, company_id=company_id, branch_id=branch_uuid)
    rev = revenue_summary(actor=actor, company_id=company_id, branch_id=branch_uuid)
    _ = job_summary(actor=actor, company_id=company_id, branch_id=branch_uuid)

    customer_jobs = GarageJob.objects.filter(
        tenant=company, context=GarageJob.Context.EXTERNAL_CUSTOMER
    )
    if not scope.is_company_reader:
        customer_jobs = customer_jobs.filter(branch_id__in=scope.allowed_branch_ids)
    if branch_uuid is not None:
        customer_jobs = customer_jobs.filter(branch_id=branch_uuid)
    job_counts = customer_jobs.aggregate(
        customer_vehicle_count=Count("vehicle_id", distinct=True),
        open_customer_jobs=Count("id", filter=Q(status=GarageJob.Status.OPEN)),
        completed_customer_jobs=Count("id", filter=Q(status=GarageJob.Status.COMPLETED)),
    )

    money = DecimalField(max_digits=38, decimal_places=2)
    zero = Value(Decimal("0.00"), output_field=money)

    returned_cost_qs = StockMovement.objects.filter(
        garage_cost_id=OuterRef("pk"),
        movement_type=StockMovement.MovementType.RETURN_IN,
    )
    latest_cost_amt = (
        GarageCustomerCostCorrection.objects.filter(cost_id=OuterRef("pk"))
        .order_by("-version", "-id")
        .values("amount")[:1]
    )
    cost_qs = GarageCustomerCost.objects.filter(
        job__tenant=company,
        cancellation__isnull=True,
    ).filter(~Exists(returned_cost_qs))
    if not scope.is_company_reader:
        cost_qs = cost_qs.filter(job__branch_id__in=scope.allowed_branch_ids)
    if branch_uuid is not None:
        cost_qs = cost_qs.filter(job__branch_id=branch_uuid)
    garage_direct_costs_total = (
        cost_qs.annotate(
            current_amount=Coalesce(Subquery(latest_cost_amt, output_field=money), F("amount"), output_field=money)
        ).aggregate(total=Coalesce(Sum("current_amount"), zero, output_field=money))["total"]
        or Decimal("0.00")
    )

    acct_events = AccountingEvent.objects.filter(tenant=company).exclude(
        owner_distribution_payment__isnull=False
    )
    if not scope.is_company_reader:
        acct_events = acct_events.filter(branch_id__in=scope.allowed_branch_ids)
    if branch_uuid is not None:
        acct_events = acct_events.filter(branch_id=branch_uuid)
    income_expr, expense_expr = profit_event_expressions()
    net_amount_expr = ExpressionWrapper(F("amount") * F("effect_sign"), output_field=money)
    acct_totals = acct_events.aggregate(
        recognized_income=Coalesce(income_expr, zero, output_field=money),
        recognized_expense=Coalesce(expense_expr, zero, output_field=money),
        labour_paid=Coalesce(
            Sum(
                Case(
                    When(event_type=AccountingEvent.EventType.LABOUR_PAYMENT, then=net_amount_expr),
                    default=zero,
                    output_field=money,
                )
            ),
            zero,
            output_field=money,
        ),
        company_expenses=Coalesce(
            Sum(
                Case(
                    When(event_type=AccountingEvent.EventType.EXPENSE, then=net_amount_expr),
                    default=zero,
                    output_field=money,
                )
            ),
            zero,
            output_field=money,
        ),
    )
    recognized_income = acct_totals["recognized_income"] or Decimal("0.00")
    recognized_expense = acct_totals["recognized_expense"] or Decimal("0.00")
    with localcontext() as context:
        context.prec = max(80, len(recognized_income.as_tuple().digits) + 2, len(recognized_expense.as_tuple().digits) + 2)
        net_accounting_result = recognized_income - recognized_expense

    products = InventoryProduct.objects.filter(company=company)
    if not scope.is_company_reader:
        products = products.filter(branch_id__in=scope.allowed_branch_ids)
    if branch_uuid is not None:
        products = products.filter(branch_id=branch_uuid)
    batch_vals = dict(
        StockBatch.objects.filter(company=company, remaining_qty__gt=0)
        .values("product_id")
        .annotate(val=Sum(ExpressionWrapper(F("remaining_qty") * F("unit_purchase_price"), output_field=money)))
        .values_list("product_id", "val")
    )
    with localcontext() as context:
        context.prec = 80
        inventory_fifo_value = sum(
            (
                Decimal(batch_vals.get(p.pk, Decimal(p.stock_qty) * Decimal(p.purchase_price)))
                for p in products
            ),
            Decimal("0.00"),
        )

    cash_bank_balance = None
    if scope.is_company_reader and branch_uuid is None:
        cash_bank_balance = format(
            AccountMovement.objects.filter(tenant=company).aggregate(
                total=Coalesce(Sum("delta"), zero, output_field=money)
            )["total"]
            or Decimal("0.00"),
            ".2f",
        )

    from apps.investment.models import Investor, InvestorFundCredit
    from apps.investment.selectors import (
        exclude_reversed_fund_credits,
        with_effective_fund_credit_state,
        with_fund_credit_available,
    )

    active_investor_ids = Investor.objects.filter(tenant=company, is_active=True).values("id")
    inv_credit_qs = with_fund_credit_available(
        with_effective_fund_credit_state(
            exclude_reversed_fund_credits(InvestorFundCredit.objects.filter(tenant=company))
        )
    ).filter(current_investor_id__in=active_investor_ids)
    if not scope.is_company_reader:
        inv_credit_qs = inv_credit_qs.filter(branch_id__in=scope.allowed_branch_ids)
    if branch_uuid is not None:
        inv_credit_qs = inv_credit_qs.filter(branch_id=branch_uuid)
    inv_totals = (
        inv_credit_qs.values("current_investor_id")
        .annotate(total_avail=Sum("fund_available"))
    )
    with localcontext() as context:
        context.prec = 80
        investor_overdraft_outstanding = sum(
            (abs(Decimal(row["total_avail"])) for row in inv_totals if row["total_avail"] is not None and Decimal(row["total_avail"]) < 0),
            Decimal("0.00"),
        )
        total_company_capital_deployed = Decimal(ops["running_capital_outstanding"]) + investor_overdraft_outstanding

    return {
        "company_id": str(company.pk),
        "branch_id": str(branch_uuid) if branch_uuid else None,
        "running_capital_contributed": ops["running_capital_contributed"],
        "running_capital_recovered": ops["running_capital_recovered"],
        "running_capital_outstanding": ops["running_capital_outstanding"],
        "investor_overdraft_outstanding": format(investor_overdraft_outstanding, ".2f"),
        "total_company_capital_deployed": format(total_company_capital_deployed, ".2f"),
        "customer_vehicle_count": job_counts["customer_vehicle_count"] or 0,
        "open_customer_jobs": job_counts["open_customer_jobs"] or 0,
        "completed_customer_jobs": job_counts["completed_customer_jobs"] or 0,
        "garage_billed_total": rev["billed_charges_total"],
        "garage_received_total": rev["actual_receipts_total"],
        "garage_outstanding_total": rev["outstanding_total"],
        "garage_direct_costs_total": format(garage_direct_costs_total, ".2f"),
        "labour_paid_total": format(acct_totals["labour_paid"] or Decimal("0.00"), ".2f"),
        "company_expenses_total": format(acct_totals["company_expenses"] or Decimal("0.00"), ".2f"),
        "recognized_income": format(recognized_income, ".2f"),
        "recognized_expense": format(recognized_expense, ".2f"),
        "net_accounting_result": format(net_accounting_result, ".2f"),
        "inventory_fifo_value": format(inventory_fifo_value, ".2f"),
        "cash_bank_balance": cash_bank_balance,
    }


def get_job(*, actor, company_id, job_id):
    job = list_jobs(actor=actor, company_id=company_id).filter(pk=job_id).first()
    if job is None:
        raise NotFound("Job not found.")
    return job


def work_data(entry):
    return {"id": str(entry.pk), "description": entry.description, "actor_id": str(entry.actor_id), "created_at": entry.created_at.isoformat()}


def charge_data(charge):
    with localcontext() as context:
        context.prec = 80
        gross = Decimal(charge.amount) + Decimal(charge.discount_amount)
    return {
        "id": str(charge.pk),
        "version": charge.version,
        "amount": format(charge.amount, ".2f"),
        "discount_amount": format(charge.discount_amount, ".2f"),
        "discount_reason": charge.discount_reason,
        "gross_amount": format(gross, ".2f"),
        "reason": charge.reason,
        "reference": charge.reference,
        "actor_id": str(charge.actor_id),
        "created_at": charge.created_at.isoformat(),
    }


def _customer_cost_inventory_pricing(cost):
    from apps.inventory.models import StockMovement
    from apps.inventory.services import inventory_item_pricing_summary, supplier_link_summary

    retail_unit, purchase_unit, _rt, _pt = inventory_item_pricing_summary(
        cost, movement_type=StockMovement.MovementType.GARAGE_OUT
    )
    return retail_unit, purchase_unit


def customer_cost_data(cost):
    from apps.inventory.models import StockMovement
    from apps.inventory.services import inventory_item_pricing_summary, supplier_link_summary

    correction = max(cost.corrections.all(), key=lambda row: row.version, default=None)
    raw_amount = correction.amount if correction else cost.amount
    effective_discount = (
        correction.discount_amount
        if (correction and correction.discount_amount is not None)
        else cost.discount_amount
    )
    effective_discount_reason = (
        correction.discount_reason
        if (correction and correction.discount_reason is not None)
        else cost.discount_reason
    )
    try:
        cancellation = cost.cancellation
    except ObjectDoesNotExist:
        cancellation = None
    stock_returned = _is_customer_cost_stock_returned(cost)
    paid = _customer_cost_paid(cost)
    refunded = _customer_cost_refunded(cost)
    if cancellation is not None or stock_returned:
        effective_amount = Decimal("0.00")
        payable = Decimal("0.00")
    else:
        effective_amount = raw_amount
        with localcontext() as context:
            context.prec = 80
            payable = max(Decimal("0.00"), Decimal(raw_amount) - Decimal(paid) + Decimal(refunded))
    product = cost.inventory_product
    effective_description = (
        correction.description
        if (correction and correction.description is not None)
        else cost.description
    )
    if correction and correction.category_cleared:
        cost_category = None
    elif correction and correction.category_id:
        cost_category = correction.category
    else:
        cost_category = getattr(cost, "category", None)
    retail_unit, purchase_unit, retail_total, purchase_total = inventory_item_pricing_summary(
        cost, movement_type=StockMovement.MovementType.GARAGE_OUT
    )
    supplier_info = supplier_link_summary(company=cost.tenant, garage_cost=cost)
    return {"id": str(cost.pk), "description": effective_description, "reference": cost.reference,
            "category_id": str(cost_category.pk) if cost_category else None,
            "category_name": cost_category.label if cost_category else None,
            "amount": format(effective_amount, ".2f"),
            "original_amount": format(raw_amount, ".2f"),
            "discount_amount": format(effective_discount, ".2f"),
            "discount_reason": effective_discount_reason,
            "gross_amount": format(Decimal(effective_amount) + Decimal(effective_discount), ".2f"),
            "is_cancelled": cancellation is not None,
            "stock_returned": stock_returned,
            "cancellation_reason": cancellation.reason if cancellation else None,
            "cancelled_at": cancellation.created_at.isoformat() if cancellation else None,
            "inventory_product_id": str(cost.inventory_product_id) if cost.inventory_product_id else None,
            "inventory_product_name": product.name if product else None,
            "inventory_product_unit": product.unit if product else None,
            "inventory_quantity": format(cost.inventory_quantity, ".2f") if cost.inventory_quantity is not None else None,
            "inventory_price_type": cost.inventory_price_type,
            "inventory_unit_price": format(cost.inventory_unit_price, ".2f") if cost.inventory_unit_price is not None else None,
            "inventory_retail_unit_price": format(retail_unit, ".2f") if retail_unit is not None else None,
            "inventory_purchase_unit_price": format(purchase_unit, ".2f") if purchase_unit is not None else None,
            "inventory_retail_total": format(retail_total, ".2f") if retail_total is not None else None,
            "inventory_purchase_total": format(purchase_total, ".2f") if purchase_total is not None else None,
            "fitting_charge": format(cost.fitting_charge, ".2f"),
            "supplier_id": supplier_info["supplier_id"],
            "supplier_name": supplier_info["supplier_name"],
            "supplier_entry_id": supplier_info["supplier_entry_id"],
            "supplier_purchase_total": supplier_info["supplier_purchase_total"],
            "supplier_return_total": supplier_info["supplier_return_total"],
            "supplier_net_credit": supplier_info["supplier_net_credit"],
            "paid": format(paid, ".2f"), "refunded": format(refunded, ".2f"),
            "payable": format(payable, ".2f"),
            "version": correction.version if correction else 0, "actor_id": str(cost.actor_id), "created_at": cost.created_at.isoformat()}


def _create_single_customer_cost_in_tx(
    *, company, branch, job, revisions, current,
    description=None, category_id=None, amount=None,
    discount_amount=Decimal("0.00"), discount_reason="", reference="",
    inventory_product_id=None, inventory_quantity=None,
    inventory_price_type=None, fitting_charge=Decimal("0.00"),
    supplier_id=None,
):
    from apps.inventory.models import StockMovement
    from apps.inventory.services import consume_stock_for_expense, lock_and_quote_stock

    reference = (reference or "").strip()
    if not reference:
        raise ValidationError({"reference": "A cost voucher reference is required."})
    has_inventory = inventory_product_id is not None
    if has_inventory and supplier_id is not None:
        raise ValidationError(
            {"supplier_id": "Do not select a Credit Shop when attaching an Inventory Product; credit is tracked on Stock In."}
        )
    inv_fitting_input = Decimal(fitting_charge) if fitting_charge is not None else Decimal("0.00")
    inv_qty_input = Decimal(inventory_quantity) if inventory_quantity is not None else None
    inv_price_type_input = (inventory_price_type or "PURCHASE") if has_inventory else None

    inv_product = None
    inv_qty = None
    inv_price_type = None
    inv_unit_price = None
    inv_fitting = Decimal("0.00")
    inventory_branch = job.vehicle.current_branch if has_inventory else branch
    if has_inventory:
        (
            inv_product,
            inv_qty,
            inv_price_type,
            inv_unit_price,
            inv_fitting,
            effective_amount,
        ) = lock_and_quote_stock(
            inventory_product_id,
            company,
            inventory_branch,
            quantity=inv_qty_input,
            price_type=inv_price_type_input,
            fitting_charge=inv_fitting_input,
        )
    else:
        effective_amount = amount
    if effective_amount is None or Decimal(effective_amount) <= 0:
        raise ValidationError({"amount": "Customer cost amount must be positive."})
    clean_discount = Decimal(discount_amount or Decimal("0.00"))
    if clean_discount < 0:
        raise ValidationError({"discount_amount": "Discount cannot be negative."})
    clean_discount_reason = (discount_reason or "").strip()
    cost_category = None
    if category_id is not None:
        from apps.accounting.models import AccountingCategory

        cost_category = AccountingCategory.objects.filter(
            tenant=company,
            pk=category_id,
            kind=AccountingCategory.Kind.GARAGE_COST,
            is_active=True,
        ).first()
        if cost_category is None:
            raise ValidationError({"category_id": "Select an active Garage Cost category."})
    norm_ref = normalize_voucher_reference(reference)
    if GarageCustomerCost.objects.filter(tenant=company, normalized_reference=norm_ref).exists():
        raise DomainConflict("This cost voucher reference already exists in this Company.", code="GARAGE_VOUCHER_REFERENCE_DUPLICATE")
    cost_description = (
        (description or "").strip()
        or (cost_category.label if cost_category else "")
        or (inv_product.name if inv_product else "")
    )
    cost = GarageCustomerCost.objects.create(
        tenant=company,
        job=job,
        description=cost_description,
        category=cost_category,
        reference=reference,
        amount=effective_amount,
        discount_amount=clean_discount,
        discount_reason=clean_discount_reason,
        inventory_product=inv_product,
        inventory_quantity=inv_qty,
        inventory_price_type=inv_price_type,
        inventory_unit_price=inv_unit_price,
        fitting_charge=inv_fitting,
        actor=current,
        module_revision=revisions[CompanyModuleCode.GARAGE],
    )
    if has_inventory:
        consume_stock_for_expense(
            current,
            inv_product.pk,
            company,
            inventory_branch,
            quantity=inv_qty,
            price_type=inv_price_type,
            fitting_charge=inv_fitting,
            movement_type=StockMovement.MovementType.GARAGE_OUT,
            reference=reference,
            note=description or "",
            garage_cost=cost,
        )
    elif supplier_id is not None:
        from apps.inventory.models import SupplierLedgerEntry
        from apps.inventory.services import record_supplier_entry

        record_supplier_entry(
            current,
            supplier_id,
            company,
            branch,
            entry_type=SupplierLedgerEntry.EntryType.PURCHASE,
            amount=effective_amount,
            reference=reference,
            description=cost_description or f"Garage Cost ({reference})",
            garage_cost=cost,
        )
    metadata = {"job_id": str(job.pk), "expense_id": str(cost.pk), "amount": format(effective_amount, ".2f"), "reference": reference}
    record_event(action="garage.customer_cost.create", actor=current, subject=current, company=company, branch=branch, resource=job, reason="", metadata=metadata)
    return customer_cost_data(cost)


_GARAGE_UNSET = object()


def write_customer_cost(*, actor, company_id, job_id, amount=None, discount_amount=_GARAGE_UNSET, discount_reason=_GARAGE_UNSET, key, path, description=_GARAGE_UNSET, category_id=_GARAGE_UNSET, cost_id=None, expected_version=None, reason="", reference="", inventory_product_id=None, inventory_quantity=None, inventory_price_type=None, fitting_charge=Decimal("0.00"), supplier_id=_GARAGE_UNSET):
    from apps.inventory.models import StockMovement

    action = "garage.customer_cost.correct" if cost_id else "garage.customer_cost.create"
    preview = _preview_scoped_job(actor=actor, company_id=company_id, job_id=job_id, action=action)
    reference = reference.strip()
    has_inventory = (not cost_id) and (inventory_product_id is not None)
    inv_fitting_input = Decimal(fitting_charge) if fitting_charge is not None else Decimal("0.00")
    inv_qty_input = Decimal(inventory_quantity) if inventory_quantity is not None else None
    inv_price_type_input = (inventory_price_type or "PURCHASE") if has_inventory else None
    body = {"amount": str(amount) if amount is not None else None,
            **({"discount_amount": str(discount_amount) if discount_amount is not None else None} if discount_amount is not _GARAGE_UNSET else {}),
            **({"discount_reason": discount_reason} if discount_reason is not _GARAGE_UNSET else {}),
            "description": None if description is _GARAGE_UNSET else description,
            "category_id": (str(category_id) if category_id else None) if category_id is not _GARAGE_UNSET else None,
            "cost_id": str(cost_id) if cost_id else None,
            "expected_version": expected_version, "reason": reason, "reference": reference,
            "inventory_product_id": str(inventory_product_id) if inventory_product_id else None,
            "inventory_quantity": str(inv_qty_input) if inv_qty_input is not None else None,
            "inventory_price_type": inv_price_type_input,
            "fitting_charge": str(inv_fitting_input),
            **({"supplier_id": str(supplier_id) if supplier_id else None} if supplier_id is not _GARAGE_UNSET else {})}

    def operation(company, branch, revisions, current):
        job = GarageJob.objects.select_for_update().filter(tenant=company, pk=job_id).first()
        if job is None:
            raise NotFound("Job not found.")
        _require_job_action(current, action, company, job.branch, job)
        if job.status != GarageJob.Status.OPEN or job.context != GarageJob.Context.EXTERNAL_CUSTOMER:
            raise DomainConflict("An open external customer Job is required.", code="GARAGE_CUSTOMER_JOB_REQUIRED")
        if cost_id:
            cost = GarageCustomerCost.objects.select_for_update().filter(job=job, pk=cost_id).first()
            if cost is None:
                raise NotFound("Customer Job cost not found.")
            if GarageCustomerCostCancellation.objects.filter(cost=cost).exists():
                raise DomainConflict("Cancelled customer cost cannot be corrected.", code="GARAGE_COST_CANCELLED")
            if cost.inventory_product_id:
                if StockMovement.objects.filter(
                    garage_cost=cost,
                    movement_type=StockMovement.MovementType.RETURN_IN,
                ).exists():
                    raise DomainConflict(
                        "Cannot correct a customer cost whose inventory stock has already been returned.",
                        code="GARAGE_COST_STOCK_RETURNED",
                    )
                from apps.inventory.services import resolve_inventory_floor_total

                quoted_total = resolve_inventory_floor_total(
                    cost, movement_type=StockMovement.MovementType.GARAGE_OUT
                )
                if amount is not None and Decimal(amount) < quoted_total:
                    raise DomainConflict(
                        "Inventory-backed customer cost cannot be reduced below its quoted inventory total.",
                        code="GARAGE_INVENTORY_COST_REDUCTION_FORBIDDEN",
                    )
            previous = cost.corrections.select_related("category").order_by("-version").first()
            version = previous.version if previous else 0
            if expected_version != version:
                raise DomainConflict("Cost changed; reload and retry.", code="GARAGE_COST_CONFLICT")
            old_amount = previous.amount if previous else cost.amount
            next_amount = Decimal(amount) if amount is not None else old_amount
            if cost.inventory_product_id and Decimal(next_amount) < quoted_total:
                raise DomainConflict(
                    "Inventory-backed customer cost cannot be reduced below its quoted inventory total.",
                    code="GARAGE_INVENTORY_COST_REDUCTION_FORBIDDEN",
                )
            old_description = (
                previous.description
                if (previous and previous.description is not None)
                else cost.description
            )
            next_description = old_description if description is _GARAGE_UNSET else (description or "").strip()
            if previous and previous.category_cleared:
                old_category = None
            elif previous and previous.category_id:
                old_category = previous.category
            else:
                old_category = cost.category
            if category_id is _GARAGE_UNSET:
                next_category = old_category
                next_category_cleared = False
            elif not category_id:
                next_category = None
                next_category_cleared = True
            else:
                from apps.accounting.models import AccountingCategory
                next_category = AccountingCategory.objects.filter(
                    tenant=company, pk=category_id, kind=AccountingCategory.Kind.GARAGE_COST,
                ).first()
                if next_category is None:
                    raise NotFound("Garage cost category not found.")
                next_category_cleared = False
            net_paid = _customer_cost_net_paid(cost)
            if next_amount < net_paid:
                raise DomainConflict("Cost cannot be less than the net amount paid after refunds.", code="GARAGE_COST_BELOW_PAYMENTS")
            old_discount = (
                previous.discount_amount
                if (previous and previous.discount_amount is not None)
                else cost.discount_amount
            )
            next_discount = (
                old_discount
                if discount_amount is _GARAGE_UNSET or discount_amount is None
                else Decimal(discount_amount)
            )
            if next_discount < 0:
                raise ValidationError({"discount_amount": "Discount cannot be negative."})
            old_discount_reason = (
                previous.discount_reason
                if (previous and previous.discount_reason is not None)
                else cost.discount_reason
            )
            next_discount_reason = (
                old_discount_reason
                if discount_reason is _GARAGE_UNSET or discount_reason is None
                else (discount_reason or "").strip()
            )
            GarageCustomerCostCorrection.objects.create(
                cost=cost,
                version=version + 1,
                amount=next_amount,
                discount_amount=next_discount,
                discount_reason=next_discount_reason,
                description=next_description,
                category=next_category,
                category_cleared=next_category_cleared,
                reason=reason,
                actor=current,
                module_revision=revisions[CompanyModuleCode.GARAGE],
            )
            if not cost.inventory_product_id and (supplier_id is not _GARAGE_UNSET or next_amount != old_amount):
                from apps.inventory.services import supplier_link_summary, sync_linked_supplier_for_source

                if supplier_id is _GARAGE_UNSET:
                    sup_info = supplier_link_summary(company=company, garage_cost=cost)
                    next_sup_id = sup_info["supplier_id"]
                else:
                    next_sup_id = supplier_id
                sync_linked_supplier_for_source(
                    current,
                    company,
                    job.branch,
                    garage_cost=cost,
                    target_supplier_id=next_sup_id,
                    target_amount=next_amount,
                    reference=cost.reference,
                    description=next_description or cost.description,
                    reason=reason,
                )
            elif cost.inventory_product_id and supplier_id not in (_GARAGE_UNSET, None):
                raise ValidationError(
                    {"supplier_id": "Do not select a Credit Shop on an inventory-backed Garage Cost."}
                )
            cost = GarageCustomerCost.objects.select_related("inventory_product", "category", "cancellation").prefetch_related("corrections", "corrections__category", "stock_movements").get(pk=cost.pk)
            metadata = {"job_id": str(job.pk), "expense_id": str(cost.pk), "amount": format(next_amount, ".2f"), "previous_amount": format(old_amount, ".2f")}
            record_event(action=action, actor=current, subject=current, company=company, branch=job.branch, resource=job, reason=reason, metadata=metadata)
            return DomainMutationResult(201, customer_cost_data(cost))

        _lock_voucher_scope(company)
        created = _create_single_customer_cost_in_tx(
            company=company,
            branch=job.branch,
            job=job,
            revisions=revisions,
            current=current,
            description="" if description is _GARAGE_UNSET else description,
            category_id=None if category_id is _GARAGE_UNSET else category_id,
            amount=amount,
            discount_amount=Decimal("0.00") if (discount_amount is _GARAGE_UNSET or discount_amount is None) else Decimal(discount_amount),
            discount_reason="" if (discount_reason is _GARAGE_UNSET or discount_reason is None) else (discount_reason or "").strip(),
            reference=reference,
            inventory_product_id=inventory_product_id,
            inventory_quantity=inventory_quantity,
            inventory_price_type=inventory_price_type,
            fitting_charge=fitting_charge,
            supplier_id=None if supplier_id is _GARAGE_UNSET else supplier_id,
        )
        return DomainMutationResult(201, created)

    try:
        return execute_domain_mutation(actor=actor, company_id=company_id, method="POST", path=path, key=key, body=body,
            action=action, module_codes=(CompanyModuleCode.GARAGE,), idempotency_model=VehicleIdempotencyRecord,
            operation=operation, branch_id=_job_actor_branch_id(actor=actor, company_id=company_id, job=preview), authorize_replay=lambda current, company, branch: _require_job_action(current, action, company, branch, GarageJob.objects.select_related("vehicle__current_branch").filter(tenant=company, pk=job_id).first()))
    except IntegrityError as exc:
        if _constraint_name(exc) == "garage_cost_norm_ref_uq":
            raise DomainConflict("This cost voucher reference already exists in this Company.", code="GARAGE_VOUCHER_REFERENCE_DUPLICATE") from exc
        raise


def write_customer_costs_batch(*, actor, company_id, job_id, items, key, path):
    if not items:
        raise ValidationError({"items": "Add at least one expense item."})
    action = "garage.customer_cost.create"
    preview = _preview_scoped_job(actor=actor, company_id=company_id, job_id=job_id, action=action)
    serialized_items = [
        {
            "description": row.get("description") or "",
            "category_id": str(row["category_id"]) if row.get("category_id") else None,
            "amount": str(row["amount"]) if row.get("amount") is not None else None,
            "reference": (row.get("reference") or "").strip(),
            "inventory_product_id": str(row["inventory_product_id"]) if row.get("inventory_product_id") else None,
            "inventory_quantity": str(row["inventory_quantity"]) if row.get("inventory_quantity") is not None else None,
            "inventory_price_type": (row.get("inventory_price_type") or "PURCHASE") if row.get("inventory_product_id") else None,
            "fitting_charge": str(row.get("fitting_charge") if row.get("fitting_charge") is not None else Decimal("0.00")),
            **({"supplier_id": str(row["supplier_id"])} if row.get("supplier_id") else {}),
        }
        for row in items
    ]
    body = {"job_id": str(job_id), "items": serialized_items}

    def operation(company, branch, revisions, current):
        job = GarageJob.objects.select_for_update().filter(tenant=company, pk=job_id).first()
        if job is None:
            raise NotFound("Job not found.")
        _require_job_action(current, action, company, job.branch, job)
        if job.status != GarageJob.Status.OPEN or job.context != GarageJob.Context.EXTERNAL_CUSTOMER:
            raise DomainConflict("An open external customer Job is required.", code="GARAGE_CUSTOMER_JOB_REQUIRED")
        _lock_voucher_scope(company)
        created = []
        for row in items:
            ref = (row.get("reference") or "").strip() or f"GC-{uuid4().hex[:10].upper()}"
            created.append(
                _create_single_customer_cost_in_tx(
                    company=company,
                    branch=job.branch,
                    job=job,
                    revisions=revisions,
                    current=current,
                    description=row.get("description"),
                    category_id=row.get("category_id"),
                    amount=row.get("amount"),
                    reference=ref,
                    inventory_product_id=row.get("inventory_product_id"),
                    inventory_quantity=row.get("inventory_quantity"),
                    inventory_price_type=row.get("inventory_price_type"),
                    fitting_charge=row.get("fitting_charge", Decimal("0.00")),
                    supplier_id=row.get("supplier_id"),
                )
            )
        return DomainMutationResult(
            201,
            {"job_id": str(job.pk), "count": len(created), "results": created},
        )

    try:
        return execute_domain_mutation(
            actor=actor,
            company_id=company_id,
            method="POST",
            path=path,
            key=key,
            body=body,
            action=action,
            module_codes=(CompanyModuleCode.GARAGE,),
            idempotency_model=VehicleIdempotencyRecord,
            operation=operation,
            branch_id=_job_actor_branch_id(actor=actor, company_id=company_id, job=preview),
            authorize_replay=lambda current, company, branch: _require_job_action(current, action, company, branch, GarageJob.objects.select_related("vehicle__current_branch").filter(tenant=company, pk=job_id).first()),
        )
    except IntegrityError as exc:
        if _constraint_name(exc) == "garage_cost_norm_ref_uq":
            raise DomainConflict("This cost voucher reference already exists in this Company.", code="GARAGE_VOUCHER_REFERENCE_DUPLICATE") from exc
        raise


def cancel_customer_cost(*, actor, company_id, job_id, cost_id, reason, key, path):
    from apps.inventory.services import restore_stock_for_reversal

    clean_reason = (reason or "").strip()
    if not clean_reason:
        raise ValidationError({"reason": "A cancellation reason is required."})
    preview = _preview_scoped_job(actor=actor, company_id=company_id, job_id=job_id, action="garage.customer_cost.correct")
    body = {"reason": clean_reason}

    def operation(company, branch, revisions, current):
        job = GarageJob.objects.select_for_update().filter(tenant=company, pk=job_id, branch=branch).first()
        if job is None:
            raise NotFound("Job not found.")
        _require_job_action(current, "garage.customer_cost.correct", company, branch, job)
        if job.status != GarageJob.Status.OPEN or job.context != GarageJob.Context.EXTERNAL_CUSTOMER:
            raise DomainConflict("An open external customer Job is required.", code="GARAGE_CUSTOMER_JOB_REQUIRED")
        cost = GarageCustomerCost.objects.select_for_update().filter(job=job, pk=cost_id).first()
        if cost is None:
            raise NotFound("Customer Job cost not found.")
        if GarageCustomerCostCancellation.objects.filter(cost=cost).exists():
            raise DomainConflict("This customer cost has already been cancelled.", code="GARAGE_COST_CANCELLED")
        if _customer_cost_paid(cost) != Decimal("0.00") or cost.refunds.exists():
            raise DomainConflict(
                "Only an unpaid customer cost without refund history can be cancelled.",
                code="GARAGE_COST_ALREADY_PAID",
            )
        GarageCustomerCostCancellation.objects.create(
            cost=cost,
            reason=clean_reason,
            actor=current,
            module_revision=revisions[CompanyModuleCode.GARAGE],
        )
        if cost.inventory_product_id:
            restore_stock_for_reversal(
                current,
                product_id=cost.inventory_product_id,
                quantity=cost.inventory_quantity,
                reference=f"GARAGE-RETURN-{cost.pk}"[:200],
                note=f"Cancelled unpaid garage customer cost {cost.pk}: {clean_reason}",
                garage_cost=cost,
            )
        else:
            from apps.inventory.services import reverse_linked_supplier_entries_for_source

            reverse_linked_supplier_entries_for_source(
                current,
                company,
                garage_cost=cost,
                reason=f"Garage cost cancelled: {clean_reason}",
            )
        cost = GarageCustomerCost.objects.select_related("inventory_product", "cancellation").prefetch_related("corrections", "stock_movements").get(pk=cost.pk)
        record_event(
            action="garage.customer_cost.cancel",
            actor=current,
            subject=current,
            company=company,
            branch=branch,
            resource=job,
            reason=clean_reason,
            metadata={"job_id": str(job.pk), "cost_id": str(cost.pk), "amount": format(cost.amount, ".2f")},
        )
        return DomainMutationResult(200, customer_cost_data(cost))

    return execute_domain_mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        action="garage.customer_cost.correct",
        module_codes=(CompanyModuleCode.GARAGE,),
        idempotency_model=VehicleIdempotencyRecord,
        operation=operation,
        branch_id=preview.branch_id,
        authorize_replay=lambda current, company, branch: _require_job_action(current, "garage.customer_cost.correct", company, branch),
    )


def supplier_return_customer_cost(*, actor, company_id, job_id, cost_id, amount, reason, reference="", key, path):
    from apps.inventory.services import record_linked_supplier_return, supplier_data, supplier_entry_data

    clean_reason = (reason or "").strip()
    if len(clean_reason) < 3:
        raise ValidationError({"reason": "A return reason of at least 3 characters is required."})
    q_amount = Decimal(amount).quantize(Decimal("0.01"))
    if q_amount <= 0:
        raise ValidationError({"amount": "Return amount must be greater than zero."})
    preview = _preview_scoped_job(actor=actor, company_id=company_id, job_id=job_id, action="garage.customer_cost.correct")
    body = {
        "cost_id": str(cost_id),
        "amount": format(q_amount, ".2f"),
        "reason": clean_reason,
        "reference": (reference or "").strip(),
    }

    def operation(company, branch, revisions, current):
        job = GarageJob.objects.select_for_update().filter(tenant=company, pk=job_id, branch=branch).first()
        if job is None:
            raise NotFound("Job not found.")
        _require_job_action(current, "garage.customer_cost.correct", company, branch, job)
        if job.status != GarageJob.Status.OPEN or job.context != GarageJob.Context.EXTERNAL_CUSTOMER:
            raise DomainConflict("An open external customer Job is required.", code="GARAGE_CUSTOMER_JOB_REQUIRED")
        cost = GarageCustomerCost.objects.select_for_update().filter(job=job, pk=cost_id).first()
        if cost is None:
            raise NotFound("Customer Job cost not found.")
        if GarageCustomerCostCancellation.objects.filter(cost=cost).exists():
            raise DomainConflict("Cancelled customer cost cannot be returned.", code="GARAGE_COST_CANCELLED")
        if cost.inventory_product_id:
            raise DomainConflict(
                "Inventory-backed customer costs must be returned via Inventory Stock Return.",
                code="GARAGE_COST_INVENTORY_RETURN_REQUIRED",
            )
        previous = cost.corrections.select_related("category").order_by("-version").first()
        version = previous.version if previous else 0
        old_amount = previous.amount if previous else cost.amount
        if q_amount > old_amount:
            raise DomainConflict(
                f"Return amount exceeds the current cost amount (₹{format(old_amount, '.2f')}).",
                code="SUPPLIER_RETURN_EXCEEDS_CREDIT",
            )
        next_amount = (old_amount - q_amount).quantize(Decimal("0.01"))
        net_paid = _customer_cost_net_paid(cost)
        if next_amount == Decimal("0.00"):
            if _customer_cost_paid(cost) != Decimal("0.00") or cost.refunds.exists():
                raise DomainConflict(
                    "Only an unpaid customer cost without refund history can be fully returned.",
                    code="GARAGE_COST_ALREADY_PAID",
                )
        elif next_amount < net_paid:
            raise DomainConflict(
                "Cost cannot be reduced below the net amount paid after refunds.",
                code="GARAGE_COST_BELOW_PAYMENTS",
            )

        supplier, ret_entry, sup_totals, remaining_net = record_linked_supplier_return(
            current,
            company,
            branch,
            garage_cost=cost,
            amount=q_amount,
            reason=clean_reason,
            reference=reference,
        )

        if next_amount == Decimal("0.00"):
            GarageCustomerCostCancellation.objects.create(
                cost=cost,
                reason=f"Full supplier return: {clean_reason}",
                actor=current,
                module_revision=revisions[CompanyModuleCode.GARAGE],
            )
        else:
            old_desc = (
                previous.description
                if (previous and previous.description is not None)
                else cost.description
            )
            old_cat = (
                None if (previous and previous.category_cleared)
                else (previous.category if (previous and previous.category_id) else cost.category)
            )
            GarageCustomerCostCorrection.objects.create(
                cost=cost,
                version=version + 1,
                amount=next_amount,
                description=old_desc,
                category=old_cat,
                category_cleared=bool(previous and previous.category_cleared),
                reason=f"Supplier return: {clean_reason}",
                actor=current,
                module_revision=revisions[CompanyModuleCode.GARAGE],
            )

        cost = GarageCustomerCost.objects.select_related("inventory_product", "category", "cancellation").prefetch_related("corrections", "corrections__category", "stock_movements").get(pk=cost.pk)
        return DomainMutationResult(
            201,
            {
                **customer_cost_data(cost),
                "supplier": supplier_data(supplier, sup_totals),
                "supplier_return_entry": supplier_entry_data(ret_entry),
                "remaining_net_credit": format(remaining_net, ".2f"),
            },
        )

    return execute_domain_mutation(
        actor=actor,
        company_id=company_id,
        method="POST",
        path=path,
        key=key,
        body=body,
        action="garage.customer_cost.correct",
        module_codes=(CompanyModuleCode.GARAGE,),
        idempotency_model=VehicleIdempotencyRecord,
        operation=operation,
        branch_id=preview.branch_id,
        authorize_replay=lambda current, company, branch: _require_job_action(current, "garage.customer_cost.correct", company, branch),
    )


def customer_cost_payment_data(payment):
    corrections = getattr(payment, "ordered_corrections", None)
    correction = (corrections[0] if corrections else None) if corrections is not None else payment.corrections.select_related("replacement_event", "previous_event").order_by("-version").first()
    event = correction.replacement_event if correction and correction.replacement_event_id else (None if correction else payment.event)
    account = _movement_account(event)
    return {
        "id": str(payment.pk),
        "event_id": str(event.pk) if event else str(correction.previous_event_id),
        "amount": format(event.amount if event else Decimal("0.00"), ".2f"),
        "effective_at": (event.effective_at if event else correction.previous_event.effective_at).isoformat(),
        "account_id": str(account.pk) if account else None,
        "account_label": account.label if account else "",
        "actor_id": str(payment.actor_id),
        "is_void": event is None,
    }


def _customer_cost_paid(cost):
    if hasattr(cost, "calculated_paid"):
        return cost.calculated_paid
    original = cost.payments.aggregate(total=Sum("event__amount"))["total"] or Decimal("0.00")
    changes = GarageCustomerCostPaymentCorrection.objects.filter(payment__cost=cost).aggregate(previous=Sum("previous_event__amount"), replacement=Sum("replacement_event__amount"))
    with localcontext() as context:
        context.prec = 80
        return Decimal(original) - Decimal(changes["previous"] or Decimal("0.00")) + Decimal(changes["replacement"] or Decimal("0.00"))


def _customer_cost_refunded(cost):
    if hasattr(cost, "calculated_refunded"):
        return cost.calculated_refunded
    return cost.refunds.aggregate(total=Sum("applied_amount"))["total"] or Decimal("0.00")


def _customer_cost_net_paid(cost):
    with localcontext() as context:
        context.prec = 80
        return Decimal(_customer_cost_paid(cost)) - Decimal(_customer_cost_refunded(cost))


def preview_customer_cost_refund(*, actor, company_id, job_id, cost_id, amount):
    """Read a consistent preview; posting must reauthorize and recalculate."""
    from apps.garage.refund_allocation import split_customer_cost_refund

    job = get_job(actor=actor, company_id=company_id, job_id=job_id)
    with transaction.atomic():
        job = GarageJob.objects.select_for_update().get(pk=job.pk, tenant_id=company_id)
        cost = job.customer_costs.filter(pk=cost_id).first()
        if cost is None:
            raise NotFound("Customer Job cost not found.")
        if GarageCustomerCostCancellation.objects.filter(cost=cost).exists():
            raise DomainConflict("Cancelled customer cost cannot be refunded.", code="GARAGE_COST_CANCELLED")
        paid = _customer_cost_paid(cost)
        refunded = cost.refunds.aggregate(total=Sum("applied_amount"))["total"] or Decimal("0.00")
        applied, excess = split_customer_cost_refund(amount, paid, refunded)
        return {"paid": format(paid, ".2f"), "previous_refunds": format(refunded, ".2f"),
                "applied_amount": format(applied, ".2f"), "excess_amount": format(excess, ".2f")}


def pay_customer_cost(*, actor, company_id, job_id, cost_id, account_id, amount, effective_at, key, path):
    preview = _preview_scoped_job(
        actor=actor,
        company_id=company_id,
        job_id=job_id,
        action="garage.customer_cost.payment",
        extra_actions=("accounting.payment.create",),
    )
    body = {"account_id": str(account_id), "amount": str(amount), "effective_at": effective_at.isoformat() if effective_at else None}

    def authorize(current, company, branch):
        _require_job_action(current, "garage.customer_cost.payment", company, branch)
        require_action(current, "accounting.payment.create", company=company, branch=branch)

    def operation(company, branch, revisions, current):
        job = GarageJob.objects.select_for_update().filter(tenant=company, branch=branch, pk=job_id).first()
        if job is None:
            raise NotFound("Job not found.")
        authorize(current, company, branch)
        cost = GarageCustomerCost.objects.select_for_update().filter(job=job, pk=cost_id).first()
        if cost is None:
            raise NotFound("Customer Job cost not found.")
        settleable, garage_revision = _pre_off_garage_obligation_is_settleable(
            company=company, record=cost, revisions=revisions
        )
        if not settleable:
            raise DomainConflict(
                "A pre-existing Garage cost payable can be paid only while Accounting is ON and Garage was disabled after the cost was recorded.",
                code="PRE_OFF_OBLIGATION_NOT_ELIGIBLE",
            )
        if GarageCustomerCostCancellation.objects.filter(cost=cost).exists():
            raise DomainConflict("Cancelled customer cost cannot be paid.", code="GARAGE_COST_CANCELLED")
        if cost.inventory_product_id:
            from apps.inventory.models import StockMovement
            if StockMovement.objects.filter(
                garage_cost=cost,
                movement_type=StockMovement.MovementType.RETURN_IN,
            ).exists():
                raise DomainConflict(
                    "Cannot pay a customer cost whose inventory stock has already been returned.",
                    code="GARAGE_COST_STOCK_RETURNED",
                )
        latest = cost.corrections.order_by("-version").first()
        cost_amount = latest.amount if latest else cost.amount
        net_paid = _customer_cost_net_paid(cost)
        with localcontext() as context:
            context.prec = 80
            projected_net_paid = Decimal(net_paid) + Decimal(amount)
        if amount <= 0 or projected_net_paid > cost_amount:
            raise DomainConflict("Payment exceeds the remaining cost amount.", code="GARAGE_COST_PAYMENT_EXCEEDED")
        when = effective_at or timezone.now()
        if when > timezone.now():
            from rest_framework.exceptions import ValidationError
            raise ValidationError({"effective_at": "Payment date cannot be in the future."})
        account = AccountingAccount.objects.select_for_update().filter(tenant=company, pk=account_id, is_active=True).first()
        if account is None:
            raise NotFound("Cash/Bank account not found.")
        event = _event_row(tenant=company, branch=branch, event_type=AccountingEvent.EventType.GARAGE_COST_PAYMENT,
            amount=amount, actor=current, revision=revisions[CompanyModuleCode.ACCOUNTING], description="Garage customer Job cost payment",
            source_reference=f"GARAGE-COST-{uuid4()}", effective_at=when)
        AccountMovement.objects.create(tenant=company, event=event, account=account, delta=Decimal(amount).copy_negate())
        payment = GarageCustomerCostPayment.objects.create(cost=cost, event=event, actor=current, module_revision=garage_revision)
        record_event(action="garage.customer_cost.payment", actor=current, subject=current, company=company, branch=branch, resource=cost,
            metadata={"job_id": str(job.pk), "expense_id": str(cost.pk), "payment_id": str(payment.pk), "accounting_event_id": str(event.pk), "amount": format(amount, ".2f")})
        return DomainMutationResult(201, customer_cost_payment_data(payment))

    return execute_domain_mutation(actor=actor, company_id=company_id, method="POST", path=path, key=key, body=body,
        action="garage.customer_cost.payment", module_codes=(CompanyModuleCode.ACCOUNTING,),
        idempotency_model=VehicleIdempotencyRecord, operation=operation, branch_id=preview.branch_id, authorize_replay=authorize)


def customer_cost_refund_data(refund, *, income_event=None):
    amount = refund.event.amount
    with localcontext() as context:
        context.prec = 80
        excess_amount = Decimal(amount) - Decimal(refund.applied_amount)
    return {
        "id": str(refund.pk),
        "event_id": str(refund.event_id),
        "amount": format(amount, ".2f"),
        "applied_amount": format(refund.applied_amount, ".2f"),
        "excess_amount": format(excess_amount, ".2f"),
        "income_event_id": str(income_event.pk) if income_event else None,
        "effective_at": refund.event.effective_at.isoformat(),
        "actor_id": str(refund.actor_id),
    }


def create_customer_cost_refund(*, actor, company_id, job_id, cost_id, account_id, amount,
                                effective_at, excess_income_category_id=None,
                                excess_income_description="", key, path):
    from apps.garage.refund_allocation import split_customer_cost_refund

    description = (excess_income_description or "").strip()
    when = effective_at or timezone.now()
    body = {
        "account_id": str(account_id),
        "amount": format(amount, ".2f"),
        "effective_at": effective_at.isoformat() if effective_at else None,
        "excess_income_category_id": str(excess_income_category_id) if excess_income_category_id else None,
        "excess_income_description": description,
    }
    preview = _preview_scoped_job(
        actor=actor,
        company_id=company_id,
        job_id=job_id,
        action="garage.customer_cost.refund",
        extra_actions=("accounting.receipt.create",),
    )

    def authorize(current, company, branch):
        _require_job_action(current, "garage.customer_cost.refund", company, branch)
        require_action(current, "accounting.receipt.create", company=company, branch=branch)

    def operation(company, branch, revisions, current):
        job = GarageJob.objects.select_for_update().filter(tenant=company, branch=branch, pk=job_id).first()
        if job is None:
            raise NotFound("Job not found.")
        authorize(current, company, branch)
        cost = GarageCustomerCost.objects.select_for_update().filter(job=job, pk=cost_id).first()
        if cost is None:
            raise NotFound("Customer Job cost not found.")
        if GarageCustomerCostCancellation.objects.filter(cost=cost).exists():
            raise DomainConflict("Cancelled customer cost cannot be refunded.", code="GARAGE_COST_CANCELLED")
        if amount <= 0 or when > timezone.now():
            raise ValidationError({"amount": "Refund must be positive and cannot be future-dated."})

        paid = _customer_cost_paid(cost)
        refunded = _customer_cost_refunded(cost)
        applied, excess = split_customer_cost_refund(amount, paid, refunded)
        category = None
        if excess > 0:
            if not excess_income_category_id or not description:
                raise ValidationError({
                    "excess_income_category_id": "The excess needs an Accountant-selected Company Income category and note.",
                    "excess_income_description": "Explain why the excess is Company Income.",
                })
            require_action(current, "accounting.income.create", company=company, branch=branch, resource=job)
            category = AccountingCategory.objects.select_for_update().filter(
                tenant=company, pk=excess_income_category_id,
                kind=AccountingCategory.Kind.INCOME, is_active=True,
            ).first()
            if category is None:
                raise NotFound("Active Company Income category not found.")
        elif excess_income_category_id or description:
            raise ValidationError({
                "excess_income_category_id": "An Income category and note are only accepted when the refund exceeds the remaining paid amount."
            })

        account = AccountingAccount.objects.select_for_update().filter(
            tenant=company, pk=account_id, is_active=True,
        ).first()
        if account is None:
            raise NotFound("Cash/Bank account not found.")

        refund_id = uuid4()
        income_event = None
        if excess > 0:
            income_event = _event_row(
                tenant=company, branch=branch, event_type=AccountingEvent.EventType.INCOME,
                amount=excess, actor=current, revision=revisions[CompanyModuleCode.ACCOUNTING],
                category=category, description=description,
                source_reference=f"GARAGE-COST-REFUND-EXCESS-{refund_id}", effective_at=when,
            )
        event = _event_row(
            tenant=company, branch=branch, event_type=AccountingEvent.EventType.GARAGE_COST_REFUND,
            amount=amount, actor=current, revision=revisions[CompanyModuleCode.ACCOUNTING],
            description=f"Garage customer Job cost refund: {cost.description}"[:500],
            source_reference=f"GARAGE-COST-REFUND-{refund_id}", effective_at=when,
        )
        AccountMovement.objects.create(tenant=company, event=event, account=account, delta=amount)
        refund = GarageCustomerCostRefund.objects.create(
            id=refund_id, cost=cost, event=event, applied_amount=applied, actor=current,
            module_revision=revisions[CompanyModuleCode.GARAGE],
        )
        if income_event is not None:
            AccountingApplication.objects.create(
                tenant=company, source_event=event, target_event=income_event,
                amount=excess, actor=current, module_revision=revisions[CompanyModuleCode.ACCOUNTING],
            )
        if cost.inventory_product_id and applied > 0:
            latest_correction = cost.corrections.order_by("-version", "-id").first()
            effective_cost_amount = (
                latest_correction.amount if latest_correction else cost.amount
            )
            with localcontext() as context:
                context.prec = 80
                total_refunded = Decimal(refunded) + Decimal(applied)
                new_net_paid = Decimal(paid) - total_refunded
            if (
                new_net_paid == Decimal("0.00")
                and total_refunded >= Decimal(effective_cost_amount)
            ):
                from apps.inventory.services import restore_stock_for_reversal

                restore_stock_for_reversal(
                    current,
                    product_id=cost.inventory_product_id,
                    quantity=cost.inventory_quantity,
                    reference=f"GARAGE-COST-REFUND-{refund.pk}"[:200],
                    note=f"Full refund of garage customer cost {cost.pk}",
                    garage_cost=cost,
                )
        record_event(action="garage.customer_cost.refund", actor=current, subject=current,
            company=company, branch=branch, resource=cost,
            metadata={"job_id": str(job.pk), "cost_id": str(cost.pk), "refund_id": str(refund.pk),
                      "accounting_event_id": str(event.pk), "amount": format(amount, ".2f"),
                      "applied_amount": format(applied, ".2f"),
                      "excess_income_event_id": str(income_event.pk) if income_event else None})
        return DomainMutationResult(201, customer_cost_refund_data(refund, income_event=income_event))

    return execute_domain_mutation(
        actor=actor, company_id=company_id, method="POST", path=path, key=key, body=body,
        action="garage.customer_cost.refund", module_codes=(CompanyModuleCode.GARAGE, CompanyModuleCode.ACCOUNTING),
        idempotency_model=VehicleIdempotencyRecord, operation=operation,
        branch_id=preview.branch_id, authorize_replay=authorize,
    )


def correct_customer_cost_payment(*, actor, company_id, job_id, cost_id, payment_id, expected_event_id, outcome, reason, replacement, key, path):
    preview = _preview_scoped_job(
        actor=actor,
        company_id=company_id,
        job_id=job_id,
        action="garage.customer_cost.payment.correct",
        extra_actions=("accounting.event.correct",),
    )
    body = {"expected_event_id": str(expected_event_id), "outcome": outcome, "reason": reason.strip(), "replacement": replacement}

    def authorize(current, company, branch):
        _require_job_action(current, "garage.customer_cost.payment.correct", company, branch)
        require_action(current, "accounting.event.correct", company=company, branch=branch)

    def operation(company, branch, revisions, current):
        job = GarageJob.objects.select_for_update().filter(tenant=company, branch=branch, pk=job_id).first()
        if job is None:
            raise NotFound("Job not found.")
        authorize(current, company, branch)
        cost = GarageCustomerCost.objects.select_for_update().filter(job=job, pk=cost_id).first()
        if cost is None:
            raise NotFound("Customer Job cost not found.")
        settleable, garage_revision = _pre_off_garage_obligation_is_settleable(
            company=company, record=cost, revisions=revisions
        )
        if not settleable:
            raise DomainConflict(
                "A pre-existing Garage cost payment can be corrected only while Accounting is ON and Garage was disabled after the cost was recorded.",
                code="PRE_OFF_OBLIGATION_NOT_ELIGIBLE",
            )
        if GarageCustomerCostCancellation.objects.filter(cost=cost).exists():
            raise DomainConflict("Cancelled customer cost payment cannot be corrected.", code="GARAGE_COST_CANCELLED")
        payment = GarageCustomerCostPayment.objects.select_for_update().select_related("event").filter(cost=cost, pk=payment_id).first()
        if payment is None:
            raise NotFound("Customer Job cost payment not found.")
        previous = payment.corrections.select_related("replacement_event").order_by("-version").first()
        current_event = previous.replacement_event if previous else payment.event
        if current_event is None or current_event.pk != expected_event_id:
            raise DomainConflict("Cost payment changed; reload and retry.", code="GARAGE_COST_PAYMENT_CONFLICT")
        latest_cost = cost.corrections.order_by("-version").first()
        cost_amount = latest_cost.amount if latest_cost else cost.amount
        with localcontext() as context:
            context.prec = 80
            new_paid = Decimal(_customer_cost_paid(cost)) - Decimal(current_event.amount) + Decimal(replacement["amount"] if replacement else "0.00")
            refunded = _customer_cost_refunded(cost)
            new_net_paid = new_paid - Decimal(refunded)
        if new_net_paid < 0:
            raise DomainConflict("Payment correction cannot reduce net payments below already applied refunds.", code="GARAGE_COST_PAYMENT_BELOW_REFUNDS")
        if new_net_paid > cost_amount:
            raise DomainConflict("Corrected payment exceeds the cost amount.", code="GARAGE_COST_PAYMENT_EXCEEDED")
        if cost.inventory_product_id and outcome == "REVERSE_AND_REPLACE" and new_net_paid > 0:
            from apps.inventory.models import StockMovement
            if StockMovement.objects.filter(
                garage_cost=cost,
                movement_type=StockMovement.MovementType.RETURN_IN,
            ).exists():
                raise DomainConflict(
                    "Cannot reinstate payment on a cost whose inventory stock has already been returned.",
                    code="GARAGE_COST_STOCK_RETURNED",
                )
        reversal, movements = _reverse_event(current_event, actor=current, revision=revisions[CompanyModuleCode.ACCOUNTING], reason=reason.strip())
        if len(movements) != 1:
            raise DomainConflict("Cost payment movement is invalid.", code="GARAGE_COST_PAYMENT_MOVEMENT_INVALID")
        replacement_event = None
        if outcome == "REVERSE_AND_REPLACE":
            account = AccountingAccount.objects.select_for_update().filter(tenant=company, pk=replacement["account_id"], is_active=True).first()
            if account is None:
                raise NotFound("Cash/Bank account not found.")
            when = replacement["effective_at"]
            if when > timezone.now():
                from rest_framework.exceptions import ValidationError
                raise ValidationError({"effective_at": "Payment date cannot be in the future."})
            replacement_event = _event_row(tenant=company, branch=branch, event_type=AccountingEvent.EventType.GARAGE_COST_PAYMENT,
                amount=replacement["amount"], actor=current, revision=revisions[CompanyModuleCode.ACCOUNTING], description=current_event.description,
                source_reference=current_event.source_reference, effective_at=when, replaces_event=current_event, correction_reason=reason.strip())
            AccountMovement.objects.create(tenant=company, event=replacement_event, account=account, delta=Decimal(replacement["amount"]).copy_negate())
        correction = GarageCustomerCostPaymentCorrection.objects.create(payment=payment, version=(previous.version + 1 if previous else 1),
            previous_event=current_event, reversal_event=reversal, replacement_event=replacement_event, reason=reason.strip(), actor=current,
            module_revision=garage_revision)
        record_event(action="garage.customer_cost.payment.correct", actor=current, subject=current, company=company, branch=branch, resource=payment,
            reason=reason.strip(), metadata={"job_id": str(job.pk), "expense_id": str(cost.pk), "payment_id": str(payment.pk),
            "correction_id": str(correction.pk), "previous_amount": format(current_event.amount, ".2f"),
            "amount": format(replacement_event.amount if replacement_event else Decimal("0.00"), ".2f")})
        return DomainMutationResult(201, {"id": str(correction.pk), "reversal_event_id": str(reversal.pk), "replacement_event_id": str(replacement_event.pk) if replacement_event else None})

    return execute_domain_mutation(actor=actor, company_id=company_id, method="POST", path=path, key=key, body=body,
        action="garage.customer_cost.payment.correct", module_codes=(CompanyModuleCode.ACCOUNTING,),
        idempotency_model=VehicleIdempotencyRecord, operation=operation, branch_id=preview.branch_id, authorize_replay=authorize)


def record_charge(*, actor, company_id, job_id, amount, expected_version, reason, key, path, reference="", discount_amount=Decimal("0.00"), discount_reason=""):
    preview = _preview_scoped_job(actor=actor, company_id=company_id, job_id=job_id, action="garage.charge.record")
    actor_branch_id = _job_actor_branch_id(actor=actor, company_id=company_id, job=preview)
    reference = reference.strip()
    clean_discount = Decimal(discount_amount or Decimal("0.00"))
    if clean_discount < 0:
        raise ValidationError({"discount_amount": "Discount cannot be negative."})
    clean_discount_reason = (discount_reason or "").strip()
    body = {
        "amount": str(amount),
        "discount_amount": str(clean_discount),
        "discount_reason": clean_discount_reason,
        "expected_version": expected_version,
        "reason": reason,
        "reference": reference,
    }

    def operation(company, branch, revisions, current):
        job = (
            GarageJob.objects.select_for_update()
            .select_related("vehicle", "branch")
            .filter(tenant=company, pk=job_id)
            .first()
        )
        if job is None or not _job_matches_actor_branch(job, branch):
            raise NotFound("Job not found.")
        _require_job_action(current, "garage.charge.record", company, job.branch, job)
        if job.status != GarageJob.Status.OPEN or job.context != GarageJob.Context.EXTERNAL_CUSTOMER:
            raise DomainConflict("An open external customer Job is required.", code="GARAGE_CUSTOMER_JOB_REQUIRED")
        previous = job.customer_charges.order_by("-version").first()
        version = previous.version if previous else 0
        if version != expected_version:
            raise DomainConflict("Charge changed; reload and retry.", code="GARAGE_CHARGE_CONFLICT")
        if previous and not reason.strip():
            raise ValidationError({"reason": "A reason is required for a charge correction."})
        voucher = reference
        if previous is None:
            if not voucher:
                raise ValidationError({"reference": "A charge voucher reference is required."})
            _lock_voucher_scope(company)
            norm_voucher = normalize_voucher_reference(voucher)
            if GarageCustomerCharge.objects.filter(tenant=company, normalized_reference=norm_voucher).exists():
                raise DomainConflict("This charge voucher reference already exists in this Company.", code="GARAGE_VOUCHER_REFERENCE_DUPLICATE")
        elif not voucher:
            # A correction keeps the voucher already attached to the charge.
            voucher = previous.reference
        elif normalize_voucher_reference(voucher) != normalize_voucher_reference(previous.reference):
            _lock_voucher_scope(company)
            norm_voucher = normalize_voucher_reference(voucher)
            if GarageCustomerCharge.objects.filter(tenant=company, normalized_reference=norm_voucher).exclude(job=job).exists():
                raise DomainConflict("This charge voucher reference already exists in this Company.", code="GARAGE_VOUCHER_REFERENCE_DUPLICATE")
        collected = _garage_received(job)
        if amount < collected:
            raise DomainConflict("Charge cannot be less than the amount already collected.", code="GARAGE_CHARGE_BELOW_RECEIPTS")
        charge = GarageCustomerCharge.objects.create(
            tenant=company,
            job=job,
            version=version + 1,
            amount=amount,
            discount_amount=clean_discount,
            discount_reason=clean_discount_reason,
            reason=reason,
            reference=voucher,
            actor=current,
            module_revision=revisions[CompanyModuleCode.GARAGE],
        )
        record_event(
            action="garage.charge.record",
            actor=current,
            subject=current,
            company=company,
            branch=branch,
            resource=job,
            reason=reason,
            metadata={
                "job_id": str(job.pk),
                "amount": format(amount, ".2f"),
                "discount_amount": format(clean_discount, ".2f"),
                "version": version + 1,
                "reference": voucher,
                "previous_amount": format(previous.amount, ".2f") if previous else None,
            },
        )
        return DomainMutationResult(201, charge_data(charge))

    try:
        return execute_domain_mutation(actor=actor, company_id=company_id, method="POST", path=path, key=key, body=body, action="garage.charge.record", module_codes=(CompanyModuleCode.GARAGE,), idempotency_model=VehicleIdempotencyRecord, operation=operation, branch_id=actor_branch_id, authorize_replay=lambda current, company, branch: _require_job_action(current, "garage.charge.record", company, branch))
    except IntegrityError as exc:
        if _constraint_name(exc) == "garage_charge_v1_norm_ref_uq":
            raise DomainConflict("This charge voucher reference already exists in this Company.", code="GARAGE_VOUCHER_REFERENCE_DUPLICATE") from exc
        raise


def receipt_data(receipt):
    corrections = getattr(receipt, "ordered_corrections", None)
    correction = (corrections[0] if corrections else None) if corrections is not None else receipt.corrections.select_related("replacement_event", "previous_event").order_by("-version").first()
    event = correction.replacement_event if correction and correction.replacement_event_id else (None if correction else receipt.event)
    account = _movement_account(event)
    return {
        "id": str(receipt.pk),
        "event_id": str(event.pk) if event else str(correction.previous_event_id),
        "amount": format(event.amount if event else Decimal("0.00"), ".2f"),
        "reference": receipt.reference,
        "effective_at": (event.effective_at if event else correction.previous_event.effective_at).isoformat(),
        "account_id": str(account.pk) if account else None,
        "account_label": account.label if account else "",
        "actor_id": str(receipt.actor_id),
        "is_void": event is None,
    }


def record_receipt(*, actor, company_id, job_id, account_id, amount, reference, key, path, effective_at=None):
    preview = _preview_scoped_job(
        actor=actor,
        company_id=company_id,
        job_id=job_id,
        action="garage.receipt.record",
        extra_actions=("accounting.receipt.create",),
    )
    actor_branch_id = _job_actor_branch_id(actor=actor, company_id=company_id, job=preview)
    reference = reference.strip()
    body = {"account_id": str(account_id), "amount": str(amount), "reference": reference,
            "effective_at": effective_at.isoformat() if effective_at else None}

    def authorize(current, company, branch):
        _require_job_action(current, "garage.receipt.record", company, branch)
        require_action(current, "accounting.receipt.create", company=company, branch=branch)

    def operation(company, branch, revisions, current):
        job = (
            GarageJob.objects.select_for_update()
            .select_related("vehicle", "branch")
            .filter(tenant=company, pk=job_id)
            .first()
        )
        if job is None or not _job_matches_actor_branch(job, branch):
            raise NotFound("Job not found.")
        _require_job_action(current, "garage.receipt.record", company, job.branch, job)
        require_action(current, "accounting.receipt.create", company=company, branch=branch)
        if job.context != GarageJob.Context.EXTERNAL_CUSTOMER:
            raise DomainConflict("An external customer Job is required.", code="GARAGE_CUSTOMER_JOB_REQUIRED")
        charge = job.customer_charges.order_by("-version").first()
        if charge is None:
            raise DomainConflict("Receipt exceeds the current outstanding Job charge.", code="GARAGE_RECEIVABLE_EXCEEDED")
        settleable, garage_revision = _pre_off_garage_obligation_is_settleable(
            company=company, record=charge, revisions=revisions
        )
        if not settleable:
            raise DomainConflict(
                "A pre-existing Garage receivable can be collected only while Accounting is ON and Garage was disabled after the charge was recorded.",
                code="PRE_OFF_OBLIGATION_NOT_ELIGIBLE",
            )
        collected = _garage_received(job)
        with localcontext() as context:
            context.prec = 80
            projected_collected = Decimal(collected) + Decimal(amount)
        if amount <= 0 or projected_collected > charge.amount:
            raise DomainConflict("Receipt exceeds the current outstanding Job charge.", code="GARAGE_RECEIVABLE_EXCEEDED")
        when = effective_at or timezone.now()
        if when > timezone.now():
            raise ValidationError({"effective_at": "Receipt date cannot be in the future."})
        norm_ref = normalize_voucher_reference(reference)
        if GarageCustomerReceipt.objects.filter(tenant=company, normalized_reference=norm_ref).exists():
            raise DomainConflict("This Garage receipt reference already exists in this Company.", code="GARAGE_RECEIPT_REFERENCE_DUPLICATE")
        account = AccountingAccount.objects.select_for_update().filter(tenant=company, pk=account_id, is_active=True).first()
        if account is None:
            raise NotFound("Cash/Bank account not found.")
        event = _event_row(tenant=company, branch=job.branch, event_type=AccountingEvent.EventType.GARAGE_RECEIPT,
            amount=amount, actor=current, revision=revisions[CompanyModuleCode.ACCOUNTING],
            description="Garage customer receipt", source_reference=reference, effective_at=when)
        AccountMovement.objects.create(tenant=company, event=event, account=account, delta=amount)
        receipt = GarageCustomerReceipt.objects.create(tenant=company, job=job, event=event, reference=reference, actor=current, module_revision=garage_revision)
        record_event(action="garage.receipt.record", actor=current, subject=current, company=company, branch=branch, resource=job,
            metadata={"job_id": str(job.pk), "receipt_id": str(receipt.pk), "accounting_event_id": str(event.pk), "amount": format(amount, ".2f")})
        return DomainMutationResult(201, receipt_data(receipt))

    try:
        return execute_domain_mutation(actor=actor, company_id=company_id, method="POST", path=path, key=key, body=body,
            action="garage.receipt.record", module_codes=(CompanyModuleCode.ACCOUNTING,),
            idempotency_model=VehicleIdempotencyRecord, operation=operation, branch_id=actor_branch_id, authorize_replay=authorize)
    except IntegrityError as exc:
        if _constraint_name(exc) in {"garage_receipt_norm_ref_uq", "garage_receipt_reference_uq"}:
            raise DomainConflict("This Garage receipt reference already exists in this Company.", code="GARAGE_RECEIPT_REFERENCE_DUPLICATE") from exc
        raise


def correct_receipt(*, actor, company_id, job_id, receipt_id, expected_event_id, outcome, reason, replacement, key, path):
    preview = _preview_scoped_job(
        actor=actor,
        company_id=company_id,
        job_id=job_id,
        action="garage.receipt.correct",
        extra_actions=("accounting.event.correct",),
    )
    body = {"expected_event_id": str(expected_event_id), "outcome": outcome, "reason": reason.strip(), "replacement": replacement}

    def authorize(current, company, branch):
        _require_job_action(current, "garage.receipt.correct", company, branch)
        require_action(current, "accounting.event.correct", company=company, branch=branch)

    def operation(company, branch, revisions, current):
        job = GarageJob.objects.select_for_update().filter(tenant=company, branch=branch, pk=job_id).first()
        if job is None:
            raise NotFound("Job not found.")
        authorize(current, company, branch)
        receipt = GarageCustomerReceipt.objects.select_for_update().select_related("event").filter(tenant=company, job=job, pk=receipt_id).first()
        if receipt is None:
            raise NotFound("Garage receipt not found.")
        charge = job.customer_charges.order_by("-version").first()
        settleable, garage_revision = _pre_off_garage_obligation_is_settleable(
            company=company, record=charge or receipt, revisions=revisions
        )
        if not settleable:
            raise DomainConflict(
                "A pre-existing Garage receipt can be corrected only while Accounting is ON and Garage was disabled after the receipt was recorded.",
                code="PRE_OFF_OBLIGATION_NOT_ELIGIBLE",
            )
        previous_correction = receipt.corrections.select_related("replacement_event").order_by("-version").first()
        current_event = previous_correction.replacement_event if previous_correction else receipt.event
        if current_event is None or current_event.pk != expected_event_id:
            raise DomainConflict("Garage receipt changed; reload and retry.", code="GARAGE_RECEIPT_CONFLICT")
        with localcontext() as context:
            context.prec = 80
            new_total = Decimal(_garage_received(job)) - Decimal(current_event.amount) + Decimal(replacement["amount"] if replacement else "0.00")
        if charge is None or new_total < 0 or new_total > charge.amount:
            raise DomainConflict("Corrected receipt exceeds the current Job charge.", code="GARAGE_RECEIVABLE_EXCEEDED")
        reversal, old_movements = _reverse_event(current_event, actor=current, revision=revisions[CompanyModuleCode.ACCOUNTING], reason=reason.strip())
        if len(old_movements) != 1:
            raise DomainConflict("Garage receipt movement is invalid.", code="GARAGE_RECEIPT_MOVEMENT_INVALID")
        replacement_event = None
        if outcome == "REVERSE_AND_REPLACE":
            account = AccountingAccount.objects.select_for_update().filter(tenant=company, pk=replacement["account_id"], is_active=True).first()
            if account is None:
                raise NotFound("Cash/Bank account not found.")
            when = replacement["effective_at"]
            if when > timezone.now():
                raise ValidationError({"effective_at": "Receipt date cannot be in the future."})
            replacement_event = _event_row(tenant=company, branch=branch, event_type=AccountingEvent.EventType.GARAGE_RECEIPT,
                amount=replacement["amount"], actor=current, revision=revisions[CompanyModuleCode.ACCOUNTING],
                description=current_event.description, source_reference=current_event.source_reference, effective_at=when,
                replaces_event=current_event, correction_reason=reason.strip())
            AccountMovement.objects.create(tenant=company, event=replacement_event, account=account, delta=replacement["amount"])
        correction = GarageReceiptCorrection.objects.create(receipt=receipt, version=(previous_correction.version + 1 if previous_correction else 1),
            previous_event=current_event, reversal_event=reversal, replacement_event=replacement_event, reason=reason.strip(), actor=current,
            module_revision=garage_revision)
        record_event(action="garage.receipt.correct", actor=current, subject=current, company=company, branch=branch, resource=receipt,
            reason=reason.strip(), metadata={"job_id": str(job.pk), "receipt_id": str(receipt.pk), "correction_id": str(correction.pk),
            "previous_amount": format(current_event.amount, ".2f"), "amount": format(replacement_event.amount if replacement_event else Decimal("0.00"), ".2f")})
        return DomainMutationResult(201, {"id": str(correction.pk), "reversal_event_id": str(reversal.pk), "replacement_event_id": str(replacement_event.pk) if replacement_event else None})

    return execute_domain_mutation(actor=actor, company_id=company_id, method="POST", path=path, key=key, body=body,
        action="garage.receipt.correct", module_codes=(CompanyModuleCode.ACCOUNTING,), idempotency_model=VehicleIdempotencyRecord,
        operation=operation, branch_id=preview.branch_id, authorize_replay=authorize)


def stock_cost_data(link):
    expense = link.expense
    state = _expense_effective_state(expense)
    amount = state["amount"]
    fund_amount = state["investor_fund_amount"]
    running_amount = state["running_capital_amount"]
    investor = state["investor"]
    paid, applied_refunds, _net_paid, payable = _expense_totals(expense)
    product = expense.inventory_product
    is_reversed = _expense_reversal(expense) is not None
    is_stock_returned = _is_expense_stock_returned(expense)
    return {
        "id": str(link.pk),
        "expense_id": str(link.expense_id),
        "amount": format(amount, ".2f"),
        "description": state["description"],
        "investor_id": str(investor.pk) if investor else None,
        "investor_name": investor.name if investor else None,
        "investor_fund_amount": format(fund_amount, ".2f"),
        "running_capital_amount": format(running_amount, ".2f"),
        "paid_amount": format(paid, ".2f"),
        "refunded_amount": format(applied_refunds, ".2f"),
        "payable": format(payable, ".2f"),
        "is_reversed": is_reversed,
        "is_stock_returned": is_stock_returned,
        "inventory_product_id": str(expense.inventory_product_id) if expense.inventory_product_id else None,
        "inventory_product_name": product.name if product else None,
        "inventory_product_unit": product.unit if product else None,
        "inventory_quantity": format(expense.inventory_quantity, ".2f") if expense.inventory_quantity is not None else None,
        "inventory_price_type": expense.inventory_price_type,
        "fitting_charge": format(expense.fitting_charge, ".2f"),
        "created_at": link.created_at.isoformat(),
    }


def link_stock_cost(*, actor, company_id, job_id, expense_id, key, path):
    preview = _preview_scoped_job(
        actor=actor,
        company_id=company_id,
        job_id=job_id,
        action="garage.cost.link",
        extra_actions=("vehicle.expense.create",),
    )
    expense_preview = _preview_scoped_vehicle_expense(
        actor=actor,
        company_id=company_id,
        expense_id=expense_id,
    )
    investor_linked = _expense_effective_state(expense_preview)["investor_id"] is not None
    modules = [CompanyModuleCode.GARAGE, CompanyModuleCode.VEHICLE_MANAGEMENT]
    if investor_linked:
        modules.append(CompanyModuleCode.INVESTMENT)

    def authorize(current, company, branch):
        _require_job_action(current, "garage.cost.link", company, branch)
        expense = VehicleExpense.objects.filter(tenant=company, pk=expense_id, branch=branch).first()
        if expense is None:
            raise NotFound("Vehicle Expense not found.")
        require_action(current, "vehicle.expense.create", company=company, branch=branch, resource=expense)
        if _expense_effective_state(expense)["investor_id"] is not None:
            require_action(current, "vehicle.expense.fund", company=company, branch=branch, resource=expense)

    def operation(company, branch, revisions, current):
        job = GarageJob.objects.select_for_update().filter(tenant=company, pk=job_id, branch=branch).first()
        if job is None:
            raise NotFound("Job not found.")
        _require_job_action(current, "garage.cost.link", company, branch, job)
        expense = (
            VehicleExpense.objects.select_for_update(of=("self",))
            .filter(tenant=company, pk=expense_id)
            .select_related("reversal", "investor", "category", "inventory_product")
            .prefetch_related("corrections", "corrections__investor", "corrections__category", "stock_movements")
            .first()
        )
        if expense is None:
            raise NotFound("Vehicle Expense not found.")
        require_action(current, "vehicle.expense.create", company=company, branch=branch, resource=expense)
        _ensure_expense_not_reversed(expense, action_label="linked to a Garage Job")
        _ensure_expense_inventory_not_returned(expense, action_label="link")
        if (_expense_effective_state(expense)["investor_id"] is not None) != investor_linked:
            raise DomainConflict("Expense funding changed; reload.", code="GARAGE_COST_SOURCE_CHANGED")
        if investor_linked:
            require_action(current, "vehicle.expense.fund", company=company, branch=branch, resource=expense)
        if job.status != GarageJob.Status.OPEN or job.context != GarageJob.Context.STOCK:
            raise DomainConflict("An open Stock Job is required.", code="GARAGE_STOCK_JOB_REQUIRED")
        if not VehiclePurchase.objects.filter(tenant=company, vehicle_id=job.vehicle_id, reversal__isnull=True).exists():
            raise DomainConflict("Only a recorded Stock Vehicle Purchase can have Stock Job costs.", code="GARAGE_STOCK_VEHICLE_PURCHASE_REQUIRED")
        if _stock_job_vehicle_closed(company=company, vehicle=job.vehicle):
            raise DomainConflict("Cannot link a Stock cost after the Vehicle is handed over or its financial result is confirmed.", code="GARAGE_STOCK_JOB_VEHICLE_CLOSED")
        if expense.vehicle_id != job.vehicle_id or expense.branch_id != job.branch_id:
            raise DomainConflict("The expense must belong to this Job's Vehicle and Branch.", code="GARAGE_COST_SCOPE_MISMATCH")
        if GarageStockCostLink.objects.filter(expense=expense).exists():
            raise DomainConflict("The Vehicle Expense is already linked to a Job.", code="GARAGE_COST_ALREADY_LINKED")
        link = GarageStockCostLink.objects.create(job=job, expense=expense, actor=current, module_revision=revisions[CompanyModuleCode.GARAGE])
        record_event(action="garage.cost.link", actor=current, subject=current, company=company, branch=branch, resource=job, metadata={"job_id": str(job.pk), "expense_id": str(expense.pk)})
        return DomainMutationResult(201, stock_cost_data(link))

    return execute_domain_mutation(actor=actor, company_id=company_id, method="POST", path=path, key=key, body={"expense_id": str(expense_id)}, action="garage.cost.link", module_codes=tuple(modules), idempotency_model=VehicleIdempotencyRecord, operation=operation, branch_id=preview.branch_id, authorize_replay=authorize)


def create_stock_cost(*, actor, company_id, job_id, key, path, amount=None, description="",
                      category_id=None, inventory_product_id=None, inventory_quantity=None,
                      inventory_price_type=None, fitting_charge=None,
                      investor_id=None, investor_fund_amount=None,
                      running_capital_amount=None, company_only=False, post_settlement=False,
                      effective_at=None, discount_amount=Decimal("0.00"), discount_reason=""):
    if post_settlement:
        raise ValidationError({"post_settlement": "Post-settlement expenses cannot be created through a Stock Garage Job."})
    investor_linked = (not company_only) and (
        investor_id is not None or (investor_fund_amount is not None and investor_fund_amount > 0)
    )
    extra = ("vehicle.expense.create", "vehicle.expense.fund") if investor_linked else ("vehicle.expense.create",)
    preview = _preview_scoped_job(
        actor=actor,
        company_id=company_id,
        job_id=job_id,
        action="garage.cost.link",
        extra_actions=extra,
    )
    modules = [CompanyModuleCode.GARAGE, CompanyModuleCode.VEHICLE_MANAGEMENT]
    if investor_linked:
        modules.append(CompanyModuleCode.INVESTMENT)
    body = {
        "amount": str(amount) if amount is not None else None,
        "discount_amount": str(discount_amount) if discount_amount is not None else "0.00",
        "discount_reason": (discount_reason or "").strip(),
        "description": description,
        "category_id": str(category_id) if category_id else None,
        "inventory_product_id": str(inventory_product_id) if inventory_product_id else None,
        "inventory_quantity": str(inventory_quantity) if inventory_quantity is not None else None,
        "inventory_price_type": inventory_price_type,
        "fitting_charge": str(fitting_charge) if fitting_charge is not None else None,
        "investor_id": str(investor_id) if investor_id else None,
        "investor_fund_amount": str(investor_fund_amount) if investor_fund_amount is not None else None,
        "running_capital_amount": str(running_capital_amount) if running_capital_amount is not None else None,
        "company_only": bool(company_only),
        "effective_at": effective_at.isoformat() if effective_at else None,
    }

    def authorize(current, company, branch):
        _require_job_action(current, "garage.cost.link", company, branch)
        require_action(current, "vehicle.expense.create", company=company, branch=branch)
        if investor_linked:
            require_action(current, "vehicle.expense.fund", company=company, branch=branch)

    def operation(company, branch, revisions, current):
        job = GarageJob.objects.select_for_update().filter(tenant=company, pk=job_id, branch=branch).first()
        if job is None:
            raise NotFound("Job not found.")
        _require_job_action(current, "garage.cost.link", company, branch, job)
        if job.status != GarageJob.Status.OPEN or job.context != GarageJob.Context.STOCK:
            raise DomainConflict("An open Stock Job is required.", code="GARAGE_STOCK_JOB_REQUIRED")
        vehicle = Vehicle.objects.select_for_update().filter(tenant=company, pk=job.vehicle_id, is_active=True).first()
        if vehicle is None or vehicle.current_branch_id != branch.pk:
            raise DomainConflict("Vehicle has moved; create the cost at its current Branch.", code="GARAGE_VEHICLE_BRANCH_CHANGED")
        if not VehiclePurchase.objects.filter(tenant=company, vehicle=vehicle, reversal__isnull=True).exists():
            raise DomainConflict("Only a recorded Stock Vehicle Purchase can have Stock Job costs.", code="GARAGE_STOCK_VEHICLE_PURCHASE_REQUIRED")
        if _stock_job_vehicle_closed(company=company, vehicle=vehicle):
            raise DomainConflict("Cannot record a Stock cost after the Vehicle is handed over or its financial result is confirmed.", code="GARAGE_STOCK_JOB_VEHICLE_CLOSED")
        result = create_vehicle_expense(
            actor=current, company_id=company.pk, vehicle_id=vehicle.pk,
            key=f"garage-internal-{uuid4()}", path=path + "#vehicle-cost",
            amount=amount, description=description, category_id=category_id,
            discount_amount=discount_amount, discount_reason=discount_reason,
            inventory_product_id=inventory_product_id,
            inventory_quantity=inventory_quantity,
            inventory_price_type=inventory_price_type,
            fitting_charge=fitting_charge,
            investor_id=investor_id, investor_fund_amount=investor_fund_amount,
            running_capital_amount=running_capital_amount, company_only=company_only,
            effective_at=effective_at,
        )
        expense = VehicleExpense.objects.get(tenant=company, pk=result.body["id"])
        link = GarageStockCostLink.objects.create(job=job, expense=expense, actor=current, module_revision=revisions[CompanyModuleCode.GARAGE])
        record_event(action="garage.cost.link", actor=current, subject=current, company=company, branch=branch, resource=job, metadata={"job_id": str(job.pk), "expense_id": str(expense.pk)})
        return DomainMutationResult(201, stock_cost_data(link))

    return execute_domain_mutation(actor=actor, company_id=company_id, method="POST", path=path, key=key, body=body,
        action="garage.cost.link", module_codes=tuple(modules), idempotency_model=VehicleIdempotencyRecord,
        operation=operation, branch_id=preview.branch_id, authorize_replay=authorize)


def add_work(*, actor, company_id, job_id, description, key, path):
    preview = _preview_scoped_job(actor=actor, company_id=company_id, job_id=job_id, action="garage.work.create")
    description = (description or "").strip()
    if not description:
        raise ValidationError({"description": "Work description is required."})
    body = {"description": description}

    def operation(company, branch, revisions, current):
        job = GarageJob.objects.select_for_update().filter(tenant=company, pk=job_id, branch=branch).first()
        if job is None:
            raise NotFound("Job not found.")
        _require_job_action(current, "garage.work.create", company, branch, job)
        if job.status != GarageJob.Status.OPEN:
            raise DomainConflict("Reopen the Job before adding work.", code="GARAGE_JOB_COMPLETED")
        entry = GarageWorkEntry.objects.create(job=job, description=description, actor=current, module_revision=revisions[CompanyModuleCode.GARAGE])
        record_event(action="garage.work.create", actor=current, subject=current, company=company, branch=branch, resource=job, metadata={"job_id": str(job.pk), "description": description})
        return DomainMutationResult(201, work_data(entry))

    return execute_domain_mutation(actor=actor, company_id=company_id, method="POST", path=path, key=key, body=body, action="garage.work.create", module_codes=(CompanyModuleCode.GARAGE,), idempotency_model=VehicleIdempotencyRecord, operation=operation, branch_id=preview.branch_id, authorize_replay=lambda current, company, branch: _require_job_action(current, "garage.work.create", company, branch))


def create_job(*, actor, company_id, branch_id, vehicle_id, context, contact_name, contact_phone, key, path):
    body = {"branch_id": str(branch_id), "vehicle_id": str(vehicle_id), "context": context, "contact_name": contact_name, "contact_phone": contact_phone}
    def operation(company, branch, revisions, current):
        _require_job_action(current, "garage.job.create", company, branch)
        if not branch.is_active:
            raise DomainConflict("Selected Branch is inactive.", code="GARAGE_BRANCH_INACTIVE")
        vehicle = Vehicle.objects.select_for_update().filter(tenant=company, pk=vehicle_id, is_active=True).first()
        if vehicle is None:
            raise NotFound("Vehicle not found.")
        if vehicle.current_branch_id != branch.pk:
            raise DomainConflict("Vehicle Branch changed. Reload and try again.", code="GARAGE_VEHICLE_BRANCH_CHANGED")
        if context == GarageJob.Context.STOCK:
            if not VehiclePurchase.objects.filter(tenant=company, vehicle=vehicle, reversal__isnull=True).exists():
                raise DomainConflict(
                    "Only a recorded Stock Vehicle Purchase can have a Stock Garage Job.",
                    code="GARAGE_STOCK_VEHICLE_PURCHASE_REQUIRED",
                )
            if _stock_job_vehicle_closed(company=company, vehicle=vehicle):
                raise DomainConflict(
                    "Cannot open a Stock Garage Job after the Vehicle is handed over or its financial result is confirmed.",
                    code="GARAGE_STOCK_JOB_VEHICLE_CLOSED",
                )
        if context == GarageJob.Context.EXTERNAL_CUSTOMER:
            if _vehicle_has_active_investor_responsibility(company=company, vehicle=vehicle):
                raise DomainConflict(
                    "Investor responsibility must be resolved before an external customer Job can be created.",
                    code="GARAGE_INVESTOR_RESPONSIBILITY_UNKNOWN",
                )
            has_active_purchase = VehiclePurchase.objects.filter(
                tenant=company, vehicle=vehicle, reversal__isnull=True,
            ).exists()
            active_sale = (
                VehicleSale.objects.filter(tenant=company, vehicle=vehicle, reversal__isnull=True)
                .select_related("handover_record")
                .prefetch_related("corrections")
                .first()
            )
            is_handed_over_sale = bool(
                active_sale is not None and _sale_handover_state(active_sale)["is_handed_over"]
            )
            if has_active_purchase and not is_handed_over_sale:
                raise DomainConflict(
                    "An unsold or unhanded-over Stock Vehicle requires a Stock Garage Job.",
                    code="GARAGE_UNSOLD_STOCK_VEHICLE_REQUIRES_STOCK_JOB",
                )
        if context == GarageJob.Context.EXTERNAL_CUSTOMER and GarageJob.objects.filter(
            tenant=company,
            vehicle=vehicle,
            context=GarageJob.Context.EXTERNAL_CUSTOMER,
            status=GarageJob.Status.OPEN,
        ).exists():
            raise DomainConflict("This Vehicle already has an open customer Job.", code="GARAGE_OPEN_CUSTOMER_JOB_EXISTS")
        job = GarageJob.objects.create(tenant=company, branch=branch, vehicle=vehicle, context=context, contact_name=contact_name, contact_phone=contact_phone, created_by=current, module_revision=revisions[CompanyModuleCode.GARAGE])
        record_event(action="garage.job.create", actor=current, subject=current, company=company, branch=branch, resource=job, metadata={"job_id": str(job.pk), "vehicle_id": str(vehicle.pk)})
        return DomainMutationResult(201, job_data(job))
    return execute_domain_mutation(actor=actor, company_id=company_id, method="POST", path=path, key=key, body=body, action="garage.job.create", module_codes=(CompanyModuleCode.GARAGE,), idempotency_model=VehicleIdempotencyRecord, operation=operation, branch_id=branch_id, require_active_branch=False, authorize_replay=lambda current, company, branch: _require_job_action(current, "garage.job.create", company, branch))


def change_status(*, actor, company_id, job_id, status, expected_version, key, path):
    preview = _preview_scoped_job(actor=actor, company_id=company_id, job_id=job_id, action="garage.job.status")
    actor_branch_id = _job_actor_branch_id(actor=actor, company_id=company_id, job=preview)
    body = {"status": status, "expected_version": expected_version}
    def operation(company, branch, revisions, current):
        job = (
            GarageJob.objects.select_for_update()
            .select_related("vehicle", "branch")
            .filter(tenant=company, pk=job_id)
            .first()
        )
        if job is None or not _job_matches_actor_branch(job, branch):
            raise NotFound("Job not found.")
        _require_job_action(current, "garage.job.status", company, job.branch, job)
        if status == GarageJob.Status.COMPLETED and job.context == GarageJob.Context.EXTERNAL_CUSTOMER:
            latest_charge = job.customer_charges.order_by("-version", "-id").first()
            if latest_charge is None:
                from apps.inventory.models import StockMovement

                returned_cost_qs = StockMovement.objects.filter(
                    garage_cost_id=OuterRef("pk"),
                    movement_type=StockMovement.MovementType.RETURN_IN,
                )
                active_costs_total = (
                    GarageCustomerCost.objects.filter(job=job, cancellation__isnull=True)
                    .filter(~Exists(returned_cost_qs))
                    .aggregate(total=Sum("amount"))["total"]
                    or Decimal("0.00")
                )
                if active_costs_total > 0:
                    raise DomainConflict(
                        "Set the customer Bill Charge and collect full payment before marking this job Completed.",
                        code="GARAGE_JOB_CHARGE_REQUIRED",
                    )
            else:
                due = Decimal(latest_charge.amount) - Decimal(_garage_received(job))
                if due > 0:
                    raise DomainConflict(
                        f"Collect the remaining balance (₹{due:.2f}) before marking this job Completed.",
                        code="GARAGE_JOB_PAYMENT_REQUIRED",
                    )
        if status == GarageJob.Status.OPEN:
            vehicle = Vehicle.objects.select_for_update().filter(
                tenant=company, pk=job.vehicle_id, is_active=True
            ).first()
            if vehicle is None:
                raise NotFound("Vehicle not found.")
            if not job.branch.is_active:
                raise DomainConflict("Cannot reopen a Job on an inactive Branch.", code="GARAGE_BRANCH_INACTIVE")
            if vehicle.current_branch_id != job.branch_id:
                raise DomainConflict(
                    "Cannot reopen a Job after the Vehicle moved to another Branch.",
                    code="GARAGE_VEHICLE_BRANCH_CHANGED",
                )
            if job.context == GarageJob.Context.STOCK:
                if not VehiclePurchase.objects.filter(tenant=company, vehicle=vehicle, reversal__isnull=True).exists():
                    raise DomainConflict(
                        "Only a recorded Stock Vehicle Purchase can have a Stock Garage Job.",
                        code="GARAGE_STOCK_VEHICLE_PURCHASE_REQUIRED",
                    )
                if _stock_job_vehicle_closed(company=company, vehicle=vehicle):
                    raise DomainConflict(
                        "Cannot reopen a Stock Garage Job after the Vehicle is handed over or its financial result is confirmed.",
                        code="GARAGE_STOCK_JOB_VEHICLE_CLOSED",
                    )
            if job.context == GarageJob.Context.EXTERNAL_CUSTOMER:
                if _vehicle_has_active_investor_responsibility(company=company, vehicle=vehicle):
                    raise DomainConflict(
                        "Investor responsibility must be resolved before an external customer Job can be reopened.",
                        code="GARAGE_INVESTOR_RESPONSIBILITY_UNKNOWN",
                    )
                if GarageJob.objects.filter(
                    tenant=company,
                    vehicle_id=job.vehicle_id,
                    context=GarageJob.Context.EXTERNAL_CUSTOMER,
                    status=GarageJob.Status.OPEN,
                ).exclude(pk=job.pk).exists():
                    raise DomainConflict("Another customer Job is already open for this Vehicle.", code="GARAGE_OPEN_CUSTOMER_JOB_EXISTS")
        if job.status_version != expected_version or job.status == status:
            raise DomainConflict("Job status changed; reload and retry.", code="GARAGE_STATUS_CONFLICT")
        previous = job.status
        GarageJobStatusChange.objects.create(job=job, version=job.status_version + 1, from_status=previous, to_status=status, actor=current, module_revision=revisions[CompanyModuleCode.GARAGE])
        job.status = status
        job.status_version += 1
        job.save(update_fields=("status", "status_version", "updated_at"))
        record_event(action="garage.job.status", actor=current, subject=current, company=company, branch=branch, resource=job, metadata={"job_id": str(job.pk), "previous_state": previous, "new_state": status})
        return DomainMutationResult(200, job_data(job))
    return execute_domain_mutation(actor=actor, company_id=company_id, method="POST", path=path, key=key, body=body, action="garage.job.status", module_codes=(CompanyModuleCode.GARAGE,), idempotency_model=VehicleIdempotencyRecord, operation=operation, branch_id=actor_branch_id, require_active_branch=False, authorize_replay=lambda current, company, branch: _require_job_action(current, "garage.job.status", company, branch))


def update_job_contact(*, actor, company_id, job_id, key, path, contact_name=None, contact_phone=None):
    preview = _preview_scoped_job(actor=actor, company_id=company_id, job_id=job_id, action="garage.job.edit")
    actor_branch_id = _job_actor_branch_id(actor=actor, company_id=company_id, job=preview)
    body = {}
    if contact_name is not None:
        body["contact_name"] = contact_name.strip()
    if contact_phone is not None:
        body["contact_phone"] = contact_phone.strip()

    def operation(company, branch, revisions, current):
        job = (
            GarageJob.objects.select_for_update()
            .select_related("vehicle", "vehicle__current_branch", "branch")
            .filter(tenant=company, pk=job_id)
            .first()
        )
        if job is None:
            raise NotFound("Job not found.")
        _require_job_action(current, "garage.job.edit", company, job.branch, job)
        next_name = job.contact_name if contact_name is None else contact_name.strip()
        next_phone = job.contact_phone if contact_phone is None else contact_phone.strip()
        if job.context == GarageJob.Context.EXTERNAL_CUSTOMER and not next_name:
            raise ValidationError({"contact_name": "Customer name is required."})
        prev_name = job.contact_name
        prev_phone = job.contact_phone
        job.contact_name = next_name
        job.contact_phone = next_phone
        job.save(update_fields=("contact_name", "contact_phone", "updated_at"))
        record_event(
            action="garage.job.edit",
            actor=current,
            subject=current,
            company=company,
            branch=branch,
            resource=job,
            metadata={
                "job_id": str(job.pk),
                "previous_contact_name": prev_name,
                "contact_name": next_name,
                "previous_contact_phone": prev_phone,
                "contact_phone": next_phone,
            },
        )
        return DomainMutationResult(200, job_data(job))

    return execute_domain_mutation(
        actor=actor,
        company_id=company_id,
        method="PATCH",
        path=path,
        key=key,
        body=body,
        action="garage.job.edit",
        module_codes=(CompanyModuleCode.GARAGE,),
        idempotency_model=VehicleIdempotencyRecord,
        operation=operation,
        branch_id=actor_branch_id,
        require_active_branch=False,
        authorize_replay=lambda current, company, branch: _require_job_action(current, "garage.job.edit", company, branch),
    )
