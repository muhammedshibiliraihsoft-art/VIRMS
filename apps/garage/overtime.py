from decimal import Decimal, ROUND_HALF_UP, localcontext

from django.db.models import Max
from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError

from apps.accounts.audit import record_event
from apps.accounts.policy import require_action
from apps.common.domain_mutations import DomainConflict, DomainMutationResult, execute_domain_mutation
from apps.garage.models import LabourAttendance, LabourOvertime, LabourOvertimeRate, LabourOvertimeRevision, LabourPerson, LabourSalaryCreditChoice
from apps.tenants.models import CompanyModuleCode, Tenant
from apps.vehicles.models import VehicleIdempotencyRecord

from .services import BUSINESS_TIME_ZONE, _labour_salary_totals_map
from .salary_credit import overtime_credit_preview


def _person_for_action(*, actor, company_id, person_id, action):
    company = Tenant.objects.filter(pk=company_id, is_active=True).first()
    if company is None:
        raise NotFound("Company not found.")
    person = LabourPerson.objects.select_related("branch").filter(tenant=company, pk=person_id).first()
    if person is None:
        raise NotFound("Worker not found.")
    require_action(actor, action, company=company, branch=person.branch, resource=person)
    return person


def rate_data(person, on_date):
    rate = person.overtime_rates.filter(effective_on__lte=on_date).order_by("-effective_on", "-version").first()
    latest_version = person.overtime_rates.aggregate(value=Max("version"))["value"] or 0
    return {
        "person_id": str(person.pk), "date": on_date.isoformat(),
        "hourly_rate": format(rate.hourly_rate, ".2f") if rate else None,
        "effective_on": rate.effective_on.isoformat() if rate else None,
        "version": latest_version,
    }


def get_rate(*, actor, company_id, person_id, on_date):
    person = _person_for_action(actor=actor, company_id=company_id, person_id=person_id, action="labour.person.read")
    return rate_data(person, on_date)


def set_rate(*, actor, company_id, person_id, effective_on, hourly_rate, expected_version, key, path):
    preview = _person_for_action(actor=actor, company_id=company_id, person_id=person_id, action="labour.overtime.rate")
    body = {"effective_on": effective_on.isoformat(), "hourly_rate": format(hourly_rate, ".2f"), "expected_version": expected_version}

    def authorize(current, company, branch):
        require_action(current, "labour.overtime.rate", company=company, branch=branch)

    def operation(company, branch, revisions, current):
        person = LabourPerson.objects.select_for_update().filter(tenant=company, branch=branch, pk=person_id).first()
        if person is None:
            raise NotFound("Worker not found.")
        require_action(current, "labour.overtime.rate", company=company, branch=branch, resource=person)
        if not person.is_active:
            raise DomainConflict("This worker is inactive.", code="LABOUR_PERSON_INACTIVE")
        last_version = person.overtime_rates.aggregate(value=Max("version"))["value"] or 0
        if last_version != expected_version:
            raise DomainConflict("The overtime rate changed. Reload and try again.", code="LABOUR_OT_RATE_CONFLICT")
        LabourOvertimeRate.objects.create(
            person=person, version=last_version + 1, effective_on=effective_on, hourly_rate=hourly_rate,
            actor=current, module_revision=revisions[CompanyModuleCode.LABOUR],
        )
        record_event(action="labour.overtime.rate", actor=current, subject=current, company=company, branch=branch,
                     resource=person, metadata={"labour_person_id": str(person.pk), "effective_on": effective_on.isoformat(), "overtime_rate": format(hourly_rate, ".2f")})
        return DomainMutationResult(200, rate_data(person, effective_on))

    return execute_domain_mutation(
        actor=actor, company_id=company_id, method="POST", path=path, key=key, body=body,
        action="labour.overtime.rate", module_codes=(CompanyModuleCode.LABOUR,),
        idempotency_model=VehicleIdempotencyRecord, operation=operation, branch_id=preview.branch_id,
        authorize_replay=authorize,
    )


