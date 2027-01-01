import os
import re
import uuid
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.common.models import TimestampedUUIDModel


def normalize_registration(value):
    """Ignore case and whitespace while preserving punctuation in a plate."""
    return re.sub(r"\s+", "", (value or "").strip()).upper()


def normalize_external_reference(value):
    return (value or "").strip().lower()


def vehicle_image_upload_path(instance, filename):
    ext = os.path.splitext(filename or "")[1].lower() or ".webp"
    if ext not in {".webp", ".jpg", ".jpeg", ".png"}:
        ext = ".webp"
    return f"tenants/{instance.tenant_id}/vehicles/{instance.pk}/{uuid.uuid4().hex}{ext}"


class Vehicle(TimestampedUUIDModel):
    tenant = models.ForeignKey(
        "tenants.Tenant", on_delete=models.PROTECT, related_name="vehicles"
    )
    current_branch = models.ForeignKey(
        "tenants.Branch", on_delete=models.PROTECT, related_name="current_vehicles"
    )
    registration = models.CharField(max_length=40)
    normalized_registration = models.CharField(max_length=40, editable=False)
    model = models.CharField(max_length=160)
    expected_selling_price = models.DecimalField(
        max_digits=38,
        decimal_places=2,
        null=True,
        blank=True,
    )
    image = models.FileField(
        upload_to=vehicle_image_upload_path,
        max_length=500,
        null=True,
        blank=True,
    )
    is_active = models.BooleanField(default=True)
    confirmed_sale = models.OneToOneField(
        "vehicles.VehicleSale",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="active_for_vehicle",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="vehicles_created",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="vehicles_updated",
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(registration__gt="")
                & Q(normalized_registration__gt="")
                & Q(model__gt=""),
                name="vehicle_identity_fields_ck",
            ),
            models.CheckConstraint(
                condition=Q(expected_selling_price__isnull=True)
                | Q(expected_selling_price__gt=0),
                name="vehicle_expected_selling_price_ck",
            ),
            models.UniqueConstraint(
                fields=("tenant", "normalized_registration"),
                condition=Q(is_active=True),
                name="vehicle_active_registration_uq",
            ),
        ]
        indexes = [
            models.Index(
                fields=("tenant", "current_branch", "is_active", "id"),
                name="vehicle_branch_scope_idx",
            )
        ]

    def save(self, *args, **kwargs):
        self.registration = (self.registration or "").strip()
        self.model = (self.model or "").strip()
        self.normalized_registration = normalize_registration(self.registration)
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Vehicle identity is retained; archive/deactivation is a separate workflow.")


class VehicleBranchMovement(TimestampedUUIDModel):
    tenant = models.ForeignKey(
        "tenants.Tenant", on_delete=models.PROTECT, related_name="vehicle_branch_movements"
    )
    vehicle = models.ForeignKey(
        Vehicle, on_delete=models.PROTECT, related_name="branch_movements"
    )
    from_branch = models.ForeignKey(
        "tenants.Branch", on_delete=models.PROTECT, related_name="vehicle_moves_from"
    )
    to_branch = models.ForeignKey(
        "tenants.Branch", on_delete=models.PROTECT, related_name="vehicle_moves_to"
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="vehicle_branch_moves_recorded",
    )
    module_revision = models.ForeignKey(
        "tenants.CompanyModuleState",
        on_delete=models.PROTECT,
        related_name="vehicle_branch_movements",
    )
    moved_at = models.DateTimeField(default=timezone.now, editable=False)
    reason = models.CharField(max_length=500)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=~Q(from_branch_id=F("to_branch_id")),
                name="vehicle_move_branch_diff_ck",
            ),
            models.CheckConstraint(
                condition=Q(reason__gt=""), name="vehicle_move_reason_ck"
            ),
        ]
        indexes = [
            models.Index(
                fields=("tenant", "vehicle", "moved_at", "id"),
                name="vehicle_move_history_idx",
            )
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("Vehicle branch movements are append-only.")
        self.reason = (self.reason or "").strip()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Vehicle branch movements are retained.")


class VehiclePurchase(TimestampedUUIDModel):
    tenant = models.ForeignKey(
        "tenants.Tenant", on_delete=models.PROTECT, related_name="vehicle_purchases"
    )
    vehicle = models.OneToOneField(
        Vehicle, on_delete=models.PROTECT, related_name="purchase"
    )
    branch = models.ForeignKey(
        "tenants.Branch", on_delete=models.PROTECT, related_name="vehicle_purchases"
    )
    purchase_cost = models.DecimalField(max_digits=38, decimal_places=2)
    discount_amount = models.DecimalField(max_digits=38, decimal_places=2, default=Decimal("0.00"))
    discount_reason = models.CharField(max_length=500, blank=True, default="")
    seller_name = models.CharField(max_length=160)
    seller_phone = models.CharField(max_length=40, blank=True)
    investor = models.ForeignKey(
        "investment.Investor",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="vehicle_purchases",
    )
    investor_fund_amount = models.DecimalField(max_digits=38, decimal_places=2)
    running_capital_amount = models.DecimalField(max_digits=38, decimal_places=2)
    investor_share_agreement = models.ForeignKey(
        "investment.InvestorProfitShareAgreement",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="vehicle_purchase_snapshots",
    )
    investor_share_percentage_snapshot = models.DecimalField(
        max_digits=7, decimal_places=4, null=True, blank=True
    )
    purchased_at = models.DateTimeField()
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="vehicle_purchases_recorded",
    )
    vehicle_module_revision = models.ForeignKey(
        "tenants.CompanyModuleState",
        on_delete=models.PROTECT,
        related_name="vehicle_purchases",
    )
    investment_module_revision = models.ForeignKey(
        "tenants.CompanyModuleState",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="funded_vehicle_purchases",
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(purchase_cost__gt=0)
                & Q(investor_fund_amount__gte=0)
                & Q(running_capital_amount__gte=0)
                & Q(purchase_cost__gte=F("investor_fund_amount") + F("running_capital_amount")),
                name="vehicle_purchase_sources_ck",
            ),
            models.CheckConstraint(
                condition=(
                    Q(investor_fund_amount=0, investor__isnull=True, investment_module_revision__isnull=True)
                    | Q(investor_fund_amount__gt=0, investor__isnull=False, investment_module_revision__isnull=False)
                ),
                name="vehicle_purchase_investor_ck",
            ),
            models.CheckConstraint(
                condition=(
                    Q(investor_share_agreement__isnull=True, investor_share_percentage_snapshot__isnull=True)
                    | Q(investor_share_agreement__isnull=False, investor_share_percentage_snapshot__isnull=False)
                ),
                name="vehicle_purchase_share_snapshot_ck",
            ),
            models.CheckConstraint(
                condition=Q(investor_share_percentage_snapshot__isnull=True)
                | Q(investor_share_percentage_snapshot__gte=Decimal("0.0000"), investor_share_percentage_snapshot__lte=Decimal("100.0000")),
                name="vehicle_purchase_share_range_ck",
            ),
            models.CheckConstraint(
                condition=Q(seller_name__gt=""), name="vehicle_purchase_seller_ck"
            ),
            models.CheckConstraint(
                condition=Q(discount_amount__gte=0), name="vehicle_purchase_discount_ck"
            ),
        ]
        indexes = [
            models.Index(
                fields=("tenant", "branch", "purchased_at", "id"),
                name="vehicle_purchase_scope_idx",
            )
        ]

    def save(self, *args, **kwargs):
        self.seller_name = (self.seller_name or "").strip()
        self.seller_phone = (self.seller_phone or "").strip()
        self.discount_reason = (self.discount_reason or "").strip()
        if not self._state.adding:
            raise ValidationError("Vehicle Purchases are immutable; use an audited correction.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Vehicle Purchases are retained.")


