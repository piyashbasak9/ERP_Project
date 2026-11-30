import uuid
from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone

from core.accounting.models import BUSINESS_LEDGER_CODE, SystemAccountMapping
from core.accounting.services import JournalService
from core.audit.services import log_action
from core.branch.models import Branch
from core.configuration.models import BusinessSettings

from .models import Product, StockChangeRequest, StockLevel, StockMovement

ZERO_QTY = Decimal("0.000")
ZERO_MONEY = Decimal("0.00")
CENT = Decimal("0.01")
MILLI = Decimal("0.001")


def _decimal(value, field, *, positive=False, allow_zero=True):
    if not isinstance(value, Decimal):
        raise ValidationError(
            {field: "Use Decimal values; floating-point amounts are not accepted."}
        )
    if (
        not value.is_finite()
        or value < 0
        or (positive and value == 0)
        or (not allow_zero and value == 0)
    ):
        raise ValidationError({field: "Enter a valid non-negative amount."})
    exponent = value.as_tuple().exponent
    allowed_places = 3 if field == "quantity" else 2
    if exponent < -allowed_places:
        raise ValidationError({field: f"Use at most {allowed_places} decimal places."})
    return value.quantize(MILLI if field == "quantity" else CENT)


def _request_key(value):
    if value is None:
        return uuid.uuid4()
    try:
        return uuid.UUID(str(value))
    except (TypeError, ValueError, AttributeError) as error:
        raise ValidationError(
            {"idempotency_key": "A valid Idempotency-Key is required."}
        ) from error


def _user(request):
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated or not user.is_active:
        raise PermissionDenied("An active user is required for stock changes.")
    return user


def _ensure_branch_access(request, branch_id):
    user = _user(request)
    if branch_id not in user.accessible_branch_ids(
        getattr(request, "active_branch_id", None)
    ):
        raise PermissionDenied("You cannot change stock in this branch.")
    branch = (
        Branch.unscoped.select_for_update()
        .filter(
            pk=branch_id,
            is_active=True,
        )
        .first()
    )
    if branch is None:
        raise ValidationError({"branch": "Select an active branch."})
    return branch


def _locked_stock(request, *, product_id, branch_id):
    branch = _ensure_branch_access(request, branch_id)
    product = (
        Product.objects.select_for_update()
        .filter(
            pk=product_id,
            is_active=True,
            track_stock=True,
        )
        .first()
    )
    if product is None:
        raise ValidationError({"product": "Select an active, stock-tracked product."})
    level, _ = StockLevel.unscoped.get_or_create(
        branch=branch,
        product=product,
    )
    level = StockLevel.unscoped.select_for_update().get(pk=level.pk)
    return branch, product, level


def _business_settings():
    return BusinessSettings.objects.order_by("pk").first() or BusinessSettings()


def _movement_replay(
    *,
    user,
    key,
    product,
    branch,
    movement_type,
    quantity,
    unit_cost,
    selling_price,
    reference_document,
    reason,
    original_movement,
):
    existing = StockMovement.unscoped.filter(
        created_by=user,
        idempotency_key=key,
    ).first()
    if existing is None:
        return None
    if (
        existing.product_id != product.pk
        or existing.branch_id != branch.pk
        or existing.movement_type != movement_type
        or existing.quantity != quantity
        or (unit_cost is not None and existing.unit_cost != unit_cost)
        or existing.selling_price != selling_price
        or existing.reference_document != (reference_document or "").strip()[:120]
        or existing.reason != (reason or "").strip()
        or existing.original_movement_id
        != (original_movement.pk if original_movement is not None else None)
    ):
        raise ValidationError(
            {
                "idempotency_key": "This key was already used with different stock movement details."
            }
        )
    existing._idempotent_replay = True
    return existing


def _mapped_account(key):
    mapping = (
        SystemAccountMapping.objects.select_related("account")
        .filter(
            ledger_id=BUSINESS_LEDGER_CODE,
            key=key,
            account__is_active=True,
            account__allows_direct_posting=True,
        )
        .first()
    )
    if mapping is None:
        raise ValidationError(
            {"accounting": f"Configure an active Business ledger mapping for {key}."}
        )
    return mapping.account


