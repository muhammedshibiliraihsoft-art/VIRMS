from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import json
import re

from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from rest_framework.exceptions import NotFound, ValidationError

from apps.accounts.audit import record_event
from apps.accounts.models import CompanyRoleGrant, User
from apps.common.business_scope import business_scope
from apps.common.domain_mutations import DomainConflict
from apps.inventory.models import (
    INVENTORY_UNIT_CODES,
    InventoryIdempotencyRecord,
    InventoryProduct,
    StockBatch,
    StockMovement,
    StockMovementBatchAllocation,
)
from apps.tenants.models import Branch, BranchAssignment, Tenant
from apps.tenants.selectors import current_interval


def _q2(value) -> Decimal:
    return Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _fifo_walk_batches(product: InventoryProduct, q_qty: Decimal, *, consume: bool = False):
    """Calculate (or consume) FIFO cost across active StockBatch layers and return batch slices."""
    batches = list(
        StockBatch.objects.select_for_update()
        .filter(product=product, remaining_qty__gt=0)
        .order_by("received_at", "created_at", "id")
    )
    remaining_to_take = q_qty
    total_cost = Decimal("0.00")
    allocations = []
    for batch in batches:
        if remaining_to_take <= 0:
            break
        take_qty = _q2(min(batch.remaining_qty, remaining_to_take))
        total_cost += take_qty * batch.unit_purchase_price
        remaining_to_take = _q2(remaining_to_take - take_qty)
        allocations.append((batch, take_qty, batch.unit_purchase_price, batch.unit_retail_price))
        if consume:
            batch.remaining_qty = _q2(batch.remaining_qty - take_qty)
            batch.save(update_fields=["remaining_qty", "updated_at"])
    if remaining_to_take > 0:
        total_cost += remaining_to_take * product.purchase_price
    weighted_unit = (total_cost / q_qty).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return _q2(total_cost), weighted_unit, allocations


def _fifo_batches_cost(product: InventoryProduct, q_qty: Decimal, *, consume: bool = False):
    """Calculate (or consume) FIFO purchase cost across active StockBatch layers."""
    total_cost, weighted_unit, _allocations = _fifo_walk_batches(product, q_qty, consume=consume)
    return total_cost, weighted_unit


def _find_outbound_movement(item, *, movement_type: str):
    cache = getattr(item, "_prefetched_objects_cache", {})
    if "stock_movements" in cache:
        return next(
            (row for row in cache["stock_movements"] if row.movement_type == movement_type),
            None,
        )
    return (
        item.stock_movements.filter(movement_type=movement_type)
        .prefetch_related("batch_allocations")
        .order_by("created_at", "id")
        .first()
    )


def _exact_out_movement_purchase_total(out_movement, quantity: Decimal, fallback_unit: Decimal):
    """Return exact FIFO purchase subtotal from persisted batch allocations when present."""
    if out_movement is None:
        return None
    cache = getattr(out_movement, "_prefetched_objects_cache", {})
    allocs = (
        list(cache["batch_allocations"])
        if "batch_allocations" in cache
        else list(out_movement.batch_allocations.all())
    )
    if not allocs:
        return None
    alloc_qty = sum((Decimal(row.quantity) for row in allocs), Decimal("0.00"))
    alloc_cost = sum(
        (Decimal(row.quantity) * Decimal(row.unit_purchase_price) for row in allocs),
        Decimal("0.00"),
    )
    unbatched = Decimal(quantity) - alloc_qty
    if unbatched > 0:
        alloc_cost += unbatched * Decimal(fallback_unit)
    return alloc_cost


def resolve_inventory_floor_total(item, *, movement_type: str) -> Decimal:
    """Return the authoritative non-reducible total for an inventory-backed cost or expense."""
    qty = Decimal(item.inventory_quantity)
    fitting = Decimal(item.fitting_charge or 0)
    if item.inventory_price_type == "PURCHASE":
        out_movement = _find_outbound_movement(item, movement_type=movement_type)
        exact_cost = _exact_out_movement_purchase_total(
            out_movement,
            qty,
            Decimal(out_movement.unit_purchase_price) if out_movement is not None else Decimal(item.inventory_unit_price),
        )
        if exact_cost is not None:
            return (exact_cost + fitting).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        # Historical PURCHASE-tier records without batch_allocations stored exact FIFO total in base amount.
        return Decimal(item.amount).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return ((qty * Decimal(item.inventory_unit_price)) + fitting).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )


