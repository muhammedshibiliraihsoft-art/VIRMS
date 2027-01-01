from decimal import Decimal, InvalidOperation, localcontext
from uuid import UUID

from django.db.models import DecimalField, ExpressionWrapper, F, Q, Sum
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.inventory import services
from apps.inventory.models import (
    InventoryProduct,
    StockBatch,
    StockMovement,
    Supplier,
    SupplierLedgerEntry,
)
from apps.inventory.serializers import (
    InventoryMovementReverseSerializer,
    InventoryProductCreateSerializer,
    InventoryProductUpdateSerializer,
    InventoryStockInSerializer,
    SupplierCreateSerializer,
    SupplierLedgerEntryCreateSerializer,
    SupplierLedgerReversalSerializer,
    SupplierProductReturnSerializer,
    SupplierUpdateSerializer,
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
        queryset = InventoryProduct.objects.filter(company=company).select_related(
            "category", "default_supplier"
        )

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
        product = (
            InventoryProduct.objects.filter(pk=product_id, company=company)
            .select_related("category", "default_supplier")
            .first()
        )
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

    def delete(self, request, product_id):
        explicit_company = (
            request.data.get("company_id")
            if isinstance(request.data, dict)
            else None
        )
        actor, company, scope, product = self._get_product(
            request, product_id, explicit_company_id=explicit_company
        )
        branch = services.resolve_authorized_branch(company, scope, product.branch_id)
        status_code, body = services.execute_inventory_idempotent_write(
            actor=actor,
            company=company,
            branch=branch,
            method="DELETE",
            path=request.path,
            key=request.headers.get("Idempotency-Key"),
            body={"product_id": str(product.pk)},
            operation=lambda: (
                200,
                services.delete_product(actor, product, company),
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
        queryset = (
            StockMovement.objects.filter(company=company)
            .select_related("product")
            .prefetch_related("created_batches")
        )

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


class InventoryMovementReverseView(InventoryAPIView):
    def post(self, request, movement_id):
        serializer = InventoryMovementReverseSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        company_id = _resolve_company_id(request, data.pop("company_id", None))
        actor, company, scope = services.resolve_inventory_company_and_scope(
            request.user, company_id
        )
        movement = (
            StockMovement.objects.filter(pk=movement_id, company=company).first()
        )
        if movement is None:
            raise NotFound("Stock movement not found.")
        if not scope.is_company_reader and movement.branch_id not in scope.allowed_branch_ids:
            raise NotFound("Stock movement not found.")
        branch = services.resolve_authorized_branch(company, scope, movement.branch_id)
        status_code, body = services.execute_inventory_idempotent_write(
            actor=actor,
            company=company,
            branch=branch,
            method="POST",
            path=request.path,
            key=request.headers.get("Idempotency-Key"),
            body={"movement_id": str(movement.pk), **data},
            operation=lambda: (
                200,
                services.reverse_stock_movement(
                    actor, movement.pk, company, branch, reason=data["reason"]
                ),
            ),
        )
        return Response(body, status=status_code)


class SupplierListCreateView(InventoryAPIView):
    def get(self, request):
        allowed = {"page", "company_id", "search", "is_active"}
        if set(request.query_params) - allowed:
            raise ValidationError({"query": "Unsupported query parameter."})

        company_id = _resolve_company_id(request)
        _actor, company, _scope = services.resolve_inventory_company_and_scope(
            request.user, company_id
        )
        qs = Supplier.objects.filter(company=company).select_related("branch")
        search = (request.query_params.get("search") or "").strip()
        if search:
            qs = qs.filter(Q(name__icontains=search) | Q(phone__icontains=search))
        is_active = request.query_params.get("is_active")
        if is_active is not None:
            lowered = is_active.lower()
            if lowered in ("true", "1"):
                qs = qs.filter(is_active=True)
            elif lowered in ("false", "0"):
                qs = qs.filter(is_active=False)
            else:
                raise ValidationError({"is_active": "Must be true or false."})

        suppliers = list(qs.order_by("-is_active", "name", "id"))
        totals_map = services.supplier_totals_bulk([s.pk for s in suppliers], company)
        results = [services.supplier_data(s, totals_map.get(s.pk)) for s in suppliers]
        with localcontext() as ctx:
            ctx.prec = 80
            summary = {
                "total_suppliers": len(suppliers),
                "active_suppliers": sum(1 for s in suppliers if s.is_active),
                "total_purchased": format(
                    sum((totals_map[s.pk]["total_purchased"] for s in suppliers), Decimal("0.00")),
                    ".2f",
                ),
                "total_paid": format(
                    sum((totals_map[s.pk]["total_paid"] for s in suppliers), Decimal("0.00")),
                    ".2f",
                ),
                "total_returned": format(
                    sum((totals_map[s.pk]["total_returned"] for s in suppliers), Decimal("0.00")),
                    ".2f",
                ),
                "total_balance_due": format(
                    sum((totals_map[s.pk]["balance_due"] for s in suppliers), Decimal("0.00")),
                    ".2f",
                ),
                "total_receivable_balance": format(
                    sum((totals_map[s.pk]["receivable_balance"] for s in suppliers), Decimal("0.00")),
                    ".2f",
                ),
            }
        return Response({"results": results, "count": len(results), "summary": summary})

    def post(self, request):
        serializer = SupplierCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        company_id = _resolve_company_id(request, data.pop("company_id", None))
        branch_id = data.pop("branch_id", None)
        actor, company, scope = services.resolve_inventory_company_and_scope(
            request.user, company_id
        )
        branch = (
            services.resolve_authorized_branch(company, scope, branch_id)
            if branch_id
            else None
        )
        status_code, body = services.execute_inventory_idempotent_write(
            actor=actor,
            company=company,
            branch=branch,
            method="POST",
            path=request.path,
            key=request.headers.get("Idempotency-Key"),
            body=data,
            allow_company_wide=True,
            operation=lambda: (
                201,
                services.supplier_data(
                    services.create_supplier(actor, company, branch, **data)
                ),
            ),
        )
        return Response(body, status=status_code)


class SupplierDetailUpdateView(InventoryAPIView):
    def get(self, request, supplier_id):
        if set(request.query_params) - {"company_id"}:
            raise ValidationError({"query": "Unsupported query parameter."})
        company_id = _resolve_company_id(request)
        _actor, company, _scope = services.resolve_inventory_company_and_scope(
            request.user, company_id
        )
        supplier = (
            Supplier.objects.select_related("branch")
            .filter(pk=supplier_id, company=company)
            .first()
        )
        if supplier is None:
            raise NotFound("Shop / Supplier not found.")
        return Response(services.supplier_data(supplier))

    def patch(self, request, supplier_id):
        serializer = SupplierUpdateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        company_id = _resolve_company_id(request, data.pop("company_id", None))
        actor, company, _scope = services.resolve_inventory_company_and_scope(
            request.user, company_id
        )
        supplier = (
            Supplier.objects.select_related("branch")
            .filter(pk=supplier_id, company=company)
            .first()
        )
        if supplier is None:
            raise NotFound("Shop / Supplier not found.")
        status_code, body = services.execute_inventory_idempotent_write(
            actor=actor,
            company=company,
            branch=supplier.branch,
            method="PATCH",
            path=request.path,
            key=request.headers.get("Idempotency-Key"),
            body={"supplier_id": str(supplier.pk), **data},
            allow_company_wide=True,
            operation=lambda: (
                200,
                services.supplier_data(services.update_supplier(actor, supplier, data)),
            ),
        )
        return Response(body, status=status_code)

    def delete(self, request, supplier_id):
        explicit_company = (
            request.data.get("company_id")
            if isinstance(request.data, dict)
            else None
        )
        company_id = _resolve_company_id(request, explicit_company)
        actor, company, _scope = services.resolve_inventory_company_and_scope(
            request.user, company_id
        )
        supplier = (
            Supplier.objects.select_related("branch")
            .filter(pk=supplier_id, company=company)
            .first()
        )
        if supplier is None:
            raise NotFound("Shop / Supplier not found.")
        status_code, body = services.execute_inventory_idempotent_write(
            actor=actor,
            company=company,
            branch=supplier.branch,
            method="DELETE",
            path=request.path,
            key=request.headers.get("Idempotency-Key"),
            body={"supplier_id": str(supplier.pk)},
            allow_company_wide=True,
            operation=lambda: (
                200,
                services.delete_supplier(actor, supplier, company),
            ),
        )
        return Response(body, status=status_code)


class SupplierLedgerEntryListCreateView(InventoryAPIView):
    def get(self, request, supplier_id):
        allowed = {"company_id"}
        if set(request.query_params) - allowed:
            raise ValidationError({"query": "Unsupported query parameter."})
        company_id = _resolve_company_id(request)
        _actor, company, _scope = services.resolve_inventory_company_and_scope(
            request.user, company_id
        )
        supplier = (
            Supplier.objects.select_related("branch")
            .filter(pk=supplier_id, company=company)
            .first()
        )
        if supplier is None:
            raise NotFound("Shop / Supplier not found.")
        entries = list(
            SupplierLedgerEntry.objects.filter(company=company, supplier=supplier)
            .select_related("reversal")
            .order_by("effective_at", "created_at", "id")
        )
        running = services._q2(supplier.opening_balance or Decimal("0.00"))
        rows = []
        with localcontext() as ctx:
            ctx.prec = 80
            for entry in entries:
                is_rev = hasattr(entry, "reversal")
                if not is_rev:
                    if entry.entry_type == SupplierLedgerEntry.EntryType.PURCHASE:
                        running += entry.amount
                    else:
                        running -= entry.amount
                rows.append(services.supplier_entry_data(entry, running))
        rows.reverse()
        return Response(
            {
                "supplier": services.supplier_data(supplier),
                "results": rows,
                "count": len(rows),
            }
        )

    def post(self, request, supplier_id):
        serializer = SupplierLedgerEntryCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        company_id = _resolve_company_id(request, data.pop("company_id", None))
        branch_id = data.pop("branch_id", None)
        actor, company, scope = services.resolve_inventory_company_and_scope(
            request.user, company_id
        )
        supplier = Supplier.objects.filter(pk=supplier_id, company=company).first()
        if supplier is None:
            raise NotFound("Shop / Supplier not found.")
        branch = (
            services.resolve_authorized_branch(company, scope, branch_id)
            if branch_id
            else supplier.branch
        )

        def _op():
            sup, entry, paired, totals = services.record_supplier_entry(
                actor, supplier.pk, company, branch, **data
            )
            return (
                201,
                {
                    "supplier": services.supplier_data(sup, totals),
                    "entry": services.supplier_entry_data(entry),
                    "paired_payment": (
                        services.supplier_entry_data(paired) if paired is not None else None
                    ),
                },
            )

        status_code, body = services.execute_inventory_idempotent_write(
            actor=actor,
            company=company,
            branch=branch,
            method="POST",
            path=request.path,
            key=request.headers.get("Idempotency-Key"),
            body={"supplier_id": str(supplier.pk), **data},
            allow_company_wide=True,
            operation=_op,
        )
        return Response(body, status=status_code)


class SupplierLedgerEntryReverseView(InventoryAPIView):
    def post(self, request, supplier_id, entry_id):
        serializer = SupplierLedgerReversalSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        company_id = _resolve_company_id(request, data.pop("company_id", None))
        actor, company, _scope = services.resolve_inventory_company_and_scope(
            request.user, company_id
        )
        supplier = Supplier.objects.filter(pk=supplier_id, company=company).first()
        if supplier is None:
            raise NotFound("Shop / Supplier not found.")

        def _op():
            sup, entry, reversal, totals = services.reverse_supplier_entry(
                actor, supplier.pk, entry_id, company, reason=data["reason"]
            )
            return (
                200,
                {
                    "supplier": services.supplier_data(sup, totals),
                    "entry": services.supplier_entry_data(entry),
                    "reversal_id": str(reversal.pk),
                },
            )

        status_code, body = services.execute_inventory_idempotent_write(
            actor=actor,
            company=company,
            branch=supplier.branch,
            method="POST",
            path=request.path,
            key=request.headers.get("Idempotency-Key"),
            body={
                "supplier_id": str(supplier.pk),
                "entry_id": str(entry_id),
                **data,
            },
            allow_company_wide=True,
            operation=_op,
        )
        return Response(body, status=status_code)


class SupplierProductReturnView(InventoryAPIView):
    def post(self, request, supplier_id):
        serializer = SupplierProductReturnSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        company_id = _resolve_company_id(request, data.pop("company_id", None))
        actor, company, scope = services.resolve_inventory_company_and_scope(
            request.user, company_id
        )
        supplier = Supplier.objects.filter(pk=supplier_id, company=company).first()
        if supplier is None:
            raise NotFound("Shop / Supplier not found.")
        if (
            supplier.branch_id is not None
            and not scope.is_company_reader
            and supplier.branch_id not in scope.allowed_branch_ids
        ):
            raise NotFound("Shop / Supplier not found.")
        product_row = InventoryProduct.objects.filter(
            pk=data["product_id"], company=company
        ).first()
        if product_row is None:
            raise NotFound("Inventory product not found.")
        branch = services.resolve_authorized_branch(
            company, scope, product_row.branch_id
        )

        def _op():
            sup, entry, product, movement, totals = services.record_supplier_product_return(
                actor, supplier.pk, company, **data
            )
            return (
                201,
                {
                    "supplier": services.supplier_data(sup, totals),
                    "entry": services.supplier_entry_data(entry),
                    "product": services.product_data(product),
                    "movement": services.movement_data(movement),
                },
            )

        status_code, body = services.execute_inventory_idempotent_write(
            actor=actor,
            company=company,
            branch=branch,
            method="POST",
            path=request.path,
            key=request.headers.get("Idempotency-Key"),
            body={"supplier_id": str(supplier.pk), **data},
            allow_company_wide=False,
            operation=_op,
        )
        return Response(body, status=status_code)
