from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP, localcontext
import hashlib
import json
import re

from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone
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
    Supplier,
    SupplierLedgerEntry,
    SupplierLedgerReversal,
    normalize_supplier_name,
)
from apps.tenants.models import Branch, BranchAssignment, Tenant
from apps.tenants.selectors import current_interval


def _q2(value) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = 80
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


def require_inventory_accountant(actor, company, branch, *, allow_company_wide=False):
    if branch is None:
        if not allow_company_wide:
            raise NotFound("Branch not found.")
    elif branch.tenant_id != company.pk or not branch.is_active:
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
        branch is not None
        and grants.filter(branch=branch).exists()
        and BranchAssignment.objects.filter(membership=membership, branch=branch)
        .filter(current_interval())
        .exists()
    ):
        return
    if branch is None and grants.exists():
        return
    raise PermissionDenied("Only Accountant roles can create or modify inventory.")


def execute_inventory_idempotent_write(
    *, actor, company, branch, method, path, key, body, operation, allow_company_wide=False
):
    require_inventory_accountant(
        actor, company, branch, allow_company_wide=allow_company_wide
    )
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
        if branch is not None:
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
    prod_supplier = getattr(product, "default_supplier", None)
    return {
        "id": str(product.pk),
        "company_id": str(product.company_id),
        "branch_id": str(product.branch_id),
        "name": product.name,
        "sku": product.sku,
        "category_id": str(product.category_id) if product.category_id else None,
        "category_name": prod_category.label if prod_category else None,
        "default_supplier_id": str(product.default_supplier_id) if product.default_supplier_id else None,
        "default_supplier_name": prod_supplier.name if prod_supplier else None,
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


def _movement_can_reverse(movement: StockMovement) -> bool:
    if movement.movement_type not in (
        StockMovement.MovementType.OPENING,
        StockMovement.MovementType.PURCHASE_IN,
    ):
        return False
    cache = getattr(movement, "_prefetched_objects_cache", {})
    batches = (
        list(cache["created_batches"])
        if "created_batches" in cache
        else list(movement.created_batches.all())
    )
    if len(batches) != 1:
        return False
    batch = batches[0]
    return batch.remaining_qty == batch.initial_qty and batch.initial_qty > 0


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
        "can_reverse": _movement_can_reverse(movement),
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


def _resolve_default_supplier(company, supplier_id, *, current_supplier_id=None):
    if supplier_id is None:
        return None
    supplier = Supplier.objects.filter(company=company, pk=supplier_id).first()
    if supplier is None:
        raise ValidationError({"default_supplier_id": "Supplier not found."})
    if not supplier.is_active and supplier.pk != current_supplier_id:
        raise ValidationError({"default_supplier_id": "Select an active supplier."})
    return supplier


def create_product(
    actor,
    company,
    branch,
    *,
    name,
    sku="",
    category_id=None,
    default_supplier_id=None,
    unit="pcs",
    purchase_price,
    retail_price,
    default_fitting_charge=Decimal("0.00"),
    opening_stock=Decimal("0.00"),
    add_opening_to_supplier_credit=False,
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
    default_supplier = _resolve_default_supplier(company, default_supplier_id)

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
                default_supplier=default_supplier,
                unit=clean_unit,
                purchase_price=q_purchase,
                retail_price=q_retail,
                default_fitting_charge=q_fitting,
                stock_qty=q_opening,
            )
        except IntegrityError as exc:
            raise ValidationError({"sku": "A product with this SKU already exists."}) from exc

        opening_movement = None
        if q_opening > 0:
            opening_movement = StockMovement.objects.create(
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
                source_movement=opening_movement,
                initial_qty=q_opening,
                remaining_qty=q_opening,
                unit_purchase_price=q_purchase,
                unit_retail_price=q_retail,
                received_at=opening_movement.created_at,
            )
        credit_added = False
        if (
            add_opening_to_supplier_credit
            and default_supplier is not None
            and opening_movement is not None
            and q_opening > 0
            and q_purchase > 0
        ):
            total_cost = _q2(q_opening * q_purchase)
            if total_cost > 0:
                record_supplier_entry(
                    actor,
                    default_supplier.pk,
                    company,
                    branch,
                    entry_type=SupplierLedgerEntry.EntryType.PURCHASE,
                    amount=total_cost,
                    reference=opening_movement.reference,
                    description=(
                        f"Opening Stock: {product.name} × {q_opening}"
                        + (f" ({opening_movement.note})" if opening_movement.note else "")
                    ),
                    effective_at=opening_movement.created_at,
                    stock_movement=opening_movement,
                )
                credit_added = True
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
                **({"supplier_id": str(default_supplier.pk)} if default_supplier is not None else {}),
                **({"supplier_credit_added": True} if credit_added else {}),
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
        if "default_supplier_id" in data:
            locked.default_supplier = _resolve_default_supplier(
                locked.company,
                data.get("default_supplier_id"),
                current_supplier_id=locked.default_supplier_id,
            )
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
                **({"supplier_id": str(locked.default_supplier_id)} if locked.default_supplier_id else {}),
            },
        )
        return locked


