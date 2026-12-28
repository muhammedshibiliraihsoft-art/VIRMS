import os
from decimal import Decimal, localcontext

from rest_framework import serializers

ALLOWED_VEHICLE_IMAGE_EXTENSIONS = {".webp", ".jpg", ".jpeg", ".png"}
ALLOWED_VEHICLE_IMAGE_CONTENT_TYPES = {"image/webp", "image/jpeg", "image/png"}
MAX_VEHICLE_IMAGE_BYTES = 5 * 1024 * 1024
_IMAGE_FORMAT_EXTENSIONS = {
    "webp": {".webp"},
    "png": {".png"},
    "jpeg": {".jpg", ".jpeg"},
}
_IMAGE_FORMAT_CONTENT_TYPES = {
    "webp": "image/webp",
    "png": "image/png",
    "jpeg": "image/jpeg",
}


def _detect_vehicle_image_format(file_obj):
    pos = None
    try:
        if hasattr(file_obj, "tell"):
            pos = file_obj.tell()
        if hasattr(file_obj, "seek"):
            file_obj.seek(0)
        header = file_obj.read(16)
    finally:
        if hasattr(file_obj, "seek"):
            file_obj.seek(pos if pos is not None else 0)
    if not header:
        return None
    if len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WEBP":
        return "webp"
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if header.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    return None


def validate_vehicle_image_file(file_obj):
    if file_obj is None:
        return None
    size = getattr(file_obj, "size", None)
    if size is not None and (size <= 0 or size > MAX_VEHICLE_IMAGE_BYTES):
        raise serializers.ValidationError("Vehicle image must be non-empty and 5 MB or smaller.")
    ext = os.path.splitext(getattr(file_obj, "name", "") or "")[1].lower()
    content_type = (getattr(file_obj, "content_type", "") or "").split(";")[0].strip().lower()
    if content_type in {"image/jpg", "image/pjpeg"}:
        content_type = "image/jpeg"
    if ext and ext not in ALLOWED_VEHICLE_IMAGE_EXTENSIONS:
        raise serializers.ValidationError("Vehicle image must be WebP, PNG, or JPEG.")
    if content_type and content_type not in ALLOWED_VEHICLE_IMAGE_CONTENT_TYPES:
        raise serializers.ValidationError("Vehicle image must be WebP, PNG, or JPEG.")
    detected = _detect_vehicle_image_format(file_obj)
    if detected is None:
        raise serializers.ValidationError("Vehicle image must be a valid WebP, PNG, or JPEG file.")
    if ext and ext not in _IMAGE_FORMAT_EXTENSIONS[detected]:
        raise serializers.ValidationError("Vehicle image file extension does not match its content.")
    if content_type and content_type != _IMAGE_FORMAT_CONTENT_TYPES[detected]:
        raise serializers.ValidationError("Vehicle image content type does not match its content.")
    return file_obj


class VehicleWriteSerializer(serializers.Serializer):
    registration = serializers.CharField(max_length=40, trim_whitespace=True)
    model = serializers.CharField(max_length=160, trim_whitespace=True)
    expected_selling_price = serializers.DecimalField(
        max_digits=38,
        decimal_places=2,
        required=False,
        allow_null=True,
        min_value=Decimal("0.01"),
    )
    branch_id = serializers.UUIDField(required=False)
    image = serializers.FileField(required=False, allow_null=True)
    remove_image = serializers.BooleanField(required=False)

    def to_internal_value(self, data):
        if "expected_selling_price" in data and isinstance(data.get("expected_selling_price"), str):
            if not data["expected_selling_price"].strip():
                mutable = data.copy()
                mutable["expected_selling_price"] = None
                data = mutable
        return super().to_internal_value(data)

    def validate_image(self, value):
        return validate_vehicle_image_file(value)

    def validate(self, attrs):
        if "registration" in attrs and not attrs.get("registration", "").strip():
            raise serializers.ValidationError({"registration": "A registration number is required."})
        if "model" in attrs and not attrs.get("model", "").strip():
            raise serializers.ValidationError({"model": "A model/description is required."})
        if not self.partial:
            if not attrs.get("registration", "").strip():
                raise serializers.ValidationError({"registration": "A registration number is required."})
            if not attrs.get("model", "").strip():
                raise serializers.ValidationError({"model": "A model/description is required."})
        return attrs


