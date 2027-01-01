from rest_framework import serializers
from decimal import Decimal
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from django.db.models import DecimalField, ExpressionWrapper, F, OuterRef, Prefetch, Subquery, Sum, Value
from django.db.models.functions import Coalesce

from apps.garage import overtime, salary_credit_operations, services
from apps.garage.models import GarageCustomerCostPayment, GarageCustomerCostPaymentCorrection, GarageCustomerCostRefund, GarageJob, GarageReceiptCorrection, LabourAttendance, LabourPaymentCorrection, LabourPerson, LabourSalaryCreditChoice, VehicleWorkDay, VehicleWorkMember
from apps.accounting.models import AccountMovement, AccountingApplication
from apps.vehicles.serializers import VehicleExpenseWriteSerializer


class JobSerializer(serializers.Serializer):
    branch_id = serializers.UUIDField()
    vehicle_id = serializers.UUIDField()
    context = serializers.ChoiceField(choices=GarageJob.Context.choices)
    contact_name = serializers.CharField(max_length=160, required=False, allow_blank=True, default="", trim_whitespace=True)
    contact_phone = serializers.CharField(max_length=40, required=False, allow_blank=True, default="", trim_whitespace=True)

    def validate(self, attrs):
        if attrs["context"] == GarageJob.Context.EXTERNAL_CUSTOMER and not attrs["contact_name"]:
            raise serializers.ValidationError({"contact_name": "Customer name is required."})
        return attrs


class JobUpdateSerializer(serializers.Serializer):
    contact_name = serializers.CharField(max_length=160, required=False, allow_blank=True, trim_whitespace=True)
    contact_phone = serializers.CharField(max_length=40, required=False, allow_blank=True, trim_whitespace=True)

    def validate(self, attrs):
        if "contact_name" not in attrs and "contact_phone" not in attrs:
            raise serializers.ValidationError("Provide at least one field to update.")
        return attrs


class StatusSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=GarageJob.Status.choices)
    expected_version = serializers.IntegerField(min_value=0)


class WorkSerializer(serializers.Serializer):
    description = serializers.CharField(max_length=500, trim_whitespace=True)


class StockCostSerializer(serializers.Serializer):
    expense_id = serializers.UUIDField()


class CustomerChargeSerializer(serializers.Serializer):
    amount = serializers.DecimalField(max_digits=38, decimal_places=2, min_value=Decimal("0.00"))
    discount_amount = serializers.DecimalField(
        max_digits=38, decimal_places=2, min_value=Decimal("0.00"), required=False, default=Decimal("0.00")
    )
    discount_reason = serializers.CharField(
        max_length=500, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    expected_version = serializers.IntegerField(min_value=0)
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True, default="", trim_whitespace=True)
    reference = serializers.CharField(max_length=200, required=False, allow_blank=True, default="", trim_whitespace=True)


class CustomerReceiptSerializer(serializers.Serializer):
    account_id = serializers.UUIDField()
    amount = serializers.DecimalField(max_digits=38, decimal_places=2, min_value=Decimal("0.01"))
    reference = serializers.CharField(max_length=200, trim_whitespace=True)
    effective_at = serializers.DateTimeField(required=False, allow_null=True, default=None)


class CustomerCostSerializer(serializers.Serializer):
    description = serializers.CharField(max_length=500, required=False, allow_blank=True, default="", trim_whitespace=True)
    category_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    amount = serializers.DecimalField(
        max_digits=38, decimal_places=2, min_value=Decimal("0.01"), required=False, allow_null=True, default=None
    )
    discount_amount = serializers.DecimalField(
        max_digits=38, decimal_places=2, min_value=Decimal("0.00"), required=False, default=Decimal("0.00")
    )
    discount_reason = serializers.CharField(
        max_length=500, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    reference = serializers.CharField(max_length=200, required=False, allow_blank=True, default="", trim_whitespace=True)
    inventory_product_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    inventory_quantity = serializers.DecimalField(
        max_digits=12, decimal_places=2, min_value=Decimal("0.01"), required=False, allow_null=True, default=None
    )
    inventory_price_type = serializers.ChoiceField(
        choices=[("PURCHASE", "Purchase"), ("RETAIL", "Retail")],
        required=False,
        allow_null=True,
        default=None,
    )
    fitting_charge = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        min_value=Decimal("0.00"),
        required=False,
        default=Decimal("0.00"),
    )
    supplier_id = serializers.UUIDField(required=False, allow_null=True, default=None)

    def validate(self, attrs):
        if attrs.get("inventory_product_id") is not None:
            if attrs.get("supplier_id") is not None:
                raise serializers.ValidationError(
                    {"supplier_id": "Do not select a Credit Shop when attaching an Inventory Product; credit is tracked on Stock In."}
                )
            if attrs.get("inventory_quantity") is None:
                raise serializers.ValidationError(
                    {"inventory_quantity": "Quantity is required when attaching an inventory product."}
                )
            if not attrs.get("inventory_price_type"):
                attrs["inventory_price_type"] = "PURCHASE"
        elif attrs.get("amount") is None:
            raise serializers.ValidationError({"amount": "Amount is required."})
        return attrs


class CustomerCostBatchSerializer(serializers.Serializer):
    items = serializers.ListField(
        child=CustomerCostSerializer(),
        min_length=1,
        max_length=50,
    )


class CustomerCostCorrectionSerializer(serializers.Serializer):
    amount = serializers.DecimalField(max_digits=38, decimal_places=2, min_value=Decimal("0.01"), required=False)
    discount_amount = serializers.DecimalField(
        max_digits=38, decimal_places=2, min_value=Decimal("0.00"), required=False, allow_null=True
    )
    discount_reason = serializers.CharField(
        max_length=500, trim_whitespace=True, required=False, allow_blank=True, allow_null=True
    )
    description = serializers.CharField(max_length=500, trim_whitespace=True, required=False, allow_blank=True)
    category_id = serializers.UUIDField(required=False, allow_null=True)
    supplier_id = serializers.UUIDField(required=False, allow_null=True)
    expected_version = serializers.IntegerField(min_value=0)
    reason = serializers.CharField(max_length=500, trim_whitespace=True)


class CustomerCostSupplierReturnSerializer(serializers.Serializer):
    amount = serializers.DecimalField(max_digits=38, decimal_places=2, min_value=Decimal("0.01"))
    reason = serializers.CharField(max_length=500, trim_whitespace=True)
    reference = serializers.CharField(max_length=200, required=False, allow_blank=True, default="", trim_whitespace=True)


class CustomerCostCancelSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=500, trim_whitespace=True)


class CustomerCostPaymentSerializer(serializers.Serializer):
    account_id = serializers.UUIDField()
    amount = serializers.DecimalField(max_digits=38, decimal_places=2, min_value=Decimal("0.01"))
    effective_at = serializers.DateTimeField(required=False, allow_null=True, default=None)


class CustomerCostRefundPreviewSerializer(serializers.Serializer):
    amount = serializers.DecimalField(max_digits=38, decimal_places=2, min_value=Decimal("0.01"))


