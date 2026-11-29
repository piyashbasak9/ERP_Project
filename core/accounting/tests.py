import ast
import inspect
import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import DatabaseError, connection, transaction
from django.test import RequestFactory, SimpleTestCase, TestCase
from django.urls import reverse

from core.accounts.models import Permission, Role, RolePermission, UserRole
from core.accounts.permission_utils import sync_permissions
from core.branch.models import Branch

from .models import (
    BUSINESS_LEDGER_CODE,
    MICROFINANCE_LEDGER_CODE,
    Account,
    AccountingPeriod,
    AccountReconciliation,
    FiscalYear,
    JournalEntry,
    JournalLine,
    Ledger,
    SystemAccountMapping,
)
from .services import JournalService, ReconciliationService, build_trial_balance


class ExplicitLedgerCallsiteTests(SimpleTestCase):
    def test_journal_and_trial_balance_calls_must_resolve_a_ledger(self):
        project_core = Path(__file__).resolve().parents[1]
        missing_ledger = []
        for source_path in project_core.rglob('*.py'):
            if source_path.name == 'tests.py' or 'migrations' in source_path.parts:
                continue
            tree = ast.parse(source_path.read_text(encoding='utf-8'))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                function = node.func
                name = (
                    function.id
                    if isinstance(function, ast.Name)
                    else function.attr
                    if isinstance(function, ast.Attribute)
                    else ''
                )
                if name in {
                    'JournalService',
                    'ReconciliationService',
                    'build_trial_balance',
                } and not any(
                    keyword.arg == 'ledger' for keyword in node.keywords
                ):
                    missing_ledger.append(f'{source_path}:{node.lineno}:{name}')

        self.assertEqual(missing_ledger, [])
        self.assertIs(
            inspect.signature(JournalService).parameters['ledger'].default,
            inspect.Parameter.empty,
        )