def inventory_item_pricing_summary(item, *, movement_type: str):
    """Return (retail_unit, purchase_unit, retail_total, purchase_total) without weighted-rounding drift."""
    if not item.inventory_product_id:
        return None, None, None, None
    out_movement = _find_outbound_movement(item, movement_type=movement_type)
    product = item.inventory_product
    retail_unit = (
        out_movement.unit_retail_price
        if out_movement is not None
        else (product.retail_price if product is not None else None)
    )
    purchase_unit = (
        out_movement.unit_purchase_price
        if out_movement is not None
        else (
            item.inventory_unit_price
            if item.inventory_price_type == "PURCHASE" and item.inventory_unit_price is not None
            else (product.purchase_price if product is not None else None)
        )
    )
    qty = item.inventory_quantity
    fitting = Decimal(item.fitting_charge or 0)
    retail_total = (
        ((Decimal(qty) * Decimal(retail_unit)) + fitting).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if retail_unit is not None and qty is not None
        else None
    )
    if purchase_unit is not None and qty is not None:
        exact_cost = _exact_out_movement_purchase_total(out_movement, Decimal(qty), Decimal(purchase_unit))
        if exact_cost is not None:
            purchase_total = (exact_cost + fitting).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        elif item.inventory_price_type == "PURCHASE":
            purchase_total = Decimal(item.amount).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        else:
            purchase_total = ((Decimal(qty) * Decimal(purchase_unit)) + fitting).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
    else:
        purchase_total = None
    return retail_unit, purchase_unit, retail_total, purchase_total


def _sync_product_fifo_purchase_price(product: InventoryProduct) -> None:
    """Keep product.purchase_price aligned with the oldest active FIFO batch if any exists."""
    oldest = (
        StockBatch.objects.filter(product=product, remaining_qty__gt=0)
        .order_by("received_at", "created_at", "id")
        .first()
    )
    if oldest is not None:
        product.purchase_price = oldest.unit_purchase_price


@dataclass(frozen=True)
class InventoryConsumptionResult:
    product: InventoryProduct
    quantity: Decimal
    price_type: str
    unit_price: Decimal
    fitting_charge: Decimal
    total_amount: Decimal
    movement: StockMovement


def resolve_inventory_company_and_scope(actor, company_id):
    if not getattr(actor, "is_authenticated", False):
        raise PermissionDenied("Not authorized")
    current = User.objects.filter(
        pk=actor.pk, is_active=True, must_change_password=False
    ).first()
    if current is None or current.account_kind != User.AccountKind.COMPANY:
        raise PermissionDenied("Not authorized")
    company = Tenant.objects.filter(pk=company_id, is_active=True).first()
    if company is None:
        raise NotFound("Company not found.")
    scope = business_scope(actor=current, company=company)
    if not scope.is_company_reader and not scope.allowed_branch_ids:
        raise PermissionDenied("Not authorized")
    return current, company, scope


def resolve_authorized_branch(company, scope, branch_id, *, allow_inactive=False):
    queryset = Branch.objects.filter(pk=branch_id, tenant=company)
    if not allow_inactive:
        queryset = queryset.filter(is_active=True)
    branch = queryset.first()
    if branch is None:
        raise NotFound("Branch not found.")
    if not scope.is_company_reader and branch.pk not in scope.allowed_branch_ids:
        raise PermissionDenied("Not authorized")
    return branch