class VehicleListQuerySerializer(serializers.Serializer):
    branch_id = serializers.UUIDField(required=False)
    vehicle_id = serializers.UUIDField(required=False)
    investor_id = serializers.UUIDField(required=False)
    search = serializers.CharField(max_length=80, required=False, allow_blank=False)
    is_sold = serializers.BooleanField(required=False, allow_null=True, default=None)
    has_workers = serializers.BooleanField(required=False, allow_null=True, default=None)
    work_date = serializers.DateField(required=False, allow_null=True, default=None)
    context = serializers.ChoiceField(choices=("all", "stock", "customer"), required=False)


class VehicleRegisterQuerySerializer(serializers.Serializer):
    page = serializers.IntegerField(required=False, min_value=1, default=1)
    branch_id = serializers.UUIDField(required=False)
    investor_id = serializers.UUIDField(required=False)
    search = serializers.CharField(max_length=80, required=False, allow_blank=False)
    context = serializers.ChoiceField(choices=("all", "stock", "customer"), required=False, default="all")
    status = serializers.ChoiceField(
        choices=("all", "unsold", "in_work", "sold", "advanced", "unpaid", "purchased", "customer_vehicles"),
        required=False,
        default="all",
    )
    has_workers = serializers.BooleanField(required=False, allow_null=True, default=None)
    work_date = serializers.DateField(required=False, allow_null=True, default=None)


class VehicleBranchMoveSerializer(serializers.Serializer):
    to_branch_id = serializers.UUIDField()
    reason = serializers.CharField(max_length=500, trim_whitespace=True)

    def validate_reason(self, value):
        if not value:
            raise serializers.ValidationError("A reason is required.")
        return value


def _apply_default_purchase_funding(attrs):
    """Preserve auto-fill for legacy callers unless deferred/explicit funding is used."""
    allow_unfunded = attrs.pop("allow_unfunded", False)
    if attrs.get("running_capital_amount") is None:
        if allow_unfunded:
            attrs["running_capital_amount"] = Decimal("0.00")
        else:
            with localcontext() as context:
                context.prec = 80
                attrs["running_capital_amount"] = (
                    Decimal(attrs["purchase_cost"]) - Decimal(attrs["investor_fund_amount"])
                )