def delete_product(actor, product: InventoryProduct, company) -> dict:
    from apps.garage.models import GarageCustomerCost
    from apps.vehicles.models import VehicleExpense

    with transaction.atomic():
        locked = (
            InventoryProduct.objects.select_for_update()
            .filter(pk=product.pk, company=company)
            .first()
        )
        if locked is None:
            raise NotFound("Inventory product not found.")
        has_refs = (
            StockMovement.objects.filter(product=locked).exists()
            or StockBatch.objects.filter(product=locked).exists()
            or VehicleExpense.objects.filter(inventory_product=locked).exists()
            or GarageCustomerCost.objects.filter(inventory_product=locked).exists()
        )
        if has_refs:
            locked.is_active = False
            locked.save(update_fields=["is_active", "updated_at"])
            record_event(
                action="inventory.product.delete",
                actor=actor,
                subject=actor,
                company=locked.company,
                branch=locked.branch,
                resource=locked,
                metadata={
                    "product_id": str(locked.pk),
                    "name": locked.name,
                    "mode": "deactivated",
                },
            )
            return {
                "deleted": True,
                "mode": "deactivated",
                "product_id": str(locked.pk),
                "product": product_data(locked),
                "message": "Product deactivated because it has stock or transaction history.",
            }
        pid = str(locked.pk)
        pname = locked.name
        pbranch = locked.branch
        record_event(
            action="inventory.product.delete",
            actor=actor,
            subject=actor,
            company=locked.company,
            branch=pbranch,
            resource=locked,
            metadata={
                "product_id": pid,
                "name": pname,
                "mode": "deleted",
            },
        )
        InventoryProduct.objects.filter(pk=locked.pk).delete()
        return {
            "deleted": True,
            "mode": "deleted",
            "product_id": pid,
            "message": "Product permanently deleted.",
        }


def delete_supplier(actor, supplier: Supplier, company) -> dict:
    with transaction.atomic():
        locked = (
            Supplier.objects.select_for_update()
            .filter(pk=supplier.pk, company=company)
            .first()
        )
        if locked is None:
            raise NotFound("Shop / Supplier not found.")
        has_entries = SupplierLedgerEntry.objects.filter(supplier=locked).exists()
        has_products = InventoryProduct.objects.filter(default_supplier=locked).exists()
        if has_entries or has_products or locked.opening_balance != Decimal("0.00"):
            totals = _supplier_totals(locked.pk, company)
            locked.is_active = False
            locked.save(update_fields=["is_active", "updated_at"])
            record_event(
                action="inventory.supplier.delete",
                actor=actor,
                subject=actor,
                company=locked.company,
                branch=locked.branch,
                resource=locked,
                metadata={
                    "supplier_id": str(locked.pk),
                    "name": locked.name,
                    "mode": "deactivated",
                },
            )
            due = totals["balance_due"]
            recv = totals["receivable_balance"]
            if due > 0:
                msg = f"Deactivated — balance due is still ₹{format(due, '.2f')}."
            elif recv > 0:
                msg = f"Deactivated — receivable balance is still ₹{format(recv, '.2f')}."
            else:
                msg = "Shop / Supplier deactivated because it has ledger, opening balance, or product history."
            return {
                "deleted": True,
                "mode": "deactivated",
                "supplier_id": str(locked.pk),
                "supplier": supplier_data(locked, totals),
                "message": msg,
            }
        sid = str(locked.pk)
        sname = locked.name
        sbranch = locked.branch
        record_event(
            action="inventory.supplier.delete",
            actor=actor,
            subject=actor,
            company=locked.company,
            branch=sbranch,
            resource=locked,
            metadata={
                "supplier_id": sid,
                "name": sname,
                "mode": "deleted",
            },
        )
        Supplier.objects.filter(pk=locked.pk).delete()
        return {
            "deleted": True,
            "mode": "deleted",
            "supplier_id": sid,
            "message": "Shop / Supplier permanently deleted.",
        }


