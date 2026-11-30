import csv
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import DecimalField, F, OuterRef, Subquery, Value
from django.db.models.functions import Coalesce
from django.http import Http404, HttpResponse, JsonResponse
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from core.audit.services import log_action
from core.branch.models import Branch
from core.bulk_imports.security import safe_report_cell
from core.common.popup import popup_json_response, render_popup_form
from core.common.private_media import private_media_response

from .forms import ProductCategoryForm, ProductForm, StockChangeForm, UnitOfMeasureForm
from .models import (
    Product,
    ProductCategory,
    StockChangeRequest,
    StockLevel,
    StockMovement,
    UnitOfMeasure,
)
from .services import (
    approve_stock_change,
    reject_stock_change,
    submit_stock_change,
)

LISTS = {
    "categories": {
        "title": "Product categories",
        "add_name": "business:business_categories_add",
        "columns": [
            ("name", "Category", 1),
            ("description", "Description", 2),
            ("is_active", "Status", 1),
            ("actions", "Actions", 2),
        ],
    },
    "units": {
        "title": "Units of measure",
        "add_name": "business:business_units_add",
        "columns": [
            ("name", "Unit", 1),
            ("abbreviation", "Abbreviation", 1),
            ("is_active", "Status", 1),
            ("actions", "Actions", 2),
        ],
    },
    "products": {
        "title": "Products",
        "add_name": "business:business_products_add",
        "columns": [
            ("code", "SKU", 1),
            ("name", "Product", 1),
            ("category", "Category", 2),
            ("unit", "Unit", 2),
            ("quantity", "On hand", 1),
            ("average_cost", "Average cost", 2),
            ("selling_price", "Selling price", 2),
            ("status", "Status", 2),
            ("actions", "Actions", 1),
        ],
    },
    "stock": {
        "title": "Stock on hand",
        "add_name": None,
        "columns": [
            ("code", "SKU", 1),
            ("product", "Product", 1),
            ("quantity", "On hand", 1),
            ("unit", "Unit", 2),
            ("average_cost", "Average cost", 2),
            ("stock_value", "Stock value", 1),
            ("reorder_level", "Reorder at", 2),
        ],
    },
    "movements": {
        "title": "Stock movements",
        "add_name": None,
        "columns": [
            ("created_at", "Date", 2),
            ("code", "SKU", 1),
            ("product", "Product", 1),
            ("movement_type", "Movement", 2),
            ("quantity", "Quantity", 1),
            ("unit_cost", "Unit cost", 2),
            ("total_cost", "Total cost", 2),
            ("reference", "Reference", 2),
        ],
    },
    "adjustments": {
        "title": "Stock adjustments and approvals",
        "add_name": "business:business_stock_adjustments_add",
        "columns": [
            ("created_at", "Date", 2),
            ("code", "SKU", 1),
            ("product", "Product", 1),
            ("movement_type", "Change", 2),
            ("quantity", "Quantity", 1),
            ("status", "Status", 1),
            ("created_by", "Requested by", 2),
            ("actions", "Actions", 1),
        ],
    },
    "low_stock": {
        "title": "Low stock",
        "add_name": None,
        "columns": [
            ("code", "SKU", 1),
            ("product", "Product", 1),
            ("quantity", "On hand", 1),
            ("reorder_level", "Reorder at", 1),
            ("unit", "Unit", 2),
            ("stock_value", "Stock value", 2),
        ],
    },
}


def _branch_for_request(request):
    allowed = request.user.accessible_branch_ids(
        getattr(request, "active_branch_id", None)
    )
    selected = (
        request.GET.get("branch")
        or getattr(request, "active_branch_id", None)
        or request.user.branch_id
    )
    if selected is None:
        selected = (
            Branch.unscoped.filter(
                pk__in=allowed,
                is_active=True,
            )
            .order_by("pk")
            .values_list("pk", flat=True)
            .first()
        )
    branch = Branch.unscoped.filter(
        pk=selected,
        pk__in=allowed,
        is_active=True,
    ).first()
    if branch is None:
        raise Http404
    return branch


def _branch_ids_for_request(request):
    if request.GET.get("branch"):
        return {_branch_for_request(request).pk}
    return request.user.accessible_branch_ids(
        getattr(request, "active_branch_id", None)
    )


def _edit_url(request, name, pk, *, branch=None):
    url = reverse(name, args=[pk])
    if branch:
        return f"{url}?branch={branch.pk}"
    return url