class VehiclePurchasePayment(TimestampedUUIDModel):
    class PaymentKind(models.TextChoices):
        ADVANCE = "ADVANCE", "Advance paid for acquisition"
        FULL = "FULL", "Full amount paid for acquisition"
        BALANCE = "BALANCE", "Balance paid for acquisition"

    tenant = models.ForeignKey(
        "tenants.Tenant", on_delete=models.PROTECT, related_name="vehicle_purchase_payments"
    )
    purchase = models.ForeignKey(
        VehiclePurchase, on_delete=models.PROTECT, related_name="payments"
    )
    branch = models.ForeignKey(
        "tenants.Branch", on_delete=models.PROTECT, related_name="vehicle_purchase_payments"
    )
    amount = models.DecimalField(max_digits=38, decimal_places=2)
    payment_kind = models.CharField(
        max_length=16, choices=PaymentKind.choices, default=PaymentKind.FULL
    )
    account = models.ForeignKey(
        "accounting.AccountingAccount", on_delete=models.PROTECT, related_name="vehicle_purchase_payments"
    )
    reference = models.CharField(max_length=200, blank=True)
    effective_at = models.DateTimeField()
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="vehicle_purchase_payments_recorded",
    )
    accounting_module_revision = models.ForeignKey(
        "tenants.CompanyModuleState",
        on_delete=models.PROTECT,
        related_name="vehicle_purchase_payments",
    )

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="vehicle_purchase_payment_amount_ck"),
            models.CheckConstraint(
                condition=Q(payment_kind__in=("ADVANCE", "FULL", "BALANCE")),
                name="vehicle_purchase_payment_kind_ck",
            ),
        ]
        indexes = [
            models.Index(fields=("tenant", "purchase", "effective_at", "id"), name="vehicle_purchase_payment_idx")
        ]

    def save(self, *args, **kwargs):
        self.reference = (self.reference or "").strip()
        if not self._state.adding:
            raise ValidationError("Vehicle Purchase payments are append-only.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Vehicle Purchase payments are retained.")


class VehicleExpense(TimestampedUUIDModel):
    """Approved direct Stock Vehicle cost, separate from Company P&L expense."""

    tenant = models.ForeignKey(
        "tenants.Tenant", on_delete=models.PROTECT, related_name="vehicle_expenses"
    )
    vehicle = models.ForeignKey(
        Vehicle, on_delete=models.PROTECT, related_name="direct_expenses"
    )
    branch = models.ForeignKey(
        "tenants.Branch", on_delete=models.PROTECT, related_name="vehicle_expenses"
    )
    amount = models.DecimalField(max_digits=38, decimal_places=2)
    discount_amount = models.DecimalField(max_digits=38, decimal_places=2, default=Decimal("0.00"))
    discount_reason = models.CharField(max_length=500, blank=True, default="")
    description = models.CharField(max_length=500, blank=True, default="")
    category = models.ForeignKey(
        "accounting.AccountingCategory",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="vehicle_expenses",
    )
    inventory_product = models.ForeignKey(
        "inventory.InventoryProduct",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="vehicle_expenses",
    )
    inventory_quantity = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True
    )
    inventory_price_type = models.CharField(
        max_length=16,
        choices=[("PURCHASE", "Purchase"), ("RETAIL", "Retail")],
        null=True,
        blank=True,
    )
    inventory_unit_price = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True
    )
    fitting_charge = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00")
    )
    investor = models.ForeignKey(
        "investment.Investor",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="vehicle_expenses",
    )
    investor_fund_amount = models.DecimalField(max_digits=38, decimal_places=2)
    running_capital_amount = models.DecimalField(max_digits=38, decimal_places=2)
    effective_at = models.DateTimeField()
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="vehicle_expenses_recorded",
    )
    vehicle_module_revision = models.ForeignKey(
        "tenants.CompanyModuleState",
        on_delete=models.PROTECT,
        related_name="vehicle_expenses",
    )
    investment_module_revision = models.ForeignKey(
        "tenants.CompanyModuleState",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="funded_vehicle_expenses",
    )
    is_post_recovery_reconciled = models.BooleanField(default=False)
    is_post_settlement = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(amount__gt=0)
                & Q(investor_fund_amount__gte=0)
                & Q(running_capital_amount__gte=0)
                & Q(amount=F("investor_fund_amount") + F("running_capital_amount")),
                name="vehicle_expense_sources_ck",
            ),
            models.CheckConstraint(
                condition=(
                    Q(investor_fund_amount=0, investor__isnull=True, investment_module_revision__isnull=True)
                    | Q(investor_fund_amount__gte=0, investor__isnull=False, investment_module_revision__isnull=False)
                ),
                name="vehicle_expense_investor_ck",
            ),
            models.CheckConstraint(
                condition=Q(fitting_charge__gte=0),
                name="vehicle_expense_fitting_charge_ck",
            ),
            models.CheckConstraint(
                condition=Q(discount_amount__gte=0),
                name="vehicle_expense_discount_ck",
            ),
            models.CheckConstraint(
                condition=(
                    Q(is_post_settlement=False)
                    | Q(
                        is_post_settlement=True,
                        investor__isnull=True,
                        investor_fund_amount=Decimal("0.00"),
                    )
                ),
                name="vehicle_expense_post_settlement_ck",
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        inventory_product__isnull=True,
                        inventory_quantity__isnull=True,
                        inventory_price_type__isnull=True,
                        inventory_unit_price__isnull=True,
                    )
                    | Q(
                        inventory_product__isnull=False,
                        inventory_quantity__gt=0,
                        inventory_price_type__in=("PURCHASE", "RETAIL"),
                        inventory_unit_price__gte=0,
                    )
                ),
                name="vehicle_expense_inventory_fields_ck",
            ),
        ]
        indexes = [
            models.Index(fields=("tenant", "branch", "vehicle", "effective_at", "id"), name="vehicle_expense_scope_idx")
        ]

    def save(self, *args, **kwargs):
        self.description = (self.description or "").strip()
        self.discount_reason = (self.discount_reason or "").strip()
        if not self._state.adding:
            raise ValidationError("Vehicle Expenses are immutable; use an audited correction.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Vehicle Expenses are retained.")


