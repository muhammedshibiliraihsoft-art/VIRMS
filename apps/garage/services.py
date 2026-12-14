from django.core.exceptions import ObjectDoesNotExist, PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Case, Count, DecimalField, Exists, ExpressionWrapper, F, OuterRef, Prefetch, Q, Subquery, Sum, Value, When
from django.db.models.functions import Coalesce
from django.utils import timezone
from decimal import Decimal, ROUND_HALF_UP, localcontext
from rest_framework.exceptions import NotFound, ValidationError
from uuid import uuid4

from apps.accounts.audit import record_event
from apps.accounts.policy import require_action
from apps.common.business_scope import business_scope
from apps.common.domain_mutations import DomainConflict, DomainMutationResult, execute_domain_mutation
from apps.garage.models import GarageCustomerCharge, GarageCustomerCost, GarageCustomerCostCancellation, GarageCustomerCostCorrection, GarageCustomerCostPayment, GarageCustomerCostPaymentCorrection, GarageCustomerCostRefund, GarageCustomerReceipt, GarageReceiptCorrection, GarageJob, GarageJobStatusChange, GarageStockCostLink, GarageWorkEntry, LabourPayment, LabourPaymentCorrection, LabourPerson, LabourStatusChange, normalize_voucher_reference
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
    rows = GarageJob.objects.filter(tenant=company, pk=job_id)
    if not scope.is_company_accountant:
        rows = rows.filter(branch_id__in=scope.allowed_branch_ids)
    job = rows.first()
    if job is None:
        raise NotFound("Job not found.")
    return job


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
    current = require_action(actor, action, company=company, branch=branch, resource=resource)
    scope = business_scope(actor=current, company=company)
    if scope.is_company_accountant:
        return
    if not BranchAssignment.objects.filter(
        membership__user=current, membership__tenant=company, branch=branch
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
            charge_version = job.annotated_charge_version or 0
            received = job.annotated_received or Decimal("0.00")
        else:
            charge = job.customer_charges.order_by("-version").first()
            charge_amount = charge.amount if charge else None
            charge_version = charge.version if charge else 0
            received = _garage_received(job)
        with localcontext() as context:
            context.prec = 80
            outstanding = (
                Decimal(charge_amount) - Decimal(received)
                if charge_amount is not None
                else None
            )
        data.update(
            {
                "customer_charge": format(charge_amount, ".2f") if charge_amount is not None else None,
                "charge_version": charge_version,
                "received": format(received, ".2f"),
                "outstanding": format(outstanding, ".2f") if outstanding is not None else None,
            }
        )
    else:
        data.update(
            {
                "customer_charge": None,
                "charge_version": 0,
                "received": None,
                "outstanding": None,
            }
        )
    return data


def labour_person_data(person):
    return {"id": str(person.pk), "branch_id": str(person.branch_id), "branch_name": person.branch.name, "name": person.name, "phone": person.phone,
            "is_active": person.is_active, "status_version": person.status_version, "created_at": person.created_at.isoformat(), "updated_at": person.updated_at.isoformat()}


def list_labour_people(*, actor, company_id):
    company = Tenant.objects.filter(pk=company_id, is_active=True).first()
    if company is None:
        raise NotFound("Company not found.")
    current = require_action(actor, "labour.person.read", company=company)
    scope = business_scope(actor=current, company=company)
    rows = LabourPerson.objects.filter(tenant=company).select_related("branch")
    if not scope.is_company_reader:
        rows = rows.filter(branch_id__in=scope.allowed_branch_ids)
    return rows.order_by("-created_at", "-id")


def create_labour_person(*, actor, company_id, branch_id, name, phone, key, path):
    body = {"branch_id": str(branch_id), "name": name, "phone": phone}
    def operation(company, branch, revisions, current):
        _require_job_action(current, "labour.person.create", company, branch)
        if not branch.is_active:
            raise DomainConflict("Selected Branch is inactive.", code="GARAGE_BRANCH_INACTIVE")
        person = LabourPerson.objects.create(tenant=company, branch=branch, name=name.strip(), phone=phone.strip(), created_by=current, module_revision=revisions[CompanyModuleCode.LABOUR])
        record_event(action="labour.person.create", actor=current, subject=current, company=company, branch=branch, resource=person, metadata={"labour_person_id": str(person.pk)})
        return DomainMutationResult(201, labour_person_data(person))
    return execute_domain_mutation(actor=actor, company_id=company_id, method="POST", path=path, key=key, body=body,
        action="labour.person.create", module_codes=(CompanyModuleCode.LABOUR,), idempotency_model=VehicleIdempotencyRecord,
        operation=operation, branch_id=branch_id, require_active_branch=False, authorize_replay=lambda current, company, branch: _require_job_action(current, "labour.person.create", company, branch))


def update_labour_person(*, actor, company_id, person_id, name, expected_updated_at, key, path, phone=None):
    preview = _preview_scoped_labour_person(actor=actor, company_id=company_id, person_id=person_id, action="labour.person.update")
    clean_phone = None if phone is None else phone.strip()
    body = {"name": name.strip(), "phone": clean_phone, "expected_updated_at": expected_updated_at.isoformat()}

    def operation(company, branch, revisions, current):
        person = LabourPerson.objects.select_for_update().filter(tenant=company, branch=branch, pk=person_id).first()
        if person is None:
            raise NotFound("Labour person not found.")
        _require_job_action(current, "labour.person.update", company, branch, person)
        if person.updated_at != expected_updated_at:
            raise DomainConflict("Labour details changed; reload and retry.", code="LABOUR_DETAILS_CONFLICT")
        old_name = person.name
        new_phone = person.phone if clean_phone is None else clean_phone
        phone_changed = person.phone != new_phone
        person.name = body["name"]
        person.phone = new_phone
        person.save(update_fields=("name", "phone", "updated_at"))
        record_event(action="labour.person.update", actor=current, subject=current, company=company, branch=branch, resource=person,
                     metadata={"labour_person_id": str(person.pk), "old_name": old_name, "new_name": person.name, "phone_changed": phone_changed})
        return DomainMutationResult(200, labour_person_data(person))

    return execute_domain_mutation(actor=actor, company_id=company_id, method="PATCH", path=path, key=key, body=body,
        action="labour.person.update", module_codes=(CompanyModuleCode.LABOUR,), idempotency_model=VehicleIdempotencyRecord,
        operation=operation, branch_id=preview.branch_id, authorize_replay=lambda current, company, branch: _require_job_action(current, "labour.person.update", company, branch))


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


def job_print_data(job):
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
    return data


def list_jobs(*, actor, company_id, branch_id=None, context=None, status=None, search=""):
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
    rows = GarageJob.objects.filter(tenant=company).select_related("branch", "vehicle").annotate(
        annotated_charge_amount=Subquery(latest_charge_amount, output_field=money),
        annotated_charge_version=Coalesce(Subquery(latest_charge_version), Value(0)),
        annotated_received=ExpressionWrapper(
            Coalesce(Subquery(receipts_original, output_field=money), zero, output_field=money)
            + Coalesce(Subquery(receipts_adjustments, output_field=money), zero, output_field=money),
            output_field=money,
        ),
    )
    if not scope.is_company_reader:
        rows = rows.filter(branch_id__in=scope.allowed_branch_ids)
    if branch_id is not None:
        from uuid import UUID
        branch_uuid = UUID(str(branch_id))
        branch_exists = Branch.objects.filter(pk=branch_uuid, tenant=company).exists()
        allowed_strs = {str(item) for item in scope.allowed_branch_ids}
        if not branch_exists or (not scope.is_company_reader and str(branch_uuid) not in allowed_strs):
            raise NotFound("Branch not found.")
        rows = rows.filter(branch_id=branch_uuid)
    if context is not None:
        rows = rows.filter(context=context)
    if status is not None:
        rows = rows.filter(status=status)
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
    return {"id": str(charge.pk), "version": charge.version, "amount": format(charge.amount, ".2f"), "reason": charge.reason, "reference": charge.reference, "actor_id": str(charge.actor_id), "created_at": charge.created_at.isoformat()}


def _customer_cost_inventory_pricing(cost):
    if not cost.inventory_product_id:
        return None, None
    from apps.inventory.models import StockMovement

    cache = getattr(cost, "_prefetched_objects_cache", {})
    if "stock_movements" in cache:
        out_movement = next(
            (row for row in cache["stock_movements"] if row.movement_type == StockMovement.MovementType.GARAGE_OUT),
            None,
        )
    else:
        out_movement = cost.stock_movements.filter(
            movement_type=StockMovement.MovementType.GARAGE_OUT,
        ).order_by("created_at", "id").first()
    product = cost.inventory_product
    retail_unit = (
        out_movement.unit_retail_price
        if out_movement is not None
        else (product.retail_price if product is not None else None)
    )
    purchase_unit = (
        out_movement.unit_purchase_price
        if out_movement is not None
        else (
            cost.inventory_unit_price
            if cost.inventory_price_type == "PURCHASE" and cost.inventory_unit_price is not None
            else (product.purchase_price if product is not None else None)
        )
    )
    return retail_unit, purchase_unit


def customer_cost_data(cost):
    correction = max(cost.corrections.all(), key=lambda row: row.version, default=None)
    raw_amount = correction.amount if correction else cost.amount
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
    retail_unit, purchase_unit = _customer_cost_inventory_pricing(cost)
    qty = cost.inventory_quantity
    fitting = Decimal(cost.fitting_charge or 0)
    with localcontext() as context:
        context.prec = 80
        retail_total = (
            ((Decimal(qty) * Decimal(retail_unit)) + fitting).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if retail_unit is not None and qty is not None
            else None
        )
        purchase_total = (
            ((Decimal(qty) * Decimal(purchase_unit)) + fitting).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            if purchase_unit is not None and qty is not None
            else None
        )
    return {"id": str(cost.pk), "description": effective_description, "reference": cost.reference,
            "category_id": str(cost_category.pk) if cost_category else None,
            "category_name": cost_category.label if cost_category else None,
            "amount": format(effective_amount, ".2f"),
            "original_amount": format(raw_amount, ".2f"),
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
            "paid": format(paid, ".2f"), "refunded": format(refunded, ".2f"),
            "payable": format(payable, ".2f"),
            "version": correction.version if correction else 0, "actor_id": str(cost.actor_id), "created_at": cost.created_at.isoformat()}


def _create_single_customer_cost_in_tx(
    *, company, branch, job, revisions, current,
    description=None, category_id=None, amount=None, reference="",
    inventory_product_id=None, inventory_quantity=None,
    inventory_price_type=None, fitting_charge=Decimal("0.00"),
):
    from apps.inventory.models import StockMovement
    from apps.inventory.services import consume_stock_for_expense, lock_and_quote_stock

    reference = (reference or "").strip()
    if not reference:
        raise ValidationError({"reference": "A cost voucher reference is required."})
    has_inventory = inventory_product_id is not None
    inv_fitting_input = Decimal(fitting_charge) if fitting_charge is not None else Decimal("0.00")
    inv_qty_input = Decimal(inventory_quantity) if inventory_quantity is not None else None
    inv_price_type_input = (inventory_price_type or "PURCHASE") if has_inventory else None

    inv_product = None
    inv_qty = None
    inv_price_type = None
    inv_unit_price = None
    inv_fitting = Decimal("0.00")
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
            branch,
            quantity=inv_qty_input,
            price_type=inv_price_type_input,
            fitting_charge=inv_fitting_input,
        )
    else:
        effective_amount = amount
    if effective_amount is None or Decimal(effective_amount) <= 0:
        raise ValidationError({"amount": "Customer cost amount must be positive."})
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
            branch,
            quantity=inv_qty,
            price_type=inv_price_type,
            fitting_charge=inv_fitting,
            movement_type=StockMovement.MovementType.GARAGE_OUT,
            reference=reference,
            note=description or "",
            garage_cost=cost,
        )
    metadata = {"job_id": str(job.pk), "expense_id": str(cost.pk), "amount": format(effective_amount, ".2f"), "reference": reference}
    record_event(action="garage.customer_cost.create", actor=current, subject=current, company=company, branch=branch, resource=job, reason="", metadata=metadata)
    return customer_cost_data(cost)