def _resource_rows(request, resource, branch):
    query = request.GET.get("q", "").strip()
    if resource in {"categories", "units"}:
        model = ProductCategory if resource == "categories" else UnitOfMeasure
        rows = model.objects.all()
        if query:
            rows = rows.filter(name__icontains=query)
        if resource == "categories":
            return [
                {
                    "name": item.name,
                    "description": item.description,
                    "is_active": "Active" if item.is_active else "Inactive",
                    "actions": format_html(
                        '<a class="btn btn-sm btn-outline-primary" href="{}?popup=1" data-popup data-popup-title="Edit category">Edit</a>',
                        reverse("business:business_categories_edit", args=[item.pk]),
                    ),
                }
                for item in rows
            ]
        return [
            {
                "name": item.name,
                "abbreviation": item.abbreviation,
                "is_active": "Active" if item.is_active else "Inactive",
                "actions": format_html(
                    '<a class="btn btn-sm btn-outline-primary" href="{}?popup=1" data-popup data-popup-title="Edit unit">Edit</a>',
                    reverse("business:business_units_edit", args=[item.pk]),
                ),
            }
            for item in rows
        ]

    if resource == "products":
        products = Product.objects.select_related("category", "unit").all()
        if query:
            products = products.filter(name__icontains=query) | products.filter(
                code__icontains=query
            )
        result = []
        levels = {
            level.product_id: level
            for level in StockLevel.unscoped.filter(
                branch=branch,
                product__in=products,
            ).select_related("product")
        }
        for product in products.distinct():
            level = levels.get(product.pk)
            detail_url = _edit_url(
                request,
                "business:business_products_detail",
                product.pk,
                branch=branch,
            )
            result.append(
                {
                    "code": product.code,
                    "name": product.name,
                    "category": product.category.name,
                    "unit": product.unit.abbreviation,
                    "quantity": str(
                        level.quantity_on_hand if level else Decimal("0.000")
                    ),
                    "average_cost": str(
                        level.average_cost if level else Decimal("0.00")
                    ),
                    "selling_price": str(product.default_selling_price),
                    "status": "Active" if product.is_active else "Inactive",
                    "actions": format_html(
                        '<a class="btn btn-sm btn-outline-primary" href="{}">View</a> '
                        '<a class="btn btn-sm btn-outline-secondary" href="{}?popup=1" data-popup data-popup-title="Edit product">Edit</a>',
                        detail_url,
                        reverse("business:business_products_edit", args=[product.pk]),
                    ),
                }
            )
        return result

    if resource in {"stock", "low_stock"}:
        level_query = StockLevel.unscoped.filter(
            branch=branch,
            product_id=OuterRef("pk"),
        )
        products = (
            Product.objects.filter(
                is_active=True,
                track_stock=True,
            )
            .select_related("unit")
            .annotate(
                quantity_on_hand=Coalesce(
                    Subquery(level_query.values("quantity_on_hand")[:1]),
                    Value(Decimal("0.000")),
                    output_field=DecimalField(max_digits=18, decimal_places=3),
                ),
                average_cost=Coalesce(
                    Subquery(level_query.values("average_cost")[:1]),
                    Value(Decimal("0.00")),
                    output_field=DecimalField(max_digits=18, decimal_places=2),
                ),
                stock_value=Coalesce(
                    Subquery(level_query.values("stock_value")[:1]),
                    Value(Decimal("0.00")),
                    output_field=DecimalField(max_digits=18, decimal_places=2),
                ),
            )
            .order_by("code")
        )
        if query:
            products = products.filter(name__icontains=query) | products.filter(
                code__icontains=query
            )
        if resource == "low_stock":
            products = products.filter(quantity_on_hand__lte=F("reorder_level"))
        return [
            {
                "code": product.code,
                "product": product.name,
                "quantity": str(product.quantity_on_hand),
                "unit": product.unit.abbreviation,
                "average_cost": str(product.average_cost),
                "stock_value": str(product.stock_value),
                "reorder_level": str(product.reorder_level),
            }
            for product in products.distinct()
        ]

    if resource == "movements":
        movements = (
            StockMovement.unscoped.filter(
                branch=branch,
            )
            .select_related("product")
            .order_by("-created_at", "-pk")
        )
        if query:
            movements = movements.filter(
                product__name__icontains=query
            ) | movements.filter(product__code__icontains=query)
        return [
            {
                "created_at": timezone.localtime(movement.created_at).strftime(
                    "%Y-%m-%d %H:%M"
                ),
                "code": movement.product.code,
                "product": movement.product.name,
                "movement_type": movement.get_movement_type_display(),
                "quantity": str(movement.quantity),
                "unit_cost": str(movement.unit_cost),
                "total_cost": str(movement.total_cost),
                "reference": movement.reference_document,
            }
            for movement in movements
        ]

    if resource == "adjustments":
        changes = (
            StockChangeRequest.objects.filter(
                branch=branch,
            )
            .select_related("product", "created_by")
            .order_by("-created_at", "-pk")
        )
        if query:
            changes = changes.filter(product__name__icontains=query) | changes.filter(
                product__code__icontains=query
            )
        return [
            {
                "created_at": timezone.localtime(change.created_at).strftime(
                    "%Y-%m-%d %H:%M"
                ),
                "code": change.product.code,
                "product": change.product.name,
                "movement_type": change.get_movement_type_display(),
                "quantity": str(change.quantity),
                "status": change.get_status_display(),
                "created_by": change.created_by.get_username(),
                "actions": (
                    format_html(
                        '<form method="post" action="{}"><input type="hidden" name="csrfmiddlewaretoken" value="{}"><button class="btn btn-sm btn-primary" type="submit">Approve</button></form>',
                        reverse(
                            "business:business_stock_adjustments_approve",
                            args=[change.pk],
                        ),
                        get_token(request),
                    )
                    if change.status == StockChangeRequest.STATUS_PENDING
                    and change.created_by_id != request.user.pk
                    else ""
                ),
            }
            for change in changes
        ]
    raise Http404


