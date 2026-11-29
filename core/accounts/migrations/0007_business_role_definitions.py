from django.db import migrations


def seed_business_roles(apps, schema_editor):
    Role = apps.get_model('accounts', 'Role')
    for name in (
        'Business Owner',
        'Business Manager',
        'Sales',
        'Store Keeper',
        'Business Accountant',
        'Business Viewer',
    ):
        Role.objects.get_or_create(name=name)


def remove_business_roles(apps, schema_editor):
    Role = apps.get_model('accounts', 'Role')
    Role.objects.filter(
        name__in=[
            'Business Owner',
            'Business Manager',
            'Sales',
            'Store Keeper',
            'Business Accountant',
            'Business Viewer',
        ]
    ).filter(user_roles__isnull=True).delete()


class Migration(migrations.Migration):
    dependencies = [
        ('accounts', '0006_customuser_last_workspace'),
    ]

    operations = [
        migrations.RunPython(seed_business_roles, remove_business_roles),
    ]
