import uuid
from io import BytesIO

from django import forms
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import UploadedFile
from PIL import Image, UnidentifiedImageError

from core.common.upload_validation import (
    detect_upload_mime,
    validate_upload_size,
)

from .models import Product, ProductCategory, StockMovement, UnitOfMeasure


class ProductCategoryForm(forms.ModelForm):
    class Meta:
        model = ProductCategory
        fields = ["name", "description", "is_active"]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "description": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }


class UnitOfMeasureForm(forms.ModelForm):
    class Meta:
        model = UnitOfMeasure
        fields = ["name", "abbreviation", "is_active"]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "abbreviation": forms.TextInput(attrs={"class": "form-control"}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }


class ProductForm(forms.ModelForm):
    class Meta:
        model = Product
        fields = [
            "code",
            "barcode",
            "name",
            "category",
            "unit",
            "description",
            "image",
            "reorder_level",
            "default_selling_price",
            "tax_rate",
            "track_stock",
            "is_active",
        ]
        widgets = {
            "code": forms.TextInput(attrs={"class": "form-control"}),
            "barcode": forms.TextInput(attrs={"class": "form-control"}),
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "category": forms.Select(attrs={"class": "form-select"}),
            "unit": forms.Select(attrs={"class": "form-select"}),
            "description": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
            "image": forms.ClearableFileInput(
                attrs={
                    "class": "form-control",
                    "accept": "image/jpeg,image/png",
                }
            ),
            "reorder_level": forms.NumberInput(
                attrs={"class": "form-control", "step": "0.001", "min": "0"}
            ),
            "default_selling_price": forms.NumberInput(
                attrs={"class": "form-control", "step": "0.01", "min": "0"}
            ),
            "tax_rate": forms.NumberInput(
                attrs={
                    "class": "form-control",
                    "step": "0.0001",
                    "min": "0",
                    "max": "100",
                }
            ),
            "track_stock": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = ProductCategory.objects.filter(
            is_active=True
        )
        self.fields["unit"].queryset = UnitOfMeasure.objects.filter(is_active=True)
        self.fields["image"].required = False

    def clean_image(self):
        uploaded = self.cleaned_data.get("image")
        if not isinstance(uploaded, UploadedFile):
            return uploaded
        validate_upload_size(uploaded)
        if detect_upload_mime(uploaded) not in {"image/jpeg", "image/png"}:
            raise forms.ValidationError("Product images must be JPG or PNG files.")
        try:
            uploaded.seek(0)
            image = Image.open(uploaded)
            image.verify()
            uploaded.seek(0)
            image = Image.open(uploaded).convert("RGB")
            output = BytesIO()
            image.save(output, format="JPEG", quality=90, optimize=True)
        except (
            UnidentifiedImageError,
            OSError,
            Image.DecompressionBombError,
        ) as error:
            raise forms.ValidationError(
                "The uploaded product image is invalid."
            ) from error
        return ContentFile(output.getvalue(), name="product-image.jpg")


class StockChangeForm(forms.Form):
    MOVEMENT_TYPES = (
        (StockMovement.OPENING, "Opening stock"),
        (StockMovement.ADJUSTMENT_IN, "Adjustment in"),
        (StockMovement.ADJUSTMENT_OUT, "Adjustment out"),
        (StockMovement.DAMAGE, "Damage write-off"),
    )

    product = forms.ModelChoiceField(
        queryset=Product.objects.none(),
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    idempotency_key = forms.UUIDField(
        initial=uuid.uuid4,
        widget=forms.HiddenInput,
    )
    movement_type = forms.ChoiceField(
        choices=MOVEMENT_TYPES,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    quantity = forms.DecimalField(
        max_digits=18,
        decimal_places=3,
        min_value=0.001,
        widget=forms.NumberInput(
            attrs={"class": "form-control", "step": "0.001", "min": "0.001"}
        ),
    )
    unit_cost = forms.DecimalField(
        max_digits=18,
        decimal_places=2,
        min_value=0,
        required=False,
        widget=forms.NumberInput(
            attrs={"class": "form-control", "step": "0.01", "min": "0"}
        ),
    )
    reference_document = forms.CharField(
        max_length=120,
        required=False,
        widget=forms.TextInput(attrs={"class": "form-control"}),
    )
    reason = forms.CharField(
        widget=forms.Textarea(attrs={"class": "form-control", "rows": 3}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["product"].queryset = Product.objects.filter(
            is_active=True,
            track_stock=True,
        ).order_by("code")

    def clean(self):
        cleaned = super().clean()
        if (
            cleaned.get("movement_type")
            in {
                StockMovement.OPENING,
                StockMovement.ADJUSTMENT_IN,
            }
            and cleaned.get("unit_cost") is None
        ):
            self.add_error("unit_cost", "Enter the unit cost for incoming stock.")
        if not (cleaned.get("reason") or "").strip():
            self.add_error("reason", "A reason is required.")
        return cleaned
