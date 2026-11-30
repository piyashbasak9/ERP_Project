import io
import random
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction
from django.test import RequestFactory, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from core.accounting.models import (
    BUSINESS_LEDGER_CODE,
    MICROFINANCE_LEDGER_CODE,
    Account,
    AccountingPeriod,
    FiscalYear,
    JournalEntry,
    Ledger,
    SystemAccountMapping,
)
from core.accounting.services import build_trial_balance
from core.accounts.models import Permission, Role, RolePermission, UserRole
from core.accounts.permission_utils import get_all_urls, sync_permissions
from core.audit.models import AuditLog
from core.branch.models import Branch
from core.common.ui_registry import get_ui_route_registry
from core.configuration.models import BusinessSettings
from core.configuration.services import get_system_configuration

from .forms import ProductForm
from .models import (
    Product,
    ProductCategory,
    StockChangeRequest,
    StockLevel,
    StockMovement,
    UnitOfMeasure,
)
from .services import (
    approve_stock_change,
    issue_stock,
    receive_stock,
    reconcile_stock_levels,
    return_stock,
    submit_stock_change,
)

User = get_user_model()


class StockFixture:
    def create_stock_fixture(self):
        Ledger.objects.get_or_create(
            code=BUSINESS_LEDGER_CODE, defaults={"name": "Business"}
        )
        self.branch = Branch.unscoped.create(
            name="B2 Inventory Branch",
            code=f"B2{uuid4().hex[:6].upper()}",
            business_date=timezone.localdate(),
        )
        self.user = User.objects.create_user(
            username=f"b2-maker-{uuid4().hex[:8]}",
            password="B2-test-password-only-123!",
            branch=self.branch,
        )
        self.checker = User.objects.create_user(
            username=f"b2-checker-{uuid4().hex[:8]}",
            password="B2-checker-password-only-123!",
            branch=self.branch,
        )
        self.request = self.request_for(self.user)
        self.category = ProductCategory.objects.create(
            name=f"B2 category {uuid4().hex[:6]}"
        )
        self.unit = UnitOfMeasure.objects.create(
            name=f"B2 unit {uuid4().hex[:6]}",
            abbreviation=f"U{uuid4().hex[:8]}",
        )
        self.product = Product.objects.create(
            code=f"B2-{uuid4().hex[:8]}",
            name="Inventory test product",
            category=self.category,
            unit=self.unit,
            default_selling_price=Decimal("150.00"),
            reorder_level=Decimal("1.000"),
        )
        self.settings, _ = BusinessSettings.objects.get_or_create(pk=1)
        self.settings.negative_stock_allowed = False
        self.settings.stock_approval_limit = Decimal("0.00")
        self.settings.save(
            update_fields=["negative_stock_allowed", "stock_approval_limit"]
        )
        today = timezone.localdate()
        self.fiscal_year = FiscalYear.objects.create(
            ledger_id=BUSINESS_LEDGER_CODE,
            name=f"B2 test FY {uuid4().hex[:8]}",
            start_date=date(today.year, 1, 1),
            end_date=date(today.year, 12, 31),
        )
        AccountingPeriod.objects.create(
            ledger_id=BUSINESS_LEDGER_CODE,
            fiscal_year=self.fiscal_year,
            number=1,
            name="B2 all-year test period",
            start_date=date(today.year, 1, 1),
            end_date=date(today.year, 12, 31),
        )
        self.ensure_business_mapping("inventory")
        self.ensure_business_mapping("opening_balance_equity")
        self.ensure_business_mapping("stock_adjustment_gain")
        self.ensure_business_mapping("stock_adjustment_loss")
        self.ensure_business_mapping("stock_damage_loss")

    @staticmethod
    def request_for(user, branch_id=None):
        request = RequestFactory().post("/business/stock/")
        request.user = user
        request.active_branch_id = branch_id
        request.session = {}
        return request

    @staticmethod
    def ensure_business_mapping(key):
        mapping = SystemAccountMapping.objects.filter(
            ledger_id=BUSINESS_LEDGER_CODE,
            key=key,
        ).first()
        if mapping is None:
            account_type = SystemAccountMapping.EXPECTED_ACCOUNT_TYPES[key]
            account = Account.objects.create(
                ledger_id=BUSINESS_LEDGER_CODE,
                code=f"T-{key}"[:30],
                name=f"Test {key}",
                account_type=account_type,
                normal_balance=(
                    Account.DEBIT
                    if account_type in {Account.ASSET, Account.EXPENSE}
                    else Account.CREDIT
                ),
            )
            mapping = SystemAccountMapping.objects.create(
                ledger_id=BUSINESS_LEDGER_CODE, key=key, account=account
            )
        return mapping