def _post_business_journal(request, movement):
    if movement.total_cost == ZERO_MONEY:
        return None
    if movement.movement_type == StockMovement.OPENING:
        debit_key, credit_key = "inventory", "opening_balance_equity"
    elif movement.movement_type == StockMovement.ADJUSTMENT_IN:
        debit_key, credit_key = "inventory", "stock_adjustment_gain"
    elif movement.movement_type == StockMovement.ADJUSTMENT_OUT:
        debit_key, credit_key = "stock_adjustment_loss", "inventory"
    elif movement.movement_type == StockMovement.DAMAGE:
        debit_key, credit_key = "stock_damage_loss", "inventory"
    else:
        return None

    journal_service = JournalService(request, ledger=BUSINESS_LEDGER_CODE)
    entry = journal_service.create_entry(
        branch_id=movement.branch_id,
        journal_date=timezone.localdate(),
        narration=f"{movement.get_movement_type_display()}: {movement.product.code}",
        source_type="business_stock_movement",
        source_id=movement.pk,
        idempotency_key=movement.idempotency_key,
    )
    journal_service.add_line(
        entry_id=entry.pk,
        account_id=_mapped_account(debit_key).pk,
        debit=movement.total_cost,
    )
    journal_service.add_line(
        entry_id=entry.pk,
        account_id=_mapped_account(credit_key).pk,
        credit=movement.total_cost,
    )
    return journal_service.post(entry_id=entry.pk)


def _create_movement(
    request,
    *,
    product_id,
    branch_id,
    movement_type,
    quantity,
    unit_cost=None,
    selling_price=None,
    reference_document="",
    reason="",
    idempotency_key=None,
    original_movement=None,
    post_accounting=True,
):
    user = _user(request)
    quantity = _decimal(quantity, "quantity", positive=True)
    key = _request_key(idempotency_key)

    product = Product.objects.filter(pk=product_id, is_active=True).first()
    if product is None:
        raise ValidationError({"product": "Select an active product."})
    if not product.track_stock:
        raise ValidationError(
            {"product": "Stock tracking is disabled for this product."}
        )

    if movement_type not in StockMovement.INCOMING_TYPES | StockMovement.OUTGOING_TYPES:
        raise ValidationError(
            {"movement_type": "Select a supported stock movement type."}
        )
    selling_price_value = (
        _decimal(selling_price, "selling_price") if selling_price is not None else None
    )
    unit_cost_value = (
        _decimal(unit_cost, "unit_cost") if unit_cost is not None else None
    )

    branch, product, level = _locked_stock(
        request,
        product_id=product.pk,
        branch_id=branch_id,
    )
    if (
        movement_type in StockMovement.OUTGOING_TYPES
        and unit_cost_value is not None
        and original_movement is None
    ):
        raise ValidationError(
            {"unit_cost": "Outgoing movements use the locked weighted-average cost."}
        )

    existing = StockMovement.unscoped.filter(
        created_by=user,
        idempotency_key=key,
    ).first()
    if existing:
        return _movement_replay(
            user=user,
            key=key,
            product=product,
            branch=branch,
            movement_type=movement_type,
            quantity=quantity,
            unit_cost=unit_cost_value,
            selling_price=selling_price_value,
            reference_document=reference_document,
            reason=reason,
            original_movement=original_movement,
        )

    if movement_type in StockMovement.INCOMING_TYPES:
        if unit_cost_value is None:
            raise ValidationError(
                {"unit_cost": "An incoming movement requires a unit cost."}
            )
        actual_unit_cost = unit_cost_value
    else:
        if (
            level.quantity_on_hand < quantity
            and not _business_settings().negative_stock_allowed
        ):
            raise ValidationError(
                {"quantity": "Insufficient stock; negative stock is disabled."}
            )
        actual_unit_cost = (
            original_movement.unit_cost
            if original_movement is not None
            else level.average_cost
        )

    total_cost = (actual_unit_cost * quantity).quantize(CENT, rounding=ROUND_HALF_UP)
    movement = StockMovement(
        branch=branch,
        product=product,
        movement_type=movement_type,
        quantity=quantity,
        unit_cost=actual_unit_cost,
        total_cost=total_cost,
        selling_price=selling_price_value,
        reference_document=(reference_document or "").strip()[:120],
        reason=(reason or "").strip(),
        idempotency_key=key,
        original_movement=original_movement,
        created_by=user,
    )
    movement.full_clean()
    movement._stock_service_authorized = True
    try:
        with transaction.atomic():
            movement.save()
    except IntegrityError:
        replay = _movement_replay(
            user=user,
            key=key,
            product=product,
            branch=branch,
            movement_type=movement_type,
            quantity=quantity,
            unit_cost=actual_unit_cost,
            selling_price=selling_price_value,
            reference_document=reference_document,
            reason=reason,
            original_movement=original_movement,
        )
        if replay is None:
            raise
        return replay
    finally:
        del movement._stock_service_authorized

    signed_quantity = (
        quantity if movement_type in StockMovement.INCOMING_TYPES else -quantity
    )
    signed_value = (
        total_cost if movement_type in StockMovement.INCOMING_TYPES else -total_cost
    )
    new_quantity = level.quantity_on_hand + signed_quantity
    new_value = level.stock_value + signed_value
    if movement_type in StockMovement.INCOMING_TYPES and new_quantity > ZERO_QTY:
        level.average_cost = (new_value / new_quantity).quantize(
            CENT,
            rounding=ROUND_HALF_UP,
        )
    elif new_quantity == ZERO_QTY:
        level.average_cost = ZERO_MONEY
    level.quantity_on_hand = new_quantity
    level.stock_value = new_value
    level._stock_service_authorized = True
    try:
        level.save(
            update_fields=[
                "quantity_on_hand",
                "average_cost",
                "stock_value",
                "updated_at",
            ]
        )
    finally:
        del level._stock_service_authorized
    if post_accounting:
        _post_business_journal(request, movement)
    log_action(
        "Post",
        "StockMovement",
        movement.pk,
        new_values={
            "product_id": product.pk,
            "movement_type": movement_type,
            "quantity": str(quantity),
            "unit_cost": str(actual_unit_cost),
            "total_cost": str(total_cost),
            "stock_quantity": str(level.quantity_on_hand),
            "stock_value": str(level.stock_value),
        },
        branch_id=branch.pk,
    )
    movement._idempotent_replay = False
    return movement


