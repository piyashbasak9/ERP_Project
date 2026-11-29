from django.apps import AppConfig
from django.conf import settings
from django.db.models.signals import post_migrate


class AccountingConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'core.accounting'
    label = 'accounting'

    def ready(self):
        post_migrate.connect(
            ensure_test_ledger_fixtures,
            sender=self,
            dispatch_uid='accounting.ensure_test_ledger_fixtures',
        )


def ensure_test_ledger_fixtures(sender, **kwargs):
    if settings.DJANGO_ENV != 'test':
        return

    from .models import Account, Ledger, SystemAccountMapping

    Ledger.objects.get_or_create(
        code='microfinance',
        defaults={'name': 'Microfinance', 'is_active': True},
    )
    business, _ = Ledger.objects.get_or_create(
        code='business',
        defaults={'name': 'Business', 'is_active': True},
    )
    template = (
        ('BUS-CASH', 'Cash', Account.ASSET, Account.DEBIT, 'cash_in_hand'),
        ('BUS-BANK', 'Bank Accounts', Account.ASSET, Account.DEBIT, 'bank_accounts'),
        ('BUS-INVENTORY', 'Inventory', Account.ASSET, Account.DEBIT, 'inventory'),
        (
            'BUS-AR',
            'Accounts Receivable',
            Account.ASSET,
            Account.DEBIT,
            'accounts_receivable',
        ),
        (
            'BUS-AP',
            'Accounts Payable',
            Account.LIABILITY,
            Account.CREDIT,
            'accounts_payable',
        ),
        (
            'BUS-TAX',
            'Tax Payable',
            Account.LIABILITY,
            Account.CREDIT,
            'tax_payable',
        ),
        (
            'BUS-SALES',
            'Sales Revenue',
            Account.INCOME,
            Account.CREDIT,
            'sales_revenue',
        ),
        (
            'BUS-COGS',
            'Cost of Goods Sold',
            Account.EXPENSE,
            Account.DEBIT,
            'cost_of_goods_sold',
        ),
        (
            'BUS-EXPENSE',
            'Operating Expenses',
            Account.EXPENSE,
            Account.DEBIT,
            'general_expense',
        ),
        (
            'BUS-EQUITY',
            'Opening Balance Equity',
            Account.EQUITY,
            Account.CREDIT,
            'opening_balance_equity',
        ),
    )
    for code, name, account_type, normal_balance, mapping_key in template:
        account, _ = Account.objects.get_or_create(
            ledger=business,
            code=code,
            defaults={
                'name': name,
                'account_type': account_type,
                'normal_balance': normal_balance,
                'allows_direct_posting': True,
                'is_system': True,
                'is_active': True,
            },
        )
        SystemAccountMapping.objects.get_or_create(
            ledger=business,
            key=mapping_key,
            defaults={'account': account},
        )