class StockServiceTests(StockFixture, TestCase):
    def setUp(self):
        self.create_stock_fixture()

    def test_weighted_average_cost_and_sale_golden_example(self):
        receive_stock(
            self.request,
            product_id=self.product.pk,
            branch_id=self.branch.pk,
            quantity=Decimal("10.000"),
            unit_cost=Decimal("100.00"),
            idempotency_key=uuid4(),
        )
        first_level = StockLevel.unscoped.get(product=self.product, branch=self.branch)
        self.assertEqual(first_level.quantity_on_hand, Decimal("10.000"))
        self.assertEqual(first_level.average_cost, Decimal("100.00"))

        receive_stock(
            self.request,
            product_id=self.product.pk,
            branch_id=self.branch.pk,
            quantity=Decimal("10.000"),
            unit_cost=Decimal("120.00"),
            idempotency_key=uuid4(),
        )
        sale = issue_stock(
            self.request,
            product_id=self.product.pk,
            branch_id=self.branch.pk,
            quantity=Decimal("5.000"),
            selling_price=Decimal("150.00"),
            idempotency_key=uuid4(),
        )
        level = StockLevel.unscoped.get(product=self.product, branch=self.branch)
        self.assertEqual(sale.total_cost, Decimal("550.00"))
        self.assertEqual(sale.revenue_amount, Decimal("750.00"))
        self.assertEqual(sale.gross_profit, Decimal("200.00"))
        self.assertEqual(level.quantity_on_hand, Decimal("15.000"))
        self.assertEqual(level.average_cost, Decimal("110.00"))
        self.assertEqual(level.stock_value, Decimal("1650.00"))

    def test_repeated_idempotency_key_posts_only_one_movement(self):
        key = uuid4()
        first = receive_stock(
            self.request,
            product_id=self.product.pk,
            branch_id=self.branch.pk,
            quantity=Decimal("1.000"),
            unit_cost=Decimal("10.00"),
            idempotency_key=key,
        )
        replay = receive_stock(
            self.request,
            product_id=self.product.pk,
            branch_id=self.branch.pk,
            quantity=Decimal("1.000"),
            unit_cost=Decimal("10.00"),
            idempotency_key=key,
        )
        self.assertEqual(first.pk, replay.pk)
        self.assertTrue(replay._idempotent_replay)
        self.assertEqual(
            StockMovement.unscoped.filter(
                created_by=self.user,
                idempotency_key=key,
            ).count(),
            1,
        )
        self.assertEqual(
            StockLevel.unscoped.get(
                product=self.product, branch=self.branch
            ).quantity_on_hand,
            Decimal("1.000"),
        )

    def test_repeated_last_unit_sale_is_idempotent_after_stock_reaches_zero(self):
        receive_stock(
            self.request,
            product_id=self.product.pk,
            branch_id=self.branch.pk,
            quantity=Decimal("1.000"),
            unit_cost=Decimal("10.00"),
            idempotency_key=uuid4(),
        )
        key = uuid4()
        sale = issue_stock(
            self.request,
            product_id=self.product.pk,
            branch_id=self.branch.pk,
            quantity=Decimal("1.000"),
            selling_price=Decimal("12.00"),
            idempotency_key=key,
        )
        replay = issue_stock(
            self.request,
            product_id=self.product.pk,
            branch_id=self.branch.pk,
            quantity=Decimal("1.000"),
            selling_price=Decimal("12.00"),
            idempotency_key=key,
        )
        self.assertEqual(replay.pk, sale.pk)
        self.assertTrue(replay._idempotent_replay)
        self.assertEqual(
            StockMovement.unscoped.filter(
                created_by=self.user,
                idempotency_key=key,
            ).count(),
            1,
        )

    def test_return_types_cannot_be_posted_without_original_movement_reference(self):
        with self.assertRaisesMessage(ValidationError, "Returns must reference"):
            receive_stock(
                self.request,
                product_id=self.product.pk,
                branch_id=self.branch.pk,
                quantity=Decimal("1.000"),
                unit_cost=Decimal("10.00"),
                movement_type=StockMovement.SALES_RETURN,
                idempotency_key=uuid4(),
            )
        with self.assertRaisesMessage(ValidationError, "Returns must reference"):
            issue_stock(
                self.request,
                product_id=self.product.pk,
                branch_id=self.branch.pk,
                quantity=Decimal("1.000"),
                movement_type=StockMovement.PURCHASE_RETURN,
                idempotency_key=uuid4(),
            )

    def test_stock_rows_cannot_be_changed_outside_stock_service(self):
        receive_stock(
            self.request,
            product_id=self.product.pk,
            branch_id=self.branch.pk,
            quantity=Decimal("1.000"),
            unit_cost=Decimal("10.00"),
            idempotency_key=uuid4(),
        )
        level = StockLevel.unscoped.get(product=self.product, branch=self.branch)
        level.quantity_on_hand = Decimal("99.000")
        with self.assertRaisesMessage(
            ValidationError, "only be updated by the stock service"
        ):
            level.save()
        with self.assertRaisesMessage(
            TypeError, "only be updated by the stock service"
        ):
            StockLevel.unscoped.filter(pk=level.pk).update(
                quantity_on_hand=Decimal("99.000")
            )
        with self.assertRaisesMessage(
            ValidationError, "must be posted by the stock service"
        ):
            StockMovement.objects.create(
                branch=self.branch,
                product=self.product,
                movement_type=StockMovement.OPENING,
                quantity=Decimal("1.000"),
                unit_cost=Decimal("10.00"),
                total_cost=Decimal("10.00"),
                created_by=self.user,
            )

    def test_return_restores_original_line_cost(self):
        purchase = receive_stock(
            self.request,
            product_id=self.product.pk,
            branch_id=self.branch.pk,
            quantity=Decimal("10.000"),
            unit_cost=Decimal("100.00"),
            idempotency_key=uuid4(),
        )
        sale = issue_stock(
            self.request,
            product_id=self.product.pk,
            branch_id=self.branch.pk,
            quantity=Decimal("2.000"),
            selling_price=Decimal("150.00"),
            idempotency_key=uuid4(),
        )
        sales_return = return_stock(
            self.request,
            original_movement_id=sale.pk,
            quantity=Decimal("1.000"),
            idempotency_key=uuid4(),
        )
        purchase_return = return_stock(
            self.request,
            original_movement_id=purchase.pk,
            quantity=Decimal("1.000"),
            idempotency_key=uuid4(),
        )
        self.assertEqual(sales_return.unit_cost, sale.unit_cost)
        self.assertEqual(purchase_return.unit_cost, purchase.unit_cost)
        self.assertEqual(purchase_return.total_cost, Decimal("100.00"))
        level = StockLevel.unscoped.get(product=self.product, branch=self.branch)
        self.assertEqual(level.quantity_on_hand, Decimal("8.000"))
        self.assertEqual(level.stock_value, Decimal("800.00"))

    def test_negative_stock_is_blocked_unless_business_setting_allows_it(self):
        with self.assertRaisesMessage(ValidationError, "Insufficient stock"):
            issue_stock(
                self.request,
                product_id=self.product.pk,
                branch_id=self.branch.pk,
                quantity=Decimal("1.000"),
                idempotency_key=uuid4(),
            )
        self.settings.negative_stock_allowed = True
        self.settings.save(update_fields=["negative_stock_allowed"])
        issue_stock(
            self.request,
            product_id=self.product.pk,
            branch_id=self.branch.pk,
            quantity=Decimal("1.000"),
            idempotency_key=uuid4(),
        )
        level = StockLevel.unscoped.get(product=self.product, branch=self.branch)
        self.assertEqual(level.quantity_on_hand, Decimal("-1.000"))

    def test_above_limit_change_requires_different_checker_and_posts_business_journal(
        self,
    ):
        self.settings.stock_approval_limit = Decimal("50.00")
        self.settings.save(update_fields=["stock_approval_limit"])
        change = submit_stock_change(
            self.request,
            branch_id=self.branch.pk,
            product_id=self.product.pk,
            movement_type=StockMovement.OPENING,
            quantity=Decimal("1.000"),
            unit_cost=Decimal("100.00"),
            reason="Opening physical inventory",
            idempotency_key=uuid4(),
        )
        self.assertEqual(change.status, StockChangeRequest.STATUS_PENDING)
        with self.assertRaisesMessage(ValidationError, "maker cannot approve"):
            approve_stock_change(self.request, change_id=change.pk)
        approval_request = self.request_for(self.checker)
        approved = approve_stock_change(approval_request, change_id=change.pk)
        self.assertEqual(approved.status, StockChangeRequest.STATUS_POSTED)
        self.assertEqual(approved.movement.total_cost, Decimal("100.00"))
        entry = JournalEntry.unscoped.get(
            ledger_id=BUSINESS_LEDGER_CODE,
            source_type="business_stock_movement",
            source_id=str(approved.movement_id),
            status=JournalEntry.STATUS_POSTED,
        )
        self.assertEqual(
            sum(line.debit for line in entry.lines.all()),
            sum(line.credit for line in entry.lines.all()),
        )
        before_microfinance = build_trial_balance(
            start_date=date(timezone.localdate().year, 1, 1),
            end_date=timezone.localdate(),
            branch_ids={self.branch.pk},
            ledger=MICROFINANCE_LEDGER_CODE,
        )
        self.assertEqual(before_microfinance["totals"]["debit"], Decimal("0.00"))
        self.assertEqual(before_microfinance["totals"]["credit"], Decimal("0.00"))

    def test_stock_level_invariant_holds_for_randomized_movement_sequences(self):
        generator = random.Random(231104)
        movements = []
        for _ in range(50):
            level = StockLevel.unscoped.filter(
                product=self.product,
                branch=self.branch,
            ).first()
            can_issue = level is not None and level.quantity_on_hand >= Decimal("0.125")
            incoming = not can_issue or generator.choice([True, False])
            quantity = Decimal(generator.randint(1, 20)) / Decimal(8)
            if incoming:
                movement = receive_stock(
                    self.request,
                    product_id=self.product.pk,
                    branch_id=self.branch.pk,
                    quantity=quantity,
                    unit_cost=Decimal(generator.randint(100, 250)) / Decimal(10),
                    idempotency_key=uuid4(),
                )
            else:
                available = level.quantity_on_hand.quantize(Decimal("0.001"))
                quantity = min(quantity, available)
                movement = issue_stock(
                    self.request,
                    product_id=self.product.pk,
                    branch_id=self.branch.pk,
                    quantity=quantity,
                    idempotency_key=uuid4(),
                )
            movements.append(movement)
            current = StockLevel.unscoped.get(product=self.product, branch=self.branch)
            expected_quantity = sum(
                (
                    item.quantity
                    if item.movement_type in StockMovement.INCOMING_TYPES
                    else -item.quantity
                )
                for item in movements
            )
            expected_value = sum(
                (
                    item.total_cost
                    if item.movement_type in StockMovement.INCOMING_TYPES
                    else -item.total_cost
                )
                for item in movements
            )
            self.assertEqual(current.quantity_on_hand, expected_quantity)
            self.assertEqual(current.stock_value, expected_value)
        self.assertEqual(reconcile_stock_levels(), [])

    def test_opening_stock_posts_only_to_business_ledger(self):
        microfinance_before = build_trial_balance(
            start_date=date(timezone.localdate().year, 1, 1),
            end_date=timezone.localdate(),
            branch_ids={self.branch.pk},
            ledger=MICROFINANCE_LEDGER_CODE,
        )
        change = submit_stock_change(
            self.request,
            branch_id=self.branch.pk,
            product_id=self.product.pk,
            movement_type=StockMovement.OPENING,
            quantity=Decimal("2.000"),
            unit_cost=Decimal("12.50"),
            reason="Initial inventory count",
            idempotency_key=uuid4(),
        )
        self.assertEqual(change.status, StockChangeRequest.STATUS_PENDING)
        change = approve_stock_change(
            self.request_for(self.checker),
            change_id=change.pk,
        )
        self.assertEqual(change.status, StockChangeRequest.STATUS_POSTED)
        journal = JournalEntry.unscoped.get(
            ledger_id=BUSINESS_LEDGER_CODE,
            source_id=str(change.movement_id),
        )
        self.assertEqual(journal.status, JournalEntry.STATUS_POSTED)
        microfinance_after = build_trial_balance(
            start_date=date(timezone.localdate().year, 1, 1),
            end_date=timezone.localdate(),
            branch_ids={self.branch.pk},
            ledger=MICROFINANCE_LEDGER_CODE,
        )
        self.assertEqual(microfinance_before, microfinance_after)
        self.assertEqual(reconcile_stock_levels(), [])

    def test_reconcile_stock_management_command_reports_zero_differences(self):
        receive_stock(
            self.request,
            product_id=self.product.pk,
            branch_id=self.branch.pk,
            quantity=Decimal("1.000"),
            unit_cost=Decimal("9.00"),
            idempotency_key=uuid4(),
        )
        output = io.StringIO()
        call_command("reconcile_stock", branch=self.branch.pk, stdout=output)
        self.assertIn("PASS: no stock differences found.", output.getvalue())

    def test_reconcile_detects_weighted_average_cost_drift(self):
        receive_stock(
            self.request,
            product_id=self.product.pk,
            branch_id=self.branch.pk,
            quantity=Decimal("2.000"),
            unit_cost=Decimal("10.00"),
            idempotency_key=uuid4(),
        )
        level = StockLevel.unscoped.get(product=self.product, branch=self.branch)
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE business_stock_levels SET average_cost = %s WHERE id = %s",
                [Decimal("12.00"), level.pk],
            )

        differences = reconcile_stock_levels(branch_ids={self.branch.pk})

        self.assertEqual(len(differences), 1)
        self.assertEqual(differences[0]["level_average_cost"], Decimal("12.00"))
        self.assertEqual(differences[0]["movement_average_cost"], Decimal("10.00"))