class JournalServiceTests(TestCase):
    def setUp(self):
        self.branch = Branch.objects.create(name='Accounting Branch', code='ACC')
        self.user = get_user_model().objects.create_user(
            username='accounting-maker',
            password='A-strong-test-password-123',  # nosec B106 - isolated test account
            branch=self.branch,
        )
        self.request = RequestFactory().post('/accounting/journal-entries/')
        self.request.user = self.user
        self.request.active_branch_id = None
        self.service = JournalService(
            self.request, ledger=MICROFINANCE_LEDGER_CODE
        )
        self.fiscal_year = FiscalYear.objects.create(
            name='FY 2025',
            start_date=date(2025, 1, 1),
            end_date=date(2025, 12, 31),
        )
        self.period = AccountingPeriod.objects.create(
            fiscal_year=self.fiscal_year,
            number=1,
            name='Annual test period',
            start_date=date(2025, 1, 1),
            end_date=date(2025, 12, 31),
        )
        self.cash = Account.objects.create(
            code='1000',
            name='Cash',
            account_type=Account.ASSET,
            normal_balance=Account.DEBIT,
        )
        self.income = Account.objects.create(
            code='4000',
            name='Interest income',
            account_type=Account.INCOME,
            normal_balance=Account.CREDIT,
        )

    def create_balanced_entry(self, requires_approval=False):
        entry = self.service.create_entry(
            branch_id=self.branch.pk,
            journal_date=date(2025, 2, 1),
            narration='Test posting',
            requires_approval=requires_approval,
        )
        self.service.add_line(
            entry_id=entry.pk,
            account_id=self.cash.pk,
            debit=Decimal('125.50'),
        )
        self.service.add_line(
            entry_id=entry.pk,
            account_id=self.income.pk,
            credit=Decimal('125.50'),
        )
        return entry

    def test_posting_requires_balanced_lines_and_closed_periods_are_rejected(self):
        entry = self.service.create_entry(
            branch_id=self.branch.pk,
            journal_date=date(2025, 2, 1),
            narration='Unbalanced entry',
        )
        self.service.add_line(
            entry_id=entry.pk,
            account_id=self.cash.pk,
            debit=Decimal('100.00'),
        )
        with self.assertRaises(ValidationError):
            self.service.post(entry_id=entry.pk)

        self.period.is_closed = True
        self.period.save(update_fields=['is_closed'])
        with self.assertRaises(ValidationError):
            self.service.create_entry(
                branch_id=self.branch.pk,
                journal_date=date(2025, 2, 1),
                narration='Closed period entry',
            )

    def test_posted_journal_is_immutable_and_trial_balance_balances(self):
        entry = self.create_balanced_entry()
        posted = self.service.post(entry_id=entry.pk)

        self.assertEqual(posted.status, JournalEntry.STATUS_POSTED)
        with self.assertRaises(TypeError):
            posted.save()
        with self.assertRaises(TypeError):
            JournalLine.objects.filter(entry=posted).update(narration='Changed')
        with self.assertRaises(TypeError):
            JournalLine.objects.filter(entry=posted).delete()
        with self.assertRaises(TypeError):
            JournalEntry.unscoped.filter(pk=posted.pk).update(status=JournalEntry.STATUS_DRAFT)

        report = build_trial_balance(
            start_date=date(2025, 2, 1),
            end_date=date(2025, 2, 28),
            branch_ids={self.branch.pk},
            ledger=MICROFINANCE_LEDGER_CODE,
        )
        self.assertEqual(report['totals']['debit'], Decimal('125.50'))
        self.assertEqual(report['totals']['credit'], Decimal('125.50'))
        self.assertEqual(report['totals']['closing_debit'], Decimal('125.50'))
        self.assertEqual(report['totals']['closing_credit'], Decimal('125.50'))

    def test_business_post_is_isolated_from_microfinance_trial_balance(self):
        business = Ledger.objects.get(code=BUSINESS_LEDGER_CODE)
        fiscal_year = FiscalYear.objects.create(
            ledger=business,
            name='Business FY 2025',
            start_date=date(2025, 1, 1),
            end_date=date(2025, 12, 31),
        )
        AccountingPeriod.objects.create(
            ledger=business,
            fiscal_year=fiscal_year,
            number=1,
            name='Business annual period',
            start_date=date(2025, 1, 1),
            end_date=date(2025, 12, 31),
        )
        cash = Account.objects.create(
            ledger=business,
            code='BUS-CASH-T',
            name='Test business cash',
            account_type=Account.ASSET,
            normal_balance=Account.DEBIT,
        )
        revenue = Account.objects.create(
            ledger=business,
            code='BUS-SALES-T',
            name='Test business sales',
            account_type=Account.INCOME,
            normal_balance=Account.CREDIT,
        )
        service = JournalService(self.request, ledger=BUSINESS_LEDGER_CODE)
        entry = service.create_entry(
            branch_id=self.branch.pk,
            journal_date=date(2025, 2, 1),
            narration='Business test posting',
        )
        service.add_line(entry_id=entry.pk, account_id=cash.pk, debit=Decimal('125.50'))
        service.add_line(entry_id=entry.pk, account_id=revenue.pk, credit=Decimal('125.50'))
        service.post(entry_id=entry.pk)

        microfinance_report = build_trial_balance(
            start_date=date(2025, 2, 1),
            end_date=date(2025, 2, 28),
            branch_ids={self.branch.pk},
            ledger='microfinance',
        )
        business_report = build_trial_balance(
            start_date=date(2025, 2, 1),
            end_date=date(2025, 2, 28),
            branch_ids={self.branch.pk},
            ledger=BUSINESS_LEDGER_CODE,
        )
        self.assertEqual(microfinance_report['totals']['debit'], Decimal('0.00'))
        self.assertEqual(business_report['totals']['debit'], Decimal('125.50'))

    def test_runtime_role_cannot_mutate_posted_journals_in_either_ledger(self):
        microfinance_entry = self.create_balanced_entry()
        self.service.post(entry_id=microfinance_entry.pk)

        business = Ledger.objects.get(code=BUSINESS_LEDGER_CODE)
        business_year = FiscalYear.objects.create(
            ledger=business,
            name='Runtime Business FY',
            start_date=date(2025, 1, 1),
            end_date=date(2025, 12, 31),
        )
        AccountingPeriod.objects.create(
            ledger=business,
            fiscal_year=business_year,
            number=1,
            name='Runtime Business period',
            start_date=date(2025, 1, 1),
            end_date=date(2025, 12, 31),
        )
        business_cash = Account.objects.create(
            ledger=business,
            code='RUNTIME-BUS-CASH',
            name='Runtime business cash',
            account_type=Account.ASSET,
            normal_balance=Account.DEBIT,
        )
        business_revenue = Account.objects.create(
            ledger=business,
            code='RUNTIME-BUS-REV',
            name='Runtime business revenue',
            account_type=Account.INCOME,
            normal_balance=Account.CREDIT,
        )
        business_service = JournalService(
            self.request, ledger=BUSINESS_LEDGER_CODE
        )
        business_entry = business_service.create_entry(
            branch_id=self.branch.pk,
            journal_date=date(2025, 2, 1),
            narration='Runtime business posting',
        )
        business_service.add_line(
            entry_id=business_entry.pk,
            account_id=business_cash.pk,
            debit=Decimal('125.50'),
        )
        business_service.add_line(
            entry_id=business_entry.pk,
            account_id=business_revenue.pk,
            credit=Decimal('125.50'),
        )
        business_service.post(entry_id=business_entry.pk)

        database_dir = Path(__file__).resolve().parents[2] / 'database'
        with connection.cursor() as cursor:
            cursor.execute('GRANT USAGE ON SCHEMA public TO erp_runtime')
            cursor.execute(
                'GRANT SELECT, INSERT, UPDATE, DELETE '
                'ON ALL TABLES IN SCHEMA public TO erp_runtime'
            )
            cursor.execute(
                'GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public '
                'TO erp_runtime'
            )
            cursor.execute(
                (database_dir / 'savings_runtime_role.sql').read_text(
                    encoding='utf-8'
                )
            )
            cursor.execute('SET ROLE erp_runtime')
            try:
                cursor.execute(
                    "SELECT has_table_privilege("
                    "'erp_runtime', 'accounting_ledgers', 'UPDATE'), "
                    "has_table_privilege("
                    "'erp_runtime', 'accounting_ledgers', 'DELETE')"
                )
                self.assertEqual(cursor.fetchone(), (False, False))

                for entry in (microfinance_entry, business_entry):
                    line = entry.lines.first()
                    statements = (
                        (
                            'UPDATE accounting_journal_entries SET status = %s WHERE id = %s',
                            [JournalEntry.STATUS_DRAFT, entry.pk],
                        ),
                        (
                            'DELETE FROM accounting_journal_entries WHERE id = %s',
                            [entry.pk],
                        ),
                        (
                            'UPDATE accounting_journal_lines SET narration = %s WHERE id = %s',
                            ['tampered', line.pk],
                        ),
                        (
                            'DELETE FROM accounting_journal_lines WHERE id = %s',
                            [line.pk],
                        ),
                    )
                    for statement, params in statements:
                        with (
                            self.subTest(
                                ledger=entry.ledger_id,
                                statement=statement.split()[0:2],
                            ),
                            self.assertRaises(DatabaseError),
                            transaction.atomic(),
                        ):
                            cursor.execute(statement, params)
            finally:
                cursor.execute('RESET ROLE')

    def test_posted_status_cannot_be_set_outside_the_journal_service(self):
        entry = self.create_balanced_entry()
        entry.status = JournalEntry.STATUS_POSTED
        entry.posted_by = self.user
        with self.assertRaises(TypeError):
            entry.save()
        with self.assertRaises(TypeError):
            JournalEntry.unscoped.filter(pk=entry.pk).update(status=JournalEntry.STATUS_POSTED)

    def test_reversal_posts_equal_opposite_lines_and_only_once(self):
        entry = self.create_balanced_entry()
        self.service.post(entry_id=entry.pk)

        reversal = self.service.reverse(
            entry_id=entry.pk,
            reversal_date=date(2025, 3, 1),
            reason='Correction',
        )

        self.assertEqual(reversal.status, JournalEntry.STATUS_POSTED)
        self.assertEqual(reversal.reversal_of_id, entry.pk)
        self.assertEqual(
            list(reversal.lines.order_by('account_id').values_list('debit', 'credit')),
            [(Decimal('0.00'), Decimal('125.50')), (Decimal('125.50'), Decimal('0.00'))],
        )
        with self.assertRaises(ValidationError):
            self.service.reverse(
                entry_id=entry.pk,
                reversal_date=date(2025, 3, 2),
                reason='Duplicate correction',
            )

    def test_approval_requires_a_different_user(self):
        entry = self.create_balanced_entry(requires_approval=True)
        self.service.submit_for_approval(entry_id=entry.pk)

        with self.assertRaises(ValidationError):
            self.service.post(entry_id=entry.pk)

        checker = get_user_model().objects.create_user(
            username='accounting-checker',
            password='A-strong-test-password-124',
            branch=self.branch,
        )
        self.request.user = checker
        posted = JournalService(
            self.request, ledger=MICROFINANCE_LEDGER_CODE
        ).post(entry_id=entry.pk)
        self.assertEqual(posted.posted_by_id, checker.pk)

    def test_journal_create_reuses_an_idempotency_key(self):
        idempotency_key = uuid.uuid4()
        original = self.service.create_entry(
            branch_id=self.branch.pk,
            journal_date=date(2025, 2, 1),
            narration='Idempotent entry',
            idempotency_key=idempotency_key,
        )
        replay = self.service.create_entry(
            branch_id=self.branch.pk,
            journal_date=date(2025, 2, 1),
            narration='Idempotent entry',
            idempotency_key=idempotency_key,
        )

        self.assertEqual(replay.pk, original.pk)
        self.assertTrue(replay._idempotent_replay)

    def test_reconciliation_requires_variance_notes_and_blocks_backdating(self):
        entry = self.create_balanced_entry()
        self.service.post(entry_id=entry.pk)
        reconciliation_service = ReconciliationService(
            self.request, ledger=MICROFINANCE_LEDGER_CODE
        )
        reconciliation = reconciliation_service.create(
            branch_id=self.branch.pk,
            account_id=self.cash.pk,
            as_of_date=date(2025, 2, 1),
            statement_balance=Decimal('130.00'),
        )

        with self.assertRaises(ValidationError):
            reconciliation_service.confirm(reconciliation_id=reconciliation.pk)

        reconciliation.notes = 'Cash count variance documented.'
        reconciliation.save(update_fields=['notes'])
        confirmed = reconciliation_service.confirm(reconciliation_id=reconciliation.pk)
        self.assertEqual(confirmed.status, AccountReconciliation.STATUS_RECONCILED)
        self.assertEqual(confirmed.variance, Decimal('4.50'))

        backdated = self.create_balanced_entry()
        with self.assertRaises(ValidationError):
            self.service.post(entry_id=backdated.pk)

        with self.assertRaises(TypeError):
            confirmed.save()
        with self.assertRaises(TypeError):
            AccountReconciliation.objects.filter(pk=confirmed.pk).delete()

    def test_system_account_mapping_requires_the_correct_account_type(self):
        mapping = SystemAccountMapping(key='member_savings', account=self.cash)

        with self.assertRaises(ValidationError):
            mapping.full_clean()