_GARAGE_UNSET = object()


def write_customer_cost(*, actor, company_id, job_id, amount=None, key, path, description=_GARAGE_UNSET, category_id=_GARAGE_UNSET, cost_id=None, expected_version=None, reason="", reference="", inventory_product_id=None, inventory_quantity=None, inventory_price_type=None, fitting_charge=Decimal("0.00")):
    from apps.inventory.models import StockMovement

    action = "garage.customer_cost.correct" if cost_id else "garage.customer_cost.create"
    preview = _preview_scoped_job(actor=actor, company_id=company_id, job_id=job_id, action=action)
    reference = reference.strip()
    has_inventory = (not cost_id) and (inventory_product_id is not None)
    inv_fitting_input = Decimal(fitting_charge) if fitting_charge is not None else Decimal("0.00")
    inv_qty_input = Decimal(inventory_quantity) if inventory_quantity is not None else None
    inv_price_type_input = (inventory_price_type or "PURCHASE") if has_inventory else None
    body = {"amount": str(amount) if amount is not None else None,
            "description": None if description is _GARAGE_UNSET else description,
            "category_id": (str(category_id) if category_id else None) if category_id is not _GARAGE_UNSET else None,
            "cost_id": str(cost_id) if cost_id else None,
            "expected_version": expected_version, "reason": reason, "reference": reference,
            "inventory_product_id": str(inventory_product_id) if inventory_product_id else None,
            "inventory_quantity": str(inv_qty_input) if inv_qty_input is not None else None,
            "inventory_price_type": inv_price_type_input,
            "fitting_charge": str(inv_fitting_input)}

    def operation(company, branch, revisions, current):
        job = GarageJob.objects.select_for_update().filter(tenant=company, pk=job_id, branch=branch).first()
        if job is None:
            raise NotFound("Job not found.")
        _require_job_action(current, action, company, branch, job)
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
                with localcontext() as context:
                    context.prec = 80
                    quoted_total = (
                        (Decimal(cost.inventory_quantity) * Decimal(cost.inventory_unit_price))
                        + Decimal(cost.fitting_charge)
                    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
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
            GarageCustomerCostCorrection.objects.create(
                cost=cost,
                version=version + 1,
                amount=next_amount,
                description=next_description,
                category=next_category,
                category_cleared=next_category_cleared,
                reason=reason,
                actor=current,
                module_revision=revisions[CompanyModuleCode.GARAGE],
            )
            cost = GarageCustomerCost.objects.select_related("inventory_product", "category", "cancellation").prefetch_related("corrections", "corrections__category", "stock_movements").get(pk=cost.pk)
            metadata = {"job_id": str(job.pk), "expense_id": str(cost.pk), "amount": format(next_amount, ".2f"), "previous_amount": format(old_amount, ".2f")}
            record_event(action=action, actor=current, subject=current, company=company, branch=branch, resource=job, reason=reason, metadata=metadata)
            return DomainMutationResult(201, customer_cost_data(cost))

        _lock_voucher_scope(company)
        created = _create_single_customer_cost_in_tx(
            company=company,
            branch=branch,
            job=job,
            revisions=revisions,
            current=current,
            description="" if description is _GARAGE_UNSET else description,
            category_id=None if category_id is _GARAGE_UNSET else category_id,
            amount=amount,
            reference=reference,
            inventory_product_id=inventory_product_id,
            inventory_quantity=inventory_quantity,
            inventory_price_type=inventory_price_type,
            fitting_charge=fitting_charge,
        )
        return DomainMutationResult(201, created)

    try:
        return execute_domain_mutation(actor=actor, company_id=company_id, method="POST", path=path, key=key, body=body,
            action=action, module_codes=(CompanyModuleCode.GARAGE,), idempotency_model=VehicleIdempotencyRecord,
            operation=operation, branch_id=preview.branch_id, authorize_replay=lambda current, company, branch: _require_job_action(current, action, company, branch))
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
        }
        for row in items
    ]
    body = {"job_id": str(job_id), "items": serialized_items}

    def operation(company, branch, revisions, current):
        job = GarageJob.objects.select_for_update().filter(tenant=company, pk=job_id, branch=branch).first()
        if job is None:
            raise NotFound("Job not found.")
        _require_job_action(current, action, company, branch, job)
        if job.status != GarageJob.Status.OPEN or job.context != GarageJob.Context.EXTERNAL_CUSTOMER:
            raise DomainConflict("An open external customer Job is required.", code="GARAGE_CUSTOMER_JOB_REQUIRED")
        _lock_voucher_scope(company)
        created = []
        for row in items:
            ref = (row.get("reference") or "").strip() or f"GC-{uuid4().hex[:10].upper()}"
            created.append(
                _create_single_customer_cost_in_tx(
                    company=company,
                    branch=branch,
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
            branch_id=preview.branch_id,
            authorize_replay=lambda current, company, branch: _require_job_action(current, action, company, branch),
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


def record_charge(*, actor, company_id, job_id, amount, expected_version, reason, key, path, reference=""):
    preview = _preview_scoped_job(actor=actor, company_id=company_id, job_id=job_id, action="garage.charge.record")
    reference = reference.strip()
    body = {"amount": str(amount), "expected_version": expected_version, "reason": reason, "reference": reference}

    def operation(company, branch, revisions, current):
        job = GarageJob.objects.select_for_update().filter(tenant=company, pk=job_id, branch=branch).first()
        if job is None:
            raise NotFound("Job not found.")
        _require_job_action(current, "garage.charge.record", company, branch, job)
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
        charge = GarageCustomerCharge.objects.create(tenant=company, job=job, version=version + 1, amount=amount, reason=reason, reference=voucher, actor=current, module_revision=revisions[CompanyModuleCode.GARAGE])
        record_event(action="garage.charge.record", actor=current, subject=current, company=company, branch=branch, resource=job, reason=reason, metadata={"job_id": str(job.pk), "amount": format(amount, ".2f"), "version": version + 1, "reference": voucher, "previous_amount": format(previous.amount, ".2f") if previous else None})
        return DomainMutationResult(201, charge_data(charge))

    try:
        return execute_domain_mutation(actor=actor, company_id=company_id, method="POST", path=path, key=key, body=body, action="garage.charge.record", module_codes=(CompanyModuleCode.GARAGE,), idempotency_model=VehicleIdempotencyRecord, operation=operation, branch_id=preview.branch_id, authorize_replay=lambda current, company, branch: _require_job_action(current, "garage.charge.record", company, branch))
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
    reference = reference.strip()
    body = {"account_id": str(account_id), "amount": str(amount), "reference": reference,
            "effective_at": effective_at.isoformat() if effective_at else None}

    def authorize(current, company, branch):
        _require_job_action(current, "garage.receipt.record", company, branch)
        require_action(current, "accounting.receipt.create", company=company, branch=branch)

    def operation(company, branch, revisions, current):
        job = GarageJob.objects.select_for_update().filter(tenant=company, pk=job_id, branch=branch).first()
        if job is None:
            raise NotFound("Job not found.")
        _require_job_action(current, "garage.receipt.record", company, branch, job)
        require_action(current, "accounting.receipt.create", company=company, branch=branch, resource=job)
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
        event = _event_row(tenant=company, branch=branch, event_type=AccountingEvent.EventType.GARAGE_RECEIPT,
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
            idempotency_model=VehicleIdempotencyRecord, operation=operation, branch_id=preview.branch_id, authorize_replay=authorize)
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
                      effective_at=None):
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
        if context == GarageJob.Context.EXTERNAL_CUSTOMER and _vehicle_has_active_investor_responsibility(company=company, vehicle=vehicle):
            raise DomainConflict("Investor responsibility must be resolved before an external customer Job can be created.", code="GARAGE_INVESTOR_RESPONSIBILITY_UNKNOWN")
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
    body = {"status": status, "expected_version": expected_version}
    def operation(company, branch, revisions, current):
        job = GarageJob.objects.select_for_update().filter(tenant=company, pk=job_id, branch=branch).first()
        if job is None:
            raise NotFound("Job not found.")
        _require_job_action(current, "garage.job.status", company, branch, job)
        if status == GarageJob.Status.OPEN:
            vehicle = Vehicle.objects.select_for_update().filter(
                tenant=company, pk=job.vehicle_id, is_active=True
            ).first()
            if vehicle is None:
                raise NotFound("Vehicle not found.")
            if not branch.is_active:
                raise DomainConflict("Cannot reopen a Job on an inactive Branch.", code="GARAGE_BRANCH_INACTIVE")
            if vehicle.current_branch_id != branch.pk:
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
    return execute_domain_mutation(actor=actor, company_id=company_id, method="POST", path=path, key=key, body=body, action="garage.job.status", module_codes=(CompanyModuleCode.GARAGE,), idempotency_model=VehicleIdempotencyRecord, operation=operation, branch_id=preview.branch_id, require_active_branch=False, authorize_replay=lambda current, company, branch: _require_job_action(current, "garage.job.status", company, branch))