@require_GET
def dashboard(request):
    request.session["active_workspace"] = "business"
    request.user.last_workspace = "business"
    request.user.save(update_fields=["last_workspace"])
    return render(
        request,
        "business/dashboard.html",
        {
            "dashboard_cards": [
                ("Inventory", "B2", "Available"),
                ("Purchases", "B3", "Planned"),
                ("Sales", "B4", "Planned"),
                ("Expenses & cash", "B5", "Planned"),
                ("Reports", "B6", "Planned"),
            ],
        },
    )


@require_GET
def resource_list(request, resource):
    branch = _branch_for_request(request)
    definition = LISTS.get(resource)
    if definition is None:
        raise Http404
    export_names = {
        "categories": "business:business_categories_export",
        "units": "business:business_units_export",
        "products": "business:business_products_export",
        "stock": "business:business_stock_export",
        "movements": "business:business_stock_movements_export",
        "adjustments": "business:business_stock_adjustments_export",
        "low_stock": "business:business_stock_low_export",
    }
    grid_names = {
        "categories": "business:business_categories_grid",
        "units": "business:business_units_grid",
        "products": "business:business_products_grid",
        "stock": "business:business_stock_grid",
        "movements": "business:business_stock_movements_grid",
        "adjustments": "business:business_stock_adjustments_grid",
        "low_stock": "business:business_stock_low_grid",
    }
    actions = [
        {"type": "print", "label": "Print"},
        {
            "type": "export",
            "url": reverse(export_names[resource]) + f"?branch={branch.pk}",
            "title": "Export",
            "label": "Export CSV",
        },
    ]
    if resource == "adjustments":
        actions.append(
            {
                "url": reverse("business:business_stock_opening") + "?popup=1",
                "title": "Opening stock",
                "label": "Opening stock",
            }
        )
    if resource == "stock":
        actions.extend(
            [
                {
                    "url": reverse("business:business_stock_opening") + "?popup=1",
                    "title": "Opening stock",
                    "label": "Opening stock",
                },
                {
                    "url": reverse("business:business_stock_adjustments_add")
                    + "?popup=1",
                    "title": "Stock adjustment",
                    "label": "Adjustment",
                },
            ]
        )
    return render(
        request,
        "business/list.html",
        {
            "list_title": definition["title"],
            "list_description": f"Branch: {branch.name}"
            if resource
            in {"products", "stock", "movements", "adjustments", "low_stock"}
            else "",
            "grid_url": reverse(grid_names[resource]) + f"?branch={branch.pk}",
            "list_columns": [
                {"name": name, "label": label, "priority": priority}
                for name, label, priority in definition["columns"]
            ],
            "list_filters": [
                {"name": "q", "label": "Search", "value": request.GET.get("q", "")},
            ],
            "add_url": reverse(definition["add_name"])
            if definition["add_name"]
            else "",
            "add_title": f"Add {resource.replace('_', ' ')}",
            "list_actions": actions,
            "initial_page_text": "Page 1 of 1",
            "default_sort_name": "code",
            "default_sort_order": "asc",
            "branch": branch,
        },
    )