class AccountingViewTests(TestCase):
    def setUp(self):
        self.branch = Branch.objects.create(name='View Branch', code='VIEW')
        self.user = get_user_model().objects.create_user(
            username='accounting-viewer',
            password='A-strong-test-password-125',
            branch=self.branch,
        )
        self.fiscal_year = FiscalYear.objects.create(
            name='View FY 2025',
            start_date=date(2025, 1, 1),
            end_date=date(2025, 12, 31),
        )
        self.period = AccountingPeriod.objects.create(
            fiscal_year=self.fiscal_year,
            number=1,
            name='Annual period',
            start_date=date(2025, 1, 1),
            end_date=date(2025, 12, 31),
        )
        self.cash = Account.objects.create(
            code='1100',
            name='Cash on hand',
            account_type=Account.ASSET,
            normal_balance=Account.DEBIT,
        )
        self.income = Account.objects.create(
            code='4100',
            name='Service income',
            account_type=Account.INCOME,
            normal_balance=Account.CREDIT,
        )
        sync_permissions()
        role = Role.objects.create(name='Accounting view role')
        route_names = [
            'Module_Accounting_account_list',
            'Module_Accounting_fiscal_years',
            'Module_Accounting_journal_list',
            'Module_Accounting_journal_add',
            'Module_Accounting_journal_detail',
            'Module_Accounting_journal_post',
            'Module_Accounting_trial_balance',
            'Module_Accounting_system_accounts',
            'Module_Accounting_system_account_add',
            'Module_Accounting_system_account_edit',
            'Module_Accounting_reconciliation_list',
            'Module_Accounting_reconciliation_add',
            'Module_Accounting_reconciliation_confirm',
            'Module_Accounting_period_close',
        ]
        for route_name in route_names:
            permission = Permission.objects.get(route_name=route_name)
            RolePermission.objects.create(role=role, permission=permission)
        UserRole.objects.create(user=self.user, role=role)
        self.client.force_login(self.user)

    def test_accounting_screens_render(self):
        account_response = self.client.get(reverse('accounting:Module_Accounting_account_list'))
        fiscal_response = self.client.get(reverse('accounting:Module_Accounting_fiscal_years'))
        mapping_response = self.client.get(reverse('accounting:Module_Accounting_system_accounts'))
        reconciliation_response = self.client.get(
            reverse('accounting:Module_Accounting_reconciliation_list')
        )

        self.assertEqual(account_response.status_code, 200)
        self.assertContains(account_response, 'Chart of accounts')
        self.assertContains(account_response, 'data-list-page')
        self.assertContains(account_response, 'erp-filter-panel--members')
        self.assertContains(account_response, 'data-name="current_balance"')
        self.assertContains(account_response, '<body class="erp-dense-body')
        self.assertEqual(fiscal_response.status_code, 200)
        self.assertContains(fiscal_response, 'Annual period')
        self.assertContains(
            fiscal_response,
            '<header class="erp-page-title fiscal-year-page-title">',
            html=False,
        )
        self.assertNotContains(fiscal_response, 'data-popup-title="Create period"')
        self.assertNotContains(
            fiscal_response,
            'data-popup-title="Create fiscal year"',
        )
        self.assertContains(fiscal_response, 'Close period')
        self.assertEqual(mapping_response.status_code, 200)
        self.assertEqual(reconciliation_response.status_code, 200)

    def test_system_account_and_reconciliation_lists_use_shared_grid(self):
        mapping = SystemAccountMapping.objects.create(
            key='cash_in_hand',
            account=self.cash,
        )
        reconciliation = AccountReconciliation.objects.create(
            branch=self.branch,
            account=self.cash,
            as_of_date=date(2025, 2, 1),
            statement_balance=Decimal('125.00'),
            book_balance=Decimal('100.00'),
            variance=Decimal('25.00'),
            status=AccountReconciliation.STATUS_OPEN,
            prepared_by=self.user,
        )
        other_branch = Branch.objects.create(name='Other Branch', code='OTHER')
        AccountReconciliation.objects.create(
            branch=other_branch,
            account=self.cash,
            as_of_date=date(2025, 2, 1),
            statement_balance=Decimal('50.00'),
            book_balance=Decimal('50.00'),
            variance=Decimal('0.00'),
            status=AccountReconciliation.STATUS_OPEN,
            prepared_by=self.user,
        )

        mapping_page = self.client.get(
            reverse('accounting:Module_Accounting_system_accounts')
        )
        reconciliation_page = self.client.get(
            reverse('accounting:Module_Accounting_reconciliation_list')
        )
        for page in (mapping_page, reconciliation_page):
            self.assertEqual(page.status_code, 200)
            self.assertContains(page, 'data-list-page')
            self.assertNotContains(page, 'js-jqgrid-source')

        mapping_data = self.client.get(
            reverse('accounting:Module_Accounting_system_accounts'),
            {'ajax': '1', 'key': 'cash', 'account': self.cash.code},
        )
        self.assertEqual(mapping_data.status_code, 200)
        self.assertEqual(mapping_data.json()['records'], 1)
        self.assertEqual(mapping_data.json()['rows'][0]['id'], mapping.pk)

        reconciliation_data = self.client.get(
            reverse('accounting:Module_Accounting_reconciliation_list'),
            {
                'ajax': '1',
                'date': '2025-02-01',
                'account': self.cash.code,
                'status': AccountReconciliation.STATUS_OPEN,
            },
        )
        self.assertEqual(reconciliation_data.status_code, 200)
        self.assertEqual(reconciliation_data.json()['records'], 1)
        row = reconciliation_data.json()['rows'][0]
        self.assertEqual(row['id'], reconciliation.pk)
        self.assertIn('Confirm', row['actions'])
        self.assertIn('csrfmiddlewaretoken', row['actions'])

        invalid_date = self.client.get(
            reverse('accounting:Module_Accounting_reconciliation_list'),
            {'ajax': '1', 'date': 'not-a-date'},
        )
        self.assertEqual(invalid_date.status_code, 200)
        self.assertEqual(invalid_date.json()['records'], 0)

    def test_account_list_shows_posted_balances_by_normal_balance(self):
        request = RequestFactory().post('/accounting/journal-entries/')
        request.user = self.user
        request.active_branch_id = None
        service = JournalService(request, ledger=MICROFINANCE_LEDGER_CODE)
        entry = service.create_entry(
            branch_id=self.branch.pk,
            journal_date=date(2025, 2, 1),
            narration='Account list balance test',
        )
        service.add_line(
            entry_id=entry.pk,
            account_id=self.cash.pk,
            debit=Decimal('25000.00'),
        )
        service.add_line(
            entry_id=entry.pk,
            account_id=self.income.pk,
            credit=Decimal('25000.00'),
        )
        service.post(entry_id=entry.pk)

        response = self.client.get(
            reverse('accounting:Module_Accounting_account_list'),
            {'ajax': '1'},
        )

        self.assertEqual(response.status_code, 200)
        rows = {row['id']: row for row in response.json()['rows']}
        self.assertEqual(
            rows[self.cash.pk]['current_balance'],
            rows[self.income.pk]['current_balance'],
        )
        self.assertIn('25,000.00', rows[self.cash.pk]['current_balance'])

    def test_journal_list_uses_shared_grid_and_filters_entries(self):
        request = RequestFactory().post('/accounting/journal-entries/')
        request.user = self.user
        request.active_branch_id = None
        service = JournalService(request, ledger=MICROFINANCE_LEDGER_CODE)
        entry = service.create_entry(
            branch_id=self.branch.pk,
            journal_date=date(2025, 2, 1),
            narration='Filtered journal entry',
        )
        service.add_line(
            entry_id=entry.pk,
            account_id=self.cash.pk,
            debit=Decimal('25000.00'),
        )
        service.add_line(
            entry_id=entry.pk,
            account_id=self.income.pk,
            credit=Decimal('25000.00'),
        )
        filters = {
            'voucher': entry.voucher_number,
            'branch': self.branch.code,
            'narration': 'Filtered',
            'date_from': '2025-02-01',
            'date_to': '2025-02-28',
            'status': JournalEntry.STATUS_DRAFT,
        }

        page = self.client.get(
            reverse('accounting:Module_Accounting_journal_list'),
            filters,
        )
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'data-list-page')
        self.assertContains(page, 'erp-filter-panel--members')
        self.assertContains(page, 'data-name="debit"')
        self.assertContains(page, '<body class="erp-dense-body')

        response = self.client.get(
            reverse('accounting:Module_Accounting_journal_list'),
            {**filters, 'ajax': '1'},
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['records'], 1)
        self.assertEqual(data['rows'][0]['voucher_number'], entry.voucher_number)
        self.assertEqual(data['rows'][0]['status'], 'Draft')
        self.assertIn('25,000.00', data['rows'][0]['debit'])
        self.assertIn('25,000.00', data['rows'][0]['credit'])

        invalid_date = self.client.get(
            reverse('accounting:Module_Accounting_journal_list'),
            {'date_from': '2025-02-31'},
        )
        self.assertEqual(invalid_date.status_code, 400)

    def test_accounting_navigation_is_permission_aware(self):
        response = self.client.get('/')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Accounting')

    def test_period_close_route_is_post_only(self):
        response = self.client.get(
            reverse('accounting:Module_Accounting_period_close', args=[self.period.pk])
        )

        self.assertEqual(response.status_code, 405)

    def test_journal_form_saves_only_a_balanced_voucher(self):
        response = self.client.post(reverse('accounting:Module_Accounting_journal_add'), {
            'idempotency_key': str(uuid.uuid4()),
            'branch': str(self.branch.pk),
            'journal_date': '2025-02-01',
            'voucher_type': 'journal',
            'narration': 'Opening service income',
            'requires_approval': '',
            'lines-TOTAL_FORMS': '2',
            'lines-INITIAL_FORMS': '0',
            'lines-MIN_NUM_FORMS': '2',
            'lines-MAX_NUM_FORMS': '1000',
            'lines-0-account': str(self.cash.pk),
            'lines-0-debit': '200.00',
            'lines-0-credit': '0.00',
            'lines-0-narration': '',
            'lines-1-account': str(self.income.pk),
            'lines-1-debit': '0.00',
            'lines-1-credit': '200.00',
            'lines-1-narration': '',
        })

        self.assertEqual(response.status_code, 302)
        entry = JournalEntry.unscoped.get()
        self.assertEqual(entry.lines.count(), 2)
        self.assertEqual(entry.status, JournalEntry.STATUS_DRAFT)

    def test_unbalanced_journal_form_does_not_create_an_entry(self):
        response = self.client.post(reverse('accounting:Module_Accounting_journal_add'), {
            'idempotency_key': str(uuid.uuid4()),
            'branch': str(self.branch.pk),
            'journal_date': '2025-02-01',
            'voucher_type': 'journal',
            'narration': 'Unbalanced voucher',
            'lines-TOTAL_FORMS': '2',
            'lines-INITIAL_FORMS': '0',
            'lines-MIN_NUM_FORMS': '2',
            'lines-MAX_NUM_FORMS': '1000',
            'lines-0-account': str(self.cash.pk),
            'lines-0-debit': '200.00',
            'lines-0-credit': '0.00',
            'lines-1-account': str(self.income.pk),
            'lines-1-debit': '0.00',
            'lines-1-credit': '150.00',
        })

        self.assertEqual(response.status_code, 400)
        self.assertFalse(JournalEntry.unscoped.exists())

    def test_trial_balance_screen_reports_period_totals(self):
        request = RequestFactory().post('/accounting/journal-entries/')
        request.user = self.user
        request.active_branch_id = None
        service = JournalService(request, ledger=MICROFINANCE_LEDGER_CODE)
        entry = service.create_entry(
            branch_id=self.branch.pk,
            journal_date=date(2025, 2, 1),
            narration='Trial balance entry',
        )
        service.add_line(
            entry_id=entry.pk,
            account_id=self.cash.pk,
            debit=Decimal('300.00'),
        )
        service.add_line(
            entry_id=entry.pk,
            account_id=self.income.pk,
            credit=Decimal('300.00'),
        )
        service.post(entry_id=entry.pk)

        response = self.client.get(reverse('accounting:Module_Accounting_trial_balance'), {
            'start_date': '2025-02-01',
            'end_date': '2025-02-28',
            'branch': str(self.branch.pk),
        })

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '300.00')
