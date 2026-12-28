"""Allow no-refund-due Sale corrections on mixed-funded vehicles without locking fund availability."""

from importlib import import_module

from django.db import migrations


UNCONDITIONAL_SALE_CORRECTION_GUARD = (
    "        IF running>0 AND EXISTS (SELECT 1 FROM vehicles_vehiclesalecorrection x WHERE x.sale_id=item.sale_id AND x.created_at>item.first_recovery)\n"
    "           AND NOT EXISTS (SELECT 1 FROM investment_vehicleprincipalrefundreview v\n"
    "             JOIN vehicles_vehiclesalecorrection c ON c.id=v.sale_correction_id\n"
    "             WHERE c.sale_id=item.sale_id AND v.tenant_id=company_uuid\n"
    "               AND c.version=(SELECT MAX(version) FROM vehicles_vehiclesalecorrection WHERE sale_id=item.sale_id))\n"
    "           AND NOT EXISTS (SELECT 1 FROM investment_vehiclecapitalrecoveryreview v\n"
    "             JOIN investment_vehiclecapitalrecovery r ON r.id=v.recovery_id\n"
    "             WHERE r.sale_id=item.sale_id AND v.tenant_id=company_uuid\n"
    "               AND NOT EXISTS (SELECT 1 FROM investment_vehiclecapitalrecoveryreversal rr WHERE rr.recovery_id=r.id)\n"
    "               AND v.sale_correction_version=(SELECT COALESCE(MAX(version),0) FROM vehicles_vehiclesalecorrection WHERE sale_id=item.sale_id))\n"
    "           THEN RETURN NULL; END IF;\n"
)


def _build_forward_sql():
    m0071 = import_module("apps.investment.migrations.0071_phase_c_investor_flexibility")
    sql = m0071._build_avail_sql()
    assert sql.count(UNCONDITIONAL_SALE_CORRECTION_GUARD) == 1, (
        "Expected 1 match for unconditional mixed-funded Sale correction guard in 0071 avail_sql."
    )
    return sql.replace(UNCONDITIONAL_SALE_CORRECTION_GUARD, "", 1)


def _build_reverse_sql():
    m0071 = import_module("apps.investment.migrations.0071_phase_c_investor_flexibility")
    return m0071._build_avail_sql()


def install_sql(apps, schema_editor):
    schema_editor.execute(_build_forward_sql(), params=None)


def restore_sql(apps, schema_editor):
    schema_editor.execute(_build_reverse_sql(), params=None)


class Migration(migrations.Migration):
    atomic = True

    dependencies = [
        ("investment", "0073_auto_capital_recovery_principal_first_sql"),
    ]

    operations = [
        migrations.RunPython(install_sql, restore_sql),
    ]