def require_inventory_accountant(actor, company, branch):
    if branch is None or branch.tenant_id != company.pk or not branch.is_active:
        raise NotFound("Branch not found.")
    membership = (
        actor.tenant_memberships.filter(tenant=company)
        .filter(current_interval())
        .first()
    )
    if membership is None:
        raise PermissionDenied("Only Accountant roles can create or modify inventory.")
    grants = CompanyRoleGrant.objects.filter(
        membership=membership,
        role=CompanyRoleGrant.Role.ACCOUNTANT,
    ).filter(current_interval())
    if grants.filter(branch__isnull=True).exists():
        return
    if (
        grants.filter(branch=branch).exists()
        and BranchAssignment.objects.filter(membership=membership, branch=branch)
        .filter(current_interval())
        .exists()
    ):
        return
    raise PermissionDenied("Only Accountant roles can create or modify inventory.")


def execute_inventory_idempotent_write(
    *, actor, company, branch, method, path, key, body, operation
):
    require_inventory_accountant(actor, company, branch)
    if key is not None:
        if not key or len(key) > 128:
            raise ValidationError(
                {"Idempotency-Key": "A key of 1 to 128 characters is required."}
            )
        canonical = json.dumps(
            body, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str
        )
        digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    else:
        digest = None

    with transaction.atomic():
        locked_company = (
            Tenant.objects.select_for_update()
            .filter(pk=company.pk, is_active=True)
            .first()
        )
        if locked_company is None:
            raise NotFound("Company not found.")
        locked_branch = (
            Branch.objects.select_for_update()
            .filter(pk=branch.pk, tenant=locked_company, is_active=True)
            .first()
        )
        if locked_branch is None:
            raise NotFound("Branch not found.")
        if key is not None:
            existing = InventoryIdempotencyRecord.objects.filter(
                tenant=company, actor=actor, key=key
            ).first()
            if existing is not None:
                if (
                    existing.method != method
                    or existing.path != path
                    or existing.request_hash != digest
                ):
                    raise DomainConflict(
                        "Idempotency-Key was already used for a different request.",
                        code="IDEMPOTENCY_KEY_REUSED",
                    )
                return existing.response_status, existing.response_body
        status_code, response_body = operation()
        if key is not None:
            InventoryIdempotencyRecord.objects.create(
                tenant=company,
                actor=actor,
                key=key,
                method=method,
                path=path,
                request_hash=digest,
                response_status=status_code,
                response_body=response_body,
            )
        return status_code, response_body


def product_data(product: InventoryProduct) -> dict:
    margin = _q2(product.retail_price - product.purchase_price)
    prod_category = getattr(product, "category", None)
    return {
        "id": str(product.pk),
        "company_id": str(product.company_id),
        "branch_id": str(product.branch_id),
        "name": product.name,
        "sku": product.sku,
        "category_id": str(product.category_id) if product.category_id else None,
        "category_name": prod_category.label if prod_category else None,
        "unit": product.unit,
        "purchase_price": format(product.purchase_price, ".2f"),
        "retail_price": format(product.retail_price, ".2f"),
        "margin": format(margin, ".2f"),
        "default_fitting_charge": format(product.default_fitting_charge, ".2f"),
        "stock_qty": format(product.stock_qty, ".2f"),
        "is_active": product.is_active,
        "created_at": product.created_at.isoformat(),
        "updated_at": product.updated_at.isoformat(),
    }


def movement_data(movement: StockMovement) -> dict:
    return {
        "id": str(movement.pk),
        "company_id": str(movement.company_id),
        "branch_id": str(movement.branch_id),
        "product_id": str(movement.product_id),
        "product_name": movement.product.name,
        "product_unit": movement.product.unit,
        "movement_type": movement.movement_type,
        "quantity": format(movement.quantity, ".2f"),
        "balance_after": format(movement.balance_after, ".2f"),
        "unit_purchase_price": format(movement.unit_purchase_price, ".2f"),
        "unit_retail_price": format(movement.unit_retail_price, ".2f"),
        "reference": movement.reference,
        "note": movement.note,
        "vehicle_expense_id": str(movement.vehicle_expense_id) if movement.vehicle_expense_id else None,
        "garage_cost_id": str(movement.garage_cost_id) if movement.garage_cost_id else None,
        "created_by_id": str(movement.created_by_id),
        "created_at": movement.created_at.isoformat(),
    }