class CustomerCostRefundSerializer(serializers.Serializer):
    account_id = serializers.UUIDField()
    amount = serializers.DecimalField(max_digits=38, decimal_places=2, min_value=Decimal("0.01"))
    effective_at = serializers.DateTimeField(required=False, allow_null=True, default=None)
    excess_income_category_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    excess_income_description = serializers.CharField(max_length=500, required=False, allow_blank=True, default="", trim_whitespace=True)


class LabourPersonSerializer(serializers.Serializer):
    branch_id = serializers.UUIDField()
    name = serializers.CharField(max_length=160, trim_whitespace=True)
    phone = serializers.CharField(max_length=40, required=False, allow_blank=True, default="", trim_whitespace=True)
    role_label = serializers.CharField(max_length=80, required=False, allow_blank=True, default="", trim_whitespace=True)
    wage_type = serializers.ChoiceField(choices=LabourPerson.WageType.choices, required=False, default=LabourPerson.WageType.NONE)
    wage_rate = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal("0.00"), required=False, default=Decimal("0.00"))
    opening_balance = serializers.DecimalField(max_digits=14, decimal_places=2, required=False, default=Decimal("0.00"))
    opening_balance_note = serializers.CharField(max_length=250, required=False, allow_blank=True, default="", trim_whitespace=True)
    face_enrolled = serializers.BooleanField(required=False, default=False)
    face_subject_ref = serializers.CharField(max_length=120, required=False, allow_blank=True, default="", trim_whitespace=True)


class LabourStatusSerializer(serializers.Serializer):
    is_active = serializers.BooleanField()
    expected_version = serializers.IntegerField(min_value=0)


class LabourDeleteSerializer(serializers.Serializer):
    expected_version = serializers.IntegerField(min_value=0)


class LabourPersonUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=160, trim_whitespace=True)
    phone = serializers.CharField(max_length=40, required=False, allow_blank=True, allow_null=True, default=None, trim_whitespace=True)
    role_label = serializers.CharField(max_length=80, required=False, allow_blank=True, allow_null=True, default=None, trim_whitespace=True)
    wage_type = serializers.ChoiceField(choices=LabourPerson.WageType.choices, required=False, allow_null=True, default=None)
    wage_rate = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal("0.00"), required=False, allow_null=True, default=None)
    wage_note = serializers.CharField(max_length=300, required=False, allow_blank=True, default="", trim_whitespace=True)
    opening_balance = serializers.DecimalField(max_digits=14, decimal_places=2, required=False, allow_null=True, default=None)
    opening_balance_note = serializers.CharField(max_length=250, required=False, allow_blank=True, allow_null=True, default=None, trim_whitespace=True)
    face_enrolled = serializers.BooleanField(required=False, allow_null=True, default=None)
    face_subject_ref = serializers.CharField(max_length=120, required=False, allow_blank=True, allow_null=True, default=None, trim_whitespace=True)
    expected_updated_at = serializers.DateTimeField()


class LabourBulkAttendanceEntrySerializer(serializers.Serializer):
    person_id = serializers.UUIDField()
    status = serializers.ChoiceField(choices=LabourAttendance.Status.choices)
    worked_hours = serializers.DecimalField(max_digits=5, decimal_places=2, min_value=Decimal("0.00"), max_value=Decimal("24.00"), required=False, allow_null=True, default=None)
    note = serializers.CharField(max_length=500, required=False, allow_blank=True, default="", trim_whitespace=True)
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True, default="", trim_whitespace=True)
    expected_revision_version = serializers.IntegerField(min_value=0, required=False, allow_null=True, default=None)
    remove_linked_work_token = serializers.CharField(max_length=64, required=False, allow_blank=False, allow_null=True, default=None)
    salary_review_token = serializers.RegexField(regex=r"^[a-f0-9]{64}$", required=False, allow_null=True, default=None)
    salary_credit_choice = serializers.ChoiceField(choices=LabourSalaryCreditChoice.Choice.choices, required=False, allow_null=True, default=None)


class LabourBulkAttendanceSerializer(serializers.Serializer):
    attendance_date = serializers.DateField()
    branch_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    source = serializers.ChoiceField(choices=LabourAttendance.Source.choices, required=False, default=LabourAttendance.Source.MANUAL)
    entries = LabourBulkAttendanceEntrySerializer(many=True)


class VehicleWorkDaySerializer(serializers.Serializer):
    work_date = serializers.DateField()
    person_ids = serializers.ListField(child=serializers.UUIDField(), max_length=500)
    expected_version = serializers.IntegerField(min_value=0)


class OvertimeRateSerializer(serializers.Serializer):
    effective_on = serializers.DateField()
    hourly_rate = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal("0.00"))
    expected_version = serializers.IntegerField(min_value=0)


class OvertimeSerializer(serializers.Serializer):
    work_date = serializers.DateField()
    hours = serializers.DecimalField(max_digits=5, decimal_places=2, min_value=Decimal("0.01"), max_value=Decimal("24.00"))
    hourly_rate = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal("0.00"))
    expected_version = serializers.IntegerField(min_value=0)
    is_void = serializers.BooleanField(required=False, default=False)
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True, default="", trim_whitespace=True)
    credit_choice = serializers.ChoiceField(choices=LabourSalaryCreditChoice.Choice.choices, required=False, allow_null=True, default=None)
    credit_preview_token = serializers.RegexField(regex=r"^[a-f0-9]{64}$", required=False, allow_null=True, default=None)


class SalaryCreditApplicationSerializer(serializers.Serializer):
    token = serializers.RegexField(regex=r"^[a-f0-9]{64}$")


class LabourAttendanceCheckInSerializer(serializers.Serializer):
    person_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    face_subject_ref = serializers.CharField(max_length=120, required=False, allow_blank=True, allow_null=True, default=None, trim_whitespace=True)
    attendance_date = serializers.DateField(required=False, allow_null=True, default=None)
    action = serializers.ChoiceField(choices=("MARK", "CHECK_IN", "CHECK_OUT"), required=False, default="MARK")
    status = serializers.ChoiceField(choices=LabourAttendance.Status.choices, required=False, allow_null=True, default=None)
    worked_hours = serializers.DecimalField(max_digits=5, decimal_places=2, min_value=Decimal("0.00"), max_value=Decimal("24.00"), required=False, allow_null=True, default=None)
    check_in_at = serializers.DateTimeField(required=False, allow_null=True, default=None)
    check_out_at = serializers.DateTimeField(required=False, allow_null=True, default=None)
    source = serializers.ChoiceField(choices=LabourAttendance.Source.choices, required=False, default=LabourAttendance.Source.MANUAL)
    external_capture_ref = serializers.CharField(max_length=160, required=False, allow_blank=True, default="", trim_whitespace=True)
    note = serializers.CharField(max_length=500, required=False, allow_blank=True, default="", trim_whitespace=True)
    reason = serializers.CharField(max_length=500, required=False, allow_blank=True, default="", trim_whitespace=True)
    expected_revision_version = serializers.IntegerField(min_value=0, required=False, allow_null=True, default=None)
    salary_review_token = serializers.RegexField(regex=r"^[a-f0-9]{64}$", required=False, allow_null=True, default=None)
    salary_credit_choice = serializers.ChoiceField(choices=LabourSalaryCreditChoice.Choice.choices, required=False, allow_null=True, default=None)