def reverse_stock_movement(actor, movement_id, company, branch, *, reason) -> dict:
    clean_reason = (reason or "").strip()
    if len(clean_reason) < 3:
        raise ValidationError({"reason": "A reversal reason of at least 3 characters is required."})
    with transaction.atomic():
        movement = (
            StockMovement.objects.select_for_update()
            .filter(pk=movement_id, company=company, branch=branch)
            .first()
        )
        if movement is None:
            raise NotFound("Stock movement not found.")
        if movement.movement_type not in (
            StockMovement.MovementType.OPENING,
            StockMovement.MovementType.PURCHASE_IN,
        ):
            raise ValidationError(
                {"movement_type": "Only OPENING or PURCHASE_IN stock entries can be reversed."}
            )
        product = (
            InventoryProduct.objects.select_for_update()
            .filter(pk=movement.product_id, company=company, branch=branch)
            .first()
        )
        if product is None:
            raise NotFound("Inventory product not found.")
        batches = list(
            StockBatch.objects.select_for_update().filter(source_movement=movement)
        )
        if len(batches) != 1:
            raise DomainConflict(
                "This stock entry has no reversible batch layer.",
                code="STOCK_BATCH_MISSING",
            )
        batch = batches[0]
        if batch.remaining_qty <= 0:
            raise DomainConflict(
                "This stock entry has already been reversed or fully consumed.",
                code="STOCK_BATCH_ALREADY_USED",
            )
        if batch.remaining_qty < batch.initial_qty:
            raise DomainConflict(
                "Cannot reverse this stock entry because some units from this batch have already been used.",
                code="STOCK_BATCH_ALREADY_USED",
            )
        qty_to_reverse = _q2(batch.initial_qty)
        if product.stock_qty < qty_to_reverse:
            raise DomainConflict(
                "Cannot reverse because current product stock is less than this batch quantity.",
                code="STOCK_BALANCE_INSUFFICIENT",
            )

        linked_entry_id = (
            SupplierLedgerEntry.objects.filter(
                company=company,
                stock_movement=movement,
                reversal__isnull=True,
            )
            .values_list("pk", flat=True)
            .first()
        )
        linked_entry = (
            SupplierLedgerEntry.objects.select_for_update()
            .filter(pk=linked_entry_id)
            .first()
            if linked_entry_id is not None
            else None
        )
        supplier_entry_reversed = False
        if linked_entry is not None:
            reverse_supplier_entry(
                actor,
                linked_entry.supplier_id,
                linked_entry.pk,
                company,
                reason=f"Stock entry reversed: {clean_reason}",
                allow_linked=True,
            )
            supplier_entry_reversed = True

        batch.remaining_qty = Decimal("0.00")
        batch.save(update_fields=["remaining_qty", "updated_at"])

        product.stock_qty = _q2(product.stock_qty - qty_to_reverse)
        _sync_product_fifo_purchase_price(product)
        product.save(update_fields=["stock_qty", "purchase_price", "updated_at"])

        ref_label = f"REV:{movement.reference or movement.movement_type}"[:200]
        adj_movement = StockMovement.objects.create(
            company=company,
            branch=branch,
            product=product,
            movement_type=StockMovement.MovementType.ADJUSTMENT,
            quantity=qty_to_reverse,
            balance_after=product.stock_qty,
            unit_purchase_price=batch.unit_purchase_price,
            unit_retail_price=batch.unit_retail_price,
            reference=ref_label,
            note=clean_reason,
            created_by=actor,
        )
        record_event(
            action="inventory.stock.reverse",
            actor=actor,
            subject=actor,
            company=company,
            branch=branch,
            resource=product,
            reason=clean_reason,
            metadata={
                "product_id": str(product.pk),
                "movement_id": str(movement.pk),
                "batch_id": str(batch.pk),
                "quantity": format(qty_to_reverse, ".2f"),
                "balance_after": format(product.stock_qty, ".2f"),
                "linked_supplier_entry_reversed": supplier_entry_reversed,
            },
        )
        return {
            "product": product_data(product),
            "adjustment_movement": movement_data(adj_movement),
            "reversed_movement_id": str(movement.pk),
            "linked_supplier_entry_reversed": supplier_entry_reversed,
        }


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
    supplier_id=None,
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
        if supplier_id is not None:
            total_cost = _q2(q_qty * batch_purchase_price)
            if total_cost > 0:
                record_supplier_entry(
                    actor,
                    supplier_id,
                    company,
                    branch,
                    entry_type=SupplierLedgerEntry.EntryType.PURCHASE,
                    amount=total_cost,
                    reference=movement.reference,
                    description=(
                        f"Stock In: {product.name} × {q_qty}"
                        + (f" ({movement.note})" if movement.note else "")
                    ),
                    effective_at=movement.created_at,
                    stock_movement=movement,
                )
        return product, movement


def _supplier_totals(supplier_id, company) -> dict:
    opening = _q2(
        Supplier.objects.filter(company=company, pk=supplier_id)
        .values_list("opening_balance", flat=True)
        .first()
        or Decimal("0.00")
    )
    active_entries = SupplierLedgerEntry.objects.filter(
        company=company, supplier_id=supplier_id, reversal__isnull=True
    )
    rows = active_entries.values("entry_type").annotate(total=Sum("amount"))
    totals = {
        SupplierLedgerEntry.EntryType.PURCHASE: Decimal("0.00"),
        SupplierLedgerEntry.EntryType.PAYMENT: Decimal("0.00"),
        SupplierLedgerEntry.EntryType.RETURN: Decimal("0.00"),
    }
    for row in rows:
        totals[row["entry_type"]] = _q2(row["total"] or Decimal("0.00"))
    purchased = totals[SupplierLedgerEntry.EntryType.PURCHASE]
    paid = totals[SupplierLedgerEntry.EntryType.PAYMENT]
    returned = totals[SupplierLedgerEntry.EntryType.RETURN]
    with localcontext() as ctx:
        ctx.prec = 80
        net_balance = _q2(opening + purchased - paid - returned)
        balance_due = max(Decimal("0.00"), net_balance)
        receivable_balance = max(Decimal("0.00"), -net_balance)
    return {
        "opening_balance": opening,
        "total_purchased": purchased,
        "total_paid": paid,
        "total_returned": returned,
        "net_balance": net_balance,
        "balance_due": balance_due,
        "receivable_balance": receivable_balance,
    }


def supplier_totals_bulk(supplier_ids, company) -> dict:
    if not supplier_ids:
        return {}
    openings = {
        sid: _q2(val or Decimal("0.00"))
        for sid, val in Supplier.objects.filter(
            company=company, pk__in=supplier_ids
        ).values_list("pk", "opening_balance")
    }
    rows = (
        SupplierLedgerEntry.objects.filter(
            company=company, supplier_id__in=supplier_ids, reversal__isnull=True
        )
        .values("supplier_id", "entry_type")
        .annotate(total=Sum("amount"))
    )
    raw = {}
    for row in rows:
        bucket = raw.setdefault(
            row["supplier_id"],
            {
                "PURCHASE": Decimal("0.00"),
                "PAYMENT": Decimal("0.00"),
                "RETURN": Decimal("0.00"),
            },
        )
        bucket[row["entry_type"]] = _q2(row["total"] or Decimal("0.00"))
    out = {}
    for sid in supplier_ids:
        b = raw.get(sid) or {
            "PURCHASE": Decimal("0.00"),
            "PAYMENT": Decimal("0.00"),
            "RETURN": Decimal("0.00"),
        }
        opening = openings.get(sid, Decimal("0.00"))
        purchased = b["PURCHASE"]
        paid = b["PAYMENT"]
        returned = b["RETURN"]
        with localcontext() as ctx:
            ctx.prec = 80
            net_balance = _q2(opening + purchased - paid - returned)
            out[sid] = {
                "opening_balance": opening,
                "total_purchased": purchased,
                "total_paid": paid,
                "total_returned": returned,
                "net_balance": net_balance,
                "balance_due": max(Decimal("0.00"), net_balance),
                "receivable_balance": max(Decimal("0.00"), -net_balance),
            }
    return out


