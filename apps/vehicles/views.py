from rest_framework.exceptions import ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from django.db.models import Exists, OuterRef, Subquery, Sum
from django.db.models.functions import Coalesce

from apps.vehicles import services
from apps.vehicles.models import VehicleExpenseCorrection
from apps.inventory.models import StockMovement
from apps.investment import services as investment_services
from apps.investment.serializers import VehicleResultConfirmationSerializer

from .serializers import (
    VehicleBranchMoveSerializer,
    VehicleListQuerySerializer,
    VehiclePurchasePaymentSerializer,
    VehiclePurchaseWriteSerializer,
    VehicleExpenseBatchCreateSerializer,
    VehicleExpensePaymentSerializer,
    VehicleExpenseRefundSerializer,
    VehicleExpenseWriteSerializer,
    VehicleExpenseCorrectionSerializer,
    VehicleExpenseReversalSerializer,
    VehicleExpenseSupplierReturnSerializer,
    VehiclePurchaseRefundSerializer,
    VehiclePurchaseCorrectionSerializer,
    VehiclePurchaseReversalSerializer,
    VehiclePurchaseShareAgreementAttachSerializer,
    VehicleInvestorReassignSerializer,
    VehicleSaleCorrectionSerializer,
    VehicleSaleHandoverSerializer,
    VehicleSaleReceiptSerializer,
    VehicleSaleRefundSerializer,
    VehicleSaleReversalSerializer,
    VehicleSaleWriteSerializer,
    VehicleRegisterQuerySerializer,
    StockVehiclePurchaseWriteSerializer,
    VehicleWriteSerializer,
    VehicleDeactivateSerializer,
    VehicleInvestorResponsibilityEndSerializer,
)


def _query(query_params):
    serializer = VehicleListQuerySerializer(data=query_params)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


class VehicleAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "private, no-store, max-age=0"
        response["Pragma"] = "no-cache"
        response["Vary"] = "Cookie"
        return response

    def paginate(self, rows, serializer):
        paginator = PageNumberPagination()
        paginator.page_size = 20
        page = paginator.paginate_queryset(rows, self.request, view=self)
        return paginator.get_paginated_response([serializer(row) for row in page])


class VehicleListCreateView(VehicleAPIView):
    def get(self, request, company_id):
        if set(request.query_params) - {"page", "branch_id", "investor_id", "search", "is_sold", "has_workers", "work_date", "context"}:
            raise ValidationError({"query": "Unsupported query parameter."})
        filters = _query(request.query_params)
        rows = services.list_vehicles(
            actor=request.user, company_id=company_id, **filters
        )
        return self.paginate(rows, services._vehicle_data)

    def post(self, request, company_id):
        serializer = VehicleWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        if "branch_id" not in data:
            raise ValidationError({"branch_id": "A Branch is required."})
        result = services.create_vehicle(
            actor=request.user,
            company_id=company_id,
            key=request.headers.get("Idempotency-Key"),
            path=request.path,
            branch_id=data["branch_id"],
            registration=data["registration"],
            model=data["model"],
            image=data.get("image"),
        )
        return Response(result.body, status=result.status)


class StockVehiclePurchaseCreateView(VehicleAPIView):
    def post(self, request, company_id):
        serializer = StockVehiclePurchaseWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.create_stock_vehicle_with_purchase(
            actor=request.user,
            company_id=company_id,
            key=request.headers.get("Idempotency-Key"),
            path=request.path,
            **serializer.validated_data,
        )
        return Response(result.body, status=result.status)


