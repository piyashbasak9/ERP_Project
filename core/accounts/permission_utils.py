from django.db import transaction
from django.urls import URLPattern, URLResolver, get_resolver

from .middleware import AUTHENTICATED_ONLY_ROUTE_NAMES, PUBLIC_ROUTE_NAMES
from .models import Permission, Role, RolePermission, UserRole

BUSINESS_ROLE_ROUTES = {
    "Business Owner": lambda name: name.startswith("business_"),
    "Business Manager": lambda name: name.startswith("business_"),
    "Store Keeper": lambda name: (
        name
        in {
            "business_dashboard",
            "business_categories_list",
            "business_categories_grid",
            "business_categories_add",
            "business_categories_edit",
            "business_categories_export",
            "business_units_list",
            "business_units_grid",
            "business_units_add",
            "business_units_edit",
            "business_units_export",
            "business_products_list",
            "business_products_grid",
            "business_products_add",
            "business_products_edit",
            "business_products_detail",
            "business_products_image",
            "business_products_export",
            "business_stock_list",
            "business_stock_grid",
            "business_stock_movements_list",
            "business_stock_movements_grid",
            "business_stock_movements_export",
            "business_stock_opening",
            "business_stock_adjustments_list",
            "business_stock_adjustments_grid",
            "business_stock_adjustments_export",
            "business_stock_adjustments_add",
            "business_stock_low_list",
            "business_stock_low_grid",
            "business_stock_low_export",
            "business_stock_export",
        }
    ),
    "Business Accountant": lambda name: (
        name
        in {
            "business_dashboard",
            "business_categories_list",
            "business_categories_grid",
            "business_categories_export",
            "business_units_list",
            "business_units_grid",
            "business_units_export",
            "business_products_list",
            "business_products_grid",
            "business_products_detail",
            "business_products_image",
            "business_products_export",
            "business_stock_list",
            "business_stock_grid",
            "business_stock_movements_list",
            "business_stock_movements_grid",
            "business_stock_movements_export",
            "business_stock_adjustments_list",
            "business_stock_adjustments_grid",
            "business_stock_adjustments_export",
            "business_stock_low_list",
            "business_stock_low_grid",
            "business_stock_low_export",
            "business_stock_export",
        }
    ),
    "Sales": lambda name: (
        name
        in {
            "business_dashboard",
            "business_categories_list",
            "business_categories_grid",
            "business_categories_export",
            "business_units_list",
            "business_units_grid",
            "business_units_export",
            "business_products_list",
            "business_products_grid",
            "business_products_detail",
            "business_products_image",
            "business_products_export",
            "business_stock_list",
            "business_stock_grid",
            "business_stock_low_list",
            "business_stock_low_grid",
            "business_stock_low_export",
            "business_stock_export",
        }
    ),
    "Business Viewer": lambda name: (
        name
        in {
            "business_dashboard",
            "business_categories_list",
            "business_categories_grid",
            "business_categories_export",
            "business_units_list",
            "business_units_grid",
            "business_units_export",
            "business_products_list",
            "business_products_grid",
            "business_products_detail",
            "business_products_image",
            "business_products_export",
            "business_stock_list",
            "business_stock_grid",
            "business_stock_movements_list",
            "business_stock_movements_grid",
            "business_stock_movements_export",
            "business_stock_low_list",
            "business_stock_low_grid",
            "business_stock_low_export",
            "business_stock_export",
        }
    ),
}


def user_has_route_permission(user, route_name):
    if not user.is_authenticated or not user.is_active:
        return False
    if user.is_superuser:
        return True
    return UserRole.objects.filter(
        user=user,
        role__permissions__route_name=route_name,
        role__permissions__is_allowed=True,
        role__permissions__is_active=True,
    ).exists()


def get_all_urls():
    url_list = []
    resolver = get_resolver()

    def rec_search(pattern, prefix=""):
        for sub_pattern in getattr(pattern, "url_patterns", []):
            if isinstance(sub_pattern, URLPattern):
                route_name = sub_pattern.name
                if (
                    route_name
                    and route_name.startswith(("Module", "API", "business"))
                    and route_name not in PUBLIC_ROUTE_NAMES
                    and route_name not in AUTHENTICATED_ONLY_ROUTE_NAMES
                ):
                    route = prefix + str(sub_pattern.pattern)
                    route_parts = route_name.removeprefix("Module_").split("_")
                    module = route_parts[0] if route_parts else ""
                    action = route_parts[-1] if route_parts else ""
                    url_list.append(
                        {
                            "url": route,
                            "route_name": route_name,
                            "module": module,
                            "action": action,
                            "description": f"{module} {action}".strip(),
                        }
                    )
            elif isinstance(sub_pattern, URLResolver):
                rec_search(sub_pattern, prefix + str(sub_pattern.pattern))

    rec_search(resolver)
    return url_list


@transaction.atomic
def sync_permissions():
    routes = get_all_urls()
    route_names = [route["route_name"] for route in routes]

    for route in routes:
        permission = Permission.objects.filter(route_name=route["route_name"]).first()
        if permission is None:
            permission = Permission.objects.filter(url_pattern=route["url"]).first()
        if permission is None:
            Permission.objects.create(
                route_name=route["route_name"],
                url_pattern=route["url"],
                is_active=True,
                module=route["module"],
                action=route["action"],
                description=route["description"],
            )
        else:
            permission.route_name = route["route_name"]
            permission.url_pattern = route["url"]
            permission.is_active = True
            permission.module = route["module"]
            permission.action = route["action"]
            permission.description = route["description"]
            permission.save()

    Permission.objects.exclude(route_name__in=route_names).update(is_active=False)
    business_routes = set(
        Permission.objects.filter(
            route_name__startswith="business_",
            is_active=True,
            is_allowed=True,
        ).values_list("route_name", flat=True)
    )
    for role_name, route_filter in BUSINESS_ROLE_ROUTES.items():
        role = Role.objects.filter(name=role_name).first()
        if role is None:
            continue
        allowed = [
            permission
            for permission in Permission.objects.filter(
                route_name__in=business_routes,
                is_active=True,
                is_allowed=True,
            )
            if route_filter(permission.route_name)
        ]
        RolePermission.objects.bulk_create(
            [
                RolePermission(role=role, permission=permission)
                for permission in allowed
            ],
            ignore_conflicts=True,
        )
    return len(routes)


def sync_permission_route_names():
    return sync_permissions()