def supplier_data(supplier: Supplier, totals=None) -> dict:
    t = totals if totals is not None else _supplier_totals(supplier.pk, supplier.company)
    return {
        "id": str(supplier.pk),
        "company_id": str(supplier.company_id),
        "branch_id": str(supplier.branch_id) if supplier.branch_id else None,
        "branch_name": supplier.branch.name if supplier.branch_id and supplier.branch else None,
        "name": supplier.name,
        "phone": supplier.phone,
        "notes": supplier.notes,
        "opening_balance": format(_q2(supplier.opening_balance or Decimal("0.00")), ".2f"),
        "opening_balance_note": supplier.opening_balance_note,
        "is_active": supplier.is_active,
        "total_purchased": format(t["total_purchased"], ".2f"),
        "total_paid": format(t["total_paid"], ".2f"),
        "total_returned": format(t["total_returned"], ".2f"),
        "net_balance": format(t["net_balance"], ".2f"),
        "balance_due": format(t["balance_due"], ".2f"),
        "receivable_balance": format(t["receivable_balance"], ".2f"),
        "created_at": supplier.created_at.isoformat(),
        "updated_at": supplier.updated_at.isoformat(),
    }


def supplier_entry_data(entry: SupplierLedgerEntry, running_balance=None) -> dict:
    reversal = None
    try:
        reversal = entry.reversal
    except SupplierLedgerReversal.DoesNotExist:
        reversal = None
    return {
        "id": str(entry.pk),
        "supplier_id": str(entry.supplier_id),
        "company_id": str(entry.company_id),
        "branch_id": str(entry.branch_id) if entry.branch_id else None,
        "entry_type": entry.entry_type,
        "amount": format(entry.amount, ".2f"),
        "discount_amount": format(entry.discount_amount, ".2f"),
        "discount_reason": entry.discount_reason,
        "gross_amount": format(Decimal(entry.amount) + Decimal(entry.discount_amount), ".2f"),
        "payment_mode": entry.payment_mode,
        "reference": entry.reference,
        "description": entry.description,
        "effective_at": entry.effective_at.isoformat(),
        "stock_movement_id": str(entry.stock_movement_id) if entry.stock_movement_id else None,
        "vehicle_expense_id": str(entry.vehicle_expense_id) if entry.vehicle_expense_id else None,
        "garage_cost_id": str(entry.garage_cost_id) if entry.garage_cost_id else None,
        "is_reversed": reversal is not None,
        "reversal_reason": reversal.reason if reversal is not None else None,
        "reversed_at": reversal.created_at.isoformat() if reversal is not None else None,
        "running_balance": format(running_balance, ".2f") if running_balance is not None else None,
        "created_by_id": str(entry.created_by_id),
        "created_at": entry.created_at.isoformat(),
    }


def create_supplier(
    actor,
    company,
    branch,
    *,
    name,
    phone="",
    notes="",
    opening_balance=Decimal("0.00"),
    opening_balance_note="",
):
    clean_name = (name or "").strip()
    if not clean_name:
        raise ValidationError({"name": "Shop / Supplier name is required."})
    q_opening = _q2(opening_balance or Decimal("0.00"))
    clean_opening_note = (opening_balance_note or "").strip()
    norm = normalize_supplier_name(clean_name)
    with transaction.atomic():
        if Supplier.objects.filter(
            company=company, normalized_name=norm, is_active=True
        ).exists():
            raise DomainConflict(
                "An active shop / supplier with this name already exists.",
                code="SUPPLIER_DUPLICATE_NAME",
            )
        supplier = Supplier.objects.create(
            company=company,
            branch=branch,
            name=clean_name,
            phone=(phone or "").strip(),
            notes=(notes or "").strip(),
            opening_balance=q_opening,
            opening_balance_note=clean_opening_note,
            created_by=actor,
        )
        metadata = {
            "supplier_id": str(supplier.pk),
            "name": supplier.name,
            "opening_balance": format(q_opening, ".2f"),
        }
        if clean_opening_note:
            metadata["opening_balance_note"] = clean_opening_note
        record_event(
            action="inventory.supplier.create",
            actor=actor,
            subject=actor,
            company=company,
            branch=branch,
            resource=supplier,
            metadata=metadata,
        )
        return supplier