class VehicleExpensePayment(TimestampedUUIDModel):
    tenant = models.ForeignKey(
        "tenants.Tenant", on_delete=models.PROTECT, related_name="vehicle_expense_payments"
    )
    expense = models.ForeignKey(
        VehicleExpense, on_delete=models.PROTECT, related_name="payments"
    )
    branch = models.ForeignKey(
        "tenants.Branch", on_delete=models.PROTECT, related_name="vehicle_expense_payments"
    )
    amount = models.DecimalField(max_digits=38, decimal_places=2)
    account = models.ForeignKey(
        "accounting.AccountingAccount", on_delete=models.PROTECT, related_name="vehicle_expense_payments"
    )
    reference = models.CharField(max_length=200)
    normalized_reference = models.CharField(max_length=200, editable=False)
    effective_at = models.DateTimeField()
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="vehicle_expense_payments_recorded",
    )
    accounting_module_revision = models.ForeignKey(
        "tenants.CompanyModuleState",
        on_delete=models.PROTECT,
        related_name="vehicle_expense_payments",
    )
    vehicle_module_revision = models.ForeignKey(
        "tenants.CompanyModuleState",
        on_delete=models.PROTECT,
        related_name="vehicle_expense_payment_vehicle_revisions",
    )

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="vehicle_expense_payment_amount_ck"),
            models.CheckConstraint(
                condition=Q(reference__gt="") & Q(normalized_reference__gt=""),
                name="vehicle_expense_payment_reference_ck",
            ),
            models.UniqueConstraint(
                fields=("tenant", "account", "normalized_reference"),
                name="vehicle_expense_payment_ref_uq",
            ),
        ]
        indexes = [
            models.Index(fields=("tenant", "expense", "effective_at", "id"), name="vehicle_expense_payment_idx")
        ]

    def save(self, *args, **kwargs):
        self.reference = (self.reference or "").strip()
        self.normalized_reference = normalize_external_reference(self.reference)
        if not self._state.adding:
            raise ValidationError("Vehicle Expense payments are append-only.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Vehicle Expense payments are retained.")


class VehicleExpenseRefund(TimestampedUUIDModel):
    tenant = models.ForeignKey(
        "tenants.Tenant", on_delete=models.PROTECT, related_name="vehicle_expense_refunds"
    )
    expense = models.ForeignKey(
        VehicleExpense, on_delete=models.PROTECT, related_name="refunds"
    )
    branch = models.ForeignKey(
        "tenants.Branch", on_delete=models.PROTECT, related_name="vehicle_expense_refunds"
    )
    amount = models.DecimalField(max_digits=38, decimal_places=2)
    applied_amount = models.DecimalField(max_digits=38, decimal_places=2)
    excess_income_category = models.ForeignKey(
        "accounting.AccountingCategory",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="vehicle_expense_refund_income",
    )
    excess_income_description = models.CharField(max_length=500, blank=True)
    excess_income_event = models.OneToOneField(
        "accounting.AccountingEvent",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="vehicle_expense_refund_source",
    )
    account = models.ForeignKey(
        "accounting.AccountingAccount", on_delete=models.PROTECT, related_name="vehicle_expense_refunds"
    )
    effective_at = models.DateTimeField()
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="vehicle_expense_refunds_recorded",
    )
    accounting_module_revision = models.ForeignKey(
        "tenants.CompanyModuleState",
        on_delete=models.PROTECT,
        related_name="vehicle_expense_refunds",
    )
    vehicle_module_revision = models.ForeignKey(
        "tenants.CompanyModuleState",
        on_delete=models.PROTECT,
        related_name="vehicle_expense_refund_vehicle_revisions",
    )
    investment_module_revision = models.ForeignKey(
        "tenants.CompanyModuleState",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="vehicle_expense_refund_investment_revisions",
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(amount__gt=0)
                & Q(applied_amount__gte=0)
                & Q(applied_amount__lte=F("amount")),
                name="vehicle_expense_refund_amount_ck",
            ),
            models.CheckConstraint(
                condition=(
                    Q(applied_amount=F("amount"), excess_income_category__isnull=True,
                      excess_income_description="", excess_income_event__isnull=True)
                    | Q(applied_amount__lt=F("amount"), excess_income_category__isnull=False,
                        excess_income_description__gt="", excess_income_event__isnull=False)
                ),
                name="vehicle_expense_refund_excess_ck",
            ),
        ]
        indexes = [
            models.Index(fields=("tenant", "expense", "effective_at", "id"), name="vehicle_expense_refund_idx")
        ]

    def save(self, *args, **kwargs):
        self.excess_income_description = (self.excess_income_description or "").strip()
        if not self._state.adding:
            raise ValidationError("Vehicle Expense refunds are append-only.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Vehicle Expense refunds are retained.")


