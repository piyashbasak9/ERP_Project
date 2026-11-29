from core.accounts.models import Permission

from .ui_registry import get_ui_route_registry
from .workspaces import BUSINESS, MICROFINANCE, SYSTEM, get_request_workspace


def _available_workspaces(user):
    if user.is_superuser:
        return [MICROFINANCE, BUSINESS]
    routes = get_ui_route_registry()
    workspace_routes = {
        route_name: route['workspace']
        for route_name, route in routes.items()
        if route['workspace'] in {MICROFINANCE, BUSINESS}
    }
    if not workspace_routes:
        return []
    permissions = Permission.objects.filter(
        role_permissions__role__user_roles__user=user,
        route_name__in=workspace_routes,
        is_allowed=True,
        is_active=True,
    ).values_list('route_name', flat=True)
    available = {workspace_routes[route_name] for route_name in permissions}
    return [workspace for workspace in (MICROFINANCE, BUSINESS) if workspace in available]


def workspace_context(request):
    if not request.user.is_authenticated or not request.user.is_active:
        return {
            'available_workspaces': [],
            'active_workspace': SYSTEM,
        }

    available = _available_workspaces(request.user)
    active = get_request_workspace(request)
    if active not in available:
        active = available[0] if available else SYSTEM
    return {
        'available_workspaces': available,
        'active_workspace': active,
    }