class StockConcurrencyTests(StockFixture, TransactionTestCase):
    reset_sequences = True

    def setUp(self):
        self.create_stock_fixture()
        receive_stock(
            self.request,
            product_id=self.product.pk,
            branch_id=self.branch.pk,
            quantity=Decimal("1.000"),
            unit_cost=Decimal("10.00"),
            idempotency_key=uuid4(),
        )

    def test_two_simultaneous_sales_of_the_last_unit_only_one_succeeds(self):
        barrier = threading.Barrier(2)
        product_id = self.product.pk
        branch_id = self.branch.pk
        user_ids = (self.user.pk, self.checker.pk)

        def attempt(user_id):
            from django.db import close_old_connections

            close_old_connections()
            user = User.objects.get(pk=user_id)
            request = self.request_for(user)
            barrier.wait(timeout=10)
            try:
                issue_stock(
                    request,
                    product_id=product_id,
                    branch_id=branch_id,
                    quantity=Decimal("1.000"),
                    idempotency_key=uuid4(),
                )
                return "posted"
            except ValidationError:
                return "blocked"
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(attempt, user_ids))
        self.assertCountEqual(results, ["posted", "blocked"])
        self.assertEqual(
            StockLevel.unscoped.get(
                product=self.product, branch=self.branch
            ).quantity_on_hand,
            Decimal("0.000"),
        )