class VehicleRegisterProjectionView(VehicleAPIView):
    def get(self, request, company_id):
        query = VehicleRegisterQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        filters = query.validated_data
        summary, rows, page = services.vehicle_register_projection(
            actor=request.user,
            company_id=company_id,
            branch_id=filters.get("branch_id"),
            investor_id=filters.get("investor_id"),
            search=filters.get("search", ""),
            context=filters["context"],
            status=filters["status"],
            has_workers=filters.get("has_workers"),
            work_date=filters.get("work_date"),
            page=filters["page"],
        )

        def page_link(number):
            if number is None:
                return None
            params = request.query_params.copy()
            params["page"] = str(number)
            return request.build_absolute_uri(f"{request.path}?{params.urlencode()}")

        return Response({
            "company_id": str(company_id),
            "branch_id": str(filters["branch_id"]) if filters.get("branch_id") else None,
            "count": page["count"],
            "next": page_link(page["page"] + 1 if page["has_next"] else None),
            "previous": page_link(page["page"] - 1 if page["has_previous"] else None),
            "results": rows,
            "summary": summary,
        })


class VehicleOperationalSummaryView(VehicleAPIView):
    def get(self, request, company_id):
        if set(request.query_params) - {"branch_id"}:
            raise ValidationError({"query": "Only the branch filter is supported."})
        filters = _query(request.query_params)
        return Response(
            services.operational_summary(
                actor=request.user,
                company_id=company_id,
                branch_id=filters.get("branch_id"),
            )
        )


class VehicleDetailView(VehicleAPIView):
    def get(self, request, company_id, vehicle_id):
        if request.query_params:
            raise ValidationError({"query": "No filters are supported."})
        return Response(
            services.get_vehicle(
                actor=request.user, company_id=company_id, vehicle_id=vehicle_id
            )
        )

    def patch(self, request, company_id, vehicle_id):
        serializer = VehicleWriteSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        if "branch_id" in values:
            raise ValidationError({"branch_id": "Use the Branch movement endpoint."})
        if not values:
            raise ValidationError({"detail": "At least one Vehicle field is required."})
        result = services.update_vehicle(
            actor=request.user,
            company_id=company_id,
            vehicle_id=vehicle_id,
            key=request.headers.get("Idempotency-Key"),
            path=request.path,
            values=values,
        )
        return Response(result.body, status=result.status)


class VehicleDeactivateView(VehicleAPIView):
    def post(self, request, company_id, vehicle_id):
        serializer = VehicleDeactivateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.deactivate_vehicle(
            actor=request.user,
            company_id=company_id,
            vehicle_id=vehicle_id,
            key=request.headers.get("Idempotency-Key"),
            path=request.path,
            **serializer.validated_data,
        )
        return Response(result.body, status=result.status)


class VehicleFinancialPositionView(VehicleAPIView):
    def get(self, request, company_id, vehicle_id):
        if request.query_params:
            raise ValidationError({"query": "No filters are supported."})
        return Response(services.get_vehicle_financial_position(
            actor=request.user, company_id=company_id, vehicle_id=vehicle_id,
        ))

    def post(self, request, company_id, vehicle_id):
        serializer = VehicleResultConfirmationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = investment_services.confirm_vehicle_result(
            actor=request.user, company_id=company_id, vehicle_id=vehicle_id,
            key=request.headers.get("Idempotency-Key"), path=request.path,
            **serializer.validated_data,
        )
        return Response(result.body, status=result.status)


class VehicleInvestorResponsibilityEndView(VehicleAPIView):
    def post(self, request, company_id, vehicle_id):
        serializer = VehicleInvestorResponsibilityEndSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.end_vehicle_investor_responsibility(
            actor=request.user,
            company_id=company_id,
            vehicle_id=vehicle_id,
            key=request.headers.get("Idempotency-Key"),
            path=request.path,
            **serializer.validated_data,
        )
        return Response(result.body, status=result.status)


class VehicleBranchMovementView(VehicleAPIView):
    def post(self, request, company_id, vehicle_id):
        serializer = VehicleBranchMoveSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.move_vehicle(
            actor=request.user,
            company_id=company_id,
            vehicle_id=vehicle_id,
            key=request.headers.get("Idempotency-Key"),
            path=request.path,
            **serializer.validated_data,
        )
        return Response(result.body, status=result.status)