def _validate_product_fields(
    *, name, sku, unit, purchase_price, retail_price, default_fitting_charge
):
    clean_name = (name or "").strip()
    clean_sku = (sku or "").strip()
    clean_unit = (unit or "").strip()
    if not clean_name:
        raise ValidationError({"name": "Product name is required."})
    if not clean_unit or clean_unit not in INVENTORY_UNIT_CODES:
        raise ValidationError(
            {
                "unit": (
                    f"Unit must be one of: {', '.join(sorted(INVENTORY_UNIT_CODES))}."
                )
            }
        )
    q_purchase = _q2(purchase_price)
    q_retail = _q2(retail_price)
    q_fitting = _q2(default_fitting_charge)
    if q_purchase < 0:
        raise ValidationError({"purchase_price": "Purchase price cannot be negative."})
    if q_retail < 0:
        raise ValidationError({"retail_price": "Retail price cannot be negative."})
    if q_fitting < 0:
        raise ValidationError(
            {"default_fitting_charge": "Default fitting charge cannot be negative."}
        )
    return clean_name, clean_sku, clean_unit, q_purchase, q_retail, q_fitting


_AUTO_SKU_RE = re.compile(r"^INV-(\d+)$")


def _generate_next_sku(company, branch) -> str:
    existing_skus = InventoryProduct.objects.filter(
        company=company, branch=branch, sku__startswith="INV-"
    ).values_list("sku", flat=True)
    max_seq = 0
    for sku in existing_skus:
        match = _AUTO_SKU_RE.match(sku)
        if match:
            max_seq = max(max_seq, int(match.group(1)))
    seq = max_seq + 1
    while True:
        candidate = f"INV-{seq:04d}"
        if not InventoryProduct.objects.filter(
            company=company, branch=branch, sku=candidate
        ).exists():
            return candidate
        seq += 1


def _resolve_inventory_category(company, category_id):
    if category_id is None:
        return None
    from apps.accounting.models import AccountingCategory

    category = AccountingCategory.objects.filter(
        tenant=company,
        pk=category_id,
        kind=AccountingCategory.Kind.INVENTORY_PRODUCT,
        is_active=True,
    ).first()
    if category is None:
        raise ValidationError({"category_id": "Select an active Inventory Product category."})
    return category


def create_product(
    actor,
    company,
    branch,
    *,
    name,
    sku="",
    category_id=None,
    unit="pcs",
    purchase_price,
    retail_price,
    default_fitting_charge=Decimal("0.00"),
    opening_stock=Decimal("0.00"),
    reference="",
    note="",
):
    clean_name, clean_sku, clean_unit, q_purchase, q_retail, q_fitting = (
        _validate_product_fields(
            name=name,
            sku=sku,
            unit=unit,
            purchase_price=purchase_price,
            retail_price=retail_price,
            default_fitting_charge=default_fitting_charge,
        )
    )
    q_opening = _q2(opening_stock)
    if q_opening < 0:
        raise ValidationError({"opening_stock": "Opening stock cannot be negative."})
    prod_category = _resolve_inventory_category(company, category_id)

    with transaction.atomic():
        Branch.objects.select_for_update().filter(pk=branch.pk).first()
        if not clean_sku:
            clean_sku = _generate_next_sku(company, branch)
        elif InventoryProduct.objects.filter(
            company=company, branch=branch, sku=clean_sku
        ).exists():
            raise ValidationError(
                {"sku": "A product with this SKU already exists in this branch."}
            )
        try:
            product = InventoryProduct.objects.create(
                company=company,
                branch=branch,
                name=clean_name,
                sku=clean_sku,
                category=prod_category,
                unit=clean_unit,
                purchase_price=q_purchase,
                retail_price=q_retail,
                default_fitting_charge=q_fitting,
                stock_qty=q_opening,
            )
        except IntegrityError as exc:
            raise ValidationError({"sku": "A product with this SKU already exists."}) from exc

        if q_opening > 0:
            movement = StockMovement.objects.create(
                company=company,
                branch=branch,
                product=product,
                movement_type=StockMovement.MovementType.OPENING,
                quantity=q_opening,
                balance_after=q_opening,
                unit_purchase_price=q_purchase,
                unit_retail_price=q_retail,
                reference=(reference or "").strip(),
                note=(note or "").strip(),
                created_by=actor,
            )
            StockBatch.objects.create(
                company=company,
                branch=branch,
                product=product,
                source_movement=movement,
                initial_qty=q_opening,
                remaining_qty=q_opening,
                unit_purchase_price=q_purchase,
                unit_retail_price=q_retail,
                received_at=movement.created_at,
            )
        record_event(
            action="inventory.product.create",
            actor=actor,
            subject=actor,
            company=company,
            branch=branch,
            resource=product,
            metadata={
                "product_id": str(product.pk),
                "name": product.name,
                "sku": product.sku,
                "unit": product.unit,
                "opening_stock": format(q_opening, ".2f"),
                "purchase_price": format(q_purchase, ".2f"),
                "retail_price": format(q_retail, ".2f"),
                "default_fitting_charge": format(q_fitting, ".2f"),
            },
        )
        return product