@transaction.atomic
def receive_stock(
    request,
    *,
    product_id,
    branch_id,
    quantity,
    unit_cost,
    movement_type=StockMovement.PURCHASE,
    reference_document="",
    reason="",
    idempotency_key=None,
):
    if movement_type != StockMovement.PURCHASE:
        raise ValidationError(
            {
                "movement_type": "Returns must reference the original movement through return_stock."
            }
        )
    return _create_movement(
        request,
        product_id=product_id,
        branch_id=branch_id,
        movement_type=movement_type,
        quantity=quantity,
        unit_cost=unit_cost,
        reference_document=reference_document,
        reason=reason,
        idempotency_key=idempotency_key,
    )


@transaction.atomic
def issue_stock(
    request,
    *,
    product_id,
    branch_id,
    quantity,
    movement_type=StockMovement.SALE,
    selling_price=None,
    reference_document="",
    reason="",
    idempotency_key=None,
):
    if movement_type != StockMovement.SALE:
        raise ValidationError(
            {
                "movement_type": "Returns must reference the original movement through return_stock."
            }
        )
    return _create_movement(
        request,
        product_id=product_id,
        branch_id=branch_id,
        movement_type=movement_type,
        quantity=quantity,
        selling_price=selling_price,
        reference_document=reference_document,
        reason=reason,
        idempotency_key=idempotency_key,
    )


@transaction.atomic
def return_stock(
    request,
    *,
    original_movement_id,
    quantity,
    idempotency_key=None,
    reference_document="",
    reason="",
):
    original = (
        StockMovement.unscoped.select_for_update()
        .filter(pk=original_movement_id)
        .first()
    )
    if original is None:
        raise ValidationError(
            {"original_movement": "The original stock movement was not found."}
        )
    _ensure_branch_access(request, original.branch_id)
    if original.movement_type == StockMovement.SALE:
        return_type = StockMovement.SALES_RETURN
    elif original.movement_type == StockMovement.PURCHASE:
        return_type = StockMovement.PURCHASE_RETURN
    else:
        raise ValidationError(
            {"original_movement": "Only a purchase or sale can be returned."}
        )
    quantity_value = _decimal(quantity, "quantity", positive=True)
    prior_returns = original.returns.aggregate(total=Sum("quantity"))["total"]
    if (prior_returns or ZERO_QTY) + quantity_value > original.quantity:
        raise ValidationError(
            {"quantity": "The return exceeds the original movement quantity."}
        )
    return _create_movement(
        request,
        product_id=original.product_id,
        branch_id=original.branch_id,
        movement_type=return_type,
        quantity=quantity_value,
        unit_cost=original.unit_cost,
        reference_document=reference_document,
        reason=reason,
        idempotency_key=idempotency_key,
        original_movement=original,
        post_accounting=False,
    )


def _change_value(request, change):
    if change.movement_type in {StockMovement.OPENING, StockMovement.ADJUSTMENT_IN}:
        if change.unit_cost is None:
            raise ValidationError(
                {"unit_cost": "An incoming stock change requires a unit cost."}
            )
        return (change.quantity * change.unit_cost).quantize(CENT)
    level = StockLevel.unscoped.filter(
        branch_id=change.branch_id,
        product_id=change.product_id,
    ).first()
    cost = level.average_cost if level else ZERO_MONEY
    return (change.quantity * cost).quantize(CENT)