class VehicleExpenseCorrection(TimestampedUUIDModel):
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.PROTECT, related_name="vehicle_expense_corrections")
    expense = models.ForeignKey(VehicleExpense, on_delete=models.PROTECT, related_name="corrections")
    branch = models.ForeignKey("tenants.Branch", on_delete=models.PROTECT, related_name="vehicle_expense_corrections")
    version = models.PositiveIntegerField()
    previous_amount = models.DecimalField(max_digits=38, decimal_places=2)
    amount = models.DecimalField(max_digits=38, decimal_places=2)
    discount_amount = models.DecimalField(max_digits=38, decimal_places=2, null=True, blank=True)
    discount_reason = models.CharField(max_length=500, null=True, blank=True)
    previous_investor_fund_amount = models.DecimalField(max_digits=38, decimal_places=2)
    investor_fund_amount = models.DecimalField(max_digits=38, decimal_places=2)
    previous_running_capital_amount = models.DecimalField(max_digits=38, decimal_places=2)
    running_capital_amount = models.DecimalField(max_digits=38, decimal_places=2)
    category = models.ForeignKey(
        "accounting.AccountingCategory",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="vehicle_expense_corrections",
    )
    has_category_override = models.BooleanField(default=False)
    description = models.CharField(max_length=500, null=True, blank=True)
    has_description_override = models.BooleanField(default=False)
    new_effective_at = models.DateTimeField(null=True, blank=True)
    investor = models.ForeignKey(
        "investment.Investor",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="vehicle_expense_corrections",
    )
    has_investor_override = models.BooleanField(default=False)
    is_post_recovery_reconciled = models.BooleanField(default=False)
    reason = models.CharField(max_length=500)
    effective_at = models.DateTimeField()
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="vehicle_expense_corrections_recorded"
    )
    vehicle_module_revision = models.ForeignKey(
        "tenants.CompanyModuleState", on_delete=models.PROTECT, related_name="vehicle_expense_corrections"
    )
    investment_module_revision = models.ForeignKey(
        "tenants.CompanyModuleState",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="vehicle_expense_correction_investment_revisions",
    )
    accounting_module_revision = models.ForeignKey(
        "tenants.CompanyModuleState", on_delete=models.PROTECT, related_name="vehicle_expense_correction_accounting_revisions"
    )

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(version__gt=0), name="vehicle_expense_correction_version_ck"),
            models.CheckConstraint(
                condition=Q(amount__gt=0) & Q(investor_fund_amount__gte=0) & Q(running_capital_amount__gte=0)
                & Q(amount=F("investor_fund_amount") + F("running_capital_amount")),
                name="vehicle_expense_correction_sources_ck",
            ),
            models.CheckConstraint(
                condition=Q(previous_amount__gt=0) & Q(previous_investor_fund_amount__gte=0)
                & Q(previous_running_capital_amount__gte=0)
                & Q(previous_amount=F("previous_investor_fund_amount") + F("previous_running_capital_amount")),
                name="vehicle_expense_correction_previous_ck",
            ),
            models.CheckConstraint(
                condition=(
                    Q(has_category_override=False, category__isnull=True)
                    | Q(has_category_override=True)
                ),
                name="vehicle_expense_corr_cat_ck",
            ),
            models.CheckConstraint(
                condition=(
                    Q(has_description_override=False, description__isnull=True)
                    | Q(has_description_override=True, description__isnull=False)
                ),
                name="vehicle_expense_corr_desc_ck",
            ),
            models.CheckConstraint(
                condition=(
                    Q(has_investor_override=False, investor__isnull=True)
                    | Q(has_investor_override=True, investor__isnull=True, investor_fund_amount=Decimal("0.00"))
                    | Q(has_investor_override=True, investor__isnull=False)
                ),
                name="vehicle_expense_corr_investor_ck",
            ),
            models.CheckConstraint(condition=Q(reason__gt=""), name="vehicle_expense_correction_reason_ck"),
            models.CheckConstraint(
                condition=Q(discount_amount__isnull=True) | Q(discount_amount__gte=0),
                name="vehicle_expense_corr_discount_ck",
            ),
            models.UniqueConstraint(fields=("expense", "version"), name="vehicle_expense_correction_version_uq"),
        ]

    def save(self, *args, **kwargs):
        self.reason = (self.reason or "").strip()
        if self.description is not None:
            self.description = self.description.strip()
        if not self._state.adding:
            raise ValidationError("Vehicle Expense corrections are append-only.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Vehicle Expense corrections are retained.")


class VehicleExpenseReversal(TimestampedUUIDModel):
    """Append-only void/reversal of an erroneous Vehicle Expense."""

    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.PROTECT, related_name="vehicle_expense_reversals")
    expense = models.OneToOneField(VehicleExpense, on_delete=models.PROTECT, related_name="reversal")
    branch = models.ForeignKey("tenants.Branch", on_delete=models.PROTECT, related_name="vehicle_expense_reversals")
    reversed_amount = models.DecimalField(max_digits=38, decimal_places=2)
    reversed_investor_fund_amount = models.DecimalField(max_digits=38, decimal_places=2)
    reversed_running_capital_amount = models.DecimalField(max_digits=38, decimal_places=2)
    reason = models.CharField(max_length=500)
    effective_at = models.DateTimeField()
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="vehicle_expense_reversals_recorded"
    )
    vehicle_module_revision = models.ForeignKey(
        "tenants.CompanyModuleState", on_delete=models.PROTECT, related_name="vehicle_expense_reversals"
    )
    investment_module_revision = models.ForeignKey(
        "tenants.CompanyModuleState",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="vehicle_expense_reversal_investment_revisions",
    )
    accounting_module_revision = models.ForeignKey(
        "tenants.CompanyModuleState", on_delete=models.PROTECT, related_name="vehicle_expense_reversal_accounting_revisions"
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(reversed_amount__gt=0)
                & Q(reversed_investor_fund_amount__gte=0)
                & Q(reversed_running_capital_amount__gte=0)
                & Q(reversed_amount=F("reversed_investor_fund_amount") + F("reversed_running_capital_amount")),
                name="vehicle_expense_reversal_sources_ck",
            ),
            models.CheckConstraint(condition=Q(reason__gt=""), name="vehicle_expense_reversal_reason_ck"),
        ]

    def save(self, *args, **kwargs):
        self.reason = (self.reason or "").strip()
        if not self._state.adding:
            raise ValidationError("Vehicle Expense reversals are append-only.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Vehicle Expense reversals are retained.")


class VehiclePurchaseReversal(TimestampedUUIDModel):
    """Append-only void/reversal of an unsold, expense-free mistaken Vehicle Purchase."""

    tenant = models.ForeignKey(
        "tenants.Tenant", on_delete=models.PROTECT, related_name="vehicle_purchase_reversals"
    )
    purchase = models.OneToOneField(
        VehiclePurchase, on_delete=models.PROTECT, related_name="reversal"
    )
    vehicle = models.ForeignKey(
        Vehicle, on_delete=models.PROTECT, related_name="purchase_reversals"
    )
    branch = models.ForeignKey(
        "tenants.Branch", on_delete=models.PROTECT, related_name="vehicle_purchase_reversals"
    )
    reversed_purchase_cost = models.DecimalField(max_digits=38, decimal_places=2)
    reversed_paid_amount = models.DecimalField(max_digits=38, decimal_places=2)
    reason = models.CharField(max_length=500)
    effective_at = models.DateTimeField()
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="vehicle_purchase_reversals_recorded",
    )
    vehicle_module_revision = models.ForeignKey(
        "tenants.CompanyModuleState",
        on_delete=models.PROTECT,
        related_name="vehicle_purchase_reversals",
    )
    accounting_module_revision = models.ForeignKey(
        "tenants.CompanyModuleState",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="vehicle_purchase_reversal_accounting_revisions",
    )
    investment_module_revision = models.ForeignKey(
        "tenants.CompanyModuleState",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="vehicle_purchase_reversal_investment_revisions",
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(reversed_purchase_cost__gt=0) & Q(reversed_paid_amount__gte=0),
                name="vehicle_purchase_rev_amt_ck",
            ),
            models.CheckConstraint(
                condition=Q(reason__gt=""),
                name="vehicle_purchase_rev_reason_ck",
            ),
        ]
        indexes = [
            models.Index(
                fields=("tenant", "purchase", "effective_at", "id"),
                name="vehicle_purchase_rev_idx",
            )
        ]

    def save(self, *args, **kwargs):
        self.reason = (self.reason or "").strip()
        if not self._state.adding:
            raise ValidationError("Vehicle Purchase reversals are append-only.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Vehicle Purchase reversals are retained.")


