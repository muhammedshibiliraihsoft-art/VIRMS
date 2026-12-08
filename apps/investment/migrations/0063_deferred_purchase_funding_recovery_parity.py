"""Allow deferred seller-payable funding allocations after partial recovery in SQL checks."""

from importlib import import_module

from django.db import migrations


PREVIOUS_0061 = import_module("apps.investment.migrations.0061_part2_settlement_caps_and_sql_parity").FORWARD_SQL
PREVIOUS_0033 = import_module("apps.investment.migrations.0033_capital_recovery_review").FORWARD

CREDIT_AVAIL_OLD = PREVIOUS_0061[
    PREVIOUS_0061.index("CREATE OR REPLACE FUNCTION investment_credit_available(credit_uuid uuid)") : PREVIOUS_0061.index(
        "CREATE OR REPLACE FUNCTION investor_exit_profit_payment_guard()"
    )
]
CREDIT_CHECK_OLD = (
    "IF EXISTS (SELECT 1 FROM vehicles_vehiclepurchasecorrection x "
    "WHERE x.purchase_id=purchase_uuid AND x.created_at>item.first_recovery)"
)
CREDIT_CHECK_NEW = (
    "IF EXISTS (SELECT 1 FROM vehicles_vehiclepurchasecorrection x "
    "WHERE x.purchase_id=purchase_uuid AND x.created_at>item.first_recovery AND NOT x.is_deferred_funding)"
)
assert CREDIT_CHECK_OLD in CREDIT_AVAIL_OLD

REVIEW_GUARD_OLD = PREVIOUS_0033[
    PREVIOUS_0033.index("CREATE FUNCTION capital_recovery_review_guard()") : PREVIOUS_0033.index(
        "CREATE TRIGGER capital_recovery_review_scope"
    )
]
REVIEW_CHECK_OLD = (
    "OR EXISTS (SELECT 1 FROM vehicles_vehiclepurchasecorrection "
    "WHERE purchase_id=result.purchase_id AND created_at>first_recovery)"
)
REVIEW_CHECK_NEW = (
    "OR EXISTS (SELECT 1 FROM vehicles_vehiclepurchasecorrection "
    "WHERE purchase_id=result.purchase_id AND created_at>first_recovery AND NOT is_deferred_funding)"
)
assert REVIEW_CHECK_OLD in REVIEW_GUARD_OLD

FORWARD_SQL = (
    CREDIT_AVAIL_OLD.replace(CREDIT_CHECK_OLD, CREDIT_CHECK_NEW, 1)
    + "\n"
    + REVIEW_GUARD_OLD.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1).replace(
        REVIEW_CHECK_OLD, REVIEW_CHECK_NEW, 1
    )
)
REVERSE_SQL = CREDIT_AVAIL_OLD + "\n" + REVIEW_GUARD_OLD.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)


class Migration(migrations.Migration):
    dependencies = [
        ("investment", "0062_fund_credit_edit_and_reversal"),
        ("vehicles", "0022_deferred_funding_flag"),
    ]

    operations = [
        migrations.RunSQL(FORWARD_SQL, REVERSE_SQL),
    ]