def update_product(actor, product: InventoryProduct, data: dict) -> InventoryProduct:
    if "stock_qty" in data:
        raise ValidationError(
            {"stock_qty": "Direct stock_qty updates are forbidden; use stock-in."}
        )
    with transaction.atomic():
        locked = InventoryProduct.objects.select_for_update().get(pk=product.pk)
        name = data.get("name", locked.name)
        sku = data.get("sku", locked.sku)
        unit = data.get("unit", locked.unit)
        purchase_price = data.get("purchase_price", locked.purchase_price)
        retail_price = data.get("retail_price", locked.retail_price)
        default_fitting_charge = data.get(
            "default_fitting_charge", locked.default_fitting_charge
        )
        is_active = data.get("is_active", locked.is_active)

        clean_name, clean_sku, clean_unit, q_purchase, q_retail, q_fitting = (
            _validate_product_fields(
                name=name,
                sku=sku,
                unit=unit,
                purchase_price=purchase_price,
                retail_price=retail_price,
                default_fitting_charge=default_fitting_charge,
            )
        )
        if (
            clean_sku
            and InventoryProduct.objects.filter(
                company=locked.company, branch=locked.branch, sku=clean_sku
            )
            .exclude(pk=locked.pk)
            .exists()
        ):
            raise ValidationError(
                {"sku": "A product with this SKU already exists in this branch."}
            )
        locked.name = clean_name
        locked.sku = clean_sku
        if "category_id" in data:
            locked.category = _resolve_inventory_category(locked.company, data.get("category_id"))
        locked.unit = clean_unit
        locked.purchase_price = q_purchase
        _sync_product_fifo_purchase_price(locked)
        locked.retail_price = q_retail
        locked.default_fitting_charge = q_fitting
        locked.is_active = bool(is_active)
        locked.save()
        record_event(
            action="inventory.product.update",
            actor=actor,
            subject=actor,
            company=locked.company,
            branch=locked.branch,
            resource=locked,
            metadata={
                "product_id": str(locked.pk),
                "name": locked.name,
                "sku": locked.sku,
                "unit": locked.unit,
                "is_active": locked.is_active,
                "purchase_price": format(locked.purchase_price, ".2f"),
                "retail_price": format(locked.retail_price, ".2f"),
                "default_fitting_charge": format(locked.default_fitting_charge, ".2f"),
            },
        )
        return locked


