"""Allow negative Investor Available Fund for Vehicle Purchases & Expenses."""

from importlib import import_module

from django.db import migrations


def _build_avail_sql():
    m0066 = import_module("apps.investment.migrations.0066_expense_and_recovery_reversal_sql_parity")
    full_0066 = m0066._build_sql()
    avail_sql = full_0066[
        full_0066.index("CREATE OR REPLACE FUNCTION investment_credit_available(credit_uuid uuid)") : full_0066.index(
            "CREATE OR REPLACE FUNCTION capital_recovery_assert_complete()"
        )
    ]

    replacements = [
        (
            "    SELECT COALESCE(SUM(investment_credit_gross_available(c.id)),0),\n"
            "           COALESCE(SUM(investment_credit_gross_available(c.id)) FILTER (WHERE (COALESCE((SELECT a.new_effective_at FROM investment_investorfundcreditamendment a WHERE a.credit_id=c.id ORDER BY a.version DESC,a.id DESC LIMIT 1),c.effective_at),c.id)<(target_effective,credit_uuid)),0)\n"
            "      INTO total_gross, prior_gross FROM investment_investorfundcredit c\n"
            "     WHERE c.tenant_id=company_uuid AND NOT EXISTS (SELECT 1 FROM investment_investorfundcreditreversal r WHERE r.credit_id=c.id) AND COALESCE((SELECT x.to_investor_id FROM investment_investorfundcreditcorrection x\n"
            "         WHERE x.credit_id=c.id ORDER BY x.version DESC,x.id DESC LIMIT 1),c.investor_id)=investor_uuid;\n"
            "    IF EXISTS (SELECT 1 FROM investment_investorfundcredit c WHERE c.tenant_id=company_uuid\n"
            "       AND COALESCE((SELECT x.to_investor_id FROM investment_investorfundcreditcorrection x\n"
            "           WHERE x.credit_id=c.id ORDER BY x.version DESC,x.id DESC LIMIT 1),c.investor_id)=investor_uuid\n"
            "       AND NOT EXISTS (SELECT 1 FROM investment_investorfundcreditreversal r WHERE r.credit_id=c.id) AND investment_credit_gross_available(c.id)<0) THEN RETURN NULL; END IF;",
            "    SELECT COALESCE(SUM(GREATEST(investment_credit_gross_available(c.id), 0)), 0),\n"
            "           COALESCE(SUM(GREATEST(investment_credit_gross_available(c.id), 0)) FILTER (WHERE (COALESCE((SELECT a.new_effective_at FROM investment_investorfundcreditamendment a WHERE a.credit_id=c.id ORDER BY a.version DESC,a.id DESC LIMIT 1),c.effective_at),c.id)<(target_effective,credit_uuid)), 0)\n"
            "      INTO total_gross, prior_gross FROM investment_investorfundcredit c\n"
            "     WHERE c.tenant_id=company_uuid AND NOT EXISTS (SELECT 1 FROM investment_investorfundcreditreversal r WHERE r.credit_id=c.id) AND COALESCE((SELECT x.to_investor_id FROM investment_investorfundcreditcorrection x\n"
            "         WHERE x.credit_id=c.id ORDER BY x.version DESC,x.id DESC LIMIT 1),c.investor_id)=investor_uuid;",
        ),
        (
            "    held_reserve := LEAST(principal_due,total_gross);\n"
            "    RETURN target_gross - LEAST(target_gross,GREATEST(held_reserve-prior_gross,0));",
            "    IF target_gross <= 0 THEN\n"
            "        RETURN target_gross;\n"
            "    END IF;\n"
            "    held_reserve := LEAST(principal_due, total_gross);\n"
            "    RETURN target_gross - LEAST(target_gross, GREATEST(held_reserve - prior_gross, 0));",
        ),
    ]
    for old, new in replacements:
        assert avail_sql.count(old) == 1, f"Expected 1 match in avail_sql for: {old!r}"
        avail_sql = avail_sql.replace(old, new, 1)
    return avail_sql


