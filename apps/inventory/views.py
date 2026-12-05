from decimal import Decimal, InvalidOperation
from uuid import UUID

from django.db.models import DecimalField, ExpressionWrapper, F, Q, Sum
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.inventory import services
from apps.inventory.models import InventoryProduct, StockBatch, StockMovement
from apps.inventory.serializers import (
    InventoryProductCreateSerializer,
    InventoryProductUpdateSerializer,
    InventoryStockInSerializer,
)
from apps.tenants.selectors import current_interval


def _parse_uuid(value, field_name):
    try:
        return UUID(str(value))
    except (ValueError, TypeError) as exc:
        raise ValidationError({field_name: f"Invalid UUID for {field_name}."}) from exc


def _resolve_company_id(request, explicit_company_id=None):
    raw = explicit_company_id or request.query_params.get("company_id")
    if raw:
        return _parse_uuid(raw, "company_id")
    memberships = list(
        request.user.tenant_memberships.filter(current_interval())
        .filter(tenant__is_active=True)
        .values_list("tenant_id", flat=True)[:2]
    )
    if len(memberships) == 1:
        return memberships[0]
    raise ValidationError({"company_id": "company_id is required."})


class InventoryAPIView(APIView):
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


class InventoryProductListCreateView(InventoryAPIView):
    def get(self, request):
        allowed = {"page", "company_id", "branch_id", "search", "is_active", "low_stock_lte"}
        if set(request.query_params) - allowed:
            raise ValidationError({"query": "Unsupported query parameter."})

        company_id = _resolve_company_id(request)
        _actor, company, scope = services.resolve_inventory_company_and_scope(
            request.user, company_id
        )
        queryset = InventoryProduct.objects.filter(company=company)

        branch_id = request.query_params.get("branch_id")
        if branch_id:
            branch = services.resolve_authorized_branch(
                company,
                scope,
                _parse_uuid(branch_id, "branch_id"),
                allow_inactive=True,
            )
            queryset = queryset.filter(branch=branch)
        elif not scope.is_company_reader:
            queryset = queryset.filter(branch_id__in=scope.allowed_branch_ids)

        search = (request.query_params.get("search") or "").strip()
        if search:
            queryset = queryset.filter(
                Q(name__icontains=search) | Q(sku__icontains=search)
            )

        is_active = request.query_params.get("is_active")
        if is_active is not None:
            lowered = is_active.lower()
            if lowered in ("true", "1"):
                queryset = queryset.filter(is_active=True)
            elif lowered in ("false", "0"):
                queryset = queryset.filter(is_active=False)
            else:
                raise ValidationError({"is_active": "Must be true or false."})

        low_stock_lte = request.query_params.get("low_stock_lte")
        if low_stock_lte is not None:
            try:
                threshold = Decimal(low_stock_lte)
            except (InvalidOperation, TypeError) as exc:
                raise ValidationError({"low_stock_lte": "Must be a valid number."}) from exc
            queryset = queryset.filter(stock_qty__lte=threshold)

        total_products = queryset.count()
        low_stock_count = queryset.filter(stock_qty__gt=0, stock_qty__lte=5).count()
        out_of_stock_count = queryset.filter(stock_qty__lte=0).count()
        value_field = DecimalField(max_digits=20, decimal_places=2)
        total_stock_value = (
            StockBatch.objects.filter(product__in=queryset, remaining_qty__gt=0).aggregate(
                total=Sum(
                    ExpressionWrapper(
                        F("remaining_qty") * F("unit_purchase_price"),
                        output_field=value_field,
                    )
                )
            )["total"]
            or Decimal("0.00")
        )
        response = self.paginate(queryset.order_by("-created_at", "-id"), services.product_data)
        response.data["summary"] = {
            "total_products": total_products,
            "low_stock_count": low_stock_count,
            "out_of_stock_count": out_of_stock_count,
            "total_stock_value": format(Decimal(total_stock_value).quantize(Decimal("0.01")), ".2f"),
        }
        return response

    def post(self, request):
        serializer = InventoryProductCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        company_id = _resolve_company_id(request, data.pop("company_id", None))
        actor, company, scope = services.resolve_inventory_company_and_scope(
            request.user, company_id
        )
        branch = services.resolve_authorized_branch(
            company, scope, data.pop("branch_id")
        )
        status_code, body = services.execute_inventory_idempotent_write(
            actor=actor,
            company=company,
            branch=branch,
            method="POST",
            path=request.path,
            key=request.headers.get("Idempotency-Key"),
            body={"company_id": str(company.pk), "branch_id": str(branch.pk), **data},
            operation=lambda: (
                201,
                services.product_data(services.create_product(actor, company, branch, **data)),
            ),
        )
        return Response(body, status=status_code)