class LabourPaymentSerializer(serializers.Serializer):
    account_id = serializers.UUIDField()
    amount = serializers.DecimalField(max_digits=38, decimal_places=2, min_value=Decimal("0.01"))
    effective_at = serializers.DateTimeField()
    note = serializers.CharField(max_length=500, required=False, allow_blank=True, default="", trim_whitespace=True)


class LabourPaymentReplacementSerializer(serializers.Serializer):
    account_id = serializers.UUIDField()
    amount = serializers.DecimalField(max_digits=38, decimal_places=2, min_value=Decimal("0.01"))
    effective_at = serializers.DateTimeField()


class LabourPaymentCorrectionSerializer(serializers.Serializer):
    expected_event_id = serializers.UUIDField()
    outcome = serializers.ChoiceField(choices=("REVERSE_ONLY", "REVERSE_AND_REPLACE"))
    reason = serializers.CharField(max_length=500, trim_whitespace=True)
    replacement = LabourPaymentReplacementSerializer(required=False, allow_null=True)

    def validate(self, attrs):
        replacement = attrs.get("replacement")
        if (attrs["outcome"] == "REVERSE_AND_REPLACE") != bool(replacement):
            raise serializers.ValidationError({"replacement": "Provide replacement details only when correcting an actual payment."})
        return attrs


class GarageView(APIView):
    permission_classes = [IsAuthenticated]

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "private, no-store, max-age=0"
        response["Vary"] = "Cookie"
        return response


def _parse_bool_query(raw, name):
    if raw is None or raw == "":
        return None
    if raw in ("true", "1", "True"):
        return True
    if raw in ("false", "0", "False"):
        return False
    raise serializers.ValidationError({name: f"Invalid boolean filter for {name}."})


def _parse_uuid_query(raw, name):
    if not raw:
        return None
    try:
        return serializers.UUIDField().to_internal_value(raw)
    except Exception:
        raise serializers.ValidationError({name: f"Invalid {name}."})


def _parse_date_query(raw, name):
    if not raw:
        return None
    try:
        return serializers.DateField().to_internal_value(raw)
    except Exception:
        raise serializers.ValidationError({name: f"Invalid date for {name}."})


class LabourPersonListCreateView(GarageView):
    def get(self, request, company_id):
        if set(request.query_params) - {"page", "branch_id", "is_active", "search", "month"}:
            raise serializers.ValidationError({"query": "Unsupported query parameter."})
        branch_id = _parse_uuid_query(request.query_params.get("branch_id"), "branch_id")
        is_active = _parse_bool_query(request.query_params.get("is_active"), "is_active")
        search = request.query_params.get("search")
        month = request.query_params.get("month")
        rows = services.list_labour_people(
            actor=request.user,
            company_id=company_id,
            branch_id=branch_id,
            is_active=is_active,
            search=search,
        )
        paginator = PageNumberPagination()
        paginator.page_size = 20
        page = paginator.paginate_queryset(rows, request, view=self)
        start_d = end_d = start_dt = end_dt = None
        if month:
            start_d, end_d, start_dt, end_dt = services._parse_month_window(month)
        totals_map = services._labour_salary_totals_map(
            person_ids=[person.pk for person in page],
            start_date=start_d,
            end_date=end_d,
            start_dt=start_dt,
            end_dt=end_dt,
        )
        return paginator.get_paginated_response(
            [services.labour_person_data(person, totals=totals_map[person.pk], include_period=bool(month)) for person in page]
        )

    def post(self, request, company_id):
        serializer = LabourPersonSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.create_labour_person(actor=request.user, company_id=company_id, key=request.headers.get("Idempotency-Key"), path=request.path, **serializer.validated_data)
        return Response(result.body, status=result.status)


class VehicleWorkDayView(GarageView):
    def get(self, request, company_id, vehicle_id):
        if set(request.query_params) != {"date"}:
            raise serializers.ValidationError({"date": "Choose a work date."})
        work_date = _parse_date_query(request.query_params.get("date"), "date")
        if work_date is None:
            raise serializers.ValidationError({"date": "Choose a work date."})
        return Response(services.get_vehicle_work_day(
            actor=request.user, company_id=company_id, vehicle_id=vehicle_id, work_date=work_date,
        ))

    def post(self, request, company_id, vehicle_id):
        serializer = VehicleWorkDaySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.set_vehicle_work_day(
            actor=request.user, company_id=company_id, vehicle_id=vehicle_id,
            key=request.headers.get("Idempotency-Key"), path=request.path, **serializer.validated_data,
        )
        return Response(result.body, status=result.status)


class VehicleWorkSummaryView(GarageView):
    def get(self, request, company_id, vehicle_id):
        if request.query_params:
            raise serializers.ValidationError({"query": "Unsupported query parameter."})
        return Response(services.get_vehicle_work_summary(
            actor=request.user, company_id=company_id, vehicle_id=vehicle_id,
        ))


class VehicleWorkHistoryView(GarageView):
    def get(self, request, company_id, vehicle_id):
        if set(request.query_params) - {"page"}:
            raise serializers.ValidationError({"query": "Unsupported query parameter."})
        services.get_vehicle_work_summary(actor=request.user, company_id=company_id, vehicle_id=vehicle_id)
        active_members = VehicleWorkMember.objects.filter(is_active=True).select_related("person__branch").order_by("person__name", "person_id")
        rows = VehicleWorkDay.objects.filter(
            tenant_id=company_id, vehicle_id=vehicle_id, members__is_active=True,
        ).distinct().select_related("branch").prefetch_related(Prefetch("members", queryset=active_members, to_attr="active_members")).order_by("-work_date", "-id")
        paginator = PageNumberPagination()
        paginator.page_size = 20
        page = paginator.paginate_queryset(rows, request, view=self)
        company = services.Tenant.objects.get(pk=company_id)
        checked_vehicle_branches = set()
        checked_worker_branches = set()
        for row in page:
            if row.branch_id not in checked_vehicle_branches:
                services.require_action(request.user, "vehicle.read", company=company, branch=row.branch)
                checked_vehicle_branches.add(row.branch_id)
            for member in row.active_members:
                if member.person.branch_id not in checked_worker_branches:
                    services._require_job_action(request.user, "labour.person.read", company, member.person.branch)
                    checked_worker_branches.add(member.person.branch_id)
        return paginator.get_paginated_response([
            {
                "work_date": row.work_date.isoformat(),
                "version": row.version,
                "workers": [{"id": str(member.person_id), "name": member.person.name} for member in row.active_members],
            }
            for row in page
        ])