def record_stock_in(
    actor,
    product_id,
    company,
    branch,
    *,
    quantity,
    purchase_price=None,
    retail_price=None,
    reference="",
    note="",
):
    q_qty = _q2(quantity)
    if q_qty <= 0:
        raise ValidationError({"quantity": "Stock-in quantity must be positive."})
    if purchase_price is not None and _q2(purchase_price) < 0:
        raise ValidationError({"purchase_price": "Purchase price cannot be negative."})
    if retail_price is not None and _q2(retail_price) < 0:
        raise ValidationError({"retail_price": "Retail price cannot be negative."})

    with transaction.atomic():
        product = (
            InventoryProduct.objects.select_for_update()
            .filter(pk=product_id, company=company, branch=branch)
            .first()
        )
        if product is None:
            raise NotFound("Inventory product not found.")
        if not product.is_active:
            raise ValidationError(
                {"product": "Cannot record stock-in for an inactive product."}
            )
        had_prior_stock = product.stock_qty > 0
        batch_purchase_price = _q2(purchase_price) if purchase_price is not None else product.purchase_price
        if retail_price is not None:
            product.retail_price = _q2(retail_price)
        product.stock_qty = _q2(product.stock_qty + q_qty)
        if not had_prior_stock:
            product.purchase_price = batch_purchase_price
        product.save()

        movement = StockMovement.objects.create(
            company=company,
            branch=branch,
            product=product,
            movement_type=StockMovement.MovementType.PURCHASE_IN,
            quantity=q_qty,
            balance_after=product.stock_qty,
            unit_purchase_price=batch_purchase_price,
            unit_retail_price=product.retail_price,
            reference=(reference or "").strip(),
            note=(note or "").strip(),
            created_by=actor,
        )
        StockBatch.objects.create(
            company=company,
            branch=branch,
            product=product,
            source_movement=movement,
            initial_qty=q_qty,
            remaining_qty=q_qty,
            unit_purchase_price=batch_purchase_price,
            unit_retail_price=product.retail_price,
            received_at=movement.created_at,
        )
        _sync_product_fifo_purchase_price(product)
        product.save(update_fields=["purchase_price", "updated_at"])
        record_event(
            action="inventory.stock.in",
            actor=actor,
            subject=actor,
            company=company,
            branch=branch,
            resource=product,
            metadata={
                "product_id": str(product.pk),
                "movement_id": str(movement.pk),
                "quantity": format(q_qty, ".2f"),
                "balance_after": format(product.stock_qty, ".2f"),
                "purchase_price": format(product.purchase_price, ".2f"),
                "retail_price": format(product.retail_price, ".2f"),
                "reference": movement.reference,
            },
        )
        return product, movement


def lock_and_quote_stock(
    product_id,
    company,
    branch,
    *,
    quantity,
    price_type="PURCHASE",
    fitting_charge=Decimal("0.00"),
):
    """Lock product row, validate availability/scope, and return (product, qty, price_type, unit_price, fitting_charge, total_amount)."""
    if quantity is None:
        raise ValidationError(
            {"inventory_quantity": "Quantity is required when attaching a product."}
        )
    q_qty = _q2(quantity)
    if q_qty <= 0:
        raise ValidationError(
            {"inventory_quantity": "Inventory quantity must be greater than 0."}
        )
    q_fitting = _q2(fitting_charge if fitting_charge is not None else Decimal("0.00"))
    if q_fitting < 0:
        raise ValidationError({"fitting_charge": "Fitting charge cannot be negative."})
    if price_type not in ("PURCHASE", "RETAIL"):
        raise ValidationError(
            {"inventory_price_type": "Price type must be PURCHASE or RETAIL."}
        )

    product = (
        InventoryProduct.objects.select_for_update()
        .filter(pk=product_id)
        .first()
    )
    if product is None or product.company_id != company.pk:
        raise ValidationError(
            {"inventory_product_id": "Inventory product not found in this company."}
        )
    if product.branch_id != branch.pk:
        raise ValidationError(
            {"inventory_product_id": "Inventory product belongs to a different branch."}
        )
    if not product.is_active:
        raise ValidationError(
            {"inventory_product_id": "Selected inventory product is inactive."}
        )
    if product.stock_qty < q_qty:
        raise ValidationError(
            {
                "inventory_quantity": (
                    f"Insufficient stock for {product.name}: "
                    f"available {format(product.stock_qty, '.2f')}, "
                    f"requested {format(q_qty, '.2f')}."
                )
            }
        )

    if price_type == "PURCHASE":
        fifo_cost, unit_price = _fifo_batches_cost(product, q_qty, consume=False)
        total_amount = (fifo_cost + q_fitting).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
    else:
        unit_price = product.retail_price
        total_amount = ((q_qty * unit_price) + q_fitting).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
    return product, q_qty, price_type, unit_price, q_fitting, total_amount


