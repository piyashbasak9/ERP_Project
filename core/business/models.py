import uuid
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from core.common.managers import BranchScopedManager, BranchScopedModel


def product_image_path(instance, _filename):
    return f"business/products/{uuid.uuid4().hex}.jpg"


class ProductCategory(models.Model):
    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True, default="")
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = "business_product_categories"
        ordering = ["name", "pk"]

    def __str__(self):
        return self.name


class UnitOfMeasure(models.Model):
    name = models.CharField(max_length=80, unique=True)
    abbreviation = models.CharField(max_length=16, unique=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = "business_units"
        ordering = ["name", "pk"]

    def __str__(self):
        return f"{self.name} ({self.abbreviation})"


class Product(models.Model):
    code = models.CharField(max_length=40, unique=True)
    barcode = models.CharField(max_length=80, blank=True, default="")
    name = models.CharField(max_length=160)
    category = models.ForeignKey(
        ProductCategory,
        on_delete=models.PROTECT,
        related_name="products",
    )
    unit = models.ForeignKey(
        UnitOfMeasure,
        on_delete=models.PROTECT,
        related_name="products",
    )
    description = models.TextField(blank=True, default="")
    image = models.ImageField(upload_to=product_image_path, blank=True)
    reorder_level = models.DecimalField(
        max_digits=18, decimal_places=3, default=Decimal(0)
    )
    default_selling_price = models.DecimalField(
        max_digits=18,
        decimal_places=2,
        default=Decimal("0.00"),
    )
    tax_rate = models.DecimalField(
        max_digits=7, decimal_places=4, default=Decimal("0.0000")
    )
    track_stock = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "business_products"
        ordering = ["code", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["barcode"],
                condition=~Q(barcode=""),
                name="uniq_business_product_barcode",
            ),
            models.CheckConstraint(
                condition=Q(reorder_level__gte=0),
                name="business_product_reorder_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(default_selling_price__gte=0),
                name="business_product_price_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(tax_rate__gte=0) & Q(tax_rate__lte=100),
                name="business_product_tax_rate_range",
            ),
        ]

    def clean(self):
        errors = {}
        self.code = self.code.strip()
        self.barcode = self.barcode.strip()
        self.name = self.name.strip()
        if not self.code:
            errors["code"] = "Product code is required."
        if not self.name:
            errors["name"] = "Product name is required."
        if self.category_id and not self.category.is_active:
            errors["category"] = "Select an active category."
        if self.unit_id and not self.unit.is_active:
            errors["unit"] = "Select an active unit."
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f"{self.code} — {self.name}"


class StockLevelQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise TypeError("Stock levels can only be updated by the stock service.")

    def bulk_update(self, *args, **kwargs):
        raise TypeError("Stock levels can only be updated by the stock service.")


class StockLevel(BranchScopedModel):
    product = models.ForeignKey(
        Product, on_delete=models.PROTECT, related_name="stock_levels"
    )
    quantity_on_hand = models.DecimalField(
        max_digits=18, decimal_places=3, default=Decimal(0)
    )
    average_cost = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0.00")
    )
    stock_value = models.DecimalField(
        max_digits=18, decimal_places=2, default=Decimal("0.00")
    )
    updated_at = models.DateTimeField(auto_now=True)

    objects = BranchScopedManager.from_queryset(StockLevelQuerySet)()
    unscoped = StockLevelQuerySet.as_manager()

    class Meta:
        db_table = "business_stock_levels"
        ordering = ["branch_id", "product__code"]
        constraints = [
            models.UniqueConstraint(
                fields=["branch", "product"],
                name="uniq_business_stock_level_branch_product",
            ),
        ]

    def __str__(self):
        return f"{self.product} @ {self.branch}: {self.quantity_on_hand}"

    def save(self, *args, **kwargs):
        if self.pk and not getattr(self, "_stock_service_authorized", False):
            raise ValidationError(
                "Stock levels can only be updated by the stock service."
            )
        super().save(*args, **kwargs)


class StockMovementQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise TypeError("Stock movements are append-only.")

    def delete(self):
        raise TypeError("Stock movements are append-only.")

    def bulk_create(self, *args, **kwargs):
        raise TypeError("Stock movements must be posted by the stock service.")

    def bulk_update(self, *args, **kwargs):
        raise TypeError("Stock movements are append-only.")


