from core.accounts.models import Permission

from .workspaces import BUSINESS, MICROFINANCE


def workspace_context(request):
    if not request.user.is_authenticated or not request.user.is_active:
        return {
            'available_workspaces': [],
            'active_workspace': MICROFINANCE,
        }

    available = [MICROFINANCE]
    if request.user.is_superuser:
        available.append(BUSINESS)
    else:
        has_business_permission = Permission.objects.filter(
            role_permissions__role__user_roles__user=request.user,
            route_name__startswith='business',
            is_allowed=True,
            is_active=True,
        ).exists()
        if has_business_permission:
            available.append(BUSINESS)

    active = request.session.get(
        'active_workspace',
        getattr(request.user, 'last_workspace', MICROFINANCE),
    )
    if active not in available:
        active = MICROFINANCE
    return {
        'available_workspaces': available,
        'active_workspace': active,
    }
