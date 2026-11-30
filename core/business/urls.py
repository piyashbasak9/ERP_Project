from django.urls import path

from . import views

app_name = "business"

urlpatterns = [
    path("", views.dashboard, name="business_dashboard"),
    path(
        "categories/",
        views.resource_list,
        {"resource": "categories"},
        name="business_categories_list",
    ),
    path(
        "categories/data/",
        views.resource_grid,
        {"resource": "categories"},
        name="business_categories_grid",
    ),
    path("categories/add/", views.category_form, name="business_categories_add"),
    path(
        "categories/<int:pk>/edit/",
        views.category_form,
        name="business_categories_edit",
    ),
    path(
        "categories/export/",
        views.stock_export,
        {"resource": "categories"},
        name="business_categories_export",
    ),
    path(
        "units/", views.resource_list, {"resource": "units"}, name="business_units_list"
    ),
    path(
        "units/data/",
        views.resource_grid,
        {"resource": "units"},
        name="business_units_grid",
    ),
    path("units/add/", views.unit_form, name="business_units_add"),
    path("units/<int:pk>/edit/", views.unit_form, name="business_units_edit"),
    path(
        "units/export/",
        views.stock_export,
        {"resource": "units"},
        name="business_units_export",
    ),
    path(
        "products/",
        views.resource_list,
        {"resource": "products"},
        name="business_products_list",
    ),
    path(
        "products/data/",
        views.resource_grid,
        {"resource": "products"},
        name="business_products_grid",
    ),
    path("products/add/", views.product_form, name="business_products_add"),
    path("products/<int:pk>/edit/", views.product_form, name="business_products_edit"),
    path("products/<int:pk>/", views.product_detail, name="business_products_detail"),
    path(
        "products/<int:pk>/image/", views.product_image, name="business_products_image"
    ),
    path(
        "products/export/",
        views.stock_export,
        {"resource": "products"},
        name="business_products_export",
    ),
    path(
        "stock/", views.resource_list, {"resource": "stock"}, name="business_stock_list"
    ),
    path(
        "stock/data/",
        views.resource_grid,
        {"resource": "stock"},
        name="business_stock_grid",
    ),
    path(
        "stock/movements/",
        views.resource_list,
        {"resource": "movements"},
        name="business_stock_movements_list",
    ),
    path(
        "stock/movements/data/",
        views.resource_grid,
        {"resource": "movements"},
        name="business_stock_movements_grid",
    ),
    path(
        "stock/movements/export/",
        views.stock_export,
        {"resource": "movements"},
        name="business_stock_movements_export",
    ),
    path(
        "stock/opening/",
        views.stock_change_form,
        {"kind": "opening"},
        name="business_stock_opening",
    ),
    path(
        "stock/adjustments/",
        views.resource_list,
        {"resource": "adjustments"},
        name="business_stock_adjustments_list",
    ),
    path(
        "stock/adjustments/data/",
        views.resource_grid,
        {"resource": "adjustments"},
        name="business_stock_adjustments_grid",
    ),
    path(
        "stock/adjustments/export/",
        views.stock_export,
        {"resource": "adjustments"},
        name="business_stock_adjustments_export",
    ),
    path(
        "stock/adjustments/add/",
        views.stock_change_form,
        {"kind": "adjustment"},
        name="business_stock_adjustments_add",
    ),
    path(
        "stock/adjustments/<int:pk>/approve/",
        views.stock_change_approve,
        name="business_stock_adjustments_approve",
    ),
    path(
        "stock/adjustments/<int:pk>/reject/",
        views.stock_change_reject,
        name="business_stock_adjustments_reject",
    ),
    path(
        "stock/low/",
        views.resource_list,
        {"resource": "low_stock"},
        name="business_stock_low_list",
    ),
    path(
        "stock/low/data/",
        views.resource_grid,
        {"resource": "low_stock"},
        name="business_stock_low_grid",
    ),
    path(
        "stock/low/export/",
        views.stock_export,
        {"resource": "low_stock"},
        name="business_stock_low_export",
    ),
    path("stock/export/", views.stock_export, name="business_stock_export"),
]