class VehiclePurchaseRefund(TimestampedUUIDModel):
    tenant = models.ForeignKey(
        "tenants.Tenant", on_delete=models.PROTECT, related_name="vehicle_purchase_refunds"
    )
    purchase = models.ForeignKey(
        VehiclePurchase, on_delete=models.PROTECT, related_name="refunds"
    )
    purchase_reversal = models.OneToOneField(
        VehiclePurchaseReversal,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="refund_record",
    )
    branch = models.ForeignKey(
        "tenants.Branch", on_delete=models.PROTECT, related_name="vehicle_purchase_refunds"
    )
    amount = models.DecimalField(max_digits=38, decimal_places=2)
    account = models.ForeignKey(
        "accounting.AccountingAccount", on_delete=models.PROTECT, related_name="vehicle_purchase_refunds"
    )
    effective_at = models.DateTimeField()
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name="vehicle_purchase_refunds_recorded",
    )
    accounting_module_revision = models.ForeignKey(
        "tenants.CompanyModuleState", on_delete=models.PROTECT,
        related_name="vehicle_purchase_refunds",
    )
    vehicle_module_revision = models.ForeignKey(
        "tenants.CompanyModuleState", on_delete=models.PROTECT,
        related_name="vehicle_purchase_refund_vehicle_revisions",
    )

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(amount__gt=0), name="vehicle_purchase_refund_amount_ck")]
        indexes = [models.Index(fields=("tenant", "purchase", "effective_at", "id"), name="vehicle_purchase_refund_idx")]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("Vehicle Purchase refunds are append-only.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Vehicle Purchase refunds are retained.")


class VehiclePurchaseCorrection(TimestampedUUIDModel):
    tenant = models.ForeignKey(
        "tenants.Tenant", on_delete=models.PROTECT, related_name="vehicle_purchase_corrections"
    )
    purchase = models.ForeignKey(
        VehiclePurchase, on_delete=models.PROTECT, related_name="corrections"
    )
    branch = models.ForeignKey(
        "tenants.Branch", on_delete=models.PROTECT, related_name="vehicle_purchase_corrections"
    )
    version = models.PositiveIntegerField()
    previous_purchase_cost = models.DecimalField(max_digits=38, decimal_places=2)
    purchase_cost = models.DecimalField(max_digits=38, decimal_places=2)
    discount_amount = models.DecimalField(max_digits=38, decimal_places=2, null=True, blank=True)
    discount_reason = models.CharField(max_length=500, null=True, blank=True)
    previous_investor_fund_amount = models.DecimalField(max_digits=38, decimal_places=2)
    investor_fund_amount = models.DecimalField(max_digits=38, decimal_places=2)
    previous_running_capital_amount = models.DecimalField(max_digits=38, decimal_places=2)
    running_capital_amount = models.DecimalField(max_digits=38, decimal_places=2)
    investor = models.ForeignKey(
        "investment.Investor",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="vehicle_purchase_corrections",
    )
    has_investor_override = models.BooleanField(default=False)
    investor_share_agreement = models.ForeignKey(
        "investment.InvestorProfitShareAgreement",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="vehicle_purchase_corrections",
    )
    investor_share_percentage_snapshot = models.DecimalField(
        max_digits=7, decimal_places=4, null=True, blank=True
    )
    seller_name = models.CharField(max_length=160, null=True, blank=True)
    seller_phone = models.CharField(max_length=40, null=True, blank=True)
    purchased_at = models.DateTimeField(null=True, blank=True)
    is_deferred_funding = models.BooleanField(default=False)
    is_post_recovery_reconciled = models.BooleanField(default=False)
    reason = models.CharField(max_length=500)
    effective_at = models.DateTimeField()
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
        related_name="vehicle_purchase_corrections_recorded",
    )
    vehicle_module_revision = models.ForeignKey(
        "tenants.CompanyModuleState", on_delete=models.PROTECT,
        related_name="vehicle_purchase_corrections",
    )
    investment_module_revision = models.ForeignKey(
        "tenants.CompanyModuleState",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="vehicle_purchase_correction_investment_revisions",
    )
    accounting_module_revision = models.ForeignKey(
        "tenants.CompanyModuleState", on_delete=models.PROTECT,
        related_name="vehicle_purchase_correction_accounting_revisions",
    )

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(version__gt=0), name="vehicle_purchase_correction_version_ck"),
            models.CheckConstraint(
                condition=Q(purchase_cost__gt=0)
                & Q(investor_fund_amount__gte=0)
                & Q(running_capital_amount__gte=0)
                & Q(purchase_cost__gte=F("investor_fund_amount") + F("running_capital_amount")),
                name="vehicle_purchase_correction_sources_ck",
            ),
            models.CheckConstraint(
                condition=Q(previous_purchase_cost__gt=0)
                & Q(previous_investor_fund_amount__gte=0)
                & Q(previous_running_capital_amount__gte=0)
                & Q(previous_purchase_cost__gte=F("previous_investor_fund_amount") + F("previous_running_capital_amount")),
                name="vehicle_purchase_correction_previous_ck",
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        has_investor_override=False,
                        investor__isnull=True,
                        investor_share_agreement__isnull=True,
                        investor_share_percentage_snapshot__isnull=True,
                    )
                    | Q(
                        has_investor_override=True,
                        investor__isnull=True,
                        investor_fund_amount=Decimal("0.00"),
                        investor_share_agreement__isnull=True,
                        investor_share_percentage_snapshot__isnull=True,
                    )
                    | Q(
                        has_investor_override=True,
                        investor__isnull=False,
                        investor_fund_amount__gt=Decimal("0.00"),
                    )
                ),
                name="vehicle_purchase_corr_investor_ck",
            ),
            models.CheckConstraint(
                condition=(
                    Q(is_deferred_funding=False)
                    | (
                        Q(purchase_cost=F("previous_purchase_cost"))
                        & Q(investor_fund_amount__gte=F("previous_investor_fund_amount"))
                        & Q(running_capital_amount__gte=F("previous_running_capital_amount"))
                        & (
                            Q(investor_fund_amount__gt=F("previous_investor_fund_amount"))
                            | Q(running_capital_amount__gt=F("previous_running_capital_amount"))
                        )
                        & Q(seller_name__isnull=True)
                        & Q(seller_phone__isnull=True)
                        & Q(purchased_at__isnull=True)
                        & (Q(previous_investor_fund_amount=Decimal("0.00")) | Q(has_investor_override=False))
                    )
                ),
                name="vehicle_purchase_corr_deferred_ck",
            ),
            models.CheckConstraint(condition=Q(reason__gt=""), name="vehicle_purchase_correction_reason_ck"),
            models.CheckConstraint(
                condition=Q(discount_amount__isnull=True) | Q(discount_amount__gte=0),
                name="vehicle_purchase_corr_discount_ck",
            ),
            models.UniqueConstraint(fields=("purchase", "version"), name="vehicle_purchase_correction_version_uq"),
        ]

    def save(self, *args, **kwargs):
        self.reason = (self.reason or "").strip()
        if not self._state.adding:
            raise ValidationError("Vehicle Purchase corrections are append-only.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Vehicle Purchase corrections are retained.")