class ProductImageTests(StockFixture, TestCase):
    def setUp(self):
        self.create_stock_fixture()

    @staticmethod
    def upload_image():
        buffer = io.BytesIO()
        Image.new("RGB", (12, 12), color=(60, 100, 140)).save(buffer, format="PNG")
        return SimpleUploadedFile(
            "unsafe-name.png", buffer.getvalue(), content_type="image/png"
        )

    @override_settings(DEBUG=True)
    def test_product_image_upload_is_signature_checked_reencoded_and_randomly_named(
        self,
    ):
        image = self.upload_image()
        form = ProductForm(
            data={
                "code": f"IMG-{uuid4().hex[:8]}",
                "name": "Uploaded product image",
                "category": self.category.pk,
                "unit": self.unit.pk,
                "reorder_level": "0.000",
                "default_selling_price": "1.00",
                "tax_rate": "0.0000",
                "track_stock": "on",
                "is_active": "on",
            },
            files={"image": image},
        )
        self.assertTrue(form.is_valid(), form.errors)
        cleaned = form.cleaned_data["image"]
        self.assertEqual(cleaned.name, "product-image.jpg")
        self.assertEqual(cleaned.read(3), b"\xff\xd8\xff")
        first_path = Product.image.field.generate_filename(self.product, "same.jpg")
        second_path = Product.image.field.generate_filename(self.product, "same.jpg")
        self.assertNotEqual(first_path, second_path)

        fake = SimpleUploadedFile("fake.png", b"not-image", content_type="image/png")
        invalid_form = ProductForm(
            data={
                "code": f"BAD-{uuid4().hex[:8]}",
                "name": "Invalid image product",
                "category": self.category.pk,
                "unit": self.unit.pk,
            },
            files={"image": fake},
        )
        self.assertFalse(invalid_form.is_valid())
        self.assertIn("image", invalid_form.errors)

    def test_product_image_upload_rejects_files_over_configured_size_limit(self):
        max_bytes = get_system_configuration().upload_limit_mb * 1024 * 1024
        image_bytes = self.upload_image().read()
        oversized = SimpleUploadedFile(
            "oversized.png",
            image_bytes + b"x" * max_bytes,
            content_type="image/png",
        )
        form = ProductForm(
            data={
                "code": f"BIG-{uuid4().hex[:8]}",
                "name": "Oversized product image",
                "category": self.category.pk,
                "unit": self.unit.pk,
            },
            files={"image": oversized},
        )
        self.assertFalse(form.is_valid())
        self.assertIn("image", form.errors)
        self.assertIn("size", str(form.errors["image"]).lower())

    @override_settings(DEBUG=True)
    def test_product_image_download_requires_route_permission_and_audits(self):
        sync_permissions()
        image = self.upload_image()
        self.product.image.save("photo.png", ContentFile(image.read()))
        route = Permission.objects.get(route_name="business_products_image")
        role = Role.objects.create(name=f"B2 image reader {uuid4().hex[:8]}")
        RolePermission.objects.create(role=role, permission=route)
        UserRole.objects.create(user=self.user, role=role)
        self.client.force_login(self.user)
        url = reverse("business:business_products_image", args=[self.product.pk])
        response = self.client.get(f"{url}?branch={self.branch.pk}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "image/jpeg")
        self.assertNotIn("Location", response)
        self.assertTrue(
            AuditLog.objects.filter(
                action="Download",
                entity_name="BusinessProductImage",
                entity_id=str(self.product.pk),
                branch=self.branch,
            ).exists()
        )
        other_branch = Branch.unscoped.create(
            name="B2 inaccessible branch",
            code=f"X{uuid4().hex[:7].upper()}",
        )
        self.assertEqual(
            self.client.get(f"{url}?branch={other_branch.pk}").status_code,
            404,
        )


class BusinessRouteTests(StockFixture, TestCase):
    def setUp(self):
        self.create_stock_fixture()
        sync_permissions()

    def test_all_business_routes_are_registered_with_workspace_and_type(self):
        routes = get_ui_route_registry()
        business_routes = {
            route["route_name"]
            for route in get_all_urls()
            if route["route_name"].startswith("business_")
        }
        self.assertTrue(business_routes)
        self.assertEqual(
            {
                name
                for name in business_routes
                if name not in routes
                or routes[name]["workspace"] != "business"
                or not routes[name]["type"]
            },
            set(),
        )

    def test_every_business_route_denies_user_without_permission(self):
        self.client.force_login(self.user)
        failures = []
        for item in get_all_urls():
            if not item["route_name"].startswith("business_"):
                continue
            path = re.sub(
                r"<(?:(?P<converter>[a-zA-Z_]\w*):)?(?P<name>\w+)>",
                lambda match: "999999",
                "/" + item["url"].lstrip("/"),
            )
            response = self.client.get(path)
            if response.status_code != 403:
                failures.append((item["route_name"], response.status_code))
        self.assertEqual(failures, [])

    def test_forged_branch_id_is_not_found_and_state_routes_reject_get(self):
        role = Role.objects.create(name=f"B2 Store Keeper {uuid4().hex[:8]}")
        names = {
            "business_stock_list",
            "business_stock_adjustments_approve",
            "business_stock_adjustments_reject",
            "business_stock_grid",
        }
        for permission in Permission.objects.filter(route_name__in=names):
            RolePermission.objects.create(role=role, permission=permission)
        UserRole.objects.create(user=self.user, role=role)
        other_branch = Branch.unscoped.create(
            name="Other B2 branch",
            code=f"Y{uuid4().hex[:7].upper()}",
        )
        self.client.force_login(self.user)
        stock_url = reverse("business:business_stock_list")
        self.assertEqual(
            self.client.get(f"{stock_url}?branch={other_branch.pk}").status_code,
            404,
        )
        self.assertEqual(
            self.client.get(
                reverse("business:business_stock_adjustments_approve", args=[1])
            ).status_code,
            405,
        )
        self.assertEqual(
            self.client.get(reverse("business:business_stock_grid")).status_code,
            200,
        )

    def test_csv_export_is_permission_checked_branch_scoped_audited_and_safe(self):
        role = Role.objects.create(name=f"B2 exporter {uuid4().hex[:8]}")
        permission_names = {
            "business_products_list",
            "business_products_export",
        }
        for permission in Permission.objects.filter(route_name__in=permission_names):
            RolePermission.objects.create(role=role, permission=permission)
        UserRole.objects.create(user=self.user, role=role)
        formula_category = ProductCategory.objects.create(name="=SUM(1,1)")
        formula_product = Product.objects.create(
            code=f"CSV-{uuid4().hex[:8]}",
            name="CSV-safe product",
            category=formula_category,
            unit=self.unit,
        )
        self.client.force_login(self.user)
        export_url = reverse("business:business_products_export")
        response = self.client.get(f"{export_url}?branch={self.branch.pk}")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response["Content-Type"].startswith("text/csv"))
        self.assertIn(b"'=SUM(1,1)", response.content)
        self.assertTrue(
            AuditLog.objects.filter(
                action="Export",
                entity_name="BusinessResourceExport",
                entity_id="products",
                branch=self.branch,
            ).exists()
        )
        self.assertEqual(
            self.client.get(
                f"{export_url}?branch={Branch.unscoped.create(name='CSV other', code=f'Z{uuid4().hex[:7]}').pk}"
            ).status_code,
            404,
        )
        list_response = self.client.get(
            f"{reverse('business:business_products_list')}?branch={self.branch.pk}"
        )
        self.assertEqual(list_response.status_code, 200)
        self.assertContains(list_response, "data-print-window")
        self.assertEqual(
            Product.objects.filter(pk=formula_product.pk).count(),
            1,
        )

    def test_product_detail_escapes_untrusted_product_content(self):
        malicious_name = "<script>alert(1)</script>"
        product = Product.objects.create(
            code=f"XSS-{uuid4().hex[:8]}",
            name=malicious_name,
            category=self.category,
            unit=self.unit,
            description="<img src=x onerror=alert(1)>",
        )
        role = Role.objects.create(name=f"B2 XSS reader {uuid4().hex[:8]}")
        permission = Permission.objects.get(route_name="business_products_detail")
        RolePermission.objects.create(role=role, permission=permission)
        UserRole.objects.create(user=self.user, role=role)
        self.client.force_login(self.user)

        response = self.client.get(
            f"{reverse('business:business_products_detail', args=[product.pk])}"
            f"?branch={self.branch.pk}"
        )

        html = response.content.decode(response.charset or "utf-8")
        self.assertEqual(response.status_code, 200)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", html)
        self.assertNotIn(malicious_name, html)

    def test_product_creation_and_stock_change_are_audited(self):
        role = Role.objects.create(name=f"B2 product maker {uuid4().hex[:8]}")
        permissions = Permission.objects.filter(
            route_name__in={
                "business_products_add",
                "business_stock_grid",
                "business_stock_opening",
            }
        )
        for permission in permissions:
            RolePermission.objects.create(role=role, permission=permission)
        UserRole.objects.create(user=self.user, role=role)
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("business:business_products_add"),
            {
                "code": f"NEW-{uuid4().hex[:8]}",
                "name": "Audited B2 product",
                "category": self.category.pk,
                "unit": self.unit.pk,
                "reorder_level": "0.000",
                "default_selling_price": "3.00",
                "tax_rate": "0.0000",
                "track_stock": "on",
                "is_active": "on",
            },
        )
        self.assertEqual(response.status_code, 302)
        created = Product.objects.get(name="Audited B2 product")
        self.assertTrue(
            AuditLog.objects.filter(
                action="Create",
                entity_name="BusinessProduct",
                entity_id=str(created.pk),
            ).exists()
        )
        movement = receive_stock(
            self.request,
            product_id=self.product.pk,
            branch_id=self.branch.pk,
            quantity=Decimal("1.000"),
            unit_cost=Decimal("1.00"),
            idempotency_key=uuid4(),
        )
        self.assertTrue(
            AuditLog.objects.filter(
                action="Post",
                entity_name="StockMovement",
                entity_id=str(movement.pk),
            ).exists()
        )