@transaction.atomic
def submit_stock_change(
    request,
    *,
    branch_id,
    product_id,
    movement_type,
    quantity,
    reason,
    unit_cost=None,
    reference_document="",
    idempotency_key=None,
):
    user = _user(request)
    branch, product, level = _locked_stock(
        request,
        product_id=product_id,
        branch_id=branch_id,
    )
    del level
    if movement_type not in {
        StockMovement.OPENING,
        StockMovement.ADJUSTMENT_IN,
        StockMovement.ADJUSTMENT_OUT,
        StockMovement.DAMAGE,
    }:
        raise ValidationError(
            {"movement_type": "Select an opening, adjustment, or damage type."}
        )
    quantity_value = _decimal(quantity, "quantity", positive=True)
    unit_cost_value = (
        _decimal(unit_cost, "unit_cost") if unit_cost is not None else None
    )
    if (
        movement_type in {StockMovement.OPENING, StockMovement.ADJUSTMENT_IN}
        and unit_cost_value is None
    ):
        raise ValidationError(
            {"unit_cost": "An incoming stock change requires a unit cost."}
        )
    if not (reason or "").strip():
        raise ValidationError({"reason": "A reason is required."})
    key = _request_key(idempotency_key)
    replay = StockChangeRequest.objects.filter(
        created_by=user,
        idempotency_key=key,
    ).first()
    if replay:
        if (
            replay.branch_id != branch.pk
            or replay.product_id != product.pk
            or replay.movement_type != movement_type
            or replay.quantity != quantity_value
            or replay.unit_cost != unit_cost_value
            or replay.reference_document != (reference_document or "").strip()[:120]
            or replay.reason != reason.strip()
        ):
            raise ValidationError(
                {"idempotency_key": "This key was already used for another request."}
            )
        replay._idempotent_replay = True
        return replay
    change = StockChangeRequest.objects.create(
        branch=branch,
        product=product,
        movement_type=movement_type,
        quantity=quantity_value,
        unit_cost=unit_cost_value,
        reference_document=(reference_document or "").strip()[:120],
        reason=reason.strip(),
        idempotency_key=key,
        created_by=user,
    )
    log_action(
        "Create",
        "StockChangeRequest",
        change.pk,
        new_values={
            "status": change.status,
            "movement_type": movement_type,
            "quantity": str(quantity_value),
        },
        branch_id=branch.pk,
    )
    approval_limit = _business_settings().stock_approval_limit
    if _change_value(request, change) > approval_limit:
        change.status = StockChangeRequest.STATUS_PENDING
        change.save(update_fields=["status", "updated_at"])
        log_action(
            "SubmitForApproval",
            "StockChangeRequest",
            change.pk,
            new_values={"status": change.status, "movement_type": movement_type},
            branch_id=branch.pk,
        )
        change._idempotent_replay = False
        return change
    change.approved_by = user
    change.status = StockChangeRequest.STATUS_POSTED
    change.save(update_fields=["approved_by", "status", "updated_at"])
    change.movement = _post_change(request, change)
    change.save(update_fields=["movement", "updated_at"])
    change._idempotent_replay = False
    return change


def _post_change(request, change):
    movement = _create_movement(
        request,
        product_id=change.product_id,
        branch_id=change.branch_id,
        movement_type=change.movement_type,
        quantity=change.quantity,
        unit_cost=(
            change.unit_cost
            if change.movement_type
            in {
                StockMovement.OPENING,
                StockMovement.ADJUSTMENT_IN,
            }
            else None
        ),
        reference_document=change.reference_document,
        reason=change.reason,
        idempotency_key=change.idempotency_key,
    )
    log_action(
        "Approve",
        "StockChangeRequest",
        change.pk,
        new_values={
            "status": StockChangeRequest.STATUS_POSTED,
            "movement_id": movement.pk,
        },
        branch_id=change.branch_id,
    )
    return movement


@transaction.atomic
def approve_stock_change(request, *, change_id):
    user = _user(request)
    change = StockChangeRequest.objects.select_for_update().filter(pk=change_id).first()
    if change is None:
        raise StockChangeRequest.DoesNotExist
    _ensure_branch_access(request, change.branch_id)
    if change.status != StockChangeRequest.STATUS_PENDING:
        raise ValidationError("This stock change is not awaiting approval.")
    if change.created_by_id == user.pk:
        raise ValidationError("The maker cannot approve their own stock change.")
    change.approved_by = user
    change.status = StockChangeRequest.STATUS_POSTED
    change.save(update_fields=["approved_by", "status", "updated_at"])
    change.movement = _post_change(request, change)
    change.save(update_fields=["movement", "updated_at"])
    return change