def update_supplier(actor, supplier, data: dict):
    with transaction.atomic():
        locked = Supplier.objects.select_for_update().get(pk=supplier.pk)
        next_name = (data["name"] if "name" in data else locked.name).strip()
        next_active = data["is_active"] if "is_active" in data else locked.is_active
        if not next_name:
            raise ValidationError({"name": "Shop / Supplier name is required."})
        next_norm = normalize_supplier_name(next_name)
        if next_active and Supplier.objects.filter(
            company=locked.company, normalized_name=next_norm, is_active=True
        ).exclude(pk=locked.pk).exists():
            raise DomainConflict(
                "An active shop / supplier with this name already exists.",
                code="SUPPLIER_DUPLICATE_NAME",
            )
        previous_opening = _q2(locked.opening_balance or Decimal("0.00"))
        locked.name = next_name
        if "phone" in data:
            locked.phone = (data["phone"] or "").strip()
        if "notes" in data:
            locked.notes = (data["notes"] or "").strip()
        if "opening_balance" in data:
            locked.opening_balance = _q2(data["opening_balance"] or Decimal("0.00"))
        if "opening_balance_note" in data:
            locked.opening_balance_note = (data["opening_balance_note"] or "").strip()
        locked.is_active = next_active
        locked.save()
        metadata = {
            "supplier_id": str(locked.pk),
            "name": locked.name,
            "is_active": locked.is_active,
            "previous_opening_balance": format(previous_opening, ".2f"),
            "opening_balance": format(_q2(locked.opening_balance), ".2f"),
        }
        if locked.opening_balance_note:
            metadata["opening_balance_note"] = locked.opening_balance_note
        record_event(
            action="inventory.supplier.update",
            actor=actor,
            subject=actor,
            company=locked.company,
            branch=locked.branch,
            resource=locked,
            metadata=metadata,
        )
        return locked


def record_supplier_entry(
    actor,
    supplier_id,
    company,
    branch,
    *,
    entry_type,
    amount,
    discount_amount=Decimal("0.00"),
    discount_reason="",
    paid_now_amount=Decimal("0.00"),
    payment_mode="",
    reference="",
    description="",
    effective_at=None,
    stock_movement=None,
    vehicle_expense=None,
    garage_cost=None,
):
    q_amount = _q2(amount)
    q_discount = _q2(discount_amount or Decimal("0.00"))
    if q_discount < 0:
        raise ValidationError({"discount_amount": "Discount cannot be negative."})
    clean_discount_reason = (discount_reason or "").strip()
    q_paid_now = _q2(paid_now_amount or Decimal("0.00"))
    if q_amount <= 0:
        raise ValidationError({"amount": "Amount must be greater than zero."})
    if entry_type not in SupplierLedgerEntry.EntryType.values:
        raise ValidationError({"entry_type": "Invalid entry type."})
    when = effective_at or timezone.now()
    if when > timezone.now():
        raise ValidationError({"effective_at": "Entry date cannot be in the future."})
    clean_mode = (payment_mode or "").strip().upper()
    if clean_mode not in ("", "CASH", "BANK", "UPI"):
        raise ValidationError({"payment_mode": "Payment mode must be CASH, BANK, or UPI."})

    with transaction.atomic():
        supplier = (
            Supplier.objects.select_for_update()
            .filter(pk=supplier_id, company=company)
            .first()
        )
        if supplier is None:
            raise NotFound("Shop / Supplier not found.")
        if not supplier.is_active:
            raise DomainConflict(
                "Cannot record entries for an inactive shop / supplier.",
                code="SUPPLIER_INACTIVE",
            )
        if entry_type == SupplierLedgerEntry.EntryType.PURCHASE:
            if q_paid_now < 0 or q_paid_now > q_amount:
                raise ValidationError(
                    {"paid_now_amount": "Paid now must be between 0 and the bill amount."}
                )
            entry_mode = ""
        else:
            totals_before = _supplier_totals(supplier.pk, company)
            if q_amount > totals_before["balance_due"]:
                raise DomainConflict(
                    "Amount exceeds the current Supplier balance due.",
                    code="SUPPLIER_BALANCE_EXCEEDED",
                )
            q_paid_now = Decimal("0.00")
            entry_mode = (
                clean_mode or "CASH"
                if entry_type == SupplierLedgerEntry.EntryType.PAYMENT
                else ""
            )

        entry = SupplierLedgerEntry.objects.create(
            company=company,
            branch=branch if branch is not None else supplier.branch,
            supplier=supplier,
            entry_type=entry_type,
            amount=q_amount,
            discount_amount=q_discount if entry_type == SupplierLedgerEntry.EntryType.PURCHASE else Decimal("0.00"),
            discount_reason=clean_discount_reason if entry_type == SupplierLedgerEntry.EntryType.PURCHASE else "",
            payment_mode=entry_mode,
            reference=(reference or "").strip(),
            description=(description or "").strip(),
            effective_at=when,
            stock_movement=stock_movement,
            vehicle_expense=vehicle_expense,
            garage_cost=garage_cost,
            created_by=actor,
        )
        paired_payment = None
        if entry_type == SupplierLedgerEntry.EntryType.PURCHASE and q_paid_now > 0:
            paired_payment = SupplierLedgerEntry.objects.create(
                company=company,
                branch=branch if branch is not None else supplier.branch,
                supplier=supplier,
                entry_type=SupplierLedgerEntry.EntryType.PAYMENT,
                amount=q_paid_now,
                payment_mode=clean_mode or "CASH",
                reference=(reference or "").strip(),
                description=(
                    f"Paid at purchase: {entry.description}"
                    if entry.description
                    else "Paid at purchase"
                ),
                effective_at=when,
                created_by=actor,
            )

        action_map = {
            SupplierLedgerEntry.EntryType.PURCHASE: "inventory.supplier.purchase",
            SupplierLedgerEntry.EntryType.PAYMENT: "inventory.supplier.payment",
            SupplierLedgerEntry.EntryType.RETURN: "inventory.supplier.return",
        }
        record_event(
            action=action_map[entry_type],
            actor=actor,
            subject=actor,
            company=company,
            branch=entry.branch,
            resource=entry,
            metadata={
                "supplier_id": str(supplier.pk),
                "entry_id": str(entry.pk),
                "entry_type": entry_type,
                "amount": format(q_amount, ".2f"),
                "paid_now": format(q_paid_now, ".2f"),
                "payment_mode": paired_payment.payment_mode if paired_payment else entry_mode,
                "reference": entry.reference,
            },
        )
        updated_totals = _supplier_totals(supplier.pk, company)
        return supplier, entry, paired_payment, updated_totals


