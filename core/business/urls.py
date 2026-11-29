from django.urls import path

from . import views

app_name = 'business'

urlpatterns = [
    path('', views.dashboard, name='business_dashboard'),
]