class LabourPersonAttendanceView(GarageView):
    def get(self, request, company_id, person_id):
        if set(request.query_params) - {"page", "month", "date_from", "date_to"}:
            raise serializers.ValidationError({"query": "Unsupported query parameter."})
        month = request.query_params.get("month")
        date_from = _parse_date_query(request.query_params.get("date_from"), "date_from")
        date_to = _parse_date_query(request.query_params.get("date_to"), "date_to")
        if month and (date_from is None and date_to is None):
            date_from, date_to, _, _ = services._parse_month_window(month)
        rows = services.list_person_attendance(
            actor=request.user,
            company_id=company_id,
            person_id=person_id,
            date_from=date_from,
            date_to=date_to,
        )
        paginator = PageNumberPagination()
        paginator.page_size = 31
        page = paginator.paginate_queryset(rows, request, view=self)
        return paginator.get_paginated_response([services.labour_attendance_data(row) for row in page])


class LabourOvertimeRateView(GarageView):
    def get(self, request, company_id, person_id):
        if set(request.query_params) - {"date"}:
            raise serializers.ValidationError({"query": "Unsupported query parameter."})
        on_date = _parse_date_query(request.query_params.get("date"), "date") or services.timezone.localdate(timezone=services.BUSINESS_TIME_ZONE)
        return Response(overtime.get_rate(actor=request.user, company_id=company_id, person_id=person_id, on_date=on_date))

    def post(self, request, company_id, person_id):
        serializer = OvertimeRateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = overtime.set_rate(actor=request.user, company_id=company_id, person_id=person_id,
                                   key=request.headers.get("Idempotency-Key"), path=request.path, **serializer.validated_data)
        return Response(result.body, status=result.status)


class LabourOvertimeView(GarageView):
    def get(self, request, company_id, person_id):
        if set(request.query_params) - {"date", "page"}:
            raise serializers.ValidationError({"query": "Unsupported query parameter."})
        work_date = _parse_date_query(request.query_params.get("date"), "date")
        rows = overtime.list_overtime(actor=request.user, company_id=company_id, person_id=person_id, work_date=work_date)
        paginator = PageNumberPagination()
        paginator.page_size = 20
        page = paginator.paginate_queryset(rows, request, view=self)
        return paginator.get_paginated_response([overtime.overtime_data(row) for row in page])

    def post(self, request, company_id, person_id, overtime_id=None):
        serializer = OvertimeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = overtime.save_overtime(actor=request.user, company_id=company_id, person_id=person_id, overtime_id=overtime_id,
                                        key=request.headers.get("Idempotency-Key"), path=request.path, **serializer.validated_data)
        return Response(result.body, status=result.status)


class LabourOvertimeCreditPreviewView(GarageView):
    def post(self, request, company_id, person_id, overtime_id):
        serializer = OvertimeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        if data["credit_choice"] is not None or data["credit_preview_token"] is not None:
            raise serializers.ValidationError({"credit_choice": "Choose how to handle credit after reviewing."})
        return Response(overtime.preview_overtime_credit(
            actor=request.user, company_id=company_id, person_id=person_id, overtime_id=overtime_id,
            work_date=data["work_date"], hours=data["hours"], hourly_rate=data["hourly_rate"],
            expected_version=data["expected_version"], is_void=data["is_void"],
        ))


class LabourOpenCreditView(GarageView):
    def get(self, request, company_id, person_id):
        if set(request.query_params) - {"page"}:
            raise serializers.ValidationError({"query": "Unsupported query parameter."})
        rows = salary_credit_operations.list_open_credits(actor=request.user, company_id=company_id, person_id=person_id)
        paginator = PageNumberPagination()
        paginator.page_size = 20
        page = paginator.paginate_queryset(rows, request, view=self)
        return paginator.get_paginated_response([salary_credit_operations.credit_data(row) for row in page])


class LabourCreditApplicationView(GarageView):
    def get(self, request, company_id, person_id, credit_id):
        if request.query_params:
            raise serializers.ValidationError({"query": "Unsupported query parameter."})
        return Response(salary_credit_operations.preview_credit_application(
            actor=request.user, company_id=company_id, person_id=person_id, credit_id=credit_id,
        ))

    def post(self, request, company_id, person_id, credit_id):
        serializer = SalaryCreditApplicationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = salary_credit_operations.apply_open_credit(
            actor=request.user, company_id=company_id, person_id=person_id, credit_id=credit_id,
            key=request.headers.get("Idempotency-Key"), path=request.path, **serializer.validated_data,
        )
        return Response(result.body, status=result.status)


class LabourDailyAttendanceView(GarageView):
    def get(self, request, company_id):
        if set(request.query_params) - {"date", "branch_id", "is_active"}:
            raise serializers.ValidationError({"query": "Unsupported query parameter."})
        att_date = _parse_date_query(request.query_params.get("date"), "date")
        branch_id = _parse_uuid_query(request.query_params.get("branch_id"), "branch_id")
        is_active = _parse_bool_query(request.query_params.get("is_active"), "is_active")
        return Response(
            services.list_labour_daily_attendance(
                actor=request.user,
                company_id=company_id,
                attendance_date=att_date,
                branch_id=branch_id,
                is_active=is_active,
            )
        )


class LabourRecentActivityView(GarageView):
    def get(self, request, company_id):
        allowed = {"from_date", "to_date", "branch_id", "search"}
        if set(request.query_params) - allowed:
            raise serializers.ValidationError({"query": "Unsupported query parameter."})
        from_date = _parse_date_query(request.query_params.get("from_date"), "from_date")
        to_date = _parse_date_query(request.query_params.get("to_date"), "to_date")
        branch_id = _parse_uuid_query(request.query_params.get("branch_id"), "branch_id")
        search = (request.query_params.get("search") or "").strip()
        return Response(
            services.list_labour_recent_activity(
                actor=request.user,
                company_id=company_id,
                from_date=from_date,
                to_date=to_date,
                branch_id=branch_id,
                search=search,
            )
        )


class LabourBulkAttendanceView(GarageView):
    def post(self, request, company_id):
        serializer = LabourBulkAttendanceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.bulk_mark_labour_attendance(
            actor=request.user,
            company_id=company_id,
            key=request.headers.get("Idempotency-Key"),
            path=request.path,
            **serializer.validated_data,
        )
        return Response(result.body, status=result.status)


class LabourAbsencePreviewView(GarageView):
    def get(self, request, company_id):
        if set(request.query_params) - {"date", "person_id"}:
            raise serializers.ValidationError({"query": "Unsupported query parameter."})
        attendance_date = _parse_date_query(request.query_params.get("date"), "date")
        raw_ids = request.query_params.getlist("person_id")
        if attendance_date is None or not raw_ids:
            raise serializers.ValidationError({"query": "Choose a date and workers."})
        person_ids = [_parse_uuid_query(value, "person_id") for value in raw_ids]
        if any(value is None for value in person_ids):
            raise serializers.ValidationError({"person_id": "Choose valid workers."})
        return Response(services.preview_absence_links(
            actor=request.user, company_id=company_id,
            attendance_date=attendance_date, person_ids=person_ids,
        ))


