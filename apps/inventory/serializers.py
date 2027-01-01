from decimal import Decimal

from rest_framework import serializers

from apps.inventory.models import INVENTORY_UNIT_CHOICES


class InventoryProductCreateSerializer(serializers.Serializer):
    company_id = serializers.UUIDField(required=False)
    branch_id = serializers.UUIDField()
    name = serializers.CharField(max_length=160, trim_whitespace=True)
    sku = serializers.CharField(
        max_length=64, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    category_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    default_supplier_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    unit = serializers.ChoiceField(
        choices=INVENTORY_UNIT_CHOICES, required=False, default="pcs"
    )
    purchase_price = serializers.DecimalField(
        max_digits=12, decimal_places=2, min_value=Decimal("0.00")
    )
    retail_price = serializers.DecimalField(
        max_digits=12, decimal_places=2, min_value=Decimal("0.00")
    )
    default_fitting_charge = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        min_value=Decimal("0.00"),
        required=False,
        default=Decimal("0.00"),
    )
    opening_stock = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        min_value=Decimal("0.00"),
        required=False,
        default=Decimal("0.00"),
    )
    add_opening_to_supplier_credit = serializers.BooleanField(required=False, default=False)
    reference = serializers.CharField(
        max_length=120, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    note = serializers.CharField(
        required=False, allow_blank=True, default="", trim_whitespace=True
    )


class InventoryProductUpdateSerializer(serializers.Serializer):
    company_id = serializers.UUIDField(required=False)
    name = serializers.CharField(max_length=160, required=False, trim_whitespace=True)
    sku = serializers.CharField(
        max_length=64, required=False, allow_blank=True, trim_whitespace=True
    )
    category_id = serializers.UUIDField(required=False, allow_null=True)
    default_supplier_id = serializers.UUIDField(required=False, allow_null=True)
    unit = serializers.ChoiceField(choices=INVENTORY_UNIT_CHOICES, required=False)
    purchase_price = serializers.DecimalField(
        max_digits=12, decimal_places=2, min_value=Decimal("0.00"), required=False
    )
    retail_price = serializers.DecimalField(
        max_digits=12, decimal_places=2, min_value=Decimal("0.00"), required=False
    )
    default_fitting_charge = serializers.DecimalField(
        max_digits=12, decimal_places=2, min_value=Decimal("0.00"), required=False
    )
    is_active = serializers.BooleanField(required=False)


class InventoryStockInSerializer(serializers.Serializer):
    company_id = serializers.UUIDField(required=False)
    quantity = serializers.DecimalField(
        max_digits=12, decimal_places=2, min_value=Decimal("0.01")
    )
    purchase_price = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        min_value=Decimal("0.00"),
        required=False,
        allow_null=True,
    )
    retail_price = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        min_value=Decimal("0.00"),
        required=False,
        allow_null=True,
    )
    reference = serializers.CharField(
        max_length=120, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    note = serializers.CharField(
        required=False, allow_blank=True, default="", trim_whitespace=True
    )
    supplier_id = serializers.UUIDField(required=False, allow_null=True, default=None)


class SupplierCreateSerializer(serializers.Serializer):
    company_id = serializers.UUIDField(required=False)
    branch_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    name = serializers.CharField(max_length=160, trim_whitespace=True)
    phone = serializers.CharField(
        max_length=40, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    notes = serializers.CharField(
        max_length=500, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    opening_balance = serializers.DecimalField(
        max_digits=14, decimal_places=2, required=False, default=Decimal("0.00")
    )
    opening_balance_note = serializers.CharField(
        max_length=250, required=False, allow_blank=True, default="", trim_whitespace=True
    )


class SupplierUpdateSerializer(serializers.Serializer):
    company_id = serializers.UUIDField(required=False)
    name = serializers.CharField(max_length=160, required=False, trim_whitespace=True)
    phone = serializers.CharField(
        max_length=40, required=False, allow_blank=True, trim_whitespace=True
    )
    notes = serializers.CharField(
        max_length=500, required=False, allow_blank=True, trim_whitespace=True
    )
    opening_balance = serializers.DecimalField(
        max_digits=14, decimal_places=2, required=False
    )
    opening_balance_note = serializers.CharField(
        max_length=250, required=False, allow_blank=True, trim_whitespace=True
    )
    is_active = serializers.BooleanField(required=False)


class SupplierLedgerEntryCreateSerializer(serializers.Serializer):
    company_id = serializers.UUIDField(required=False)
    branch_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    entry_type = serializers.ChoiceField(choices=("PURCHASE", "PAYMENT", "RETURN"))
    amount = serializers.DecimalField(
        max_digits=38, decimal_places=2, min_value=Decimal("0.01")
    )
    discount_amount = serializers.DecimalField(
        max_digits=38, decimal_places=2, min_value=Decimal("0.00"), required=False, default=Decimal("0.00")
    )
    discount_reason = serializers.CharField(
        max_length=500, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    paid_now_amount = serializers.DecimalField(
        max_digits=38,
        decimal_places=2,
        min_value=Decimal("0.00"),
        required=False,
        default=Decimal("0.00"),
    )
    payment_mode = serializers.ChoiceField(
        choices=("", "CASH", "BANK", "UPI"),
        required=False,
        allow_blank=True,
        default="",
    )
    reference = serializers.CharField(
        max_length=200, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    description = serializers.CharField(
        max_length=500, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    effective_at = serializers.DateTimeField(required=False, allow_null=True, default=None)


class SupplierLedgerReversalSerializer(serializers.Serializer):
    company_id = serializers.UUIDField(required=False)
    reason = serializers.CharField(max_length=500, trim_whitespace=True)


class InventoryMovementReverseSerializer(serializers.Serializer):
    company_id = serializers.UUIDField(required=False)
    reason = serializers.CharField(max_length=500, trim_whitespace=True)


class SupplierProductReturnSerializer(serializers.Serializer):
    company_id = serializers.UUIDField(required=False)
    product_id = serializers.UUIDField()
    quantity = serializers.DecimalField(
        max_digits=12, decimal_places=2, min_value=Decimal("0.01")
    )
    unit_price = serializers.DecimalField(
        max_digits=12,
        decimal_places=2,
        min_value=Decimal("0.01"),
        required=False,
        allow_null=True,
        default=None,
    )
    reference = serializers.CharField(
        max_length=200, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    description = serializers.CharField(
        max_length=500, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    effective_at = serializers.DateTimeField(required=False, allow_null=True, default=None)