class VehicleSale(TimestampedUUIDModel):
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.PROTECT, related_name="vehicle_sales")
    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT, related_name="sales")
    branch = models.ForeignKey("tenants.Branch", on_delete=models.PROTECT, related_name="vehicle_sales")
    sale_price = models.DecimalField(max_digits=38, decimal_places=2)
    discount_amount = models.DecimalField(max_digits=38, decimal_places=2, default=Decimal("0.00"))
    discount_reason = models.CharField(max_length=500, blank=True, default="")
    buyer_name = models.CharField(max_length=160)
    buyer_phone = models.CharField(max_length=40)
    sold_at = models.DateTimeField()
    is_handed_over = models.BooleanField(default=True)
    handover_at = models.DateTimeField(null=True, blank=True)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="vehicle_sales_recorded"
    )
    vehicle_module_revision = models.ForeignKey(
        "tenants.CompanyModuleState", on_delete=models.PROTECT, related_name="vehicle_sales"
    )

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(sale_price__gt=0), name="vehicle_sale_price_ck"),
            models.CheckConstraint(condition=Q(discount_amount__gte=0), name="vehicle_sale_discount_ck"),
            models.CheckConstraint(condition=Q(buyer_name__gt="") & Q(buyer_phone__gt=""), name="vehicle_sale_buyer_ck"),
            models.CheckConstraint(
                condition=Q(is_handed_over=False, handover_at__isnull=True) | Q(is_handed_over=True),
                name="vehicle_sale_handover_ck",
            ),
        ]
        indexes = [models.Index(fields=("tenant", "branch", "sold_at", "id"), name="vehicle_sale_scope_idx")]

    def save(self, *args, **kwargs):
        self.buyer_name = (self.buyer_name or "").strip()
        self.buyer_phone = (self.buyer_phone or "").strip()
        self.discount_reason = (self.discount_reason or "").strip()
        if not self._state.adding:
            raise ValidationError("Confirmed Vehicle Sales are append-only; use an audited correction.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Confirmed Vehicle Sales are retained.")


class VehicleSaleReversal(TimestampedUUIDModel):
    """Append-only cancellation/reversal returning a sold/advanced Vehicle to Unsold."""

    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.PROTECT, related_name="vehicle_sale_reversals")
    sale = models.OneToOneField(VehicleSale, on_delete=models.PROTECT, related_name="reversal")
    branch = models.ForeignKey("tenants.Branch", on_delete=models.PROTECT, related_name="vehicle_sale_reversals")
    reversed_sale_price = models.DecimalField(max_digits=38, decimal_places=2)
    reversed_received_amount = models.DecimalField(max_digits=38, decimal_places=2)
    cancellation_fee = models.DecimalField(
        max_digits=38, decimal_places=2, default=Decimal("0.00")
    )
    cancellation_income_category = models.ForeignKey(
        "accounting.AccountingCategory",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="sale_reversal_forfeitures",
    )
    cancellation_income_event = models.OneToOneField(
        "accounting.AccountingEvent",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="sale_reversal_forfeiture",
    )
    reason = models.CharField(max_length=500)
    effective_at = models.DateTimeField()
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="vehicle_sale_reversals_recorded"
    )
    vehicle_module_revision = models.ForeignKey(
        "tenants.CompanyModuleState", on_delete=models.PROTECT, related_name="vehicle_sale_reversals"
    )
    accounting_module_revision = models.ForeignKey(
        "tenants.CompanyModuleState",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="vehicle_sale_reversal_accounting_revisions",
    )
    investment_module_revision = models.ForeignKey(
        "tenants.CompanyModuleState",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="vehicle_sale_reversal_investment_revisions",
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(reversed_sale_price__gt=0)
                & Q(reversed_received_amount__gte=0)
                & Q(cancellation_fee__gte=0)
                & Q(cancellation_fee__lte=F("reversed_received_amount"))
                & (
                    Q(
                        cancellation_fee=Decimal("0.00"),
                        cancellation_income_category__isnull=True,
                        cancellation_income_event__isnull=True,
                    )
                    | Q(
                        cancellation_fee__gt=Decimal("0.00"),
                        cancellation_income_category__isnull=False,
                        cancellation_income_event__isnull=False,
                    )
                ),
                name="vehicle_sale_reversal_amounts_ck",
            ),
            models.CheckConstraint(condition=Q(reason__gt=""), name="vehicle_sale_reversal_reason_ck"),
        ]
        indexes = [models.Index(fields=("tenant", "sale", "effective_at", "id"), name="vehicle_sale_reversal_idx")]

    def save(self, *args, **kwargs):
        self.reason = (self.reason or "").strip()
        if not self._state.adding:
            raise ValidationError("Vehicle Sale reversals are append-only.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Vehicle Sale reversals are retained.")