class LabourAttendanceSalaryPreviewView(GarageView):
    def post(self, request, company_id):
        serializer = LabourBulkAttendanceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        if any(item.get("remove_linked_work_token") or item.get("salary_review_token") or item.get("salary_credit_choice") for item in data["entries"]):
            raise serializers.ValidationError({"entries": "Review salary before choosing credit."})
        return Response(services.preview_attendance_salary(
            actor=request.user, company_id=company_id, attendance_date=data["attendance_date"],
            branch_id=data["branch_id"], entries=data["entries"],
        ))


class LabourAttendanceCheckInSalaryPreviewView(GarageView):
    def post(self, request, company_id):
        serializer = LabourAttendanceCheckInSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        if serializer.validated_data.get("salary_review_token") or serializer.validated_data.get("salary_credit_choice"):
            raise serializers.ValidationError({"salary_review_token": "Review salary before choosing credit."})
        return Response(services.preview_checkin_salary(
            actor=request.user, company_id=company_id, **serializer.validated_data,
        ))


class LabourAttendanceCheckInView(GarageView):
    def post(self, request, company_id):
        serializer = LabourAttendanceCheckInSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.check_in_labour_attendance(
            actor=request.user,
            company_id=company_id,
            key=request.headers.get("Idempotency-Key"),
            path=request.path,
            **serializer.validated_data,
        )
        return Response(result.body, status=result.status)


class LabourSalarySummaryView(GarageView):
    def get(self, request, company_id):
        if set(request.query_params) - {"month", "branch_id"}:
            raise serializers.ValidationError({"query": "Unsupported query parameter."})
        month = request.query_params.get("month")
        branch_id = _parse_uuid_query(request.query_params.get("branch_id"), "branch_id")
        return Response(
            services.get_labour_salary_summary(
                actor=request.user,
                company_id=company_id,
                month=month,
                branch_id=branch_id,
            )
        )


class LabourPersonDetailView(GarageView):
    def get(self, request, company_id, person_id):
        if request.query_params:
            raise serializers.ValidationError({"query": "No filters are supported."})
        from rest_framework.exceptions import NotFound
        person = services.list_labour_people(actor=request.user, company_id=company_id).filter(pk=person_id).first()
        if person is None:
            raise NotFound("Labour person not found.")
        return Response(services.labour_person_data(person))

    def patch(self, request, company_id, person_id):
        serializer = LabourPersonUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.update_labour_person(actor=request.user, company_id=company_id, person_id=person_id, key=request.headers.get("Idempotency-Key"), path=request.path, **serializer.validated_data)
        return Response(result.body, status=result.status)

    def delete(self, request, company_id, person_id):
        raw_data = request.data if isinstance(request.data, dict) and "expected_version" in request.data else request.query_params
        serializer = LabourDeleteSerializer(data={"expected_version": raw_data.get("expected_version")})
        serializer.is_valid(raise_exception=True)
        result = services.delete_labour_person(
            actor=request.user,
            company_id=company_id,
            person_id=person_id,
            key=request.headers.get("Idempotency-Key"),
            path=request.path,
            **serializer.validated_data,
        )
        return Response(result.body, status=result.status)


class LabourStatusView(GarageView):
    def post(self, request, company_id, person_id):
        serializer = LabourStatusSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.change_labour_status(actor=request.user, company_id=company_id, person_id=person_id, key=request.headers.get("Idempotency-Key"), path=request.path, **serializer.validated_data)
        return Response(result.body, status=result.status)


class LabourPaymentView(GarageView):
    def get(self, request, company_id, person_id):
        if set(request.query_params) - {"page"}:
            raise serializers.ValidationError({"query": "Unsupported query parameter."})
        from rest_framework.exceptions import NotFound
        person = services.list_labour_people(actor=request.user, company_id=company_id).filter(pk=person_id).first()
        if person is None:
            raise NotFound("Labour person not found.")
        paginator = PageNumberPagination()
        paginator.page_size = 20
        rows = person.payments.select_related("event").prefetch_related(
            Prefetch("event__movements", queryset=AccountMovement.objects.select_related("account"), to_attr="prefetched_movements"),
            Prefetch(
                "corrections",
                queryset=LabourPaymentCorrection.objects.select_related("replacement_event", "previous_event").prefetch_related(
                    Prefetch("replacement_event__movements", queryset=AccountMovement.objects.select_related("account"), to_attr="prefetched_movements"),
                ).order_by("-version"),
                to_attr="ordered_corrections",
            ),
        ).order_by("-created_at", "id")
        page = paginator.paginate_queryset(rows, request, view=self)
        return paginator.get_paginated_response([services.labour_payment_data(payment) for payment in page])

    def post(self, request, company_id, person_id):
        serializer = LabourPaymentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.create_labour_payment(actor=request.user, company_id=company_id, person_id=person_id, key=request.headers.get("Idempotency-Key"), path=request.path, **serializer.validated_data)
        return Response(result.body, status=result.status)


class LabourPaymentCorrectionView(GarageView):
    def get(self, request, company_id, person_id, payment_id):
        if set(request.query_params) - {"page"}:
            raise serializers.ValidationError({"query": "Unsupported query parameter."})
        from rest_framework.exceptions import NotFound
        person = services.list_labour_people(actor=request.user, company_id=company_id).filter(pk=person_id).first()
        payment = person.payments.filter(pk=payment_id).first() if person else None
        if payment is None:
            raise NotFound("Labour payment not found.")
        paginator = PageNumberPagination()
        paginator.page_size = 20
        rows = payment.corrections.select_related("previous_event", "replacement_event").order_by("version")
        page = paginator.paginate_queryset(rows, request, view=self)
        return paginator.get_paginated_response([{"id": str(row.pk), "version": row.version,
            "previous_amount": format(row.previous_event.amount, ".2f"), "replacement_amount": format(row.replacement_event.amount, ".2f") if row.replacement_event else None,
            "reason": row.reason, "actor_id": str(row.actor_id), "created_at": row.created_at.isoformat()} for row in page])

    def post(self, request, company_id, person_id, payment_id):
        serializer = LabourPaymentCorrectionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        result = services.correct_labour_payment(actor=request.user, company_id=company_id, person_id=person_id, payment_id=payment_id,
            expected_event_id=data["expected_event_id"], outcome=data["outcome"], reason=data["reason"], replacement=data.get("replacement"),
            key=request.headers.get("Idempotency-Key"), path=request.path)
        return Response(result.body, status=result.status)


