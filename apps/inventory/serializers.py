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