class InventoryProductDetailView(InventoryAPIView):
    def _get_product(self, request, product_id, explicit_company_id=None):
        company_id = _resolve_company_id(request, explicit_company_id)
        actor, company, scope = services.resolve_inventory_company_and_scope(
            request.user, company_id
        )
        product = InventoryProduct.objects.filter(
            pk=product_id, company=company
        ).first()
        if product is None:
            raise NotFound("Inventory product not found.")
        if not scope.is_company_reader and product.branch_id not in scope.allowed_branch_ids:
            raise NotFound("Inventory product not found.")
        return actor, company, scope, product

    def get(self, request, product_id):
        if set(request.query_params) - {"company_id"}:
            raise ValidationError({"query": "Unsupported query parameter."})
        _actor, _company, _scope, product = self._get_product(request, product_id)
        return Response(services.product_data(product))

    def patch(self, request, product_id):
        if "stock_qty" in request.data:
            raise ValidationError(
                {"stock_qty": "Direct stock_qty updates are forbidden; use stock-in."}
            )
        serializer = InventoryProductUpdateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        explicit_company = data.pop("company_id", None)
        actor, company, scope, product = self._get_product(
            request, product_id, explicit_company_id=explicit_company
        )
        branch = services.resolve_authorized_branch(company, scope, product.branch_id)
        status_code, body = services.execute_inventory_idempotent_write(
            actor=actor,
            company=company,
            branch=branch,
            method="PATCH",
            path=request.path,
            key=request.headers.get("Idempotency-Key"),
            body={"product_id": str(product.pk), **data},
            operation=lambda: (
                200,
                services.product_data(services.update_product(actor, product, data)),
            ),
        )
        return Response(body, status=status_code)


class InventoryProductStockInView(InventoryAPIView):
    def post(self, request, product_id):
        serializer = InventoryStockInSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        company_id = _resolve_company_id(request, data.pop("company_id", None))
        actor, company, scope = services.resolve_inventory_company_and_scope(
            request.user, company_id
        )
        product_row = InventoryProduct.objects.filter(
            pk=product_id, company=company
        ).first()
        if product_row is None:
            raise NotFound("Inventory product not found.")
        branch = services.resolve_authorized_branch(
            company, scope, product_row.branch_id
        )
        status_code, body = services.execute_inventory_idempotent_write(
            actor=actor,
            company=company,
            branch=branch,
            method="POST",
            path=request.path,
            key=request.headers.get("Idempotency-Key"),
            body={"product_id": str(product_row.pk), **data},
            operation=lambda: (
                lambda product, movement: (
                    201,
                    {
                        "product": services.product_data(product),
                        "movement": services.movement_data(movement),
                    },
                )
            )(*services.record_stock_in(actor, product_row.pk, company, branch, **data)),
        )
        return Response(body, status=status_code)


class InventoryMovementListView(InventoryAPIView):
    def get(self, request):
        allowed = {"page", "company_id", "branch_id", "product_id", "movement_type"}
        if set(request.query_params) - allowed:
            raise ValidationError({"query": "Unsupported query parameter."})

        company_id = _resolve_company_id(request)
        _actor, company, scope = services.resolve_inventory_company_and_scope(
            request.user, company_id
        )
        queryset = StockMovement.objects.filter(company=company).select_related("product")

        branch_id = request.query_params.get("branch_id")
        if branch_id:
            branch = services.resolve_authorized_branch(
                company,
                scope,
                _parse_uuid(branch_id, "branch_id"),
                allow_inactive=True,
            )
            queryset = queryset.filter(branch=branch)
        elif not scope.is_company_reader:
            queryset = queryset.filter(branch_id__in=scope.allowed_branch_ids)

        product_id = request.query_params.get("product_id")
        if product_id:
            queryset = queryset.filter(product_id=_parse_uuid(product_id, "product_id"))

        movement_type = request.query_params.get("movement_type")
        if movement_type:
            if movement_type not in StockMovement.MovementType.values:
                raise ValidationError({"movement_type": "Invalid movement_type."})
            queryset = queryset.filter(movement_type=movement_type)

        return self.paginate(
            queryset.order_by("-created_at", "-id"), services.movement_data
        )