class JobListCreateView(GarageView):
    def get(self, request, company_id):
        if set(request.query_params) - {"page", "branch_id", "context", "status", "search", "payment_status"}:
            raise serializers.ValidationError({"query": "Unsupported query parameter."})
        branch_id = request.query_params.get("branch_id")
        if branch_id:
            try:
                from uuid import UUID
                branch_id = str(UUID(branch_id))
            except (TypeError, ValueError):
                raise serializers.ValidationError({"branch_id": "A valid Branch id is required."})
        else:
            branch_id = None
        context = request.query_params.get("context") or None
        if context is not None and context not in GarageJob.Context.values:
            raise serializers.ValidationError({"context": "A valid Job context is required."})
        job_status = request.query_params.get("status") or None
        if job_status is not None and job_status not in GarageJob.Status.values:
            raise serializers.ValidationError({"status": "A valid Job status is required."})
        payment_status = (request.query_params.get("payment_status") or "").strip().lower() or None
        if payment_status is not None and payment_status not in ("unpaid", "paid"):
            raise serializers.ValidationError({"payment_status": "A valid payment_status (unpaid, paid) is required."})
        search = (request.query_params.get("search") or "").strip()[:80]
        rows = services.list_jobs(
            actor=request.user,
            company_id=company_id,
            branch_id=branch_id,
            context=context,
            status=job_status,
            payment_status=payment_status,
            search=search,
        )
        paginator = PageNumberPagination()
        paginator.page_size = 20
        page = paginator.paginate_queryset(rows, request, view=self)
        return paginator.get_paginated_response([services.job_data(job) for job in page])

    def post(self, request, company_id):
        serializer = JobSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.create_job(actor=request.user, company_id=company_id, key=request.headers.get("Idempotency-Key"), path=request.path, **serializer.validated_data)
        return Response(result.body, status=result.status)


class JobDashboardSummaryView(GarageView):
    def get(self, request, company_id):
        if set(request.query_params) - {"branch_id"}:
            raise serializers.ValidationError({"query": "Only the Branch filter is supported."})
        branch_id = request.query_params.get("branch_id")
        if branch_id:
            try:
                from uuid import UUID
                branch_id = str(UUID(branch_id))
            except (TypeError, ValueError):
                raise serializers.ValidationError({"branch_id": "A valid Branch id is required."})
        else:
            branch_id = None
        return Response(services.job_summary(actor=request.user, company_id=company_id, branch_id=branch_id))


class JobRevenueSummaryView(GarageView):
    def get(self, request, company_id):
        if set(request.query_params) - {"branch_id"}:
            raise serializers.ValidationError({"query": "Only the Branch filter is supported."})
        branch_id = request.query_params.get("branch_id")
        if branch_id:
            try:
                from uuid import UUID
                branch_id = str(UUID(branch_id))
            except (TypeError, ValueError):
                raise serializers.ValidationError({"branch_id": "A valid Branch id is required."})
        else:
            branch_id = None
        return Response(services.revenue_summary(actor=request.user, company_id=company_id, branch_id=branch_id))


class CompanyGaragePoolSummaryView(GarageView):
    def get(self, request, company_id):
        if set(request.query_params) - {"branch_id"}:
            raise serializers.ValidationError({"query": "Only the Branch filter is supported."})
        branch_id = request.query_params.get("branch_id")
        if branch_id:
            try:
                from uuid import UUID
                branch_id = str(UUID(branch_id))
            except (TypeError, ValueError):
                raise serializers.ValidationError({"branch_id": "A valid Branch id is required."})
        else:
            branch_id = None
        return Response(services.company_pool_summary(actor=request.user, company_id=company_id, branch_id=branch_id))


class JobStatusView(GarageView):
    def post(self, request, company_id, job_id):
        serializer = StatusSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.change_status(actor=request.user, company_id=company_id, job_id=job_id, key=request.headers.get("Idempotency-Key"), path=request.path, **serializer.validated_data)
        return Response(result.body, status=result.status)


class JobDetailView(GarageView):
    def get(self, request, company_id, job_id):
        if request.query_params:
            raise serializers.ValidationError({"query": "No filters are supported."})
        job = services.get_job(actor=request.user, company_id=company_id, job_id=job_id)
        return Response(services.job_detail(job))

    def patch(self, request, company_id, job_id):
        serializer = JobUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.update_job_contact(
            actor=request.user,
            company_id=company_id,
            job_id=job_id,
            key=request.headers.get("Idempotency-Key"),
            path=request.path,
            **serializer.validated_data,
        )
        return Response(result.body, status=result.status)


class JobPrintView(GarageView):
    """Read-only payload for printed Garage documents.

    Printing is presentation only: this endpoint never creates a charge, cost or
    Accounting receipt, and it reuses the existing Job read scope.
    """

    def get(self, request, company_id, job_id):
        if request.query_params:
            raise serializers.ValidationError({"query": "No filters are supported."})
        job = services.get_job(actor=request.user, company_id=company_id, job_id=job_id)
        if job.context != GarageJob.Context.EXTERNAL_CUSTOMER:
            raise serializers.ValidationError({"context": "Only external customer Jobs can be printed."})
        return Response(services.job_print_data(job, actor=request.user))


class JobWorkView(GarageView):
    def get(self, request, company_id, job_id):
        if set(request.query_params) - {"page"}:
            raise serializers.ValidationError({"query": "Unsupported query parameter."})
        job = services.get_job(actor=request.user, company_id=company_id, job_id=job_id)
        paginator = PageNumberPagination()
        paginator.page_size = 20
        page = paginator.paginate_queryset(job.work_entries.order_by("created_at", "id"), request, view=self)
        return paginator.get_paginated_response([services.work_data(entry) for entry in page])

    def post(self, request, company_id, job_id):
        serializer = WorkSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.add_work(actor=request.user, company_id=company_id, job_id=job_id, key=request.headers.get("Idempotency-Key"), path=request.path, **serializer.validated_data)
        return Response(result.body, status=result.status)


class JobStatusHistoryView(GarageView):
    def get(self, request, company_id, job_id):
        if set(request.query_params) - {"page"}:
            raise serializers.ValidationError({"query": "Unsupported query parameter."})
        job = services.get_job(actor=request.user, company_id=company_id, job_id=job_id)
        paginator = PageNumberPagination()
        paginator.page_size = 20
        page = paginator.paginate_queryset(job.status_history.order_by("version"), request, view=self)
        return paginator.get_paginated_response([{"version": row.version, "from_status": row.from_status, "to_status": row.to_status, "actor_id": str(row.actor_id), "created_at": row.created_at.isoformat()} for row in page])


class JobStockCostView(GarageView):
    def get(self, request, company_id, job_id):
        if set(request.query_params) - {"page"}:
            raise serializers.ValidationError({"query": "Unsupported query parameter."})
        job = services.get_job(actor=request.user, company_id=company_id, job_id=job_id)
        paginator = PageNumberPagination()
        paginator.page_size = 20
        page = paginator.paginate_queryset(
            job.stock_cost_links.select_related(
                "expense__investor", "expense__inventory_product", "expense__category", "expense__reversal",
            ).prefetch_related(
                "expense__corrections",
                "expense__corrections__investor",
                "expense__corrections__category",
                "expense__payments",
                "expense__refunds",
                "expense__stock_movements",
            ).order_by("created_at", "id"),
            request,
            view=self,
        )
        return paginator.get_paginated_response([services.stock_cost_data(link) for link in page])

    def post(self, request, company_id, job_id):
        serializer = StockCostSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.link_stock_cost(actor=request.user, company_id=company_id, job_id=job_id, key=request.headers.get("Idempotency-Key"), path=request.path, **serializer.validated_data)
        return Response(result.body, status=result.status)


