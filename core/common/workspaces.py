from django.urls import Resolver404, resolve

MICROFINANCE = 'microfinance'
BUSINESS = 'business'
SYSTEM = 'system'

WORKSPACE_TYPES = {
    MICROFINANCE: 'Microfinance',
    BUSINESS: 'Business',
    SYSTEM: 'System',
}


def get_route_workspace(route_name):
    if not route_name:
        return None
    if route_name.startswith(('business_', 'business:')):
        return BUSINESS
    if route_name in {
        'Module_Auth_login',
        'Module_Auth_mfa_setup',
        'Module_Auth_mfa_verify',
        'Module_Auth_logout',
        'Module_Auth_change_password',
        'Module_Auth_change_password_done',
        'Module_Home_home',
        'health',
        'favicon',
        'Module_Workspace_switch',
    }:
        return SYSTEM
    if route_name.startswith('admin:'):
        return SYSTEM
    if route_name.startswith(
        (
            'Module_Auth_',
            'Module_Settings_',
            'Module_Audit_',
            'Module_Notifications_',
            'Module_Import_',
        )
    ) or route_name in {
        'Module_Branch_index_branch',
        'Module_Branch_add_branch',
        'Module_Branch_edit_branch',
        'Module_Branch_delete_branch',
        'Module_Branch_tree',
        'Module_Branch_switch',
    }:
        return SYSTEM
    if route_name.startswith(('Module_', 'API_')) or ':' in route_name:
        return MICROFINANCE
    return None


def get_request_workspace(request):
    if not request.user.is_authenticated:
        return MICROFINANCE
    try:
        route_name = resolve(request.path_info).url_name
    except Resolver404:
        route_name = None
    route_workspace = get_route_workspace(route_name)
    if route_workspace in {MICROFINANCE, BUSINESS}:
        return route_workspace
    return request.session.get(
        'active_workspace',
        getattr(request.user, 'last_workspace', MICROFINANCE),
    )


def validate_route_registry():
    from .ui_registry import get_ui_route_registry

    missing = []
    for name, route in get_ui_route_registry().items():
        if not route['workspace'] or not route['type']:
            missing.append((name, route['path']))
    return missing
