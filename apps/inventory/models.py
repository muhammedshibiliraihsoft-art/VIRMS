from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.common.models import TimestampedUUIDModel

INVENTORY_UNIT_CHOICES = [
    ("pcs", "pcs"),
    ("ltr", "ltr"),
    ("set", "set"),
    ("box", "box"),
    ("kg", "kg"),
    ("mtr", "mtr"),
    ("pair", "pair"),
    ("pack", "pack"),
]
INVENTORY_UNIT_CODES = frozenset(code for code, _ in INVENTORY_UNIT_CHOICES)


class InventoryProduct(TimestampedUUIDModel):
    """Company-and-branch-scoped inventory catalog item with dual pricing."""

    company = models.ForeignKey(
        "tenants.Tenant",
        on_delete=models.PROTECT,
        related_name="inventory_products",
    )
    branch = models.ForeignKey(
        "tenants.Branch",
        on_delete=models.PROTECT,
        related_name="inventory_products",
    )
    name = models.CharField(max_length=160)
    sku = models.CharField(max_length=64, blank=True, default="")
    category = models.ForeignKey(
        "accounting.AccountingCategory",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="inventory_products",
    )
    default_supplier = models.ForeignKey(
        "inventory.Supplier",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="default_products",
    )
    unit = models.CharField(
        max_length=24, choices=INVENTORY_UNIT_CHOICES, default="pcs"
    )
    purchase_price = models.DecimalField(max_digits=12, decimal_places=2)
    retail_price = models.DecimalField(max_digits=12, decimal_places=2)
    default_fitting_charge = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00")
    )
    stock_qty = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00")
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(stock_qty__gte=0),
                name="inventory_product_stock_qty_ck",
            ),
            models.CheckConstraint(
                condition=Q(purchase_price__gte=0),
                name="inventory_product_purchase_price_ck",
            ),
            models.CheckConstraint(
                condition=Q(retail_price__gte=0),
                name="inventory_product_retail_price_ck",
            ),
            models.CheckConstraint(
                condition=Q(default_fitting_charge__gte=0),
                name="inventory_product_fitting_charge_ck",
            ),
            models.CheckConstraint(
                condition=Q(name__regex=r"\S"),
                name="inventory_product_name_ck",
            ),
            models.CheckConstraint(
                condition=Q(unit__regex=r"\S"),
                name="inventory_product_unit_ck",
            ),
            models.UniqueConstraint(
                fields=("company", "branch", "sku"),
                condition=~Q(sku=""),
                name="inventory_product_company_branch_sku_uq",
            ),
        ]
        indexes = [
            models.Index(
                fields=("company", "branch", "is_active", "name"),
                name="inventory_product_scope_idx",
            ),
        ]

    def save(self, *args, **kwargs):
        self.name = (self.name or "").strip()
        self.sku = (self.sku or "").strip()
        self.unit = (self.unit or "").strip()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Inventory products are retained; deactivate instead.")

    def __str__(self):
        return f"{self.name} ({self.sku})" if self.sku else self.name