def consume_stock_for_expense(
    actor,
    product_id,
    company,
    branch,
    *,
    quantity,
    price_type="PURCHASE",
    fitting_charge=Decimal("0.00"),
    movement_type,
    reference="",
    note="",
    vehicle_expense=None,
    garage_cost=None,
) -> InventoryConsumptionResult:
    if quantity is None:
        raise ValidationError(
            {"inventory_quantity": "Quantity is required when attaching a product."}
        )
    q_qty = _q2(quantity)
    if q_qty <= 0:
        raise ValidationError(
            {"inventory_quantity": "Inventory quantity must be greater than 0."}
        )
    q_fitting = _q2(fitting_charge if fitting_charge is not None else Decimal("0.00"))
    if q_fitting < 0:
        raise ValidationError({"fitting_charge": "Fitting charge cannot be negative."})
    if price_type not in ("PURCHASE", "RETAIL"):
        raise ValidationError(
            {"inventory_price_type": "Price type must be PURCHASE or RETAIL."}
        )
    if movement_type not in (
        StockMovement.MovementType.VEHICLE_OUT,
        StockMovement.MovementType.GARAGE_OUT,
    ):
        raise ValidationError({"movement_type": "Invalid consumption movement type."})

    with transaction.atomic():
        product = (
            InventoryProduct.objects.select_for_update()
            .filter(pk=product_id)
            .first()
        )
        if product is None or product.company_id != company.pk:
            raise ValidationError(
                {"inventory_product_id": "Inventory product not found in this company."}
            )
        if product.branch_id != branch.pk:
            raise ValidationError(
                {
                    "inventory_product_id": "Inventory product belongs to a different branch."
                }
            )
        if not product.is_active:
            raise ValidationError(
                {"inventory_product_id": "Selected inventory product is inactive."}
            )
        if product.stock_qty < q_qty:
            raise ValidationError(
                {
                    "inventory_quantity": (
                        f"Insufficient stock for {product.name}: "
                        f"available {format(product.stock_qty, '.2f')}, "
                        f"requested {format(q_qty, '.2f')}."
                    )
                }
            )

        fifo_cost, fifo_unit_purchase, batch_allocations = _fifo_walk_batches(
            product, q_qty, consume=True
        )
        if price_type == "PURCHASE":
            unit_price = fifo_unit_purchase
            total_amount = (fifo_cost + q_fitting).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
        else:
            unit_price = product.retail_price
            total_amount = ((q_qty * unit_price) + q_fitting).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )

        product.stock_qty = _q2(product.stock_qty - q_qty)
        _sync_product_fifo_purchase_price(product)
        product.save()

        movement = StockMovement.objects.create(
            company=company,
            branch=branch,
            product=product,
            movement_type=movement_type,
            quantity=q_qty,
            balance_after=product.stock_qty,
            unit_purchase_price=fifo_unit_purchase,
            unit_retail_price=product.retail_price,
            reference=(reference or "").strip(),
            note=(note or "").strip(),
            vehicle_expense=vehicle_expense,
            garage_cost=garage_cost,
            created_by=actor,
        )
        if batch_allocations:
            StockMovementBatchAllocation.objects.bulk_create(
                [
                    StockMovementBatchAllocation(
                        movement=movement,
                        batch=batch,
                        quantity=take_qty,
                        unit_purchase_price=unit_purchase_price,
                        unit_retail_price=unit_retail_price,
                    )
                    for batch, take_qty, unit_purchase_price, unit_retail_price in batch_allocations
                ]
            )
        return InventoryConsumptionResult(
            product=product,
            quantity=q_qty,
            price_type=price_type,
            unit_price=unit_price,
            fitting_charge=q_fitting,
            total_amount=total_amount,
            movement=movement,
        )