class VehiclePurchaseListCreateView(VehicleAPIView):
    def get(self, request, company_id):
        if set(request.query_params) - {"page", "branch_id", "vehicle_id", "include_reversed"}:
            raise ValidationError({"query": "Unsupported query parameter."})
        branch_id = request.query_params.get("branch_id")
        vehicle_id = request.query_params.get("vehicle_id")
        include_reversed = (
            str(request.query_params.get("include_reversed", "")).strip().lower()
            in ("1", "true", "yes")
        )
        if branch_id:
            serializer = VehicleListQuerySerializer(data={"branch_id": branch_id})
            serializer.is_valid(raise_exception=True)
            branch_id = serializer.validated_data["branch_id"]
        if vehicle_id:
            serializer = VehicleListQuerySerializer(data={"vehicle_id": vehicle_id})
            serializer.is_valid(raise_exception=True)
            vehicle_id = serializer.validated_data["vehicle_id"]
        rows = services.list_purchases(
            actor=request.user, company_id=company_id, branch_id=branch_id,
            vehicle_id=vehicle_id, include_reversed=include_reversed,
        )
        return self.paginate(rows, services._purchase_data)

    def post(self, request, company_id):
        serializer = VehiclePurchaseWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        result = services.create_purchase(
            actor=request.user,
            company_id=company_id,
            key=request.headers.get("Idempotency-Key"),
            path=request.path,
            **data,
        )
        return Response(result.body, status=result.status)


class VehiclePurchaseDetailView(VehicleAPIView):
    def get(self, request, company_id, purchase_id):
        if request.query_params:
            raise ValidationError({"query": "No filters are supported."})
        return Response(
            services.get_purchase(
                actor=request.user, company_id=company_id, purchase_id=purchase_id
            )
        )


class VehiclePurchaseInstallmentView(VehicleAPIView):
    def post(self, request, company_id, purchase_id):
        serializer = VehiclePurchasePaymentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.create_purchase_installment(
            actor=request.user,
            company_id=company_id,
            purchase_id=purchase_id,
            key=request.headers.get("Idempotency-Key"),
            path=request.path,
            **serializer.validated_data,
        )
        return Response(result.body, status=result.status)


class VehiclePurchaseRefundView(VehicleAPIView):
    def post(self, request, company_id, purchase_id):
        serializer = VehiclePurchaseRefundSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.create_purchase_refund(
            actor=request.user, company_id=company_id, purchase_id=purchase_id,
            key=request.headers.get("Idempotency-Key"), path=request.path,
            **serializer.validated_data,
        )
        return Response(result.body, status=result.status)


class VehiclePurchaseCorrectionView(VehicleAPIView):
    def post(self, request, company_id, purchase_id):
        serializer = VehiclePurchaseCorrectionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.correct_purchase(
            actor=request.user, company_id=company_id, purchase_id=purchase_id,
            key=request.headers.get("Idempotency-Key"), path=request.path,
            **serializer.validated_data,
        )
        return Response(result.body, status=result.status)


class VehiclePurchaseReversalView(VehicleAPIView):
    def post(self, request, company_id, purchase_id):
        serializer = VehiclePurchaseReversalSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.reverse_vehicle_purchase(
            actor=request.user, company_id=company_id, purchase_id=purchase_id,
            key=request.headers.get("Idempotency-Key"), path=request.path,
            **serializer.validated_data,
        )
        return Response(result.body, status=result.status)


class VehiclePurchaseShareAgreementAttachView(VehicleAPIView):
    def post(self, request, company_id, purchase_id):
        serializer = VehiclePurchaseShareAgreementAttachSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.attach_purchase_share_agreement(
            actor=request.user, company_id=company_id, purchase_id=purchase_id,
            key=request.headers.get("Idempotency-Key"), path=request.path,
            **serializer.validated_data,
        )
        return Response(result.body, status=result.status)


class VehicleInvestorReassignView(VehicleAPIView):
    def post(self, request, company_id, vehicle_id):
        serializer = VehicleInvestorReassignSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.reassign_vehicle_investor(
            actor=request.user, company_id=company_id, vehicle_id=vehicle_id,
            key=request.headers.get("Idempotency-Key"), path=request.path,
            **serializer.validated_data,
        )
        return Response(result.body, status=result.status)