class StockMovement(TimestampedUUIDModel):
    """Append-only stock ledger entry recording every inventory quantity mutation."""

    class MovementType(models.TextChoices):
        OPENING = "OPENING", "Opening Stock"
        PURCHASE_IN = "PURCHASE_IN", "Purchase In"
        VEHICLE_OUT = "VEHICLE_OUT", "Vehicle Expense Out"
        GARAGE_OUT = "GARAGE_OUT", "Garage Cost Out"
        RETURN_IN = "RETURN_IN", "Return In"
        ADJUSTMENT = "ADJUSTMENT", "Adjustment"

    company = models.ForeignKey(
        "tenants.Tenant",
        on_delete=models.PROTECT,
        related_name="inventory_stock_movements",
    )
    branch = models.ForeignKey(
        "tenants.Branch",
        on_delete=models.PROTECT,
        related_name="inventory_stock_movements",
    )
    product = models.ForeignKey(
        InventoryProduct,
        on_delete=models.PROTECT,
        related_name="movements",
    )
    movement_type = models.CharField(max_length=24, choices=MovementType.choices)
    quantity = models.DecimalField(max_digits=12, decimal_places=2)
    balance_after = models.DecimalField(max_digits=12, decimal_places=2)
    unit_purchase_price = models.DecimalField(max_digits=12, decimal_places=2)
    unit_retail_price = models.DecimalField(max_digits=12, decimal_places=2)
    reference = models.CharField(max_length=200, blank=True, default="")
    note = models.TextField(blank=True, default="")
    vehicle_expense = models.ForeignKey(
        "vehicles.VehicleExpense",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="stock_movements",
    )
    garage_cost = models.ForeignKey(
        "garage.GarageCustomerCost",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="stock_movements",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="inventory_stock_movements",
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gt=0),
                name="inventory_movement_qty_ck",
            ),
            models.CheckConstraint(
                condition=Q(balance_after__gte=0),
                name="inventory_movement_balance_ck",
            ),
            models.CheckConstraint(
                condition=Q(unit_purchase_price__gte=0),
                name="inventory_movement_purchase_price_ck",
            ),
            models.CheckConstraint(
                condition=Q(unit_retail_price__gte=0),
                name="inventory_movement_retail_price_ck",
            ),
            models.CheckConstraint(
                condition=Q(
                    movement_type__in=(
                        "OPENING",
                        "PURCHASE_IN",
                        "VEHICLE_OUT",
                        "GARAGE_OUT",
                        "RETURN_IN",
                        "ADJUSTMENT",
                    )
                ),
                name="inventory_movement_type_ck",
            ),
            models.CheckConstraint(
                condition=~(Q(vehicle_expense__isnull=False) & Q(garage_cost__isnull=False)),
                name="inventory_movement_single_source_ck",
            ),
            models.UniqueConstraint(
                fields=("vehicle_expense", "movement_type"),
                condition=Q(vehicle_expense__isnull=False, movement_type="RETURN_IN"),
                name="inventory_movement_vehicle_return_uq",
            ),
            models.UniqueConstraint(
                fields=("garage_cost", "movement_type"),
                condition=Q(garage_cost__isnull=False, movement_type="RETURN_IN"),
                name="inventory_movement_garage_return_uq",
            ),
        ]
        indexes = [
            models.Index(
                fields=("product", "-created_at"),
                name="inventory_movement_product_idx",
            ),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("Stock movements are append-only.")
        self.reference = (self.reference or "").strip()
        self.note = (self.note or "").strip()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Stock movements are retained.")


class StockBatch(TimestampedUUIDModel):
    """FIFO cost layer for remaining inventory stock."""

    company = models.ForeignKey(
        "tenants.Tenant",
        on_delete=models.PROTECT,
        related_name="inventory_stock_batches",
    )
    branch = models.ForeignKey(
        "tenants.Branch",
        on_delete=models.PROTECT,
        related_name="inventory_stock_batches",
    )
    product = models.ForeignKey(
        InventoryProduct,
        on_delete=models.PROTECT,
        related_name="batches",
    )
    source_movement = models.ForeignKey(
        StockMovement,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="created_batches",
    )
    initial_qty = models.DecimalField(max_digits=12, decimal_places=2)
    remaining_qty = models.DecimalField(max_digits=12, decimal_places=2)
    unit_purchase_price = models.DecimalField(max_digits=12, decimal_places=2)
    unit_retail_price = models.DecimalField(max_digits=12, decimal_places=2)
    received_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(initial_qty__gt=0),
                name="inventory_batch_initial_qty_ck",
            ),
            models.CheckConstraint(
                condition=Q(remaining_qty__gte=0) & Q(remaining_qty__lte=models.F("initial_qty")),
                name="inventory_batch_remaining_qty_ck",
            ),
            models.CheckConstraint(
                condition=Q(unit_purchase_price__gte=0),
                name="inventory_batch_purchase_price_ck",
            ),
            models.CheckConstraint(
                condition=Q(unit_retail_price__gte=0),
                name="inventory_batch_retail_price_ck",
            ),
        ]
        indexes = [
            models.Index(
                fields=("product", "received_at", "id"),
                name="inventory_batch_fifo_idx",
            ),
        ]

    def __str__(self):
        return f"{self.product_id} ({self.remaining_qty}/{self.initial_qty} @ {self.unit_purchase_price})"