def restore_stock_for_reversal(
    actor,
    *,
    product_id,
    quantity,
    reference="",
    note="",
    vehicle_expense=None,
    garage_cost=None,
):
    q_qty = _q2(quantity)
    if q_qty <= 0:
        raise ValidationError({"quantity": "Restore quantity must be positive."})
    if vehicle_expense is None and garage_cost is None:
        raise ValidationError("A source expense or cost is required for stock restoration.")
    if vehicle_expense is not None and garage_cost is not None:
        raise ValidationError("Provide only one source for stock restoration.")

    with transaction.atomic():
        product = InventoryProduct.objects.select_for_update().get(pk=product_id)
        if vehicle_expense is not None:
            if StockMovement.objects.filter(
                vehicle_expense=vehicle_expense,
                movement_type=StockMovement.MovementType.RETURN_IN,
            ).exists():
                return None
        if garage_cost is not None:
            if StockMovement.objects.filter(
                garage_cost=garage_cost,
                movement_type=StockMovement.MovementType.RETURN_IN,
            ).exists():
                return None

        source_out = None
        if vehicle_expense is not None:
            source_out = StockMovement.objects.filter(
                vehicle_expense=vehicle_expense,
                movement_type=StockMovement.MovementType.VEHICLE_OUT,
            ).first()
        elif garage_cost is not None:
            source_out = StockMovement.objects.filter(
                garage_cost=garage_cost,
                movement_type=StockMovement.MovementType.GARAGE_OUT,
            ).first()
        restore_purchase_price = source_out.unit_purchase_price if source_out else product.purchase_price
        restore_retail_price = source_out.unit_retail_price if source_out else product.retail_price
        allocations = (
            list(
                source_out.batch_allocations.select_related("batch")
                .order_by("batch__received_at", "batch__created_at", "batch_id")
            )
            if source_out is not None
            else []
        )
        unbatched_qty = q_qty
        if allocations:
            batch_ids = [alloc.batch_id for alloc in allocations]
            locked_batches = {
                batch.pk: batch
                for batch in StockBatch.objects.select_for_update().filter(pk__in=batch_ids)
            }
            batched_qty = Decimal("0.00")
            restored_cost = Decimal("0.00")
            for alloc in allocations:
                batch = locked_batches[alloc.batch_id]
                batch.remaining_qty = _q2(batch.remaining_qty + alloc.quantity)
                batch.save(update_fields=["remaining_qty", "updated_at"])
                batched_qty = _q2(batched_qty + alloc.quantity)
                restored_cost += Decimal(alloc.quantity) * Decimal(alloc.unit_purchase_price)
            unbatched_qty = _q2(q_qty - batched_qty)
            if unbatched_qty > 0:
                restored_cost += unbatched_qty * restore_purchase_price
            restore_purchase_price = (restored_cost / q_qty).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        product.stock_qty = _q2(product.stock_qty + q_qty)
        movement = StockMovement.objects.create(
            company=product.company,
            branch=product.branch,
            product=product,
            movement_type=StockMovement.MovementType.RETURN_IN,
            quantity=q_qty,
            balance_after=product.stock_qty,
            unit_purchase_price=restore_purchase_price,
            unit_retail_price=restore_retail_price,
            reference=(reference or "").strip(),
            note=(note or "").strip(),
            vehicle_expense=vehicle_expense,
            garage_cost=garage_cost,
            created_by=actor,
        )
        if not allocations or unbatched_qty > 0:
            fallback_qty = q_qty if not allocations else unbatched_qty
            StockBatch.objects.create(
                company=product.company,
                branch=product.branch,
                product=product,
                source_movement=movement,
                initial_qty=fallback_qty,
                remaining_qty=fallback_qty,
                unit_purchase_price=restore_purchase_price if not allocations else product.purchase_price,
                unit_retail_price=restore_retail_price,
                received_at=movement.created_at,
            )
        _sync_product_fifo_purchase_price(product)
        product.save()
        return movement
