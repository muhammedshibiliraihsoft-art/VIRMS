import hashlib
import json

from django.utils import timezone
from rest_framework.exceptions import NotFound

from apps.accounts.audit import record_event
from apps.accounts.policy import require_action
from apps.common.domain_mutations import DomainConflict, DomainMutationResult, execute_domain_mutation
from apps.garage.models import LabourPerson, LabourSalaryCreditApplication, LabourSalaryCreditChoice
from apps.tenants.models import CompanyModuleCode, Tenant
from apps.vehicles.models import VehicleIdempotencyRecord

from .services import _labour_salary_totals_map


def _person(*, actor, company_id, person_id, action):
    company = Tenant.objects.filter(pk=company_id, is_active=True).first()
    if company is None:
        raise NotFound("Company not found.")
    person = LabourPerson.objects.select_related("branch").filter(tenant=company, pk=person_id).first()
    if person is None:
        raise NotFound("Worker not found.")
    require_action(actor, action, company=company, branch=person.branch, resource=person)
    return person


def list_open_credits(*, actor, company_id, person_id):
    person = _person(actor=actor, company_id=company_id, person_id=person_id, action="labour.person.read")
    return LabourSalaryCreditChoice.objects.filter(
        tenant_id=company_id, person=person, choice=LabourSalaryCreditChoice.Choice.OPEN, application__isnull=True,
    ).order_by("-created_at", "-id")


def credit_data(credit):
    return {
        "id": str(credit.pk), "person_id": str(credit.person_id), "amount": format(credit.amount, ".2f"),
        "created_at": credit.created_at.isoformat(),
        "source": "OVERTIME" if credit.overtime_revision_id else "ATTENDANCE",
    }


def _preview(credit, totals):
    values = {
        "credit_id": str(credit.pk), "person_id": str(credit.person_id),
        "amount": format(credit.amount, ".2f"),
        "paid_total": format(totals["paid_total"], ".2f"),
        "earned_total": format(totals["earned_total"], ".2f"),
        "open_credit": format(totals["open_salary_credit"], ".2f"),
        "before_balance": format(totals["balance_due"], ".2f"),
        "after_balance": format(totals["balance_due"] - credit.amount, ".2f"),
    }
    values["token"] = hashlib.sha256(json.dumps(values, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return values


def preview_credit_application(*, actor, company_id, person_id, credit_id):
    person = _person(actor=actor, company_id=company_id, person_id=person_id, action="labour.salary_credit.manage")
    credit = LabourSalaryCreditChoice.objects.filter(
        tenant_id=company_id, person=person, pk=credit_id,
        choice=LabourSalaryCreditChoice.Choice.OPEN, application__isnull=True,
    ).first()
    if credit is None:
        raise NotFound("Open credit not found.")
    return _preview(credit, _labour_salary_totals_map(person_ids=[person.pk])[person.pk])


def apply_open_credit(*, actor, company_id, person_id, credit_id, token, key, path):
    person = _person(actor=actor, company_id=company_id, person_id=person_id, action="labour.salary_credit.manage")

    def authorize(current, company, branch):
        require_action(current, "labour.salary_credit.manage", company=company, branch=branch)

    def operation(company, branch, revisions, current):
        worker = LabourPerson.objects.select_for_update().filter(tenant=company, branch=branch, pk=person_id).first()
        if worker is None:
            raise NotFound("Worker not found.")
        require_action(current, "labour.salary_credit.manage", company=company, branch=branch, resource=worker)
        credit = LabourSalaryCreditChoice.objects.select_for_update().filter(
            tenant=company, person=worker, pk=credit_id, choice=LabourSalaryCreditChoice.Choice.OPEN,
        ).first()
        if credit is None:
            raise NotFound("Open credit not found.")
        if LabourSalaryCreditApplication.objects.filter(credit=credit).exists():
            raise DomainConflict("This credit was already applied.", code="LABOUR_CREDIT_ALREADY_APPLIED")
        totals = _labour_salary_totals_map(person_ids=[worker.pk])[worker.pk]
        preview = _preview(credit, totals)
        if preview["token"] != token:
            raise DomainConflict("Salary changed. Review the credit again.", code="LABOUR_CREDIT_PREVIEW_CHANGED")
        LabourSalaryCreditApplication.objects.create(
            credit=credit, actor=current, module_revision=revisions[CompanyModuleCode.LABOUR],
        )
        record_event(
            action="labour.salary_credit.manage", actor=current, subject=current, company=company, branch=branch,
            resource=worker, metadata={
                "labour_person_id": str(worker.pk), "salary_credit_id": str(credit.pk),
                "salary_credit_choice": "NEXT_SALARY", "salary_credit_amount": format(credit.amount, ".2f"),
            },
        )
        after = _labour_salary_totals_map(person_ids=[worker.pk])[worker.pk]
        return DomainMutationResult(200, {
            "credit_id": str(credit.pk), "person_id": str(worker.pk),
            "applied_amount": format(credit.amount, ".2f"),
            "balance_due": format(after["balance_due"], ".2f"),
            "open_salary_credit": format(after["open_salary_credit"], ".2f"),
            "applied_at": timezone.now().isoformat(),
        })

    return execute_domain_mutation(
        actor=actor, company_id=company_id, method="POST", path=path, key=key,
        body={"token": token}, action="labour.salary_credit.manage",
        module_codes=(CompanyModuleCode.LABOUR,), idempotency_model=VehicleIdempotencyRecord,
        operation=operation, branch_id=person.branch_id, authorize_replay=authorize,
    )