class StockMovementBatchAllocation(TimestampedUUIDModel):
    """Exact per-batch FIFO consumption slice linked to an outbound StockMovement."""

    movement = models.ForeignKey(
        StockMovement,
        on_delete=models.PROTECT,
        related_name="batch_allocations",
    )
    batch = models.ForeignKey(
        StockBatch,
        on_delete=models.PROTECT,
        related_name="consumption_allocations",
    )
    quantity = models.DecimalField(max_digits=12, decimal_places=2)
    unit_purchase_price = models.DecimalField(max_digits=12, decimal_places=2)
    unit_retail_price = models.DecimalField(max_digits=12, decimal_places=2)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("movement", "batch"),
                name="inventory_movement_batch_uq",
            ),
            models.CheckConstraint(
                condition=Q(quantity__gt=0),
                name="inventory_mov_batch_qty_ck",
            ),
            models.CheckConstraint(
                condition=Q(unit_purchase_price__gte=0),
                name="inventory_mov_batch_purchase_ck",
            ),
            models.CheckConstraint(
                condition=Q(unit_retail_price__gte=0),
                name="inventory_mov_batch_retail_ck",
            ),
        ]
        ordering = ("batch__received_at", "batch__created_at", "id")

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("Stock movement batch allocations are append-only.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Stock movement batch allocations are retained.")


def normalize_supplier_name(value):
    return " ".join((value or "").split()).lower()


class Supplier(TimestampedUUIDModel):
    """Outside shop / parts supplier for tracking credit purchases and payable balances."""

    company = models.ForeignKey(
        "tenants.Tenant",
        on_delete=models.PROTECT,
        related_name="inventory_suppliers",
    )
    branch = models.ForeignKey(
        "tenants.Branch",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="inventory_suppliers",
    )
    name = models.CharField(max_length=160)
    normalized_name = models.CharField(max_length=160, editable=False)
    phone = models.CharField(max_length=40, blank=True, default="")
    notes = models.CharField(max_length=500, blank=True, default="")
    opening_balance = models.DecimalField(
        max_digits=14, decimal_places=2, default=Decimal("0.00")
    )
    opening_balance_note = models.CharField(max_length=250, blank=True, default="")
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="inventory_suppliers_created",
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(name__regex=r"\S") & Q(normalized_name__regex=r"\S"),
                name="inventory_supplier_name_ck",
            ),
            models.UniqueConstraint(
                fields=("company", "normalized_name"),
                condition=Q(is_active=True),
                name="inventory_supplier_active_name_uq",
            ),
        ]
        indexes = [
            models.Index(
                fields=("company", "is_active", "name"),
                name="inventory_supplier_scope_idx",
            ),
        ]

    def save(self, *args, **kwargs):
        self.name = (self.name or "").strip()
        self.normalized_name = normalize_supplier_name(self.name)
        self.phone = (self.phone or "").strip()
        self.notes = (self.notes or "").strip()
        self.opening_balance_note = (self.opening_balance_note or "").strip()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Suppliers are retained; deactivate instead.")

    def __str__(self):
        return self.name


