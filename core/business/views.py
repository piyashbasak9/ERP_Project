from django.shortcuts import render
from django.views.decorators.http import require_GET


@require_GET
def dashboard(request):
    request.session['active_workspace'] = 'business'
    request.user.last_workspace = 'business'
    request.user.save(update_fields=['last_workspace'])
    return render(
        request,
        'business/dashboard.html',
        {
            'dashboard_cards': [
                ('Inventory', 'B2', 'Planned'),
                ('Purchases', 'B3', 'Planned'),
                ('Sales', 'B4', 'Planned'),
                ('Expenses & cash', 'B5', 'Planned'),
                ('Reports', 'B6', 'Planned'),
            ],
        },
    )