@transaction.atomic
def reject_stock_change(request, *, change_id, reason):
    user = _user(request)
    change = StockChangeRequest.objects.select_for_update().filter(pk=change_id).first()
    if change is None:
        raise StockChangeRequest.DoesNotExist
    _ensure_branch_access(request, change.branch_id)
    if change.status != StockChangeRequest.STATUS_PENDING:
        raise ValidationError("This stock change is not awaiting approval.")
    if change.created_by_id == user.pk:
        raise ValidationError("The maker cannot reject their own stock change.")
    if not reason.strip():
        raise ValidationError({"reason": "A rejection reason is required."})
    change.status = StockChangeRequest.STATUS_REJECTED
    change.reason = f"{change.reason}\nRejection: {reason.strip()}"
    change.save(update_fields=["status", "reason", "updated_at"])
    log_action(
        "Reject",
        "StockChangeRequest",
        change.pk,
        new_values={"status": change.status, "reason": reason.strip()},
        branch_id=change.branch_id,
    )
    return change


@transaction.atomic
def post_approved_import_opening_stock(
    request,
    *,
    product_id,
    branch_id,
    quantity,
    unit_cost,
    maker_id,
    reference_document,
    reason,
    idempotency_key,
):
    user = _user(request)
    if maker_id == user.pk:
        raise ValidationError(
            "The maker cannot approve their own opening-stock import."
        )
    if not reason.strip():
        raise ValidationError({"reason": "A reason is required."})
    return _create_movement(
        request,
        product_id=product_id,
        branch_id=branch_id,
        movement_type=StockMovement.OPENING,
        quantity=quantity,
        unit_cost=unit_cost,
        reference_document=reference_document,
        reason=reason,
        idempotency_key=idempotency_key,
    )


def _stock_values_from_movements(movements):
    quantity = ZERO_QTY
    value = ZERO_MONEY
    average_cost = ZERO_MONEY
    for movement in movements.order_by("created_at", "pk").only(
        "movement_type",
        "quantity",
        "total_cost",
    ):
        incoming = movement.movement_type in StockMovement.INCOMING_TYPES
        quantity += movement.quantity if incoming else -movement.quantity
        value += movement.total_cost if incoming else -movement.total_cost
        if incoming and quantity > ZERO_QTY:
            average_cost = (value / quantity).quantize(
                CENT,
                rounding=ROUND_HALF_UP,
            )
        elif quantity == ZERO_QTY:
            average_cost = ZERO_MONEY
    return quantity, average_cost, value


def reconcile_stock_levels(*, branch_ids=None):
    levels = StockLevel.unscoped.select_related("product", "branch").all()
    movements = StockMovement.unscoped.all()
    if branch_ids is not None:
        levels = levels.filter(branch_id__in=branch_ids)
        movements = movements.filter(branch_id__in=branch_ids)
    differences = []
    seen = set()
    for level in levels:
        quantity, average_cost, value = _stock_values_from_movements(
            movements.filter(
                branch_id=level.branch_id,
                product_id=level.product_id,
            )
        )
        seen.add((level.branch_id, level.product_id))
        if (
            quantity != level.quantity_on_hand
            or average_cost != level.average_cost
            or value != level.stock_value
        ):
            differences.append(
                {
                    "branch": level.branch.code,
                    "product": level.product.code,
                    "level_quantity": level.quantity_on_hand,
                    "movement_quantity": quantity,
                    "level_average_cost": level.average_cost,
                    "movement_average_cost": average_cost,
                    "level_value": level.stock_value,
                    "movement_value": value,
                }
            )
    movement_pairs = movements.values_list("branch_id", "product_id").distinct()
    for branch_id, product_id in movement_pairs:
        if (branch_id, product_id) not in seen:
            quantity, average_cost, value = _stock_values_from_movements(
                movements.filter(
                    branch_id=branch_id,
                    product_id=product_id,
                )
            )
            differences.append(
                {
                    "branch": branch_id,
                    "product": product_id,
                    "level_quantity": ZERO_QTY,
                    "movement_quantity": quantity,
                    "level_average_cost": ZERO_MONEY,
                    "movement_average_cost": average_cost,
                    "level_value": ZERO_MONEY,
                    "movement_value": value,
                    "missing_level": True,
                }
            )
    return differences