class JobStockCostCreateView(GarageView):
    def post(self, request, company_id, job_id):
        serializer = VehicleExpenseWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.create_stock_cost(
            actor=request.user,
            company_id=company_id,
            job_id=job_id,
            key=request.headers.get("Idempotency-Key"),
            path=request.path,
            **serializer.validated_data,
        )
        return Response(result.body, status=result.status)


class JobCustomerChargeView(GarageView):
    def get(self, request, company_id, job_id):
        if set(request.query_params) - {"page"}:
            raise serializers.ValidationError({"query": "Unsupported query parameter."})
        job = services.get_job(actor=request.user, company_id=company_id, job_id=job_id)
        paginator = PageNumberPagination()
        paginator.page_size = 20
        page = paginator.paginate_queryset(job.customer_charges.order_by("-version"), request, view=self)
        return paginator.get_paginated_response([services.charge_data(charge) for charge in page])

    def post(self, request, company_id, job_id):
        serializer = CustomerChargeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.record_charge(actor=request.user, company_id=company_id, job_id=job_id, key=request.headers.get("Idempotency-Key"), path=request.path, **serializer.validated_data)
        return Response(result.body, status=result.status)


class JobCustomerReceiptView(GarageView):
    def get(self, request, company_id, job_id):
        if set(request.query_params) - {"page"}:
            raise serializers.ValidationError({"query": "Unsupported query parameter."})
        job = services.get_job(actor=request.user, company_id=company_id, job_id=job_id)
        paginator = PageNumberPagination()
        paginator.page_size = 20
        rows = job.customer_receipts.select_related("event").prefetch_related(
            Prefetch("event__movements", queryset=AccountMovement.objects.select_related("account"), to_attr="prefetched_movements"),
            Prefetch(
                "corrections",
                queryset=GarageReceiptCorrection.objects.select_related("replacement_event", "previous_event").prefetch_related(
                    Prefetch("replacement_event__movements", queryset=AccountMovement.objects.select_related("account"), to_attr="prefetched_movements"),
                ).order_by("-version"),
                to_attr="ordered_corrections",
            ),
        ).order_by("created_at", "id")
        page = paginator.paginate_queryset(rows, request, view=self)
        return paginator.get_paginated_response([services.receipt_data(receipt) for receipt in page])

    def post(self, request, company_id, job_id):
        serializer = CustomerReceiptSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.record_receipt(actor=request.user, company_id=company_id, job_id=job_id, key=request.headers.get("Idempotency-Key"), path=request.path, **serializer.validated_data)
        return Response(result.body, status=result.status)


class GarageReceiptCorrectionView(GarageView):
    def get(self, request, company_id, job_id, receipt_id):
        if set(request.query_params) - {"page"}:
            raise serializers.ValidationError({"query": "Unsupported query parameter."})
        from rest_framework.exceptions import NotFound
        job = services.get_job(actor=request.user, company_id=company_id, job_id=job_id)
        receipt = job.customer_receipts.filter(pk=receipt_id).first()
        if receipt is None:
            raise NotFound("Garage receipt not found.")
        paginator = PageNumberPagination()
        paginator.page_size = 20
        rows = receipt.corrections.select_related("previous_event", "replacement_event").order_by("version")
        page = paginator.paginate_queryset(rows, request, view=self)
        return paginator.get_paginated_response([{"id": str(row.pk), "version": row.version,
            "previous_amount": format(row.previous_event.amount, ".2f"), "replacement_amount": format(row.replacement_event.amount, ".2f") if row.replacement_event else None,
            "reason": row.reason, "actor_id": str(row.actor_id), "created_at": row.created_at.isoformat()} for row in page])

    def post(self, request, company_id, job_id, receipt_id):
        serializer = LabourPaymentCorrectionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        result = services.correct_receipt(actor=request.user, company_id=company_id, job_id=job_id, receipt_id=receipt_id,
            expected_event_id=data["expected_event_id"], outcome=data["outcome"], reason=data["reason"], replacement=data.get("replacement"),
            key=request.headers.get("Idempotency-Key"), path=request.path)
        return Response(result.body, status=result.status)


class JobCustomerCostView(GarageView):
    def get(self, request, company_id, job_id):
        if set(request.query_params) - {"page"}:
            raise serializers.ValidationError({"query": "Unsupported query parameter."})
        job = services.get_job(actor=request.user, company_id=company_id, job_id=job_id)
        paginator = PageNumberPagination()
        paginator.page_size = 20
        amount_field = DecimalField(max_digits=38, decimal_places=2)
        original = GarageCustomerCostPayment.objects.filter(cost_id=OuterRef("pk")).order_by().values("cost_id").annotate(total=Sum("event__amount")).values("total")
        adjustments = GarageCustomerCostPaymentCorrection.objects.filter(payment__cost_id=OuterRef("pk")).order_by().values("payment__cost_id").annotate(
            total=Sum(Coalesce(F("replacement_event__amount"), Value(Decimal("0.00")), output_field=amount_field) - F("previous_event__amount"))).values("total")
        refunds = GarageCustomerCostRefund.objects.filter(cost_id=OuterRef("pk")).order_by().values("cost_id").annotate(total=Sum("applied_amount")).values("total")
        paid = ExpressionWrapper(Coalesce(Subquery(original, output_field=amount_field), Value(Decimal("0.00")), output_field=amount_field) +
                                 Coalesce(Subquery(adjustments, output_field=amount_field), Value(Decimal("0.00")), output_field=amount_field), output_field=amount_field)
        rows = job.customer_costs.select_related("inventory_product", "category", "cancellation").annotate(calculated_paid=paid,
            calculated_refunded=Coalesce(Subquery(refunds, output_field=amount_field), Value(Decimal("0.00")), output_field=amount_field)
        ).prefetch_related("corrections", "corrections__category", "stock_movements").order_by("created_at", "id")
        page = paginator.paginate_queryset(rows, request, view=self)
        return paginator.get_paginated_response([services.customer_cost_data(cost) for cost in page])

    def post(self, request, company_id, job_id):
        serializer = CustomerCostSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.write_customer_cost(actor=request.user, company_id=company_id, job_id=job_id, key=request.headers.get("Idempotency-Key"), path=request.path, **serializer.validated_data)
        return Response(result.body, status=result.status)


class JobCustomerCostBatchView(GarageView):
    def post(self, request, company_id, job_id):
        serializer = CustomerCostBatchSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.write_customer_costs_batch(
            actor=request.user,
            company_id=company_id,
            job_id=job_id,
            items=serializer.validated_data["items"],
            key=request.headers.get("Idempotency-Key"),
            path=request.path,
        )
        return Response(result.body, status=result.status)


class JobCustomerCostRefundPreviewView(GarageView):
    def get(self, request, company_id, job_id, cost_id):
        if set(request.query_params) != {"amount"} or len(request.query_params.getlist("amount")) != 1:
            raise serializers.ValidationError({"query": "Provide one amount only."})
        serializer = CustomerCostRefundPreviewSerializer(data=request.query_params)
        serializer.is_valid(raise_exception=True)
        return Response(services.preview_customer_cost_refund(actor=request.user, company_id=company_id, job_id=job_id,
            cost_id=cost_id, amount=serializer.validated_data["amount"]))