def reverse_supplier_entry(
    actor, supplier_id, entry_id, company, *, reason, allow_linked=False
):
    clean_reason = (reason or "").strip()
    if len(clean_reason) < 3:
        raise ValidationError({"reason": "A reversal reason of at least 3 characters is required."})
    with transaction.atomic():
        supplier = (
            Supplier.objects.select_for_update()
            .filter(pk=supplier_id, company=company)
            .first()
        )
        if supplier is None:
            raise NotFound("Shop / Supplier not found.")
        entry = (
            SupplierLedgerEntry.objects.select_for_update()
            .filter(pk=entry_id, company=company, supplier=supplier)
            .first()
        )
        if entry is None:
            raise NotFound("Supplier ledger entry not found.")
        if not allow_linked and (
            entry.stock_movement_id
            or entry.vehicle_expense_id
            or entry.garage_cost_id
        ):
            raise DomainConflict(
                "This entry is linked to a Vehicle Expense, Garage Cost, or Stock Movement. Edit, cancel, or reverse it from that source record.",
                code="SUPPLIER_ENTRY_LINKED",
            )
        if SupplierLedgerReversal.objects.filter(entry=entry).exists():
            raise DomainConflict(
                "This entry has already been reversed.",
                code="SUPPLIER_ENTRY_ALREADY_REVERSED",
            )
        totals = _supplier_totals(supplier.pk, company)
        if entry.entry_type == SupplierLedgerEntry.EntryType.PURCHASE:
            with localcontext() as ctx:
                ctx.prec = 80
                floor = min(totals["opening_balance"], Decimal("0.00"))
                projected_net = _q2(totals["net_balance"] - entry.amount)
            if projected_net < floor:
                raise DomainConflict(
                    "Cannot reverse this purchase because payments/returns exceed the remaining balance. Reverse those first.",
                    code="SUPPLIER_REVERSAL_EXCEEDS_BALANCE",
                )
        reversal = SupplierLedgerReversal.objects.create(
            company=company,
            entry=entry,
            reason=clean_reason,
            created_by=actor,
        )
        record_event(
            action="inventory.supplier.entry.reverse",
            actor=actor,
            subject=actor,
            company=company,
            branch=entry.branch,
            resource=entry,
            reason=clean_reason,
            metadata={
                "supplier_id": str(supplier.pk),
                "entry_id": str(entry.pk),
                "reversal_id": str(reversal.pk),
                "entry_type": entry.entry_type,
                "amount": format(entry.amount, ".2f"),
            },
        )
        updated_totals = _supplier_totals(supplier.pk, company)
        return supplier, entry, reversal, updated_totals


def _source_filter_kwargs(*, company, vehicle_expense=None, garage_cost=None):
    if (vehicle_expense is None) == (garage_cost is None):
        raise ValidationError({"source": "Exactly one of vehicle_expense or garage_cost is required."})
    if vehicle_expense is not None:
        return {"company": company, "vehicle_expense": vehicle_expense}
    return {"company": company, "garage_cost": garage_cost}


def supplier_link_summary(*, company, vehicle_expense=None, garage_cost=None) -> dict:
    empty = {
        "supplier_id": None,
        "supplier_name": None,
        "supplier_entry_id": None,
        "supplier_purchase_total": "0.00",
        "supplier_return_total": "0.00",
        "supplier_net_credit": "0.00",
    }
    if vehicle_expense is None and garage_cost is None:
        return empty
    kw = _source_filter_kwargs(company=company, vehicle_expense=vehicle_expense, garage_cost=garage_cost)
    entries = list(
        SupplierLedgerEntry.objects.filter(**kw, reversal__isnull=True)
        .select_related("supplier")
        .order_by("created_at", "id")
    )
    if not entries:
        return empty
    purchase_total = Decimal("0.00")
    return_total = Decimal("0.00")
    active_purchase = None
    for row in entries:
        if row.entry_type == SupplierLedgerEntry.EntryType.PURCHASE:
            purchase_total += row.amount
            active_purchase = row
        elif row.entry_type == SupplierLedgerEntry.EntryType.RETURN:
            return_total += row.amount
    anchor = active_purchase or entries[-1]
    net = max(Decimal("0.00"), _q2(purchase_total - return_total))
    return {
        "supplier_id": str(anchor.supplier_id),
        "supplier_name": anchor.supplier.name if anchor.supplier else None,
        "supplier_entry_id": str(active_purchase.pk) if active_purchase else None,
        "supplier_purchase_total": format(_q2(purchase_total), ".2f"),
        "supplier_return_total": format(_q2(return_total), ".2f"),
        "supplier_net_credit": format(net, ".2f"),
    }