class StockMovementDatabaseImmutabilityTests(StockFixture, TestCase):
    def setUp(self):
        self.create_stock_fixture()
        self.movement = receive_stock(
            self.request,
            product_id=self.product.pk,
            branch_id=self.branch.pk,
            quantity=Decimal("1.000"),
            unit_cost=Decimal("1.00"),
            idempotency_key=uuid4(),
        )

    def test_runtime_role_cannot_update_or_delete_stock_movements(self):
        database_dir = Path(__file__).resolve().parents[2] / "database"
        with connection.cursor() as cursor:
            cursor.execute("GRANT USAGE ON SCHEMA public TO erp_runtime")
            cursor.execute(
                "GRANT SELECT, INSERT, UPDATE, DELETE "
                "ON ALL TABLES IN SCHEMA public TO erp_runtime"
            )
            cursor.execute(
                "GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO erp_runtime"
            )
            cursor.execute(
                (database_dir / "savings_runtime_role.sql").read_text(encoding="utf-8")
            )
            cursor.execute("SET ROLE erp_runtime")
            try:
                cursor.execute(
                    "SELECT has_table_privilege('erp_runtime', "
                    "'business_stock_movements', 'UPDATE'), "
                    "has_table_privilege('erp_runtime', "
                    "'business_stock_movements', 'DELETE')"
                )
                self.assertEqual(cursor.fetchone(), (False, False))
                for statement in (
                    "UPDATE business_stock_movements SET reason = %s WHERE id = %s",
                    "DELETE FROM business_stock_movements WHERE id = %s",
                ):
                    params = (
                        ("tampered", self.movement.pk)
                        if statement.startswith("UPDATE")
                        else (self.movement.pk,)
                    )
                    with (
                        self.subTest(statement=statement.split()[0]),
                        self.assertRaises(DatabaseError),
                        transaction.atomic(),
                    ):
                        cursor.execute(statement, params)
            finally:
                cursor.execute("RESET ROLE")