class VehicleExpenseListCreateView(VehicleAPIView):
    def get(self, request, company_id, vehicle_id):
        if set(request.query_params) - {"page", "branch_id"}:
            raise ValidationError({"query": "Unsupported query parameter."})
        branch_id = request.query_params.get("branch_id")
        if branch_id:
            branch_id = _query({"branch_id": branch_id})["branch_id"]
        rows = services.list_expenses(
            actor=request.user, company_id=company_id,
            vehicle_id=vehicle_id, branch_id=branch_id,
        )
        returned_expense_qs = StockMovement.objects.filter(
            vehicle_expense_id=OuterRef("pk"),
            movement_type=StockMovement.MovementType.RETURN_IN,
        )
        current_capital = VehicleExpenseCorrection.objects.filter(
            expense_id=OuterRef("pk")
        ).order_by("-version", "-id").values("running_capital_amount")[:1]
        total = rows.filter(reversal__isnull=True, is_post_settlement=False).filter(~Exists(returned_expense_qs)).order_by().aggregate(
            total=Sum(Coalesce(Subquery(current_capital), "running_capital_amount"))
        )["total"]
        response = self.paginate(rows, services._expense_data)
        response.data["running_capital_total"] = format(total or 0, ".2f")
        return response

    def post(self, request, company_id, vehicle_id):
        serializer = VehicleExpenseWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.create_vehicle_expense(
            actor=request.user,
            company_id=company_id,
            vehicle_id=vehicle_id,
            key=request.headers.get("Idempotency-Key"),
            path=request.path,
            **serializer.validated_data,
        )
        return Response(result.body, status=result.status)


class VehicleExpenseBatchCreateView(VehicleAPIView):
    def post(self, request, company_id, vehicle_id):
        serializer = VehicleExpenseBatchCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.create_vehicle_expenses_batch(
            actor=request.user,
            company_id=company_id,
            vehicle_id=vehicle_id,
            key=request.headers.get("Idempotency-Key"),
            path=request.path,
            items=serializer.validated_data["items"],
        )
        return Response(result.body, status=result.status)


class VehicleExpenseDetailView(VehicleAPIView):
    def get(self, request, company_id, expense_id):
        if request.query_params:
            raise ValidationError({"query": "No filters are supported."})
        return Response(services.get_expense(
            actor=request.user, company_id=company_id, expense_id=expense_id
        ))


class VehicleExpenseInstallmentView(VehicleAPIView):
    def post(self, request, company_id, expense_id):
        serializer = VehicleExpensePaymentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.create_expense_installment(
            actor=request.user, company_id=company_id, expense_id=expense_id,
            key=request.headers.get("Idempotency-Key"), path=request.path,
            **serializer.validated_data,
        )
        return Response(result.body, status=result.status)


class VehicleExpenseRefundView(VehicleAPIView):
    def post(self, request, company_id, expense_id):
        serializer = VehicleExpenseRefundSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.create_expense_refund(
            actor=request.user, company_id=company_id, expense_id=expense_id,
            key=request.headers.get("Idempotency-Key"), path=request.path,
            **serializer.validated_data,
        )
        return Response(result.body, status=result.status)


class VehicleExpenseCorrectionView(VehicleAPIView):
    def post(self, request, company_id, expense_id):
        serializer = VehicleExpenseCorrectionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.correct_vehicle_expense(
            actor=request.user, company_id=company_id, expense_id=expense_id,
            key=request.headers.get("Idempotency-Key"), path=request.path,
            **serializer.validated_data,
        )
        return Response(result.body, status=result.status)


class VehicleExpenseReversalView(VehicleAPIView):
    def post(self, request, company_id, expense_id):
        serializer = VehicleExpenseReversalSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.reverse_vehicle_expense(
            actor=request.user, company_id=company_id, expense_id=expense_id,
            key=request.headers.get("Idempotency-Key"), path=request.path,
            **serializer.validated_data,
        )
        return Response(result.body, status=result.status)


