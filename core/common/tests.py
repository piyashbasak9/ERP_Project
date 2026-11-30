import re
from datetime import date
from decimal import Decimal
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from django.conf import settings
from django.contrib.auth import get_user_model
from django.http import HttpResponse
from django.template.loader import get_template
from django.test import RequestFactory, SimpleTestCase, TestCase
from django.utils import timezone

from core.accounting.models import (
    Account,
    AccountingPeriod,
    FiscalYear,
    JournalEntry,
    SystemAccountMapping,
)
from core.accounts.models import Role
from core.accounts.permission_utils import get_all_urls
from core.audit.models import AuditLog
from core.branch.models import (
    Branch,
    BranchHoliday,
    Center,
    Group,
    Member,
    MemberKYC,
    Staff,
)
from core.business.models import (
    Product as BusinessProduct,
)
from core.business.models import (
    ProductCategory,
    UnitOfMeasure,
)
from core.collections.models import CollectionSheet
from core.common.middleware import ContentSecurityPolicyMiddleware
from core.common.ui_registry import (
    LIST_PAGE_TEMPLATES,
    UI_PAGE_TYPES,
    get_ui_route_registry,
)
from core.common.workspaces import validate_route_registry
from core.loans.models import (
    Loan,
    LoanApplication,
    LoanApprovalTier,
    LoanInstallment,
    LoanProduct,
)
from core.reports.registry import REPORTS
from core.savings.models import SavingsAccount, SavingsProduct, SavingsTransaction


class TemplateSecurityParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.inline_scripts = []
        self.external_assets = []
        self.event_handlers = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "script" and not attributes.get("src"):
            self.inline_scripts.append(tag)
        for attribute in ("src", "href"):
            value = attributes.get(attribute, "")
            if urlsplit(value).scheme in {"http", "https"}:
                self.external_assets.append(value)
        self.event_handlers.extend(
            name for name in attributes if name.lower().startswith("on")
        )


class ContentSecurityPolicyTests(SimpleTestCase):
    def test_policy_blocks_inline_and_external_scripts(self):
        middleware = ContentSecurityPolicyMiddleware(
            lambda _request: HttpResponse("ok")
        )
        response = middleware(RequestFactory().get("/"))
        script_policy = next(
            directive
            for directive in response["Content-Security-Policy"].split("; ")
            if directive.startswith("script-src ")
        )

        self.assertEqual(
            response["Content-Security-Policy"],
            ContentSecurityPolicyMiddleware.policy,
        )
        self.assertEqual(script_policy, "script-src 'self'")
        self.assertIn("object-src 'none'", response["Content-Security-Policy"])
        self.assertIn("frame-ancestors 'none'", response["Content-Security-Policy"])

    def test_policy_middleware_is_enabled(self):
        self.assertIn(
            "core.common.middleware.ContentSecurityPolicyMiddleware",
            settings.MIDDLEWARE,
        )

    def test_templates_have_no_inline_scripts_external_assets_or_event_handlers(self):
        template_root = Path(settings.BASE_DIR) / "templates"
        violations = []
        for template_path in template_root.rglob("*.html"):
            parser = TemplateSecurityParser()
            parser.feed(template_path.read_text(encoding="utf-8"))
            if parser.inline_scripts:
                violations.append(f"{template_path}: inline script")
            if parser.external_assets:
                violations.append(f"{template_path}: external asset")
            if parser.event_handlers:
                violations.append(f"{template_path}: inline event handler")

        self.assertEqual(violations, [])


class UIConventionRegistryTests(SimpleTestCase):
    def test_every_registered_application_route_has_a_ui_type(self):
        routes = get_ui_route_registry()
        unclassified = {
            name: route["view"]
            for name, route in routes.items()
            if route["type"] not in UI_PAGE_TYPES
        }
        self.assertEqual(unclassified, {})
        unregistered_workspace = {
            name: route["workspace"]
            for name, route in routes.items()
            if route["workspace"] is None
        }
        self.assertEqual(unregistered_workspace, {})
        self.assertEqual(validate_route_registry(), [])
        self.assertTrue(
            {route["route_name"] for route in get_all_urls()} <= routes.keys()
        )

    def test_every_list_page_uses_the_shared_listpage_template(self):
        routes = get_ui_route_registry()
        list_views = {
            route["view"] for route in routes.values() if route["type"] == "list_page"
        }
        self.assertEqual(list_views, set(LIST_PAGE_TEMPLATES))
        templates_without_listpage = []
        for template_name in LIST_PAGE_TEMPLATES.values():
            template = get_template(template_name)
            source = template.template.source
            if "partials/list_page.html" not in source:
                templates_without_listpage.append(template_name)
        self.assertEqual(templates_without_listpage, [])

    def test_base_shell_exposes_route_type_and_uses_dense_layout_for_lists(self):
        source = get_template("base.html").template.source
        self.assertIn("{% ui_page_type as current_ui_page_type %}", source)
        self.assertIn('data-ui-page-type="{{ current_ui_page_type }}"', source)
        self.assertIn("current_ui_page_type == 'list_page'", source)