class SupplierLedgerEntry(TimestampedUUIDModel):
    """Append-only credit purchase, payment, or return entry for a Supplier."""

    class EntryType(models.TextChoices):
        PURCHASE = "PURCHASE", "Credit Purchase"
        PAYMENT = "PAYMENT", "Payment"
        RETURN = "RETURN", "Return / Credit Note"

    class PaymentMode(models.TextChoices):
        NONE = "", "—"
        CASH = "CASH", "Cash"
        BANK = "BANK", "Bank"
        UPI = "UPI", "UPI"

    company = models.ForeignKey(
        "tenants.Tenant",
        on_delete=models.PROTECT,
        related_name="supplier_ledger_entries",
    )
    branch = models.ForeignKey(
        "tenants.Branch",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="supplier_ledger_entries",
    )
    supplier = models.ForeignKey(
        Supplier,
        on_delete=models.PROTECT,
        related_name="entries",
    )
    entry_type = models.CharField(max_length=16, choices=EntryType.choices)
    amount = models.DecimalField(max_digits=38, decimal_places=2)
    discount_amount = models.DecimalField(max_digits=38, decimal_places=2, default=Decimal("0.00"))
    discount_reason = models.CharField(max_length=500, blank=True, default="")
    payment_mode = models.CharField(
        max_length=16, choices=PaymentMode.choices, blank=True, default=""
    )
    reference = models.CharField(max_length=200, blank=True, default="")
    description = models.CharField(max_length=500, blank=True, default="")
    effective_at = models.DateTimeField(default=timezone.now)
    stock_movement = models.ForeignKey(
        StockMovement,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="supplier_entries",
    )
    vehicle_expense = models.ForeignKey(
        "vehicles.VehicleExpense",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="supplier_entries",
    )
    garage_cost = models.ForeignKey(
        "garage.GarageCustomerCost",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="supplier_entries",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="supplier_ledger_entries_created",
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(amount__gt=0),
                name="supplier_entry_amount_ck",
            ),
            models.CheckConstraint(
                condition=Q(discount_amount__gte=0),
                name="supplier_entry_discount_ck",
            ),
            models.CheckConstraint(
                condition=Q(entry_type__in=("PURCHASE", "PAYMENT", "RETURN")),
                name="supplier_entry_type_ck",
            ),
            models.CheckConstraint(
                condition=Q(payment_mode__in=("", "CASH", "BANK", "UPI")),
                name="supplier_entry_pay_mode_ck",
            ),
            models.CheckConstraint(
                condition=~(
                    (Q(stock_movement__isnull=False) & Q(vehicle_expense__isnull=False))
                    | (Q(stock_movement__isnull=False) & Q(garage_cost__isnull=False))
                    | (Q(vehicle_expense__isnull=False) & Q(garage_cost__isnull=False))
                ),
                name="supplier_entry_single_source_ck",
            ),
        ]
        indexes = [
            models.Index(
                fields=("company", "supplier", "effective_at", "id"),
                name="supplier_entry_scope_idx",
            ),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("Supplier ledger entries are append-only.")
        self.reference = (self.reference or "").strip()
        self.description = (self.description or "").strip()
        self.discount_reason = (self.discount_reason or "").strip()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Supplier ledger entries are retained.")


class SupplierLedgerReversal(TimestampedUUIDModel):
    """Append-only reversal marking a mistaken SupplierLedgerEntry inactive."""

    company = models.ForeignKey(
        "tenants.Tenant",
        on_delete=models.PROTECT,
        related_name="supplier_ledger_reversals",
    )
    entry = models.OneToOneField(
        SupplierLedgerEntry,
        on_delete=models.PROTECT,
        related_name="reversal",
    )
    reason = models.CharField(max_length=500)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="supplier_ledger_reversals_created",
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(reason__regex=r"\S"),
                name="supplier_reversal_reason_ck",
            ),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("Supplier ledger reversals are append-only.")
        self.reason = (self.reason or "").strip()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Supplier ledger reversals are retained.")


class InventoryIdempotencyRecord(TimestampedUUIDModel):
    tenant = models.ForeignKey(
        "tenants.Tenant", on_delete=models.PROTECT, related_name="inventory_idempotency"
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="inventory_idempotency_records",
    )
    key = models.CharField(max_length=128)
    method = models.CharField(max_length=8)
    path = models.CharField(max_length=240)
    request_hash = models.CharField(max_length=64)
    response_status = models.PositiveSmallIntegerField()
    response_body = models.JSONField()
    completed_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("tenant", "actor", "key"), name="inventory_idem_scope_key_uq"
            ),
            models.CheckConstraint(
                condition=Q(method__in=("POST", "PATCH", "DELETE")),
                name="inventory_idem_method_ck",
            ),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("Inventory idempotency records are append-only.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Inventory idempotency records are retained.")
