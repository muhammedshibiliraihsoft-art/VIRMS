"""Restore Investor-Principal-first ordering and allow partial mixed-funded capital recovery in SQL."""

from importlib import import_module

from django.db import migrations


def _build_forward_sql():
    m0070 = import_module("apps.investment.migrations.0070_phase_b_sold_expense_parity")
    sql = m0070._build_cap_assert_sql()

    order_old = "OR (recovered_investor > 0 AND funded_company > 0 AND recovered_company < funded_company)"
    order_new = "OR (recovered_company > 0 AND funded_investor > 0 AND recovered_investor < funded_investor)"
    assert sql.count(order_old) == 1, f"Expected 1 match for ordering guard: {order_old!r}"
    sql = sql.replace(order_old, order_new, 1)

    full_collection_old = "\n       OR (funded_investor > 0 AND funded_company > 0 AND net_received < current_price)"
    assert sql.count(full_collection_old) == 1, f"Expected 1 match for full-collection guard: {full_collection_old!r}"
    sql = sql.replace(full_collection_old, "", 1)

    return sql


def _build_reverse_sql():
    m0070 = import_module("apps.investment.migrations.0070_phase_b_sold_expense_parity")
    return m0070._build_cap_assert_sql()


def install_sql(apps, schema_editor):
    schema_editor.execute(_build_forward_sql(), params=None)


def restore_sql(apps, schema_editor):
    schema_editor.execute(_build_reverse_sql(), params=None)


class Migration(migrations.Migration):
    dependencies = [
        ("investment", "0072_loss_settlement_effective_offsetable_parity"),
    ]

    operations = [
        migrations.RunPython(install_sql, restore_sql),
    ]