def _build_cap_assert_sql():
    m0066 = import_module("apps.investment.migrations.0066_expense_and_recovery_reversal_sql_parity")
    full_0066 = m0066._build_sql()
    cap_sql = full_0066[
        full_0066.index("CREATE OR REPLACE FUNCTION capital_recovery_assert_complete()") : full_0066.index(
            "CREATE OR REPLACE FUNCTION investment_profit_period_source_version(reconciliation_id uuid)"
        )
    ]
    old = "OR (recovered_company > 0 AND funded_investor > 0 AND recovered_investor < funded_investor)"
    new = "OR (recovered_investor > 0 AND funded_company > 0 AND recovered_company < funded_company)"
    assert cap_sql.count(old) == 1, "Expected 1 match in cap_sql"
    return cap_sql.replace(old, new, 1)


def _build_adj_guard_sql():
    m0024 = import_module("apps.vehicles.migrations.0024_vehicle_expense_edit_reversal_triggers")
    full_0024 = m0024.FORWARD_SQL
    adj_sql = full_0024[
        full_0024.index("CREATE OR REPLACE FUNCTION investor_fund_use_adjustment_current_owner_guard()") : full_0024.index(
            "CREATE OR REPLACE FUNCTION investor_fund_use_adjustment_assert_complete()"
        )
    ]
    old = (
        "    IF NEW.amount_delta > 0 THEN\n"
        "        IF investment_credit_available(NEW.credit_id) IS NULL OR NEW.amount_delta > investment_credit_available(NEW.credit_id) THEN\n"
        "            RAISE EXCEPTION 'Fund-use increase exceeds currently available Investor Fund'\n"
        "                USING ERRCODE = '23514';\n"
        "        END IF;\n"
        "    END IF;"
    )
    new = (
        "    IF NEW.amount_delta > 0 THEN\n"
        "        IF investment_credit_available(NEW.credit_id) IS NULL THEN\n"
        "            RAISE EXCEPTION 'Fund-use increase requires resolved Investor Fund review'\n"
        "                USING ERRCODE = '23514';\n"
        "        END IF;\n"
        "    END IF;"
    )
    assert adj_sql.count(old) == 1, "Expected 1 match in adj_sql"
    return adj_sql.replace(old, new, 1)


LOT_GUARD_SQL = r"""
CREATE OR REPLACE FUNCTION investment_recovery_lot_allocation_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE company_uuid uuid; owner_uuid uuid; available numeric;
BEGIN
    SELECT c.tenant_id, COALESCE((SELECT x.to_investor_id FROM investment_investorfundcreditcorrection x
           WHERE x.credit_id=c.id ORDER BY x.version DESC,x.id DESC LIMIT 1),c.investor_id)
      INTO company_uuid,owner_uuid FROM investment_investorfundcredit c WHERE c.id=NEW.credit_id;
    IF company_uuid IS NULL OR company_uuid IS DISTINCT FROM NEW.tenant_id THEN
        RAISE EXCEPTION 'Fund allocation Company mismatch' USING ERRCODE='23514';
    END IF;
    PERFORM 1 FROM tenants_tenant WHERE id=company_uuid FOR UPDATE;
    PERFORM 1 FROM investment_investorfundcredit WHERE id=NEW.credit_id FOR UPDATE;
    IF TG_TABLE_NAME = 'investment_investorprincipalreturnallocation' THEN
        available := investment_credit_available(NEW.credit_id);
        IF available IS NULL OR available <= 0 OR NEW.amount > available THEN
            RAISE EXCEPTION 'Fund allocation exceeds available Fund or requires recovery review' USING ERRCODE='23514';
        END IF;
    ELSIF EXISTS (SELECT 1 FROM investment_vehiclecapitalrecovery r WHERE r.tenant_id=company_uuid AND r.investor_id=owner_uuid
                  AND NOT EXISTS (SELECT 1 FROM investment_vehiclecapitalrecoveryreversal rr WHERE rr.recovery_id=r.id))
       OR EXISTS (SELECT 1 FROM investment_vehiclecapitalrecoverycreditallocation x
                  JOIN investment_vehiclecapitalrecovery r ON r.id=x.recovery_id
                  WHERE x.credit_id=NEW.credit_id
                    AND NOT EXISTS (SELECT 1 FROM investment_vehiclecapitalrecoveryreversal rr WHERE rr.recovery_id=r.id)) THEN
        available := investment_credit_available(NEW.credit_id);
        IF available IS NULL THEN
            RAISE EXCEPTION 'Fund allocation exceeds available Fund or requires recovery review' USING ERRCODE='23514';
        END IF;
    END IF;
    RETURN NEW;
END; $$;
"""


