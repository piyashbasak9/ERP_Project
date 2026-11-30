from django.db import migrations


def seed_stock_accounts(apps, schema_editor):
    Account = apps.get_model("accounting", "Account")
    Ledger = apps.get_model("accounting", "Ledger")
    Mapping = apps.get_model("accounting", "SystemAccountMapping")
    business = Ledger.objects.get(code="business")
    accounts = (
        (
            "BUS-STOCK-GAIN",
            "Stock Adjustment Gain",
            "income",
            "credit",
            "stock_adjustment_gain",
        ),
        (
            "BUS-STOCK-LOSS",
            "Stock Adjustment Loss",
            "expense",
            "debit",
            "stock_adjustment_loss",
        ),
        (
            "BUS-STOCK-DAMAGE",
            "Stock Damage Loss",
            "expense",
            "debit",
            "stock_damage_loss",
        ),
    )
    for code, name, account_type, normal_balance, key in accounts:
        account, _ = Account.objects.get_or_create(
            ledger=business,
            code=code,
            defaults={
                "name": name,
                "account_type": account_type,
                "normal_balance": normal_balance,
                "allows_direct_posting": True,
                "is_system": True,
                "is_active": True,
            },
        )
        Mapping.objects.get_or_create(
            ledger=business,
            key=key,
            defaults={"account": account},
        )


def remove_stock_accounts(apps, schema_editor):
    Movement = apps.get_model("business", "StockMovement")
    JournalEntry = apps.get_model("accounting", "JournalEntry")
    if (
        Movement.objects.exists()
        or JournalEntry.objects.filter(source_type="business_stock_movement").exists()
    ):
        raise RuntimeError(
            "Cannot remove Business stock accounts after stock has been posted."
        )
    Account = apps.get_model("accounting", "Account")
    Mapping = apps.get_model("accounting", "SystemAccountMapping")
    keys = ("stock_adjustment_gain", "stock_adjustment_loss", "stock_damage_loss")
    codes = ("BUS-STOCK-GAIN", "BUS-STOCK-LOSS", "BUS-STOCK-DAMAGE")
    Mapping.objects.filter(ledger_id="business", key__in=keys).delete()
    Account.objects.filter(ledger_id="business", code__in=codes).delete()


FORWARD_SQL = """
CREATE OR REPLACE FUNCTION prevent_business_stock_movement_mutation()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = pg_catalog, public
AS $$
BEGIN
    RAISE EXCEPTION 'Business stock movements are append-only';
END;
$$;
CREATE TRIGGER business_stock_movement_immutable
BEFORE UPDATE OR DELETE ON business_stock_movements
FOR EACH ROW EXECUTE FUNCTION prevent_business_stock_movement_mutation();
"""

REVERSE_SQL = """
DROP TRIGGER IF EXISTS business_stock_movement_immutable
    ON business_stock_movements;
DROP FUNCTION IF EXISTS prevent_business_stock_movement_mutation();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("accounting", "0010_alter_systemaccountmapping_key"),
        ("business", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(seed_stock_accounts, remove_stock_accounts),
        migrations.RunSQL(FORWARD_SQL, REVERSE_SQL),
    ]