class VehicleSaleHandover(TimestampedUUIDModel):
    """Append-only handover event when a Sale was recorded before vehicle handover."""

    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.PROTECT, related_name="vehicle_sale_handovers")
    sale = models.OneToOneField(VehicleSale, on_delete=models.PROTECT, related_name="handover_record")
    branch = models.ForeignKey("tenants.Branch", on_delete=models.PROTECT, related_name="vehicle_sale_handovers")
    handover_at = models.DateTimeField()
    note = models.CharField(max_length=500, blank=True, default="")
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="vehicle_sale_handovers_recorded"
    )
    vehicle_module_revision = models.ForeignKey(
        "tenants.CompanyModuleState", on_delete=models.PROTECT, related_name="vehicle_sale_handovers"
    )

    class Meta:
        indexes = [models.Index(fields=("tenant", "sale", "handover_at", "id"), name="vehicle_sale_handover_idx")]

    def save(self, *args, **kwargs):
        self.note = (self.note or "").strip()
        if not self._state.adding:
            raise ValidationError("Vehicle Sale handover records are append-only.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Vehicle Sale handover records are retained.")


class VehicleSaleCorrection(TimestampedUUIDModel):
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.PROTECT, related_name="vehicle_sale_corrections")
    sale = models.ForeignKey(VehicleSale, on_delete=models.PROTECT, related_name="corrections")
    branch = models.ForeignKey("tenants.Branch", on_delete=models.PROTECT, related_name="vehicle_sale_corrections")
    version = models.PositiveIntegerField()
    previous_sale_price = models.DecimalField(max_digits=38, decimal_places=2)
    sale_price = models.DecimalField(max_digits=38, decimal_places=2)
    discount_amount = models.DecimalField(max_digits=38, decimal_places=2, null=True, blank=True)
    discount_reason = models.CharField(max_length=500, null=True, blank=True)
    has_buyer_override = models.BooleanField(default=False)
    buyer_name = models.CharField(max_length=160, blank=True, default="")
    buyer_phone = models.CharField(max_length=40, blank=True, default="")
    has_sold_at_override = models.BooleanField(default=False)
    new_sold_at = models.DateTimeField(null=True, blank=True)
    has_handover_override = models.BooleanField(default=False)
    new_is_handed_over = models.BooleanField(null=True, blank=True)
    new_handover_at = models.DateTimeField(null=True, blank=True)
    reason = models.CharField(max_length=500)
    effective_at = models.DateTimeField()
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="vehicle_sale_corrections_recorded"
    )
    vehicle_module_revision = models.ForeignKey(
        "tenants.CompanyModuleState", on_delete=models.PROTECT, related_name="vehicle_sale_corrections"
    )
    accounting_module_revision = models.ForeignKey(
        "tenants.CompanyModuleState", on_delete=models.PROTECT, related_name="vehicle_sale_correction_accounting_revisions"
    )

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(version__gt=0), name="vehicle_sale_correction_version_ck"),
            models.CheckConstraint(condition=Q(previous_sale_price__gt=0) & Q(sale_price__gt=0), name="vehicle_sale_correction_price_ck"),
            models.CheckConstraint(
                condition=(
                    Q(has_buyer_override=False, buyer_name="", buyer_phone="")
                    | Q(has_buyer_override=True, buyer_name__gt="", buyer_phone__gt="")
                ),
                name="vehicle_sale_corr_buyer_ck",
            ),
            models.CheckConstraint(
                condition=(
                    Q(has_sold_at_override=False, new_sold_at__isnull=True)
                    | Q(has_sold_at_override=True, new_sold_at__isnull=False)
                ),
                name="vehicle_sale_corr_sold_at_ck",
            ),
            models.CheckConstraint(
                condition=(
                    Q(has_handover_override=False, new_is_handed_over__isnull=True, new_handover_at__isnull=True)
                    | Q(has_handover_override=True, new_is_handed_over=False, new_handover_at__isnull=True)
                    | Q(has_handover_override=True, new_is_handed_over=True)
                ),
                name="vehicle_sale_corr_handover_ck",
            ),
            models.CheckConstraint(condition=Q(reason__gt=""), name="vehicle_sale_correction_reason_ck"),
            models.CheckConstraint(
                condition=Q(discount_amount__isnull=True) | Q(discount_amount__gte=0),
                name="vehicle_sale_corr_discount_ck",
            ),
            models.UniqueConstraint(fields=("sale", "version"), name="vehicle_sale_correction_version_uq"),
        ]

    def save(self, *args, **kwargs):
        self.reason = (self.reason or "").strip()
        self.buyer_name = (self.buyer_name or "").strip()
        self.buyer_phone = (self.buyer_phone or "").strip()
        if not self._state.adding:
            raise ValidationError("Vehicle Sale corrections are append-only.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Vehicle Sale corrections are retained.")


class VehicleSaleReceipt(TimestampedUUIDModel):
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.PROTECT, related_name="vehicle_sale_receipts")
    sale = models.ForeignKey(VehicleSale, on_delete=models.PROTECT, related_name="receipts")
    branch = models.ForeignKey("tenants.Branch", on_delete=models.PROTECT, related_name="vehicle_sale_receipts")
    amount = models.DecimalField(max_digits=38, decimal_places=2)
    account = models.ForeignKey("accounting.AccountingAccount", on_delete=models.PROTECT, related_name="vehicle_sale_receipts")
    reference = models.CharField(max_length=200)
    normalized_reference = models.CharField(max_length=200, editable=False)
    effective_at = models.DateTimeField()
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="vehicle_sale_receipts_recorded"
    )
    vehicle_module_revision = models.ForeignKey(
        "tenants.CompanyModuleState", on_delete=models.PROTECT, related_name="vehicle_sale_receipt_vehicle_revisions"
    )
    accounting_module_revision = models.ForeignKey(
        "tenants.CompanyModuleState", on_delete=models.PROTECT, related_name="vehicle_sale_receipts"
    )
    investment_module_revision = models.ForeignKey(
        "tenants.CompanyModuleState", null=True, blank=True, on_delete=models.PROTECT,
        related_name="vehicle_sale_receipt_investment_revisions",
    )

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="vehicle_sale_receipt_amount_ck"),
            models.CheckConstraint(condition=Q(reference__gt="") & Q(normalized_reference__gt=""), name="vehicle_sale_receipt_reference_ck"),
            models.UniqueConstraint(fields=("tenant", "account", "normalized_reference"), name="vehicle_sale_receipt_ref_uq"),
        ]
        indexes = [models.Index(fields=("tenant", "sale", "effective_at", "id"), name="vehicle_sale_receipt_idx")]

    def save(self, *args, **kwargs):
        self.reference = (self.reference or "").strip()
        self.normalized_reference = normalize_external_reference(self.reference)
        if not self._state.adding:
            raise ValidationError("Buyer receipts are append-only.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Buyer receipts are retained.")