def overtime_data(entry):
    return {
        "id": str(entry.pk), "person_id": str(entry.person_id), "branch_id": str(entry.branch_id),
        "work_date": entry.work_date.isoformat(), "hours": format(entry.hours, ".2f"),
        "hourly_rate": format(entry.hourly_rate, ".2f"), "earned_amount": format(entry.earned_amount, ".2f"),
        "version": entry.version, "is_void": entry.is_void, "updated_at": entry.updated_at.isoformat(),
    }


def list_overtime(*, actor, company_id, person_id, work_date=None):
    person = _person_for_action(actor=actor, company_id=company_id, person_id=person_id, action="labour.person.read")
    rows = LabourOvertime.objects.filter(tenant_id=company_id, person=person)
    if work_date:
        rows = rows.filter(work_date=work_date)
    return rows.order_by("-work_date", "-created_at", "-id")


def _earned_amount(hours, hourly_rate):
    with localcontext() as context:
        context.prec = 40
        earned = (hours * hourly_rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if earned > Decimal("999999999999.99"):
        raise ValidationError({"hourly_rate": "The overtime amount is too large."})
    return earned


def preview_overtime_credit(*, actor, company_id, person_id, overtime_id, work_date, hours, hourly_rate, expected_version, is_void):
    person = _person_for_action(actor=actor, company_id=company_id, person_id=person_id, action="labour.overtime.manage")
    entry = LabourOvertime.objects.filter(tenant_id=company_id, person=person, pk=overtime_id).first()
    if entry is None:
        raise NotFound("Overtime entry not found.")
    if entry.work_date != work_date:
        raise ValidationError({"work_date": "The date of an overtime entry cannot be changed."})
    if entry.version != expected_version:
        raise DomainConflict("Overtime changed. Reload and try again.", code="LABOUR_OT_CONFLICT")
    amount = Decimal("0.00") if is_void else _earned_amount(hours, hourly_rate)
    totals = _labour_salary_totals_map(person_ids=[person.pk])[person.pk]
    return overtime_credit_preview(entry=entry, totals=totals, replacement_amount=amount,
                                   hours=hours, hourly_rate=hourly_rate, is_void=is_void)


def save_overtime(*, actor, company_id, person_id, overtime_id, work_date, hours, hourly_rate, expected_version, is_void, reason, credit_choice=None, credit_preview_token=None, key, path):
    preview = _person_for_action(actor=actor, company_id=company_id, person_id=person_id, action="labour.overtime.manage")
    if work_date > timezone.localdate(timezone=BUSINESS_TIME_ZONE):
        raise ValidationError({"work_date": "Work date cannot be in the future."})
    earned = _earned_amount(hours, hourly_rate)
    body = {
        "work_date": work_date.isoformat(), "hours": format(hours, ".2f"), "hourly_rate": format(hourly_rate, ".2f"),
        "expected_version": expected_version, "is_void": is_void, "reason": reason.strip(),
    }
    if credit_choice is not None:
        body["credit_choice"] = credit_choice
    if credit_preview_token is not None:
        body["credit_preview_token"] = credit_preview_token

    def authorize(current, company, branch):
        require_action(current, "labour.overtime.manage", company=company, branch=branch)

    def operation(company, branch, revisions, current):
        person = LabourPerson.objects.select_for_update().filter(tenant=company, branch=branch, pk=person_id).first()
        if person is None:
            raise NotFound("Worker not found.")
        require_action(current, "labour.overtime.manage", company=company, branch=branch, resource=person)
        if not person.is_active:
            raise DomainConflict("This worker is inactive.", code="LABOUR_PERSON_INACTIVE")
        attendance = LabourAttendance.objects.select_for_update().filter(
            tenant=company, person=person, attendance_date=work_date,
            status__in=(LabourAttendance.Status.PRESENT, LabourAttendance.Status.HALF_DAY),
        ).first()
        if attendance is None:
            raise ValidationError({"work_date": "Mark attendance before adding overtime."})
        entry = None
        credit_amount = Decimal("0.00")
        if overtime_id:
            entry = LabourOvertime.objects.select_for_update().filter(tenant=company, person=person, pk=overtime_id).first()
            if entry is None:
                raise NotFound("Overtime entry not found.")
            if entry.work_date != work_date:
                raise ValidationError({"work_date": "The date of an overtime entry cannot be changed."})
            if entry.version != expected_version:
                raise DomainConflict("Overtime changed. Reload and try again.", code="LABOUR_OT_CONFLICT")
            totals = _labour_salary_totals_map(person_ids=[person.pk])[person.pk]
            previous = Decimal("0.00") if entry.is_void else entry.earned_amount
            replacement = Decimal("0.00") if is_void else earned
            projection = overtime_credit_preview(
                entry=entry, totals=totals, replacement_amount=replacement, hours=hours, hourly_rate=hourly_rate, is_void=is_void,
            )
            credit_amount = Decimal(projection["additional_credit"])
            if totals["paid_total"] > 0 and projection["token"] != credit_preview_token:
                raise DomainConflict("Review the previous payments before saving.", code="LABOUR_OT_CREDIT_REVIEW")
            if credit_amount > 0:
                if credit_choice not in LabourSalaryCreditChoice.Choice.values:
                    raise ValidationError({"credit_choice": "Choose how to handle the extra payment."})
                require_action(current, "labour.salary_credit.manage", company=company, branch=branch, resource=person)
            elif credit_choice is not None:
                raise ValidationError({"credit_choice": "There is no new extra payment to choose."})
            entry.hours = hours
            entry.hourly_rate = hourly_rate
            entry.earned_amount = earned
            entry.is_void = is_void
            entry.version += 1
            entry.updated_by = current
            entry.save(update_fields=("hours", "hourly_rate", "earned_amount", "is_void", "version", "updated_by", "updated_at"))
        else:
            if expected_version != 0 or is_void:
                raise ValidationError({"expected_version": "A new overtime entry must start at version zero."})
            if credit_choice is not None or credit_preview_token is not None:
                raise ValidationError({"credit_choice": "Salary credit applies only to a correction."})
            entry = LabourOvertime.objects.create(
                tenant=company, branch=branch, person=person, work_date=work_date, hours=hours,
                hourly_rate=hourly_rate, earned_amount=earned, created_by=current, updated_by=current,
                module_revision=revisions[CompanyModuleCode.LABOUR],
            )
        overtime_revision = LabourOvertimeRevision.objects.create(
            overtime=entry, version=entry.version, hours=entry.hours, hourly_rate=entry.hourly_rate,
            earned_amount=entry.earned_amount, is_void=entry.is_void, reason=reason.strip(),
            actor=current, module_revision=revisions[CompanyModuleCode.LABOUR],
        )
        if credit_amount > 0:
            LabourSalaryCreditChoice.objects.create(
                tenant=company, branch=branch, person=person, overtime_revision=overtime_revision,
                choice=credit_choice, amount=credit_amount, actor=current, module_revision=revisions[CompanyModuleCode.LABOUR],
            )
            record_event(
                action="labour.salary_credit.manage", actor=current, subject=current, company=company, branch=branch,
                resource=person, metadata={"labour_person_id": str(person.pk), "overtime_id": str(entry.pk),
                    "salary_credit_choice": credit_choice, "salary_credit_amount": format(credit_amount, ".2f")},
            )
        record_event(action="labour.overtime.manage", actor=current, subject=current, company=company, branch=branch,
                     resource=person, metadata={"labour_person_id": str(person.pk), "overtime_id": str(entry.pk),
                     "work_date": work_date.isoformat(), "overtime_hours": format(hours, ".2f"),
                     "overtime_rate": format(hourly_rate, ".2f"), "earned_amount": format(earned, ".2f")})
        return DomainMutationResult(200 if overtime_id else 201, overtime_data(entry))

    return execute_domain_mutation(
        actor=actor, company_id=company_id, method="POST", path=path, key=key, body=body,
        action="labour.overtime.manage", module_codes=(CompanyModuleCode.LABOUR,),
        idempotency_model=VehicleIdempotencyRecord, operation=operation, branch_id=preview.branch_id,
        authorize_replay=authorize,
    )