REVERSE_LOT_GUARD_SQL = r"""
CREATE OR REPLACE FUNCTION investment_recovery_lot_allocation_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE company_uuid uuid; owner_uuid uuid; available numeric;
BEGIN
    SELECT c.tenant_id, COALESCE((SELECT x.to_investor_id FROM investment_investorfundcreditcorrection x
           WHERE x.credit_id=c.id ORDER BY x.version DESC,x.id DESC LIMIT 1),c.investor_id)
      INTO company_uuid,owner_uuid FROM investment_investorfundcredit c WHERE c.id=NEW.credit_id;
    IF company_uuid IS NULL OR company_uuid IS DISTINCT FROM NEW.tenant_id THEN
        RAISE EXCEPTION 'Fund allocation Company mismatch' USING ERRCODE='23514';
    END IF;
    PERFORM 1 FROM tenants_tenant WHERE id=company_uuid FOR UPDATE;
    PERFORM 1 FROM investment_investorfundcredit WHERE id=NEW.credit_id FOR UPDATE;
    IF EXISTS (SELECT 1 FROM investment_vehiclecapitalrecovery r WHERE r.tenant_id=company_uuid AND r.investor_id=owner_uuid)
       OR EXISTS (SELECT 1 FROM investment_vehiclecapitalrecoverycreditallocation x WHERE x.credit_id=NEW.credit_id) THEN
        available := investment_credit_available(NEW.credit_id);
        IF available IS NULL OR NEW.amount > available THEN
            RAISE EXCEPTION 'Fund allocation exceeds available Fund or requires recovery review' USING ERRCODE='23514';
        END IF;
    END IF;
    RETURN NEW;
END; $$;
"""


def install_sql(apps, schema_editor):
    sql = "\n".join([_build_avail_sql(), _build_cap_assert_sql(), LOT_GUARD_SQL, _build_adj_guard_sql()])
    schema_editor.execute(sql, params=None)


def restore_sql(apps, schema_editor):
    m0066 = import_module("apps.investment.migrations.0066_expense_and_recovery_reversal_sql_parity")
    m0024 = import_module("apps.vehicles.migrations.0024_vehicle_expense_edit_reversal_triggers")
    full_0066 = m0066._build_sql()
    avail_0066 = full_0066[
        full_0066.index("CREATE OR REPLACE FUNCTION investment_credit_available(credit_uuid uuid)") : full_0066.index(
            "CREATE OR REPLACE FUNCTION capital_recovery_assert_complete()"
        )
    ]
    cap_0066 = full_0066[
        full_0066.index("CREATE OR REPLACE FUNCTION capital_recovery_assert_complete()") : full_0066.index(
            "CREATE OR REPLACE FUNCTION investment_profit_period_source_version(reconciliation_id uuid)"
        )
    ]
    full_0024 = m0024.FORWARD_SQL
    adj_0024 = full_0024[
        full_0024.index("CREATE OR REPLACE FUNCTION investor_fund_use_adjustment_current_owner_guard()") : full_0024.index(
            "CREATE OR REPLACE FUNCTION investor_fund_use_adjustment_assert_complete()"
        )
    ]
    schema_editor.execute("\n".join([avail_0066, cap_0066, REVERSE_LOT_GUARD_SQL, adj_0024]), params=None)


class Migration(migrations.Migration):
    dependencies = [
        ("investment", "0066_expense_and_recovery_reversal_sql_parity"),
        ("vehicles", "0024_vehicle_expense_edit_reversal_triggers"),
    ]

    operations = [
        migrations.RunPython(install_sql, restore_sql),
    ]