@require_GET
def resource_grid(request, resource):
    branch = _branch_for_request(request)
    rows = _resource_rows(request, resource, branch)
    try:
        page_number = max(int(request.GET.get("page", 1)), 1)
        page_size = min(max(int(request.GET.get("rows", 20)), 1), 200)
    except (TypeError, ValueError):
        page_number, page_size = 1, 20
    page = Paginator(rows, page_size).get_page(page_number)
    return JsonResponse(
        {
            "rows": [
                {"id": index + (page.number - 1) * page_size, **row}
                for index, row in enumerate(page.object_list)
            ],
            "total": page.paginator.num_pages,
            "records": page.paginator.count,
            "page": page.number,
        }
    )


@require_http_methods(["GET", "POST"])
def category_form(request, pk=None):
    instance = get_object_or_404(ProductCategory, pk=pk) if pk else None
    form = ProductCategoryForm(request.POST or None, instance=instance)
    if request.method == "POST" and form.is_valid():
        item = form.save()
        log_action(
            "Update" if instance else "Create",
            "ProductCategory",
            item.pk,
            new_values={"name": item.name, "is_active": item.is_active},
            branch_id=_branch_for_request(request).pk,
        )
        response = popup_json_response(
            request,
            message="Product category saved.",
            data={"id": item.pk},
        )
        return response or redirect("business:business_categories_list")
    return render_popup_form(
        request,
        "business/form.html",
        {
            "form": form,
            "title": "Edit category" if instance else "Add category",
            "save_url": request.path,
            "cancel_url": reverse("business:business_categories_list"),
        },
    )


@require_http_methods(["GET", "POST"])
def unit_form(request, pk=None):
    instance = get_object_or_404(UnitOfMeasure, pk=pk) if pk else None
    form = UnitOfMeasureForm(request.POST or None, instance=instance)
    if request.method == "POST" and form.is_valid():
        item = form.save()
        log_action(
            "Update" if instance else "Create",
            "UnitOfMeasure",
            item.pk,
            new_values={"name": item.name, "abbreviation": item.abbreviation},
            branch_id=_branch_for_request(request).pk,
        )
        response = popup_json_response(
            request,
            message="Unit of measure saved.",
            data={"id": item.pk},
        )
        return response or redirect("business:business_units_list")
    return render_popup_form(
        request,
        "business/form.html",
        {
            "form": form,
            "title": "Edit unit" if instance else "Add unit",
            "save_url": request.path,
            "cancel_url": reverse("business:business_units_list"),
        },
    )


@require_http_methods(["GET", "POST"])
def product_form(request, pk=None):
    instance = get_object_or_404(Product, pk=pk) if pk else None
    form = ProductForm(request.POST or None, request.FILES or None, instance=instance)
    if request.method == "POST" and form.is_valid():
        product = form.save()
        log_action(
            "Update" if instance else "Create",
            "BusinessProduct",
            product.pk,
            new_values={
                "code": product.code,
                "name": product.name,
                "category_id": product.category_id,
                "unit_id": product.unit_id,
                "track_stock": product.track_stock,
            },
            branch_id=_branch_for_request(request).pk,
        )
        response = popup_json_response(
            request,
            message="Product saved.",
            data={"id": product.pk},
        )
        return response or redirect("business:business_products_list")
    return render_popup_form(
        request,
        "business/form.html",
        {
            "form": form,
            "title": "Edit product" if instance else "Add product",
            "save_url": request.path,
            "cancel_url": reverse("business:business_products_list"),
        },
    )


@require_GET
def product_detail(request, pk):
    product = get_object_or_404(
        Product.objects.select_related("category", "unit"), pk=pk
    )
    branch = _branch_for_request(request)
    branch_ids = request.user.accessible_branch_ids(
        getattr(request, "active_branch_id", None)
    )
    levels = (
        StockLevel.unscoped.filter(
            product=product,
            branch_id__in=branch_ids,
        )
        .select_related("branch")
        .order_by("branch__name")
    )
    movements = (
        StockMovement.unscoped.filter(
            product=product,
            branch_id__in=branch_ids,
        )
        .select_related("branch", "created_by")
        .order_by("-created_at", "-pk")[:100]
    )
    return render(
        request,
        "business/product_detail.html",
        {
            "product": product,
            "active_branch": branch,
            "stock_levels": levels,
            "movements": movements,
            "image_url": reverse("business:business_products_image", args=[product.pk])
            + f"?branch={branch.pk}",
        },
    )