def reverse_linked_supplier_entries_for_source(
    actor, company, *, vehicle_expense=None, garage_cost=None, reason
) -> int:
    """Reverse all active SupplierLedgerEntries linked to an expense/cost (RETURN first, then PURCHASE)."""
    kw = _source_filter_kwargs(company=company, vehicle_expense=vehicle_expense, garage_cost=garage_cost)
    clean_reason = (reason or "").strip()
    if len(clean_reason) < 3:
        clean_reason = f"Source reversed: {clean_reason}" if clean_reason else "Source reversed"
    active_rows = list(
        SupplierLedgerEntry.objects.filter(**kw, reversal__isnull=True)
        .values_list("pk", "supplier_id", "entry_type")
        .order_by("created_at", "id")
    )
    if not active_rows:
        return 0
    # Reverse returns first so the subsequent purchase reversal keeps balance consistent.
    ordered = [r for r in active_rows if r[2] == SupplierLedgerEntry.EntryType.RETURN] + [
        r for r in active_rows if r[2] != SupplierLedgerEntry.EntryType.RETURN
    ]
    for entry_id, supplier_id, _etype in ordered:
        reverse_supplier_entry(
            actor,
            supplier_id,
            entry_id,
            company,
            reason=clean_reason[:500],
            allow_linked=True,
        )
    return len(ordered)


def sync_linked_supplier_for_source(
    actor,
    company,
    branch,
    *,
    vehicle_expense=None,
    garage_cost=None,
    target_supplier_id,
    target_amount,
    reference="",
    description="",
    effective_at=None,
    reason="Updated linked expense/cost",
):
    """Keep linked SupplierLedgerEntry in sync when amount or supplier changes on edit/correction."""
    kw = _source_filter_kwargs(company=company, vehicle_expense=vehicle_expense, garage_cost=garage_cost)
    active_entries = list(
        SupplierLedgerEntry.objects.filter(**kw, reversal__isnull=True).order_by("created_at", "id")
    )
    active_purchases = [e for e in active_entries if e.entry_type == SupplierLedgerEntry.EntryType.PURCHASE]
    active_returns = [e for e in active_entries if e.entry_type == SupplierLedgerEntry.EntryType.RETURN]
    current_supplier_id = active_purchases[-1].supplier_id if active_purchases else None
    current_purchase_total = sum((e.amount for e in active_purchases), Decimal("0.00"))
    current_return_total = sum((e.amount for e in active_returns), Decimal("0.00"))
    next_amount = _q2(target_amount)
    next_supplier_str = str(target_supplier_id) if target_supplier_id else None
    curr_supplier_str = str(current_supplier_id) if current_supplier_id else None

    if curr_supplier_str is None and next_supplier_str is None:
        return
    if curr_supplier_str == next_supplier_str and _q2(current_purchase_total) == next_amount:
        return
    if active_returns and curr_supplier_str != next_supplier_str:
        raise DomainConflict(
            "Cannot change or remove the Credit Shop after supplier returns have been recorded.",
            code="SUPPLIER_HAS_RETURNS",
        )
    if active_returns and next_amount < current_return_total:
        raise DomainConflict(
            "Amount cannot be reduced below the total already returned to the supplier.",
            code="SUPPLIER_AMOUNT_BELOW_RETURNS",
        )
    clean_reason = (reason or "").strip()
    if len(clean_reason) < 3:
        clean_reason = "Updated linked expense/cost"
    with transaction.atomic():
        if curr_supplier_str == next_supplier_str and next_supplier_str is not None and next_amount > 0:
            # Create the replacement purchase first so editing an amount after partial
            # supplier payments does not falsely trip the remaining-balance check.
            record_supplier_entry(
                actor,
                target_supplier_id,
                company,
                branch,
                entry_type=SupplierLedgerEntry.EntryType.PURCHASE,
                amount=next_amount,
                reference=(reference or "").strip(),
                description=(description or "").strip(),
                effective_at=effective_at,
                vehicle_expense=vehicle_expense,
                garage_cost=garage_cost,
            )
            for p in active_purchases:
                reverse_supplier_entry(
                    actor,
                    p.supplier_id,
                    p.pk,
                    company,
                    reason=clean_reason[:500],
                    allow_linked=True,
                )
        else:
            for p in active_purchases:
                reverse_supplier_entry(
                    actor,
                    p.supplier_id,
                    p.pk,
                    company,
                    reason=clean_reason[:500],
                    allow_linked=True,
                )
            if next_supplier_str is not None and next_amount > 0:
                record_supplier_entry(
                    actor,
                    target_supplier_id,
                    company,
                    branch,
                    entry_type=SupplierLedgerEntry.EntryType.PURCHASE,
                    amount=next_amount,
                    reference=(reference or "").strip(),
                    description=(description or "").strip(),
                    effective_at=effective_at,
                    vehicle_expense=vehicle_expense,
                    garage_cost=garage_cost,
                )