class VehicleExpenseSupplierReturnView(VehicleAPIView):
    def post(self, request, company_id, expense_id):
        serializer = VehicleExpenseSupplierReturnSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.supplier_return_vehicle_expense(
            actor=request.user,
            company_id=company_id,
            expense_id=expense_id,
            key=request.headers.get("Idempotency-Key"),
            path=request.path,
            **serializer.validated_data,
        )
        return Response(result.body, status=result.status)


class VehicleSaleListCreateView(VehicleAPIView):
    def get(self, request, company_id):
        if set(request.query_params) - {"page", "branch_id", "investor_id", "search", "include_reversed"}:
            raise ValidationError({"query": "Unsupported query parameter."})
        filter_data = {
            key: request.query_params[key]
            for key in ("branch_id", "investor_id", "search")
            if request.query_params.get(key)
        }
        filters = _query(filter_data) if filter_data else {}
        include_reversed = (
            str(request.query_params.get("include_reversed", "")).strip().lower()
            in ("1", "true", "yes")
        )
        return self.paginate(
            services.list_sales(
                actor=request.user,
                company_id=company_id,
                branch_id=filters.get("branch_id"),
                investor_id=filters.get("investor_id"),
                search=filters.get("search", ""),
                include_reversed=include_reversed,
            ),
            services._sale_data,
        )

    def post(self, request, company_id):
        serializer = VehicleSaleWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.create_sale(
            actor=request.user, company_id=company_id,
            key=request.headers.get("Idempotency-Key"), path=request.path,
            **serializer.validated_data,
        )
        return Response(result.body, status=result.status)


class VehicleSaleDetailView(VehicleAPIView):
    def get(self, request, company_id, sale_id):
        if request.query_params:
            raise ValidationError({"query": "No filters are supported."})
        return Response(services.get_sale(actor=request.user, company_id=company_id, sale_id=sale_id))


class VehicleSaleHandoverView(VehicleAPIView):
    def post(self, request, company_id, sale_id):
        serializer = VehicleSaleHandoverSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.record_sale_handover(
            actor=request.user,
            company_id=company_id,
            sale_id=sale_id,
            key=request.headers.get("Idempotency-Key"),
            path=request.path,
            **serializer.validated_data,
        )
        return Response(result.body, status=result.status)


class VehicleSaleReceiptView(VehicleAPIView):
    def post(self, request, company_id, sale_id):
        serializer = VehicleSaleReceiptSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.create_sale_receipt(
            actor=request.user, company_id=company_id, sale_id=sale_id,
            key=request.headers.get("Idempotency-Key"), path=request.path,
            **serializer.validated_data,
        )
        return Response(result.body, status=result.status)


class VehicleSaleRefundView(VehicleAPIView):
    def post(self, request, company_id, sale_id):
        serializer = VehicleSaleRefundSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.create_sale_refund(
            actor=request.user, company_id=company_id, sale_id=sale_id,
            key=request.headers.get("Idempotency-Key"), path=request.path,
            **serializer.validated_data,
        )
        return Response(result.body, status=result.status)


class VehicleSaleCorrectionView(VehicleAPIView):
    def post(self, request, company_id, sale_id):
        serializer = VehicleSaleCorrectionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.correct_sale(
            actor=request.user, company_id=company_id, sale_id=sale_id,
            key=request.headers.get("Idempotency-Key"), path=request.path,
            **serializer.validated_data,
        )
        return Response(result.body, status=result.status)


class VehicleSaleReversalView(VehicleAPIView):
    def post(self, request, company_id, sale_id):
        serializer = VehicleSaleReversalSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.reverse_vehicle_sale(
            actor=request.user, company_id=company_id, sale_id=sale_id,
            key=request.headers.get("Idempotency-Key"), path=request.path,
            **serializer.validated_data,
        )
        return Response(result.body, status=result.status)


class VehiclePaymentAccountPreferenceView(VehicleAPIView):
    def get(self, request, company_id):
        if request.query_params:
            raise ValidationError({"query": "No filters are supported."})
        return Response(services.get_payment_account_preference(actor=request.user, company_id=company_id))