@require_GET
def product_image(request, pk):
    branch = _branch_for_request(request)
    product = get_object_or_404(Product, pk=pk)
    if not product.image:
        raise Http404
    return private_media_response(
        product.image,
        content_type="image/jpeg",
        filename=f"{product.code}.jpg",
        audit_entity="BusinessProductImage",
        audit_id=product.pk,
        branch_id=branch.pk,
        disposition="inline",
    )


@require_http_methods(["GET", "POST"])
def stock_change_form(request, kind):
    branch = _branch_for_request(request)
    form = StockChangeForm(request.POST or None)
    if kind == "opening":
        form.fields["movement_type"].choices = [
            (StockMovement.OPENING, "Opening stock"),
        ]
        form.initial["movement_type"] = StockMovement.OPENING
    else:
        form.fields["movement_type"].choices = [
            (StockMovement.ADJUSTMENT_IN, "Adjustment in"),
            (StockMovement.ADJUSTMENT_OUT, "Adjustment out"),
            (StockMovement.DAMAGE, "Damage write-off"),
        ]
    if request.method == "POST" and form.is_valid():
        cleaned = form.cleaned_data
        key = request.headers.get("Idempotency-Key") or cleaned["idempotency_key"]
        try:
            change = submit_stock_change(
                request,
                branch_id=branch.pk,
                product_id=cleaned["product"].pk,
                movement_type=cleaned["movement_type"],
                quantity=cleaned["quantity"],
                unit_cost=cleaned["unit_cost"],
                reference_document=cleaned["reference_document"],
                reason=cleaned["reason"],
                idempotency_key=key,
            )
        except ValidationError as error:
            form.add_error(None, error)
        else:
            response = popup_json_response(
                request,
                message=(
                    "Stock change submitted for approval."
                    if change.status == StockChangeRequest.STATUS_PENDING
                    else "Stock change posted."
                ),
                data={"id": change.pk, "status": change.status},
                status=202
                if change.status == StockChangeRequest.STATUS_PENDING
                else 200,
            )
            return response or redirect("business:business_stock_list")
    return render_popup_form(
        request,
        "business/form.html",
        {
            "form": form,
            "title": (
                "Opening stock" if kind == "opening" else "Stock adjustment or damage"
            ),
            "save_url": request.path,
            "cancel_url": reverse("business:business_stock_list"),
            "branch": branch,
        },
    )


@require_POST
def stock_change_approve(request, pk):
    change = get_object_or_404(
        StockChangeRequest.objects.filter(
            branch_id__in=request.user.accessible_branch_ids(request.active_branch_id)
        ),
        pk=pk,
    )
    try:
        approve_stock_change(request, change_id=change.pk)
    except ValidationError as error:
        return JsonResponse({"success": False, "errors": error.messages}, status=400)
    return JsonResponse(
        {"success": True, "message": "Stock change approved and posted."}
    )


@require_POST
def stock_change_reject(request, pk):
    change = get_object_or_404(
        StockChangeRequest.objects.filter(
            branch_id__in=request.user.accessible_branch_ids(request.active_branch_id)
        ),
        pk=pk,
    )
    try:
        reject_stock_change(
            request,
            change_id=change.pk,
            reason=request.POST.get("reason", ""),
        )
    except ValidationError as error:
        return JsonResponse({"success": False, "errors": error.messages}, status=400)
    return JsonResponse({"success": True, "message": "Stock change rejected."})


@require_GET
def stock_export(request, resource=None):
    resource = resource or request.GET.get("resource", "stock")
    branch = _branch_for_request(request)
    if resource not in LISTS:
        raise Http404
    rows = _resource_rows(request, resource, branch)
    rows = [
        {key: value for key, value in row.items() if key != "actions"} for row in rows
    ]
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = (
        f'attachment; filename="{resource}-{branch.code}.csv"'
    )
    writer = csv.DictWriter(response, fieldnames=list(rows[0]) if rows else ["message"])
    writer.writeheader()
    for row in rows:
        writer.writerow({key: safe_report_cell(value) for key, value in row.items()})
    log_action(
        "Export",
        "BusinessResourceExport",
        resource,
        new_values={"resource": resource, "row_count": len(rows)},
        branch_id=branch.pk,
    )
    return response