class UIConventionRenderTests(TestCase):
    GET_ONLY_NON_PAGE_ROUTES = frozenset(
        {
            "favicon",
            "health",
            "Module_Members_photo",
            "Module_Members_kyc_file",
            "Module_Savings_statement_export",
            "Module_Loans_classification_excel",
            "Module_Loans_classification_pdf",
            "Module_Collections_report_excel",
            "Module_Collections_report_pdf",
            "Module_Settings_system_logo",
            "Module_Settings_organization_logo",
            "Module_Import_errors",
            "Module_Import_template",
            "business_products_image",
            "business_categories_export",
            "business_units_export",
            "business_products_export",
            "business_categories_grid",
            "business_units_grid",
            "business_products_grid",
            "business_stock_grid",
            "business_stock_movements_grid",
            "business_stock_adjustments_grid",
            "business_stock_movements_export",
            "business_stock_adjustments_export",
            "business_stock_low_export",
            "business_stock_low_grid",
            "business_stock_export",
        }
    )

    def setUp(self):
        branch = Branch.unscoped.create(
            name="UI Convention Branch",
            code="UIC",
            business_date=timezone.localdate(),
        )
        cash = Account.objects.create(
            code="UIC-CASH",
            name="UI convention cash",
            account_type=Account.ASSET,
            normal_balance=Account.DEBIT,
        )
        SystemAccountMapping.objects.update_or_create(
            ledger_id="microfinance",
            key="cash_in_hand",
            defaults={"account": cash},
        )
        savings = Account.objects.create(
            code="UIC-SAVINGS",
            name="UI convention savings",
            account_type=Account.LIABILITY,
            normal_balance=Account.CREDIT,
        )
        SystemAccountMapping.objects.update_or_create(
            ledger_id="microfinance",
            key="member_savings",
            defaults={"account": savings},
        )
        user = get_user_model().objects.create_superuser(
            username="ui-convention-admin",
            email="ui-convention@example.invalid",
            password="UI-convention-only-password-123!",
            branch=branch,
        )
        self.branch = branch
        self.user = user
        self.client.force_login(user)
        self._create_object_route_fixtures()

    def _create_object_route_fixtures(self):
        today = timezone.localdate()
        center = Center.objects.create(
            branch=self.branch, name="UI Convention Center", code="UIC-CENTER"
        )
        group = Group.objects.create(
            branch=self.branch,
            center=center,
            name="UI Convention Group",
            code="UIC-GROUP",
        )
        staff = Staff.objects.create(
            branch=self.branch, full_name="UI Convention Staff"
        )
        member = Member.unscoped.create(
            branch=self.branch,
            center=center,
            group=group,
            member_code="UIC-MEMBER-001",
            first_name="UI",
            last_name="Convention",
            status=Member.STATUS_ACTIVE,
        )
        MemberKYC.objects.create(
            member=member,
            document_type=MemberKYC.DOC_TYPE_NATIONAL_ID,
            file_name="ui-convention-document.pdf",
            mime_type="application/pdf",
        )
        holiday = BranchHoliday.objects.create(
            branch=self.branch,
            date=date(2026, 12, 25),
            name="UI Convention Holiday",
        )
        audit_log = AuditLog.objects.create(
            user=self.user,
            user_name=self.user.username,
            branch=self.branch,
            action="Read",
            entity_name="Sample",
            entity_id="sample",
        )

        fiscal_year = FiscalYear.objects.create(
            name="UI Convention Fiscal Year",
            start_date=date(2000, 1, 1),
            end_date=date(2099, 12, 31),
        )
        period = AccountingPeriod.objects.create(
            fiscal_year=fiscal_year,
            number=1,
            name="UI Convention Period",
            start_date=date(2000, 1, 1),
            end_date=date(2099, 12, 31),
        )
        journal = JournalEntry.objects.create(
            branch=self.branch,
            fiscal_year=fiscal_year,
            period=period,
            voucher_type="journal",
            voucher_number="UIC-JE-001",
            journal_date=today,
            narration="UI convention journal",
            created_by=self.user,
        )

        savings_product = SavingsProduct.objects.create(
            code="UIC-SAV",
            name="UI Convention Savings",
            savings_type=SavingsProduct.TYPE_GENERAL,
        )
        savings_account = SavingsAccount(
            branch=self.branch,
            product=savings_product,
            member=member,
            account_number="UIC-SAV-001",
            status=SavingsAccount.STATUS_DORMANT,
            opened_at=today,
            created_by=self.user,
        )
        savings_account._savings_update_authorized = True
        savings_account.save()
        pending_transaction = SavingsTransaction.unscoped.create(
            branch=self.branch,
            account=savings_account,
            transaction_type=SavingsTransaction.TYPE_WITHDRAWAL,
            status=SavingsTransaction.STATUS_PENDING,
            transaction_date=today,
            amount=Decimal("1.00"),
            balance_before=Decimal("1.00"),
            balance_after=Decimal("0.00"),
            created_by=self.user,
        )
        posted_transaction = SavingsTransaction(
            branch=self.branch,
            account=savings_account,
            transaction_type=SavingsTransaction.TYPE_DEPOSIT,
            status=SavingsTransaction.STATUS_PENDING,
            transaction_date=today,
            amount=Decimal("1.00"),
            balance_before=Decimal("0.00"),
            balance_after=Decimal("1.00"),
            journal_entry=journal,
            created_by=self.user,
        )
        posted_transaction.status = SavingsTransaction.STATUS_POSTED
        posted_transaction._posting_authorized = True
        posted_transaction.save()

        loan_product = LoanProduct.objects.create(
            code="UIC-LOAN",
            name="UI Convention Loan",
            interest_method=LoanProduct.METHOD_FLAT,
            annual_interest_rate=Decimal(0),
            min_amount=Decimal("1.00"),
            max_amount=Decimal("1000.00"),
            min_term=1,
            max_term=12,
            installment_frequency=LoanProduct.FREQUENCY_MONTHLY,
        )
        product_category = ProductCategory.objects.create(name="UI Convention Category")
        product_unit = UnitOfMeasure.objects.create(
            name="UI Convention Item",
            abbreviation="UIC-ITEM",
        )
        business_product = BusinessProduct.objects.create(
            code="UIC-BUS-001",
            name="UI Convention Product",
            category=product_category,
            unit=product_unit,
            default_selling_price=Decimal("2.00"),
        )
        role = Role.objects.create(name="UI Convention Approval Role")
        approval_tier = LoanApprovalTier.objects.create(
            branch_type=self.branch.branch_type,
            role=role,
            amount_limit=Decimal("1000.00"),
        )
        application = LoanApplication.objects.create(
            branch=self.branch,
            member=member,
            product=loan_product,
            requested_amount=Decimal("100.00"),
            approved_amount=Decimal("100.00"),
            term=2,
            purpose="UI convention fixture",
            status=LoanApplication.STATUS_APPROVED,
            created_by=self.user,
            reviewed_by=self.user,
        )
        loan = Loan.objects.create(
            branch=self.branch,
            application=application,
            member=member,
            product=loan_product,
            principal=Decimal("100.00"),
            outstanding_principal=Decimal("100.00"),
            status=Loan.STATUS_WRITTEN_OFF,
            disbursed_at=today,
            disbursed_by=self.user,
            journal_entry=journal,
            idempotency_key=uuid4(),
            written_off_amount=Decimal("100.00"),
        )
        LoanInstallment.objects.create(
            loan=loan,
            schedule_version=1,
            number=1,
            due_date=today,
            principal_due=Decimal("50.00"),
            interest_due=Decimal("0.00"),
        )
        collection_sheet = CollectionSheet.unscoped.create(
            branch=self.branch,
            center=center,
            field_officer=staff,
            collection_date=today,
            idempotency_key=uuid4(),
            generated_by=self.user,
        )

        self.route_paths = {
            "Module_Center_edit": f"/branch/centers/edit/{center.pk}/",
            "Module_Group_edit": f"/branch/groups/edit/{group.pk}/",
            "Module_Staff_edit": f"/branch/staff/edit/{staff.pk}/",
            "Module_Members_edit": f"/branch/members/edit/{member.pk}/",
            "Module_Members_detail": f"/branch/members/{member.pk}/",
            "Module_Members_kyc": f"/branch/members/kyc/{member.pk}/",
            "Module_BranchHoliday_edit": f"/branch/holidays/edit/{holiday.pk}/",
            "Module_Audit_trail": f"/audit/trail/{audit_log.entity_name}/{audit_log.entity_id}/",
            "Module_Accounting_journal_detail": f"/accounting/journal-entries/{journal.pk}/",
            "Module_Accounting_journal_reverse": f"/accounting/journal-entries/{journal.pk}/reverse/",
            "Module_Auth_edit_user": f"/accounts/users/edit/{self.user.pk}/",
            "Module_Branch_edit_branch": f"/branch/edit/{self.branch.pk}/",
            "Module_Savings_product_edit": f"/savings/products/edit/{savings_product.pk}/",
            "Module_Savings_statement": f"/savings/accounts/{savings_account.pk}/statement/",
            "Module_Savings_reactivation_form": f"/savings/accounts/{savings_account.pk}/reactivate/",
            "Module_Savings_rejection_form": f"/savings/transactions/{pending_transaction.pk}/reject/",
            "Module_Savings_reversal_form": f"/savings/transactions/{posted_transaction.pk}/reverse/",
            "Module_Loans_product_edit": f"/loans/products/edit/{loan_product.pk}/",
            "Module_Loans_approval_tier_edit": f"/loans/business-rules/approval-tiers/edit/{approval_tier.pk}/",
            "Module_Loans_application_review": f"/loans/applications/{application.pk}/review/",
            "Module_Loans_disbursement_add": f"/loans/applications/{application.pk}/disburse/",
            "Module_Loans_repayment_add": f"/loans/{loan.pk}/repay/",
            "Module_Loans_schedule": f"/loans/{loan.pk}/schedule/",
            "Module_Loans_statement": f"/loans/{loan.pk}/statement/",
            "Module_Loans_history": f"/loans/{loan.pk}/history/",
            "Module_Loans_reschedule": f"/loans/{loan.pk}/reschedule/",
            "Module_Loans_settle": f"/loans/{loan.pk}/settle/",
            "Module_Loans_waive_interest": f"/loans/{loan.pk}/waive-interest/",
            "Module_Loans_write_off": f"/loans/{loan.pk}/write-off/",
            "Module_Loans_recovery": f"/loans/{loan.pk}/recovery/",
            "Module_Collections_sheet_detail": f"/collections/sheets/{collection_sheet.pk}/",
            "Module_Collections_sheet_print": f"/collections/sheets/{collection_sheet.pk}/print/",
            "business_products_edit": f"/business/products/{business_product.pk}/edit/",
            "business_products_detail": f"/business/products/{business_product.pk}/?branch={self.branch.pk}",
            "business_products_image": f"/business/products/{business_product.pk}/image/?branch={self.branch.pk}",
            "business_categories_edit": f"/business/categories/{product_category.pk}/edit/",
            "business_units_edit": f"/business/units/{product_unit.pk}/edit/",
        }

    def test_dashboard_uses_shared_status_bar_shell(self):
        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        html = response.content.decode(response.charset or "utf-8")
        self.assertIn('class="erp-dashboard-body', html)
        self.assertIn('data-ui-page-type="dashboard"', html)
        self.assertIn('class="footer-custom erp-status-bar"', html)

    def test_registered_html_pages_render_type_markers(self):
        routes = get_ui_route_registry()
        violations = []
        for route_name, route in routes.items():
            page_type = route["type"]
            if page_type == "non_page":
                continue
            path = re.sub(
                r"<(?:(?P<converter>[a-zA-Z_]\w*):)?(?P<name>\w+)>",
                lambda match: {
                    "int": "1",
                    "str": "sample",
                    "slug": "sample",
                    "uuid": str(uuid4()),
                    "path": "sample",
                }.get(match.group("converter") or "str", "sample"),
                route["path"],
            )
            path = getattr(self, "route_paths", {}).get(route_name, path)
            response = self.client.get(path, follow=True)
            content_type = response.headers.get("Content-Type", "")
            if response.status_code != 200 or not content_type.startswith("text/html"):
                violations.append(
                    f"{route_name}: HTTP {response.status_code} "
                    f"({content_type or 'no content type'})"
                )
                continue

            html = response.content.decode(response.charset or "utf-8")
            required = {
                "list_page": (
                    "data-list-page",
                    "data-list-filters",
                    "data-list-grid",
                    "data-list-state",
                    "data-grid-pager",
                    "data-view-range",
                ),
                "report_page": (
                    "report-page"
                    if route["view"] != "core.reports.views.report_index"
                    else "<h1",
                ),
                "popup_form_fragment": ("<form",),
                "auth_page": ("<form",)
                if route["view"] != "django.contrib.auth.views.PasswordChangeDoneView"
                else ("<h1",),
                "dashboard": ("<h1",),
                "detail_statement_page": ("<h1",),
                "special_screen": ("<h1",),
            }[page_type]
            if route_name == "Module_Collections_sheet_print":
                required = ("<h1",)
            for marker in required:
                if marker not in html:
                    violations.append(f"{route_name}: missing {marker}")
            if route_name not in {
                "Module_Auth_login",
                "Module_Collections_sheet_print",
            } and page_type not in {"auth_page", "popup_form_fragment"}:
                for marker in ("erp-header", "erp-status-bar"):
                    if marker not in html:
                        violations.append(f"{route_name}: missing {marker}")
            if page_type == "list_page" and 'data-ui-page-type="list_page"' not in html:
                violations.append(f"{route_name}: missing list route type marker")
        self.assertEqual(violations, [], f"UI convention marker failures: {violations}")
        page_count = sum(route["type"] != "non_page" for route in routes.values())
        print(
            f"UI convention render check visited {page_count} page routes; "
            "0 routes need fixtures."
        )

    def test_registered_non_page_routes_have_method_and_response_contracts(self):
        routes = get_ui_route_registry()
        non_page_names = {
            name for name, route in routes.items() if route["type"] == "non_page"
        }
        get_only_names = self.GET_ONLY_NON_PAGE_ROUTES | {
            name
            for name, route in routes.items()
            if route["view"]
            in {
                "core.reports.views.report_grid",
                "core.reports.views.report_excel",
                "core.reports.views.report_pdf",
            }
        }
        self.assertTrue(
            get_only_names <= non_page_names,
            f"GET-only contract references unknown routes: "
            f"{get_only_names - non_page_names}",
        )

        failures = []
        for route_name in sorted(non_page_names):
            route = routes[route_name]
            path = re.sub(
                r"<(?:(?P<converter>[a-zA-Z_]\w*):)?(?P<name>\w+)>",
                lambda match: {
                    "int": "1",
                    "str": "sample",
                    "slug": "sample",
                    "uuid": str(uuid4()),
                    "path": "sample",
                }.get(match.group("converter") or "str", "sample"),
                route["path"],
            )
            path = self.route_paths.get(route_name, path)
            response = self.client.get(path)
            if route_name in get_only_names:
                content_type = response.headers.get("Content-Type", "")
                if response.status_code >= 500:
                    failures.append(
                        f"{route_name}: GET returned HTTP {response.status_code}"
                    )
                elif response.status_code == 200 and content_type.startswith(
                    "text/html"
                ):
                    failures.append(
                        f"{route_name}: non-page GET returned {content_type}"
                    )
            elif response.status_code != 405:
                failures.append(
                    f"{route_name}: state-changing GET returned "
                    f"HTTP {response.status_code}"
                )

        self.assertEqual(
            failures,
            [],
            f"Non-page route behavior failures: {failures}",
        )

    def test_registered_report_grids_return_success(self):
        for report in REPORTS:
            response = self.client.get(
                f"/reports/{report.slug}/data/",
                {
                    "page": 1,
                    "rows": 25,
                    "sidx": report.columns[0].key,
                    "sord": "asc",
                    "_search": "false",
                },
            )
            self.assertEqual(
                response.status_code,
                200,
                f"{report.slug} grid returned HTTP {response.status_code}",
            )

    def test_list_description_renders_inside_the_shared_title_bar(self):
        response = self.client.get("/loans/business-rules/approval-tiers/")

        self.assertEqual(response.status_code, 200)
        html = response.content.decode(response.charset or "utf-8")
        title_start = html.index('<header class="erp-page-title">')
        title_end = html.index("</header>", title_start)
        title_bar = html[title_start:title_end]
        self.assertIn("erp-page-heading-copy", title_bar)
        self.assertIn("A branch-specific tier takes precedence", title_bar)