class JobCustomerCostRefundView(GarageView):
    def get(self, request, company_id, job_id, cost_id):
        if set(request.query_params) - {"page"}:
            raise serializers.ValidationError({"query": "Unsupported query parameter."})
        job = services.get_job(actor=request.user, company_id=company_id, job_id=job_id)
        cost = job.customer_costs.filter(pk=cost_id).first()
        if cost is None:
            from rest_framework.exceptions import NotFound
            raise NotFound("Customer Job cost not found.")
        paginator = PageNumberPagination()
        paginator.page_size = 20
        applications = AccountingApplication.objects.filter(effect_sign=1).select_related("target_event").order_by("id")
        rows = cost.refunds.select_related("event").prefetch_related(
            Prefetch("event__source_applications", queryset=applications, to_attr="refund_applications")
        ).order_by("created_at", "id")
        page = paginator.paginate_queryset(rows, request, view=self)
        results = []
        for refund in page:
            linked = getattr(refund.event, "refund_applications", [])
            income_event = linked[0].target_event if linked else None
            results.append(services.customer_cost_refund_data(refund, income_event=income_event))
        return paginator.get_paginated_response(results)

    def post(self, request, company_id, job_id, cost_id):
        serializer = CustomerCostRefundSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.create_customer_cost_refund(
            actor=request.user, company_id=company_id, job_id=job_id, cost_id=cost_id,
            key=request.headers.get("Idempotency-Key"), path=request.path,
            **serializer.validated_data,
        )
        return Response(result.body, status=result.status)


class JobCustomerCostPaymentView(GarageView):
    def get(self, request, company_id, job_id, cost_id):
        if set(request.query_params) - {"page"}:
            raise serializers.ValidationError({"query": "Unsupported query parameter."})
        from rest_framework.exceptions import NotFound
        job = services.get_job(actor=request.user, company_id=company_id, job_id=job_id)
        cost = job.customer_costs.filter(pk=cost_id).first()
        if cost is None:
            raise NotFound("Customer Job cost not found.")
        paginator = PageNumberPagination()
        paginator.page_size = 20
        rows = cost.payments.select_related("event").prefetch_related(
            Prefetch("event__movements", queryset=AccountMovement.objects.select_related("account"), to_attr="prefetched_movements"),
            Prefetch(
                "corrections",
                queryset=GarageCustomerCostPaymentCorrection.objects.select_related("previous_event", "replacement_event").prefetch_related(
                    Prefetch("replacement_event__movements", queryset=AccountMovement.objects.select_related("account"), to_attr="prefetched_movements"),
                ).order_by("-version"),
                to_attr="ordered_corrections",
            ),
        ).order_by("created_at", "id")
        page = paginator.paginate_queryset(rows, request, view=self)
        return paginator.get_paginated_response([services.customer_cost_payment_data(payment) for payment in page])

    def post(self, request, company_id, job_id, cost_id):
        serializer = CustomerCostPaymentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.pay_customer_cost(actor=request.user, company_id=company_id, job_id=job_id, cost_id=cost_id,
            key=request.headers.get("Idempotency-Key"), path=request.path, **serializer.validated_data)
        return Response(result.body, status=result.status)


class JobCustomerCostPaymentCorrectionView(GarageView):
    def get(self, request, company_id, job_id, cost_id, payment_id):
        if set(request.query_params) - {"page"}:
            raise serializers.ValidationError({"query": "Unsupported query parameter."})
        from rest_framework.exceptions import NotFound
        job = services.get_job(actor=request.user, company_id=company_id, job_id=job_id)
        payment = GarageCustomerCostPayment.objects.filter(cost__job=job, cost_id=cost_id, pk=payment_id).first()
        if payment is None:
            raise NotFound("Customer Job cost payment not found.")
        paginator = PageNumberPagination()
        paginator.page_size = 20
        page = paginator.paginate_queryset(payment.corrections.select_related("previous_event", "replacement_event").order_by("version"), request, view=self)
        return paginator.get_paginated_response([{"id": str(row.pk), "version": row.version, "previous_amount": format(row.previous_event.amount, ".2f"),
            "replacement_amount": format(row.replacement_event.amount, ".2f") if row.replacement_event else None,
            "reason": row.reason, "actor_id": str(row.actor_id), "created_at": row.created_at.isoformat()} for row in page])

    def post(self, request, company_id, job_id, cost_id, payment_id):
        serializer = LabourPaymentCorrectionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        result = services.correct_customer_cost_payment(actor=request.user, company_id=company_id, job_id=job_id, cost_id=cost_id,
            payment_id=payment_id, expected_event_id=data["expected_event_id"], outcome=data["outcome"], reason=data["reason"], replacement=data.get("replacement"),
            key=request.headers.get("Idempotency-Key"), path=request.path)
        return Response(result.body, status=result.status)


class JobCustomerCostCorrectionView(GarageView):
    def get(self, request, company_id, job_id, cost_id):
        if set(request.query_params) - {"page"}:
            raise serializers.ValidationError({"query": "Unsupported query parameter."})
        from rest_framework.exceptions import NotFound
        job = services.get_job(actor=request.user, company_id=company_id, job_id=job_id)
        cost = job.customer_costs.filter(pk=cost_id).first()
        if cost is None:
            raise NotFound("Customer Job cost not found.")
        paginator = PageNumberPagination()
        paginator.page_size = 20
        page = paginator.paginate_queryset(cost.corrections.order_by("version"), request, view=self)
        return paginator.get_paginated_response([{"id": str(row.pk), "version": row.version, "amount": format(row.amount, ".2f"), "reason": row.reason, "actor_id": str(row.actor_id), "created_at": row.created_at.isoformat()} for row in page])

    def post(self, request, company_id, job_id, cost_id):
        serializer = CustomerCostCorrectionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.write_customer_cost(actor=request.user, company_id=company_id, job_id=job_id, cost_id=cost_id, key=request.headers.get("Idempotency-Key"), path=request.path, **serializer.validated_data)
        return Response(result.body, status=result.status)


class JobCustomerCostCancelView(GarageView):
    def post(self, request, company_id, job_id, cost_id):
        serializer = CustomerCostCancelSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.cancel_customer_cost(
            actor=request.user,
            company_id=company_id,
            job_id=job_id,
            cost_id=cost_id,
            reason=serializer.validated_data["reason"],
            key=request.headers.get("Idempotency-Key"),
            path=request.path,
        )
        return Response(result.body, status=result.status)


class JobCustomerCostSupplierReturnView(GarageView):
    def post(self, request, company_id, job_id, cost_id):
        serializer = CustomerCostSupplierReturnSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.supplier_return_customer_cost(
            actor=request.user,
            company_id=company_id,
            job_id=job_id,
            cost_id=cost_id,
            key=request.headers.get("Idempotency-Key"),
            path=request.path,
            **serializer.validated_data,
        )
        return Response(result.body, status=result.status)