def record_linked_supplier_return(
    actor,
    company,
    branch,
    *,
    vehicle_expense=None,
    garage_cost=None,
    amount,
    reason,
    reference="",
    effective_at=None,
):
    """Record a RETURN ledger entry bounded by the remaining net credit of the linked expense/cost."""
    q_amount = _q2(amount)
    if q_amount <= 0:
        raise ValidationError({"amount": "Return amount must be greater than zero."})
    clean_reason = (reason or "").strip()
    if len(clean_reason) < 3:
        raise ValidationError({"reason": "A return reason of at least 3 characters is required."})
    kw = _source_filter_kwargs(company=company, vehicle_expense=vehicle_expense, garage_cost=garage_cost)
    active_entries = list(
        SupplierLedgerEntry.objects.filter(**kw, reversal__isnull=True).order_by("created_at", "id")
    )
    active_purchases = [e for e in active_entries if e.entry_type == SupplierLedgerEntry.EntryType.PURCHASE]
    if not active_purchases:
        raise DomainConflict(
            "This item is not linked to an active credit shop purchase.",
            code="SUPPLIER_LINK_REQUIRED",
        )
    active_returns = [e for e in active_entries if e.entry_type == SupplierLedgerEntry.EntryType.RETURN]
    purchased = sum((e.amount for e in active_purchases), Decimal("0.00"))
    returned = sum((e.amount for e in active_returns), Decimal("0.00"))
    net_credit = max(Decimal("0.00"), _q2(purchased - returned))
    if q_amount > net_credit:
        raise DomainConflict(
            f"Return amount exceeds the remaining credit purchase amount (₹{format(net_credit, '.2f')}).",
            code="SUPPLIER_RETURN_EXCEEDS_CREDIT",
        )
    supplier_id = active_purchases[-1].supplier_id
    supplier, entry, _paired, totals = record_supplier_entry(
        actor,
        supplier_id,
        company,
        branch,
        entry_type=SupplierLedgerEntry.EntryType.RETURN,
        amount=q_amount,
        reference=(reference or "").strip(),
        description=f"Return: {clean_reason}"[:500],
        effective_at=effective_at,
        vehicle_expense=vehicle_expense,
        garage_cost=garage_cost,
    )
    remaining_net = max(Decimal("0.00"), _q2(net_credit - q_amount))
    return supplier, entry, totals, remaining_net


def record_supplier_product_return(
    actor,
    supplier_id,
    company,
    *,
    product_id,
    quantity,
    unit_price=None,
    reference="",
    description="",
    effective_at=None,
):
    """Return inventory product quantity to a supplier: deducts FIFO stock and records RETURN credit atomically."""
    q_qty = _q2(quantity)
    if q_qty <= 0:
        raise ValidationError({"quantity": "Return quantity must be greater than zero."})
    when = effective_at or timezone.now()
    if when > timezone.now():
        raise ValidationError({"effective_at": "Return date cannot be in the future."})

    with transaction.atomic():
        supplier = (
            Supplier.objects.select_for_update()
            .filter(pk=supplier_id, company=company)
            .first()
        )
        if supplier is None:
            raise NotFound("Shop / Supplier not found.")
        if not supplier.is_active:
            raise DomainConflict(
                "Cannot record returns for an inactive shop / supplier.",
                code="SUPPLIER_INACTIVE",
            )
        product = (
            InventoryProduct.objects.select_for_update()
            .filter(pk=product_id, company=company)
            .first()
        )
        if product is None:
            raise NotFound("Inventory product not found.")
        if product.stock_qty < q_qty:
            raise DomainConflict(
                f"Cannot return {q_qty} {product.unit}; only {product.stock_qty} {product.unit} available in stock.",
                code="STOCK_BALANCE_INSUFFICIENT",
            )

        fifo_total, weighted_unit, allocations = _fifo_walk_batches(
            product, q_qty, consume=True
        )
        if unit_price is not None:
            q_unit = _q2(unit_price)
            if q_unit <= 0:
                raise ValidationError({"unit_price": "Unit price must be greater than zero."})
            return_amount = _q2(q_qty * q_unit)
        else:
            q_unit = weighted_unit
            return_amount = fifo_total

        if return_amount <= 0:
            raise ValidationError({"amount": "Computed return amount must be greater than zero."})

        totals_before = _supplier_totals(supplier.pk, company)
        if return_amount > totals_before["balance_due"]:
            raise DomainConflict(
                f"Return amount (₹{format(return_amount, '.2f')}) exceeds the current Supplier balance due (₹{format(totals_before['balance_due'], '.2f')}).",
                code="SUPPLIER_BALANCE_EXCEEDED",
            )

        product.stock_qty = _q2(product.stock_qty - q_qty)
        _sync_product_fifo_purchase_price(product)
        product.save(update_fields=["stock_qty", "purchase_price", "updated_at"])

        clean_ref = (reference or "").strip() or f"SUP-RET:{supplier.name[:30]}"
        clean_desc = (description or "").strip()
        note_text = f"Returned {q_qty} {product.unit} to {supplier.name}" + (
            f" ({clean_desc})" if clean_desc else ""
        )
        movement = StockMovement.objects.create(
            company=company,
            branch=product.branch,
            product=product,
            movement_type=StockMovement.MovementType.ADJUSTMENT,
            quantity=q_qty,
            balance_after=product.stock_qty,
            unit_purchase_price=q_unit,
            unit_retail_price=product.retail_price,
            reference=clean_ref[:200],
            note=note_text[:500],
            created_by=actor,
        )
        for batch, take_qty, b_purchase, b_retail in allocations:
            StockMovementBatchAllocation.objects.create(
                movement=movement,
                batch=batch,
                quantity=take_qty,
                unit_purchase_price=b_purchase,
                unit_retail_price=b_retail,
            )

        entry_desc = (
            f"Return: {product.name} × {q_qty} {product.unit} @ ₹{format(q_unit, '.2f')}"
            + (f" ({clean_desc})" if clean_desc else "")
        )
        sup, entry, _paired, updated_totals = record_supplier_entry(
            actor,
            supplier.pk,
            company,
            product.branch,
            entry_type=SupplierLedgerEntry.EntryType.RETURN,
            amount=return_amount,
            reference=clean_ref[:200],
            description=entry_desc[:500],
            effective_at=when,
            stock_movement=movement,
        )
        return sup, entry, product, movement, updated_totals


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