class VehiclePurchaseWriteSerializer(serializers.Serializer):
    vehicle_id = serializers.UUIDField()
    branch_id = serializers.UUIDField()
    purchase_cost = serializers.DecimalField(max_digits=38, decimal_places=2, min_value=Decimal("0.00"))
    discount_amount = serializers.DecimalField(
        max_digits=38, decimal_places=2, min_value=Decimal("0.00"), required=False, default=Decimal("0.00")
    )
    discount_reason = serializers.CharField(
        max_length=500, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    seller_name = serializers.CharField(max_length=160, trim_whitespace=True)
    seller_phone = serializers.CharField(max_length=40, required=False, allow_blank=True, default="")
    investor_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    investor_fund_amount = serializers.DecimalField(
        max_digits=38, decimal_places=2, min_value=Decimal("0.00"), required=False, default=Decimal("0.00")
    )
    running_capital_amount = serializers.DecimalField(
        max_digits=38, decimal_places=2, min_value=Decimal("0.00"), required=False, allow_null=True
    )
    allow_unfunded = serializers.BooleanField(required=False, default=False)
    purchased_at = serializers.DateTimeField(required=False)
    initial_payment_amount = serializers.DecimalField(
        max_digits=38, decimal_places=2, min_value=Decimal("0.00"), required=False, default="0.00"
    )
    initial_payment_account_id = serializers.UUIDField(required=False, allow_null=True)
    initial_payment_effective_at = serializers.DateTimeField(required=False)
    initial_payment_kind = serializers.ChoiceField(
        choices=("ADVANCE", "FULL", "BALANCE"),
        required=False,
        allow_null=True,
        default=None,
    )
    image = serializers.FileField(required=False, allow_null=True)
    allow_future_date = serializers.BooleanField(required=False, default=False)

    def validate_image(self, value):
        return validate_vehicle_image_file(value)

    def validate(self, attrs):
        if not attrs.get("seller_name", "").strip():
            raise serializers.ValidationError({"seller_name": "Seller name is required."})
        if attrs["purchase_cost"] <= 0:
            raise serializers.ValidationError({"purchase_cost": "Purchase cost must be greater than zero."})
        _apply_default_purchase_funding(attrs)
        return attrs


class StockVehiclePurchaseWriteSerializer(serializers.Serializer):
    registration = serializers.CharField(max_length=40, trim_whitespace=True)
    model = serializers.CharField(max_length=160, trim_whitespace=True)
    branch_id = serializers.UUIDField()
    purchase_cost = serializers.DecimalField(max_digits=38, decimal_places=2, min_value=Decimal("0.00"))
    discount_amount = serializers.DecimalField(
        max_digits=38, decimal_places=2, min_value=Decimal("0.00"), required=False, default=Decimal("0.00")
    )
    discount_reason = serializers.CharField(
        max_length=500, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    seller_name = serializers.CharField(max_length=160, trim_whitespace=True)
    seller_phone = serializers.CharField(max_length=40, required=False, allow_blank=True, default="")
    investor_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    investor_fund_amount = serializers.DecimalField(
        max_digits=38, decimal_places=2, min_value=Decimal("0.00"), required=False, default=Decimal("0.00")
    )
    running_capital_amount = serializers.DecimalField(
        max_digits=38, decimal_places=2, min_value=Decimal("0.00"), required=False, allow_null=True
    )
    allow_unfunded = serializers.BooleanField(required=False, default=False)
    purchased_at = serializers.DateTimeField(required=False)
    initial_payment_amount = serializers.DecimalField(
        max_digits=38, decimal_places=2, min_value=Decimal("0.00"), required=False, default="0.00"
    )
    initial_payment_account_id = serializers.UUIDField(required=False, allow_null=True)
    initial_payment_effective_at = serializers.DateTimeField(required=False)
    initial_payment_kind = serializers.ChoiceField(
        choices=("ADVANCE", "FULL", "BALANCE"),
        required=False,
        allow_null=True,
        default=None,
    )
    image = serializers.FileField(required=False, allow_null=True)

    def validate_image(self, value):
        return validate_vehicle_image_file(value)

    def validate(self, attrs):
        if not attrs.get("registration", "").strip():
            raise serializers.ValidationError({"registration": "A registration number is required."})
        if not attrs.get("model", "").strip():
            raise serializers.ValidationError({"model": "A model/description is required."})
        if not attrs.get("seller_name", "").strip():
            raise serializers.ValidationError({"seller_name": "Seller name is required."})
        if attrs["purchase_cost"] <= 0:
            raise serializers.ValidationError({"purchase_cost": "Purchase cost must be greater than zero."})
        _apply_default_purchase_funding(attrs)
        return attrs


class VehiclePurchasePaymentSerializer(serializers.Serializer):
    account_id = serializers.UUIDField()
    amount = serializers.DecimalField(max_digits=38, decimal_places=2, min_value=Decimal("0.00"))
    effective_at = serializers.DateTimeField(required=False)
    reference = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    payment_kind = serializers.ChoiceField(
        choices=("ADVANCE", "FULL", "BALANCE"),
        required=False,
        allow_null=True,
        default=None,
    )
    investor_id = serializers.UUIDField(required=False, allow_null=True)
    investor_fund_amount = serializers.DecimalField(
        max_digits=38, decimal_places=2, min_value=Decimal("0.00"), required=False, allow_null=True, default=None
    )
    running_capital_amount = serializers.DecimalField(
        max_digits=38, decimal_places=2, min_value=Decimal("0.00"), required=False, allow_null=True, default=None
    )

    def validate_amount(self, value):
        if value <= 0:
            raise serializers.ValidationError("Payment must be greater than zero.")
        return value


class VehicleExpenseWriteSerializer(serializers.Serializer):
    amount = serializers.DecimalField(
        max_digits=38, decimal_places=2, min_value=Decimal("0.01"), required=False, allow_null=True, default=None
    )
    discount_amount = serializers.DecimalField(
        max_digits=38, decimal_places=2, min_value=Decimal("0.00"), required=False, default=Decimal("0.00")
    )
    discount_reason = serializers.CharField(
        max_length=500, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    description = serializers.CharField(
        max_length=500, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    category_id = serializers.UUIDField(required=False, allow_null=True, default=None)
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
    investor_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    investor_fund_amount = serializers.DecimalField(
        max_digits=38, decimal_places=2, min_value=Decimal("0.00"), required=False
    )
    running_capital_amount = serializers.DecimalField(
        max_digits=38, decimal_places=2, min_value=Decimal("0.00"), required=False, allow_null=True
    )
    company_only = serializers.BooleanField(required=False, default=False)
    post_settlement = serializers.BooleanField(required=False, default=False)
    supplier_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    effective_at = serializers.DateTimeField(required=False)

    def validate(self, attrs):
        if attrs.get("post_settlement"):
            if attrs.get("investor_id") is not None:
                raise serializers.ValidationError(
                    {"investor_id": "Do not select an Investor for a Post-Settlement Company-only expense."}
                )
            if attrs.get("investor_fund_amount") not in (None, Decimal("0.00")):
                raise serializers.ValidationError(
                    {"investor_fund_amount": "Investor Fund allocation must be 0.00 for a Post-Settlement expense."}
                )
            attrs["company_only"] = True
        if attrs.get("company_only"):
            if attrs.get("investor_id") is not None:
                raise serializers.ValidationError(
                    {"investor_id": "Do not select an Investor for a Company-only expense."}
                )
            if attrs.get("investor_fund_amount") not in (None, Decimal("0.00")):
                raise serializers.ValidationError(
                    {"investor_fund_amount": "Investor Fund allocation must be 0.00 for a Company-only expense."}
                )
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
        else:
            if attrs.get("amount") is None:
                raise serializers.ValidationError({"amount": "Amount is required."})
            fund = attrs.get("investor_fund_amount")
            running = attrs.get("running_capital_amount")
            if fund is not None and running is not None:
                with localcontext() as context:
                    context.prec = 80
                    if Decimal(attrs["amount"]) != Decimal(fund) + Decimal(running):
                        raise serializers.ValidationError({
                            "running_capital_amount": "Fund and Company amounts must equal the full Vehicle Expense."
                        })
        return attrs


class VehicleExpenseBatchCreateSerializer(serializers.Serializer):
    items = serializers.ListField(
        child=VehicleExpenseWriteSerializer(),
        min_length=1,
        max_length=50,
    )


class VehicleExpensePaymentSerializer(serializers.Serializer):
    account_id = serializers.UUIDField()
    amount = serializers.DecimalField(max_digits=38, decimal_places=2, min_value=Decimal("0.01"))
    reference = serializers.CharField(max_length=200, trim_whitespace=True)
    effective_at = serializers.DateTimeField(required=False)

    def validate_reference(self, value):
        if not value.strip():
            raise serializers.ValidationError("A bank transaction ID or cash voucher number is required.")
        return value.strip()


class VehicleExpenseRefundSerializer(serializers.Serializer):
    account_id = serializers.UUIDField()
    amount = serializers.DecimalField(max_digits=38, decimal_places=2, min_value=Decimal("0.01"))
    excess_income_category_id = serializers.UUIDField(required=False, allow_null=True)
    excess_income_description = serializers.CharField(max_length=500, required=False, allow_blank=True, trim_whitespace=True)
    effective_at = serializers.DateTimeField(required=False)


class VehiclePurchaseRefundSerializer(serializers.Serializer):
    account_id = serializers.UUIDField()
    amount = serializers.DecimalField(max_digits=38, decimal_places=2, min_value=Decimal("0.01"))
    effective_at = serializers.DateTimeField(required=False)


class VehiclePurchaseCorrectionSerializer(serializers.Serializer):
    purchase_cost = serializers.DecimalField(max_digits=38, decimal_places=2, min_value=Decimal("0.01"))
    discount_amount = serializers.DecimalField(
        max_digits=38, decimal_places=2, min_value=Decimal("0.00"), required=False, allow_null=True
    )
    discount_reason = serializers.CharField(
        max_length=500, required=False, allow_blank=True, allow_null=True, trim_whitespace=True
    )
    investor_id = serializers.UUIDField(required=False, allow_null=True)
    investor_fund_amount = serializers.DecimalField(
        max_digits=38, decimal_places=2, min_value=Decimal("0.00"), required=False
    )
    running_capital_amount = serializers.DecimalField(
        max_digits=38, decimal_places=2, min_value=Decimal("0.00"), required=False, allow_null=True
    )
    seller_name = serializers.CharField(max_length=160, required=False, trim_whitespace=True)
    seller_phone = serializers.CharField(max_length=40, required=False, allow_blank=True, trim_whitespace=True)
    purchased_at = serializers.DateTimeField(required=False)
    reason = serializers.CharField(max_length=500, trim_whitespace=True)
    allow_future_date = serializers.BooleanField(required=False, default=False)

    def validate_reason(self, value):
        if not value.strip():
            raise serializers.ValidationError("A correction reason is required.")
        return value.strip()

    def validate(self, attrs):
        if "seller_name" in attrs and not attrs["seller_name"].strip():
            raise serializers.ValidationError({"seller_name": "Seller name cannot be blank."})
        if "investor_fund_amount" in attrs and attrs["investor_fund_amount"] > attrs["purchase_cost"]:
            raise serializers.ValidationError(
                {"investor_fund_amount": "Investor Fund allocation cannot exceed the Purchase cost."}
            )
        if "running_capital_amount" in attrs and attrs["running_capital_amount"] is not None:
            fund_val = attrs.get("investor_fund_amount") or Decimal("0.00")
            with localcontext() as context:
                context.prec = 80
                if Decimal(fund_val) + Decimal(attrs["running_capital_amount"]) > Decimal(attrs["purchase_cost"]):
                    raise serializers.ValidationError(
                        {"funding": "Investor Fund and Company Running Capital cannot exceed the Purchase cost."}
                    )
        return attrs


class VehicleSaleWriteSerializer(serializers.Serializer):
    vehicle_id = serializers.UUIDField()
    branch_id = serializers.UUIDField()
    sale_price = serializers.DecimalField(max_digits=38, decimal_places=2, min_value=Decimal("0.01"))
    discount_amount = serializers.DecimalField(
        max_digits=38, decimal_places=2, min_value=Decimal("0.00"), required=False, default=Decimal("0.00")
    )
    discount_reason = serializers.CharField(
        max_length=500, required=False, allow_blank=True, default="", trim_whitespace=True
    )
    buyer_name = serializers.CharField(max_length=160, trim_whitespace=True)
    buyer_phone = serializers.CharField(max_length=40, trim_whitespace=True)
    sold_at = serializers.DateTimeField(required=False)
    is_handed_over = serializers.BooleanField(required=False, default=True)
    handover_at = serializers.DateTimeField(required=False, allow_null=True, default=None)
    initial_receipt_amount = serializers.DecimalField(
        max_digits=38, decimal_places=2, min_value=Decimal("0.00"), required=False, default=Decimal("0.00")
    )
    initial_receipt_account_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    initial_receipt_reference = serializers.CharField(
        max_length=200, required=False, allow_blank=True, default="", trim_whitespace=True
    )

    def validate(self, attrs):
        if not attrs.get("buyer_name", "").strip():
            raise serializers.ValidationError({"buyer_name": "Buyer name is required."})
        if not attrs.get("buyer_phone", "").strip():
            raise serializers.ValidationError({"buyer_phone": "Buyer phone is required."})
        initial_amount = attrs.get("initial_receipt_amount") or Decimal("0.00")
        if initial_amount > 0:
            if initial_amount > attrs["sale_price"]:
                raise serializers.ValidationError({"initial_receipt_amount": "Initial receipt cannot exceed the Sale price."})
            if not attrs.get("initial_receipt_account_id"):
                raise serializers.ValidationError({"initial_receipt_account_id": "Cash/Bank account is required when recording a payment at sale."})
            if not (attrs.get("initial_receipt_reference") or "").strip():
                raise serializers.ValidationError({"initial_receipt_reference": "A bank transaction ID or cash voucher number is required."})
        if not attrs.get("is_handed_over", True) and attrs.get("handover_at") is not None:
            raise serializers.ValidationError({"handover_at": "Handover date cannot be set when the vehicle is not handed over."})
        return attrs


class VehicleSaleHandoverSerializer(serializers.Serializer):
    handover_at = serializers.DateTimeField(required=False, allow_null=True, default=None)
    note = serializers.CharField(max_length=500, required=False, allow_blank=True, default="", trim_whitespace=True)


class VehicleSaleReceiptSerializer(serializers.Serializer):
    account_id = serializers.UUIDField()
    amount = serializers.DecimalField(max_digits=38, decimal_places=2, min_value=Decimal("0.01"))
    reference = serializers.CharField(max_length=200, trim_whitespace=True)
    effective_at = serializers.DateTimeField(required=False)

    def validate_reference(self, value):
        if not value.strip():
            raise serializers.ValidationError("A bank transaction ID or cash voucher number is required.")
        return value.strip()


class VehicleSaleRefundSerializer(serializers.Serializer):
    account_id = serializers.UUIDField()
    amount = serializers.DecimalField(max_digits=38, decimal_places=2, min_value=Decimal("0.01"))
    investor_principal_amount = serializers.DecimalField(
        max_digits=38, decimal_places=2, min_value=Decimal("0.00"), required=False,
    )
    effective_at = serializers.DateTimeField(required=False)


class VehicleSaleCorrectionSerializer(serializers.Serializer):
    sale_price = serializers.DecimalField(
        max_digits=38, decimal_places=2, min_value=Decimal("0.01"), required=False, allow_null=True, default=None,
    )
    discount_amount = serializers.DecimalField(
        max_digits=38, decimal_places=2, min_value=Decimal("0.00"), required=False, allow_null=True, default=None,
    )
    discount_reason = serializers.CharField(
        max_length=500, required=False, allow_blank=True, allow_null=True, trim_whitespace=True, default=None,
    )
    buyer_name = serializers.CharField(max_length=160, required=False, allow_blank=False, trim_whitespace=True, default=None)
    buyer_phone = serializers.CharField(max_length=40, required=False, allow_blank=False, trim_whitespace=True, default=None)
    sold_at = serializers.DateTimeField(required=False, allow_null=True, default=None)
    is_handed_over = serializers.BooleanField(required=False, allow_null=True, default=None)
    handover_at = serializers.DateTimeField(required=False, allow_null=True, default=None)
    reason = serializers.CharField(max_length=500, trim_whitespace=True)

    def validate_reason(self, value):
        if not value.strip():
            raise serializers.ValidationError("A correction reason is required.")
        return value.strip()

    def validate(self, attrs):
        editable = ("sale_price", "discount_amount", "discount_reason", "buyer_name", "buyer_phone", "sold_at", "is_handed_over", "handover_at")
        if not any(attrs.get(field) is not None for field in editable):
            raise serializers.ValidationError({"reason": "Specify at least one Sale field to update."})
        return attrs


class VehiclePurchaseReversalSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=500, trim_whitespace=True)
    account_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    effective_at = serializers.DateTimeField(required=False, allow_null=True, default=None)
    deactivate_vehicle = serializers.BooleanField(required=False, default=True)

    def validate_reason(self, value):
        cleaned = value.strip()
        if len(cleaned) < 3:
            raise serializers.ValidationError("A reversal reason of at least 3 characters is required.")
        return cleaned


class VehiclePurchaseShareAgreementAttachSerializer(serializers.Serializer):
    agreement_id = serializers.UUIDField()
    reason = serializers.CharField(max_length=500, trim_whitespace=True)

    def validate_reason(self, value):
        cleaned = value.strip()
        if len(cleaned) < 3:
            raise serializers.ValidationError("A reason of at least 3 characters is required.")
        return cleaned


class VehicleInvestorReassignSerializer(serializers.Serializer):
    target_investor_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    reason = serializers.CharField(max_length=500, trim_whitespace=True)

    def validate_reason(self, value):
        cleaned = value.strip()
        if len(cleaned) < 3:
            raise serializers.ValidationError("A reason of at least 3 characters is required.")
        return cleaned


class VehicleSaleReversalSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=500, trim_whitespace=True)
    account_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    effective_at = serializers.DateTimeField(required=False, allow_null=True, default=None)
    cancellation_fee = serializers.DecimalField(
        max_digits=38, decimal_places=2, min_value=Decimal("0.00"), required=False, default=Decimal("0.00"),
    )
    cancellation_income_category_id = serializers.UUIDField(required=False, allow_null=True, default=None)

    def validate_reason(self, value):
        cleaned = value.strip()
        if len(cleaned) < 3:
            raise serializers.ValidationError("A reversal reason of at least 3 characters is required.")
        return cleaned


class VehicleExpenseCorrectionSerializer(serializers.Serializer):
    amount = serializers.DecimalField(max_digits=38, decimal_places=2, min_value=Decimal("0.01"), required=False)
    discount_amount = serializers.DecimalField(
        max_digits=38, decimal_places=2, min_value=Decimal("0.00"), required=False, allow_null=True
    )
    discount_reason = serializers.CharField(
        max_length=500, trim_whitespace=True, required=False, allow_blank=True, allow_null=True
    )
    category_id = serializers.UUIDField(required=False, allow_null=True)
    description = serializers.CharField(max_length=500, trim_whitespace=True, required=False, allow_blank=False)
    effective_at = serializers.DateTimeField(required=False, allow_null=True)
    investor_id = serializers.UUIDField(required=False, allow_null=True)
    company_only = serializers.BooleanField(required=False)
    supplier_id = serializers.UUIDField(required=False, allow_null=True)
    allow_completed_garage_override = serializers.BooleanField(required=False, default=False)
    reason = serializers.CharField(max_length=500, trim_whitespace=True)

    def validate_reason(self, value):
        if not value.strip():
            raise serializers.ValidationError("A correction reason is required.")
        return value.strip()

    def validate(self, attrs):
        if attrs.get("company_only") is True and attrs.get("investor_id") is not None:
            raise serializers.ValidationError(
                {"investor_id": "Company-only expense cannot also select an Investor."}
            )
        editable_keys = {"amount", "discount_amount", "discount_reason", "category_id", "description", "effective_at", "investor_id", "company_only"}
        if not any(key in attrs for key in editable_keys):
            raise serializers.ValidationError(
                {"reason": "Specify at least one Vehicle Expense field to update."}
            )
        return attrs


class VehicleExpenseReversalSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=500, trim_whitespace=True)
    effective_at = serializers.DateTimeField(required=False, allow_null=True)
    allow_completed_garage_override = serializers.BooleanField(required=False, default=False)

    def validate_reason(self, value):
        cleaned = value.strip()
        if len(cleaned) < 3:
            raise serializers.ValidationError("A reversal reason of at least 3 characters is required.")
        return cleaned


class VehicleExpenseSupplierReturnSerializer(serializers.Serializer):
    amount = serializers.DecimalField(max_digits=38, decimal_places=2, min_value=Decimal("0.01"))
    reason = serializers.CharField(max_length=500, trim_whitespace=True)
    reference = serializers.CharField(max_length=200, required=False, allow_blank=True, default="", trim_whitespace=True)
    effective_at = serializers.DateTimeField(required=False, allow_null=True, default=None)

    def validate_reason(self, value):
        cleaned = value.strip()
        if len(cleaned) < 3:
            raise serializers.ValidationError("A return reason of at least 3 characters is required.")
        return cleaned


class VehicleInvestorResponsibilityEndSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=500, trim_whitespace=True)

    def validate_reason(self, value):
        cleaned = value.strip()
        if len(cleaned) < 3:
            raise serializers.ValidationError("A reason of at least 3 characters is required.")
        return cleaned


class VehicleDeactivateSerializer(serializers.Serializer):
    reason = serializers.CharField(
        max_length=500, required=False, allow_blank=True, trim_whitespace=True, default="",
    )
