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
        'Module_Auth_logout',
        'Module_Auth_change_password',
        'Module_Auth_change_password_done',
        'Module_Home_home',
        'health',
        'favicon',
    }:
        return SYSTEM
    if route_name.startswith((
        'Module_',
        'Module_',
    )) or ':' in route_name:
        if route_name.startswith(('Module_Auth_', 'Module_Settings_', 'Module_Audit_', 'Module_Notifications_', 'Module_Import_', 'Module_Branch_index_branch', 'Module_Branch_add_branch', 'Module_Branch_edit_branch', 'Module_Branch_delete_branch', 'Module_Branch_tree', 'Module_Branch_switch')):
            return SYSTEM
        return MICROFINANCE
    return None


def get_request_workspace(request):
    if not request.user.is_authenticated:
        return MICROFINANCE
    try:
        route_name = resolve(request.path_info).url_name
    except Resolver404:
        route_name = None
    return get_route_workspace(route_name) or request.session.get(
        'active_workspace',
        getattr(request.user, 'last_workspace', MICROFINANCE),
    )


def validate_route_registry():
    from django.urls import get_resolver

    missing = []

    def collect(pattern, prefix=''):
        for child in getattr(pattern, 'url_patterns', []):
            from django.urls import URLPattern, URLResolver

            if isinstance(child, URLPattern):
                if child.name and get_route_workspace(child.name) is None:
                    missing.append((child.name, prefix + str(child.pattern)))
            elif isinstance(child, URLResolver):
                collect(child, prefix + str(child.pattern))

    collect(get_resolver())
    return missing