class VehicleSaleRefund(TimestampedUUIDModel):
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.PROTECT, related_name="vehicle_sale_refunds")
    sale = models.ForeignKey(VehicleSale, on_delete=models.PROTECT, related_name="refunds")
    sale_reversal = models.OneToOneField(
        VehicleSaleReversal,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="refund_record",
    )
    branch = models.ForeignKey("tenants.Branch", on_delete=models.PROTECT, related_name="vehicle_sale_refunds")
    amount = models.DecimalField(max_digits=38, decimal_places=2)
    account = models.ForeignKey("accounting.AccountingAccount", on_delete=models.PROTECT, related_name="vehicle_sale_refunds")
    effective_at = models.DateTimeField()
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="vehicle_sale_refunds_recorded"
    )
    vehicle_module_revision = models.ForeignKey(
        "tenants.CompanyModuleState", on_delete=models.PROTECT, related_name="vehicle_sale_refund_vehicle_revisions"
    )
    accounting_module_revision = models.ForeignKey(
        "tenants.CompanyModuleState", on_delete=models.PROTECT, related_name="vehicle_sale_refunds"
    )

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(amount__gt=0), name="vehicle_sale_refund_amount_ck")]
        indexes = [models.Index(fields=("tenant", "sale", "effective_at", "id"), name="vehicle_sale_refund_idx")]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("Buyer refunds are append-only.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Buyer refunds are retained.")


class VehiclePaymentAccountPreference(TimestampedUUIDModel):
    tenant = models.ForeignKey("tenants.Tenant", on_delete=models.PROTECT, related_name="vehicle_payment_preferences")
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="vehicle_payment_preferences"
    )
    account = models.ForeignKey(
        "accounting.AccountingAccount", on_delete=models.PROTECT, related_name="vehicle_payment_preferences"
    )

    class Meta:
        constraints = [models.UniqueConstraint(fields=("tenant", "actor"), name="vehicle_payment_pref_actor_uq")]

    def save(self, *args, **kwargs):
        if self.pk and not self._state.adding and (
            self.tenant_id != type(self).objects.get(pk=self.pk).tenant_id
            or self.actor_id != type(self).objects.get(pk=self.pk).actor_id
        ):
            raise ValidationError("Vehicle payment preferences keep their Company and Accountant identity.")
        return super().save(*args, **kwargs)


class VehicleIdempotencyRecord(TimestampedUUIDModel):
    tenant = models.ForeignKey(
        "tenants.Tenant", on_delete=models.PROTECT, related_name="vehicle_idempotency"
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="vehicle_idempotency_records",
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
                fields=("tenant", "actor", "key"), name="vehicle_idem_scope_key_uq"
            ),
            models.CheckConstraint(
                condition=Q(method__in=("POST", "PATCH", "DELETE")),
                name="vehicle_idem_method_ck",
            ),
        ]
        indexes = [
            models.Index(
                fields=("tenant", "actor", "created_at"),
                name="vehicle_idem_actor_idx",
            )
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("Vehicle idempotency results are immutable.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Vehicle idempotency results are retained.")


class VehicleInvestorResponsibility(TimestampedUUIDModel):
    """Explicit Vehicle-side Investor responsibility lifecycle (ACTIVE | ENDED | SUPERSEDED)."""

    class Status(models.TextChoices):
        ACTIVE = "ACTIVE", "Active"
        ENDED = "ENDED", "Ended"
        SUPERSEDED = "SUPERSEDED", "Superseded"

    tenant = models.ForeignKey(
        "tenants.Tenant", on_delete=models.PROTECT, related_name="vehicle_investor_responsibilities"
    )
    vehicle = models.ForeignKey(
        Vehicle, on_delete=models.PROTECT, related_name="investor_responsibilities"
    )
    investor = models.ForeignKey(
        "investment.Investor", on_delete=models.PROTECT, related_name="vehicle_responsibilities"
    )
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.ACTIVE)
    started_at = models.DateTimeField()
    started_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="vehicle_responsibilities_started"
    )
    ended_at = models.DateTimeField(null=True, blank=True)
    ended_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
        related_name="vehicle_responsibilities_ended",
    )
    end_reason = models.CharField(max_length=500, blank=True, default="")
    vehicle_module_revision = models.ForeignKey(
        "tenants.CompanyModuleState", on_delete=models.PROTECT, related_name="vehicle_responsibilities"
    )
    end_module_revision = models.ForeignKey(
        "tenants.CompanyModuleState", null=True, blank=True, on_delete=models.PROTECT,
        related_name="vehicle_responsibilities_ended",
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    (Q(status="ACTIVE") & Q(ended_at__isnull=True) & Q(ended_by__isnull=True) & Q(end_reason=""))
                    | (
                        Q(status__in=("ENDED", "SUPERSEDED"))
                        & Q(ended_at__isnull=False)
                        & Q(ended_by__isnull=False)
                        & Q(end_reason__gt="")
                    )
                ),
                name="vehicle_inv_resp_state_ck",
            ),
            models.UniqueConstraint(
                fields=("tenant", "vehicle"),
                condition=Q(status__in=("ACTIVE", "ENDED")),
                name="vehicle_inv_resp_current_uq",
            ),
        ]

    def save(self, *args, **kwargs):
        self.end_reason = (self.end_reason or "").strip()
        if not self._state.adding:
            previous = type(self).objects.get(pk=self.pk)
            allow_supersede_from_ended = bool(
                getattr(self, "_allow_supersede_from_ended", False)
                and previous.status == self.Status.ENDED
                and self.status == self.Status.SUPERSEDED
            )
            if previous.status == self.Status.SUPERSEDED or (
                previous.status == self.Status.ENDED and not allow_supersede_from_ended
            ):
                raise ValidationError("Ended or superseded Vehicle Investor responsibility is immutable.")
            if (
                previous.tenant_id != self.tenant_id
                or previous.vehicle_id != self.vehicle_id
                or previous.investor_id != self.investor_id
                or previous.started_at != self.started_at
                or previous.started_by_id != self.started_by_id
            ):
                raise ValidationError("Vehicle Investor responsibility identity fields cannot be changed.")
            if allow_supersede_from_ended and (
                previous.ended_at != self.ended_at
                or previous.ended_by_id != self.ended_by_id
                or previous.end_reason != self.end_reason
            ):
                raise ValidationError("Superseded responsibility must preserve original end history.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Vehicle Investor responsibility history is retained.")