class StockMovement(BranchScopedModel):
    OPENING = "opening"
    PURCHASE = "purchase"
    SALE = "sale"
    SALES_RETURN = "sales_return"
    PURCHASE_RETURN = "purchase_return"
    ADJUSTMENT_IN = "adjustment_in"
    ADJUSTMENT_OUT = "adjustment_out"
    DAMAGE = "damage"
    MOVEMENT_CHOICES = [
        (OPENING, "Opening stock"),
        (PURCHASE, "Purchase receipt"),
        (SALE, "Sale"),
        (SALES_RETURN, "Sales return"),
        (PURCHASE_RETURN, "Purchase return"),
        (ADJUSTMENT_IN, "Adjustment in"),
        (ADJUSTMENT_OUT, "Adjustment out"),
        (DAMAGE, "Damage write-off"),
    ]
    INCOMING_TYPES = {OPENING, PURCHASE, SALES_RETURN, ADJUSTMENT_IN}
    OUTGOING_TYPES = {SALE, PURCHASE_RETURN, ADJUSTMENT_OUT, DAMAGE}

    product = models.ForeignKey(
        Product, on_delete=models.PROTECT, related_name="movements"
    )
    movement_type = models.CharField(max_length=24, choices=MOVEMENT_CHOICES)
    quantity = models.DecimalField(max_digits=18, decimal_places=3)
    unit_cost = models.DecimalField(max_digits=18, decimal_places=2)
    total_cost = models.DecimalField(max_digits=18, decimal_places=2)
    selling_price = models.DecimalField(
        max_digits=18, decimal_places=2, null=True, blank=True
    )
    reference_document = models.CharField(max_length=120, blank=True, default="")
    reason = models.TextField(blank=True, default="")
    idempotency_key = models.UUIDField(default=uuid.uuid4)
    original_movement = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="returns",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="business_stock_movements",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    objects = StockMovementQuerySet.as_manager()
    unscoped = StockMovementQuerySet.as_manager()

    class Meta:
        db_table = "business_stock_movements"
        ordering = ["-created_at", "-pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["created_by", "idempotency_key"],
                name="uniq_business_stock_movement_request",
            ),
            models.CheckConstraint(
                condition=Q(quantity__gt=0), name="business_stock_qty_positive"
            ),
            models.CheckConstraint(
                condition=Q(unit_cost__gte=0), name="business_stock_cost_nonnegative"
            ),
            models.CheckConstraint(
                condition=Q(total_cost__gte=0), name="business_stock_total_nonnegative"
            ),
            models.CheckConstraint(
                condition=Q(selling_price__isnull=True) | Q(selling_price__gte=0),
                name="business_stock_selling_price_nonnegative",
            ),
        ]
        indexes = [
            models.Index(
                fields=["branch", "product", "created_at"],
                name="biz_stock_branch_prod_idx",
            ),
            models.Index(
                fields=["movement_type", "created_at"],
                name="biz_stock_type_created_idx",
            ),
        ]

    @property
    def signed_quantity(self):
        return (
            self.quantity
            if self.movement_type in self.INCOMING_TYPES
            else -self.quantity
        )

    @property
    def revenue_amount(self):
        if self.movement_type != self.SALE or self.selling_price is None:
            return Decimal("0.00")
        return (self.quantity * self.selling_price).quantize(Decimal("0.01"))

    @property
    def gross_profit(self):
        return self.revenue_amount - self.total_cost

    def save(self, *args, **kwargs):
        if not getattr(self, "_stock_service_authorized", False):
            raise ValidationError(
                "Stock movements must be posted by the stock service."
            )
        if self.pk:
            raise ValidationError("Stock movements are immutable.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Stock movements are immutable.")


class StockChangeRequest(models.Model):
    STATUS_PENDING = "pending"
    STATUS_POSTED = "posted"
    STATUS_REJECTED = "rejected"
    STATUS_CHOICES = [
        (STATUS_PENDING, "Pending approval"),
        (STATUS_POSTED, "Posted"),
        (STATUS_REJECTED, "Rejected"),
    ]

    branch = models.ForeignKey("branch.Branch", on_delete=models.PROTECT)
    product = models.ForeignKey(
        Product, on_delete=models.PROTECT, related_name="change_requests"
    )
    movement_type = models.CharField(
        max_length=24,
        choices=[
            (StockMovement.OPENING, "Opening stock"),
            (StockMovement.ADJUSTMENT_IN, "Adjustment in"),
            (StockMovement.ADJUSTMENT_OUT, "Adjustment out"),
            (StockMovement.DAMAGE, "Damage write-off"),
        ],
    )
    quantity = models.DecimalField(max_digits=18, decimal_places=3)
    unit_cost = models.DecimalField(
        max_digits=18, decimal_places=2, null=True, blank=True
    )
    reference_document = models.CharField(max_length=120, blank=True, default="")
    reason = models.TextField()
    idempotency_key = models.UUIDField(default=uuid.uuid4)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="business_stock_changes_created",
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="business_stock_changes_approved",
    )
    status = models.CharField(
        max_length=12, choices=STATUS_CHOICES, default=STATUS_PENDING
    )
    movement = models.OneToOneField(
        StockMovement,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="change_request",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "business_stock_change_requests"
        ordering = ["-created_at", "-pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["created_by", "idempotency_key"],
                name="uniq_business_stock_change_request",
            ),
            models.CheckConstraint(
                condition=Q(quantity__gt=0), name="business_change_qty_positive"
            ),
        ]

    def __str__(self):
        return f"{self.get_movement_type_display()} #{self.pk} ({self.status})"
