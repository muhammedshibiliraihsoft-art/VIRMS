"""Update Investment SQL guards and views for Vehicle Expense & Capital Recovery reversals."""

from importlib import import_module

from django.db import migrations


def _build_sql():
    m0060 = import_module("apps.investment.migrations.0060_part2_sql_trigger_parity").FORWARD_SQL
    m0061 = import_module("apps.investment.migrations.0061_part2_settlement_caps_and_sql_parity").FORWARD_SQL
    m0062 = import_module("apps.investment.migrations.0062_fund_credit_edit_and_reversal")
    m0033 = import_module("apps.investment.migrations.0033_capital_recovery_review").FORWARD
    m0032 = import_module("apps.investment.migrations.0032_profit_payment_recovery_guard").FORWARD

    # 1. investment_credit_gross_available from 0062 + exclude reversed recoveries
    gross_sql = m0062.GROSS_AVAILABLE_SQL
    old_gross_rec = "+ COALESCE((SELECT SUM(x.amount) FROM investment_vehiclecapitalrecoverycreditallocation x WHERE x.credit_id=c.id AND x.tenant_id=c.tenant_id),0)"
    new_gross_rec = (
        "+ COALESCE((SELECT SUM(x.amount) FROM investment_vehiclecapitalrecoverycreditallocation x "
        "JOIN investment_vehiclecapitalrecovery r ON r.id=x.recovery_id "
        "WHERE x.credit_id=c.id AND x.tenant_id=c.tenant_id "
        "AND NOT EXISTS (SELECT 1 FROM investment_vehiclecapitalrecoveryreversal rr WHERE rr.recovery_id=r.id)),0)"
    )
    assert gross_sql.count(old_gross_rec) == 1
    gross_sql = gross_sql.replace(old_gross_rec, new_gross_rec, 1)

    # 2. investment_credit_available: merge 0062 + 0063 + recovery/expense reversal parity
    avail_sql = m0062._build_patched_0061_sql()
    avail_sql = avail_sql[
        avail_sql.index("CREATE OR REPLACE FUNCTION investment_credit_available(credit_uuid uuid)") : avail_sql.index(
            "CREATE OR REPLACE FUNCTION investor_exit_profit_payment_guard()"
        )
    ]
    avail_replacements = [
        # 0063 deferred purchase funding parity
        (
            "IF EXISTS (SELECT 1 FROM vehicles_vehiclepurchasecorrection x WHERE x.purchase_id=purchase_uuid AND x.created_at>item.first_recovery)",
            "IF EXISTS (SELECT 1 FROM vehicles_vehiclepurchasecorrection x WHERE x.purchase_id=purchase_uuid AND x.created_at>item.first_recovery AND NOT x.is_deferred_funding)",
        ),
        # Skip reversed recoveries in quick exit check
        (
            "IF NOT EXISTS (SELECT 1 FROM investment_vehiclecapitalrecovery r\n                   WHERE r.tenant_id=company_uuid AND r.investor_id=investor_uuid)\n       AND NOT EXISTS (SELECT 1 FROM investment_vehiclecapitalrecoverycreditallocation a\n                       WHERE a.tenant_id=company_uuid AND a.credit_id=credit_uuid) THEN",
            "IF NOT EXISTS (SELECT 1 FROM investment_vehiclecapitalrecovery r\n                   WHERE r.tenant_id=company_uuid AND r.investor_id=investor_uuid\n                     AND NOT EXISTS (SELECT 1 FROM investment_vehiclecapitalrecoveryreversal rr WHERE rr.recovery_id=r.id))\n       AND NOT EXISTS (SELECT 1 FROM investment_vehiclecapitalrecoverycreditallocation a\n                       JOIN investment_vehiclecapitalrecovery r ON r.id=a.recovery_id\n                       WHERE a.tenant_id=company_uuid AND a.credit_id=credit_uuid\n                         AND NOT EXISTS (SELECT 1 FROM investment_vehiclecapitalrecoveryreversal rr WHERE rr.recovery_id=r.id)) THEN",
        ),
        # Skip reversed recoveries in credit-owner mismatch check
        (
            "WHERE a.tenant_id=company_uuid AND (r.investor_id=investor_uuid OR",
            "WHERE a.tenant_id=company_uuid AND NOT EXISTS (SELECT 1 FROM investment_vehiclecapitalrecoveryreversal rr WHERE rr.recovery_id=r.id) AND (r.investor_id=investor_uuid OR",
        ),
        # Skip reversed recoveries in recovery aggregation loop
        (
            "FROM investment_vehiclecapitalrecovery r JOIN vehicles_vehiclesale s ON s.id=r.sale_id\n                 WHERE r.tenant_id=company_uuid AND r.investor_id=investor_uuid\n                 GROUP BY r.sale_id,s.vehicle_id LOOP",
            "FROM investment_vehiclecapitalrecovery r JOIN vehicles_vehiclesale s ON s.id=r.sale_id\n                 WHERE r.tenant_id=company_uuid AND r.investor_id=investor_uuid\n                   AND NOT EXISTS (SELECT 1 FROM investment_vehiclecapitalrecoveryreversal rr WHERE rr.recovery_id=r.id)\n                 GROUP BY r.sale_id,s.vehicle_id LOOP",
        ),
        # Skip reversed or post-recovery-reconciled vehicle expenses in freshness check & running sum
        (
            "OR EXISTS (SELECT 1 FROM vehicles_vehicleexpense e WHERE e.tenant_id=company_uuid AND e.vehicle_id=item.vehicle_id\n                      AND (e.created_at>item.first_recovery OR EXISTS (SELECT 1 FROM vehicles_vehicleexpensecorrection x\n                                WHERE x.expense_id=e.id AND x.created_at>item.first_recovery))) THEN RETURN NULL; END IF;",
            "OR EXISTS (SELECT 1 FROM vehicles_vehicleexpense e WHERE e.tenant_id=company_uuid AND e.vehicle_id=item.vehicle_id\n                      AND NOT EXISTS (SELECT 1 FROM vehicles_vehicleexpensereversal er WHERE er.expense_id=e.id)\n                      AND (e.created_at>item.first_recovery OR EXISTS (SELECT 1 FROM vehicles_vehicleexpensecorrection x\n                                WHERE x.expense_id=e.id AND x.created_at>item.first_recovery AND NOT x.is_post_recovery_reconciled))) THEN RETURN NULL; END IF;",
        ),
        (
            "INTO running FROM vehicles_vehicleexpense e WHERE e.tenant_id=company_uuid AND e.vehicle_id=item.vehicle_id;",
            "INTO running FROM vehicles_vehicleexpense e WHERE e.tenant_id=company_uuid AND e.vehicle_id=item.vehicle_id AND NOT EXISTS (SELECT 1 FROM vehicles_vehicleexpensereversal er WHERE er.expense_id=e.id);",
        ),
        (
            "JOIN investment_vehiclecapitalrecovery r ON r.id=v.recovery_id\n             WHERE r.sale_id=item.sale_id AND v.tenant_id=company_uuid",
            "JOIN investment_vehiclecapitalrecovery r ON r.id=v.recovery_id\n             WHERE r.sale_id=item.sale_id AND v.tenant_id=company_uuid\n               AND NOT EXISTS (SELECT 1 FROM investment_vehiclecapitalrecoveryreversal rr WHERE rr.recovery_id=r.id)",
        ),
    ]
    for old, new in avail_replacements:
        assert avail_sql.count(old) == 1, f"Expected 1 match in avail_sql for: {old!r}"
        avail_sql = avail_sql.replace(old, new, 1)

    # 3. capital_recovery_assert_complete from 0060
    cap_assert_sql = m0060[
        m0060.index("CREATE OR REPLACE FUNCTION capital_recovery_assert_complete()") : m0060.index(
            "CREATE OR REPLACE FUNCTION investment_period_position_net("
        )
    ]
    cap_replacements = [
        (
            "WHERE a.recovery_id=rid AND (SELECT COALESCE(SUM(x.investor_principal+x.running_capital),0)\n          FROM investment_vehiclecapitalrecoveryreceiptallocation x WHERE x.receipt_id=r.id) > r.amount) THEN",
            "WHERE a.recovery_id=rid AND (SELECT COALESCE(SUM(x.investor_principal+x.running_capital),0)\n          FROM investment_vehiclecapitalrecoveryreceiptallocation x\n          JOIN investment_vehiclecapitalrecovery r2 ON r2.id=x.recovery_id\n          WHERE x.receipt_id=r.id AND NOT EXISTS (SELECT 1 FROM investment_vehiclecapitalrecoveryreversal rr WHERE rr.recovery_id=r2.id)) > r.amount) THEN",
        ),
        (
            "FROM vehicles_vehicleexpense e WHERE e.tenant_id=rec.tenant_id AND e.vehicle_id=s.vehicle_id),0),\n        COALESCE((SELECT c.running_capital_amount FROM vehicles_vehiclepurchasecorrection c\n                    WHERE c.purchase_id=p.id ORDER BY c.version DESC, c.id DESC LIMIT 1), p.running_capital_amount)\n        + COALESCE((SELECT SUM(COALESCE((SELECT c.running_capital_amount FROM vehicles_vehicleexpensecorrection c\n                    WHERE c.expense_id=e.id ORDER BY c.version DESC, c.id DESC LIMIT 1),e.running_capital_amount))\n                    FROM vehicles_vehicleexpense e WHERE e.tenant_id=rec.tenant_id AND e.vehicle_id=s.vehicle_id),0),",
            "FROM vehicles_vehicleexpense e WHERE e.tenant_id=rec.tenant_id AND e.vehicle_id=s.vehicle_id AND NOT EXISTS (SELECT 1 FROM vehicles_vehicleexpensereversal er WHERE er.expense_id=e.id)),0),\n        COALESCE((SELECT c.running_capital_amount FROM vehicles_vehiclepurchasecorrection c\n                    WHERE c.purchase_id=p.id ORDER BY c.version DESC, c.id DESC LIMIT 1), p.running_capital_amount)\n        + COALESCE((SELECT SUM(COALESCE((SELECT c.running_capital_amount FROM vehicles_vehicleexpensecorrection c\n                    WHERE c.expense_id=e.id ORDER BY c.version DESC, c.id DESC LIMIT 1),e.running_capital_amount))\n                    FROM vehicles_vehicleexpense e WHERE e.tenant_id=rec.tenant_id AND e.vehicle_id=s.vehicle_id AND NOT EXISTS (SELECT 1 FROM vehicles_vehicleexpensereversal er WHERE er.expense_id=e.id)),0),",
        ),
        (
            "SELECT COALESCE(SUM(investor_principal),0), COALESCE(SUM(running_capital),0)\n      INTO recovered_investor, recovered_company FROM investment_vehiclecapitalrecovery\n     WHERE sale_id=rec.sale_id AND tenant_id=rec.tenant_id;",
            "SELECT COALESCE(SUM(investor_principal),0), COALESCE(SUM(running_capital),0)\n      INTO recovered_investor, recovered_company FROM investment_vehiclecapitalrecovery r\n     WHERE r.sale_id=rec.sale_id AND r.tenant_id=rec.tenant_id\n       AND NOT EXISTS (SELECT 1 FROM investment_vehiclecapitalrecoveryreversal rr WHERE rr.recovery_id=r.id);",
        ),
        (
            "JOIN investment_vehiclecapitalrecovery r ON r.id=x.recovery_id\n            WHERE x.credit_id=a.credit_id AND r.sale_id=rec.sale_id)",
            "JOIN investment_vehiclecapitalrecovery r ON r.id=x.recovery_id\n            WHERE x.credit_id=a.credit_id AND r.sale_id=rec.sale_id\n              AND NOT EXISTS (SELECT 1 FROM investment_vehiclecapitalrecoveryreversal rr WHERE rr.recovery_id=r.id))",
        ),
        (
            "LEFT JOIN vehicles_vehicleexpensecorrection ec ON ec.id=x.expense_correction_id\n             LEFT JOIN vehicles_vehicleexpense e ON e.id=ec.expense_id\n            WHERE x.credit_id=a.credit_id AND x.tenant_id=rec.tenant_id\n              AND (p.vehicle_id=s.vehicle_id OR e.vehicle_id=s.vehicle_id))",
            "LEFT JOIN vehicles_vehicleexpensecorrection ec ON ec.id=x.expense_correction_id\n             LEFT JOIN vehicles_vehicleexpense e ON e.id=ec.expense_id\n             LEFT JOIN vehicles_vehicleexpensereversal er ON er.id=x.expense_reversal_id\n             LEFT JOIN vehicles_vehicleexpense e2 ON e2.id=er.expense_id\n            WHERE x.credit_id=a.credit_id AND x.tenant_id=rec.tenant_id\n              AND (p.vehicle_id=s.vehicle_id OR e.vehicle_id=s.vehicle_id OR e2.vehicle_id=s.vehicle_id))",
        ),
    ]
    for old, new in cap_replacements:
        assert cap_assert_sql.count(old) == 1, f"Expected 1 match in cap_assert_sql for: {old!r}"
        cap_assert_sql = cap_assert_sql.replace(old, new, 1)

    # 4. investment_profit_period_source_version from 0060
    period_sql = m0060[
        m0060.index("CREATE OR REPLACE FUNCTION investment_profit_period_source_version(reconciliation_id uuid)") :
    ]
    period_replacements = [
        (
            "OR EXISTS (SELECT 1 FROM vehicles_vehicleexpense c WHERE c.vehicle_id=v.vehicle_id AND c.created_at>v.created_at)\n      OR EXISTS (SELECT 1 FROM vehicles_vehicleexpensecorrection c JOIN vehicles_vehicleexpense e ON e.id=c.expense_id\n                 WHERE e.vehicle_id=v.vehicle_id AND c.created_at>v.created_at)",
            "OR EXISTS (SELECT 1 FROM vehicles_vehicleexpense c WHERE c.vehicle_id=v.vehicle_id AND c.created_at>v.created_at AND NOT EXISTS (SELECT 1 FROM vehicles_vehicleexpensereversal er WHERE er.expense_id=c.id))\n      OR EXISTS (SELECT 1 FROM vehicles_vehicleexpensecorrection c JOIN vehicles_vehicleexpense e ON e.id=c.expense_id\n                 WHERE e.vehicle_id=v.vehicle_id AND c.created_at>v.created_at AND NOT c.is_post_recovery_reconciled AND NOT EXISTS (SELECT 1 FROM vehicles_vehicleexpensereversal er WHERE er.expense_id=e.id))",
        ),
        (
            "OR EXISTS (SELECT 1 FROM vehicles_vehicleexpense c WHERE c.vehicle_id=l.vehicle_id AND c.created_at>l.created_at)\n                    OR EXISTS (SELECT 1 FROM vehicles_vehicleexpensecorrection c JOIN vehicles_vehicleexpense e ON e.id=c.expense_id\n                               WHERE e.vehicle_id=l.vehicle_id AND c.created_at>l.created_at)",
            "OR EXISTS (SELECT 1 FROM vehicles_vehicleexpense c WHERE c.vehicle_id=l.vehicle_id AND c.created_at>l.created_at AND NOT EXISTS (SELECT 1 FROM vehicles_vehicleexpensereversal er WHERE er.expense_id=c.id))\n                    OR EXISTS (SELECT 1 FROM vehicles_vehicleexpensecorrection c JOIN vehicles_vehicleexpense e ON e.id=c.expense_id\n                               WHERE e.vehicle_id=l.vehicle_id AND c.created_at>l.created_at AND NOT c.is_post_recovery_reconciled AND NOT EXISTS (SELECT 1 FROM vehicles_vehicleexpensereversal er WHERE er.expense_id=e.id))",
        ),
    ]
    for old, new in period_replacements:
        assert period_sql.count(old) == 1, f"Expected 1 match in period_sql for: {old!r}"
        period_sql = period_sql.replace(old, new, 1)

    # 5. investment_profit_payment_recovery_guard (0032 + 0033 review check)
    pay_sql = m0032[: m0032.index("CREATE TRIGGER investment_profit_payment_recovery")]
    pay_sql = pay_sql.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)
    pay_replacements = [
        (
            "FROM vehicles_vehicleexpense e\n      WHERE e.vehicle_id=result.vehicle_id AND e.tenant_id=NEW.tenant_id;",
            "FROM vehicles_vehicleexpense e\n      WHERE e.vehicle_id=result.vehicle_id AND e.tenant_id=NEW.tenant_id AND NOT EXISTS (SELECT 1 FROM vehicles_vehicleexpensereversal er WHERE er.expense_id=e.id);",
        ),
        (
            "SELECT COALESCE(SUM(investor_principal),0),COALESCE(SUM(running_capital),0)\n      INTO recovered_principal,recovered_company FROM investment_vehiclecapitalrecovery\n      WHERE sale_id=result.sale_id AND tenant_id=NEW.tenant_id;",
            "SELECT COALESCE(SUM(investor_principal),0),COALESCE(SUM(running_capital),0)\n      INTO recovered_principal,recovered_company FROM investment_vehiclecapitalrecovery r\n      WHERE r.sale_id=result.sale_id AND r.tenant_id=NEW.tenant_id AND NOT EXISTS (SELECT 1 FROM investment_vehiclecapitalrecoveryreversal rr WHERE rr.recovery_id=r.id);",
        ),
        (
            "WHERE e.vehicle_id=result.vehicle_id AND (e.created_at>result.created_at OR c.created_at>result.created_at))",
            "WHERE e.vehicle_id=result.vehicle_id AND NOT EXISTS (SELECT 1 FROM vehicles_vehicleexpensereversal er WHERE er.expense_id=e.id) AND (e.created_at>result.created_at OR (c.created_at>result.created_at AND NOT c.is_post_recovery_reconciled)))",
        ),
        (
            "AND r.investor_id=NEW.investor_id AND r.source_version=result.source_version)",
            "AND NOT EXISTS (SELECT 1 FROM investment_vehiclecapitalrecoveryreversal rr WHERE rr.recovery_id=r.id)\n          AND r.investor_id=NEW.investor_id AND (r.source_version=result.source_version\n              OR EXISTS (SELECT 1 FROM investment_vehiclecapitalrecoveryreview v\n                WHERE v.recovery_id=r.id AND v.tenant_id=NEW.tenant_id\n                  AND v.result_confirmation_id=result.id AND v.source_version=result.source_version)))",
        ),
    ]
    for old, new in pay_replacements:
        assert pay_sql.count(old) == 1, f"Expected 1 match in pay_sql for: {old!r}"
        pay_sql = pay_sql.replace(old, new, 1)

    # 6. capital_recovery_review_guard from 0033 + 0063
    rev_guard_sql = m0033[
        m0033.index("CREATE FUNCTION capital_recovery_review_guard()") : m0033.index(
            "CREATE TRIGGER capital_recovery_review_scope"
        )
    ].replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)
    rev_replacements = [
        (
            "FROM investment_vehiclecapitalrecovery WHERE sale_id=rec.sale_id AND tenant_id=NEW.tenant_id;",
            "FROM investment_vehiclecapitalrecovery r WHERE r.sale_id=rec.sale_id AND r.tenant_id=NEW.tenant_id AND NOT EXISTS (SELECT 1 FROM investment_vehiclecapitalrecoveryreversal rr WHERE rr.recovery_id=r.id);",
        ),
        (
            "OR EXISTS (SELECT 1 FROM vehicles_vehiclepurchasecorrection WHERE purchase_id=result.purchase_id AND created_at>first_recovery)",
            "OR EXISTS (SELECT 1 FROM vehicles_vehiclepurchasecorrection WHERE purchase_id=result.purchase_id AND created_at>first_recovery AND NOT is_deferred_funding)",
        ),
        (
            "OR EXISTS (SELECT 1 FROM vehicles_vehicleexpense e LEFT JOIN vehicles_vehicleexpensecorrection c ON c.expense_id=e.id\n          WHERE e.vehicle_id=result.vehicle_id AND (e.created_at>first_recovery OR c.created_at>first_recovery)) THEN",
            "OR EXISTS (SELECT 1 FROM vehicles_vehicleexpense e LEFT JOIN vehicles_vehicleexpensecorrection c ON c.expense_id=e.id\n          WHERE e.vehicle_id=result.vehicle_id AND NOT EXISTS (SELECT 1 FROM vehicles_vehicleexpensereversal er WHERE er.expense_id=e.id) AND (e.created_at>first_recovery OR (c.created_at>first_recovery AND NOT c.is_post_recovery_reconciled))) THEN",
        ),
    ]
    for old, new in rev_replacements:
        assert rev_guard_sql.count(old) == 1, f"Expected 1 match in rev_guard_sql for: {old!r}"
        rev_guard_sql = rev_guard_sql.replace(old, new, 1)

    # 7. VehicleCapitalRecoveryReversal guards & immutability triggers
    recovery_rev_triggers = r"""
CREATE OR REPLACE FUNCTION capital_recovery_reversal_scope_guard()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    r_company uuid;
    r_sale uuid;
    r_investor uuid;
    inv_company uuid; inv_mod text; inv_state text;
    veh_company uuid; veh_mod text; veh_state text;
    acc_company uuid; acc_mod text; acc_state text;
BEGIN
    PERFORM 1 FROM tenants_tenant WHERE id = NEW.tenant_id FOR UPDATE;
    SELECT tenant_id, sale_id, investor_id INTO r_company, r_sale, r_investor
      FROM investment_vehiclecapitalrecovery WHERE id = NEW.recovery_id FOR UPDATE;
    IF NOT FOUND OR r_company IS DISTINCT FROM NEW.tenant_id OR r_sale IS DISTINCT FROM NEW.sale_id
       OR btrim(NEW.reason) = '' THEN
        RAISE EXCEPTION 'Capital recovery reversal scope or reason is invalid'
            USING ERRCODE = '23514';
    END IF;
    SELECT tenant_id, module_code, state INTO inv_company, inv_mod, inv_state
      FROM tenants_companymodulestate WHERE id = NEW.investment_revision_id;
    SELECT tenant_id, module_code, state INTO veh_company, veh_mod, veh_state
      FROM tenants_companymodulestate WHERE id = NEW.vehicle_revision_id;
    SELECT tenant_id, module_code, state INTO acc_company, acc_mod, acc_state
      FROM tenants_companymodulestate WHERE id = NEW.accounting_revision_id;
    IF inv_company IS DISTINCT FROM NEW.tenant_id OR inv_mod IS DISTINCT FROM 'investment' OR inv_state IS DISTINCT FROM 'enabled'
       OR veh_company IS DISTINCT FROM NEW.tenant_id OR veh_mod IS DISTINCT FROM 'vehicle_management' OR veh_state IS DISTINCT FROM 'enabled'
       OR acc_company IS DISTINCT FROM NEW.tenant_id OR acc_mod IS DISTINCT FROM 'accounting' OR acc_state IS DISTINCT FROM 'enabled' THEN
        RAISE EXCEPTION 'Capital recovery reversal requires enabled Investment, Vehicle and Accounting revisions'
            USING ERRCODE = '23514';
    END IF;
    IF EXISTS (
        SELECT 1 FROM investment_investorvehicleprofitpayment p
        JOIN investment_vehicleresultconfirmation v ON v.id = p.result_confirmation_id
        WHERE p.tenant_id = NEW.tenant_id AND v.sale_id = NEW.sale_id
    ) OR EXISTS (
        SELECT 1 FROM investment_investorprofitlossoffset o
        JOIN investment_vehicleresultconfirmation v ON v.id = o.profit_result_id OR v.id = o.loss_result_id
        WHERE o.tenant_id = NEW.tenant_id AND v.sale_id = NEW.sale_id
    ) THEN
        RAISE EXCEPTION 'Cannot reverse Capital recovery after Investor Profit settlement or Loss offset'
            USING ERRCODE = '23514';
    END IF;
    IF r_investor IS NOT NULL AND EXISTS (
        SELECT 1 FROM investment_investorexitrequest e
        WHERE e.tenant_id = NEW.tenant_id AND e.investor_id = r_investor
          AND e.status IN ('REQUESTED', 'CANCELLATION_PENDING', 'SETTLED')
    ) THEN
        RAISE EXCEPTION 'Cannot reverse Capital recovery while Investor Exit is active or settled'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER capital_recovery_reversal_scope_insert
BEFORE INSERT ON investment_vehiclecapitalrecoveryreversal
FOR EACH ROW EXECUTE FUNCTION capital_recovery_reversal_scope_guard();

CREATE TRIGGER capital_recovery_reversal_immutable
BEFORE UPDATE OR DELETE ON investment_vehiclecapitalrecoveryreversal
FOR EACH ROW EXECUTE FUNCTION capital_recovery_immutable();
"""

    return "\n".join([gross_sql, avail_sql, cap_assert_sql, period_sql, pay_sql, rev_guard_sql, recovery_rev_triggers])


def _build_reverse_restore_sql():
    m0060 = import_module("apps.investment.migrations.0060_part2_sql_trigger_parity").FORWARD_SQL
    m0062 = import_module("apps.investment.migrations.0062_fund_credit_edit_and_reversal")
    m0063 = import_module("apps.investment.migrations.0063_deferred_purchase_funding_recovery_parity").FORWARD_SQL
    m0033 = import_module("apps.investment.migrations.0033_capital_recovery_review")

    cap_assert_sql = m0060[
        m0060.index("CREATE OR REPLACE FUNCTION capital_recovery_assert_complete()") : m0060.index(
            "CREATE OR REPLACE FUNCTION investment_period_position_net("
        )
    ]
    period_sql = m0060[
        m0060.index("CREATE OR REPLACE FUNCTION investment_profit_period_source_version(reconciliation_id uuid)") :
    ]
    pay_sql = m0033.PAYMENT_OLD.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1).replace(
        m0033.PAYMENT_CHECK, m0033.PAYMENT_REVIEW
    )
    return "\n".join([m0062.GROSS_AVAILABLE_SQL, m0063, cap_assert_sql, period_sql, pay_sql])


def install_sql(apps, schema_editor):
    schema_editor.execute(_build_sql(), params=None)


def restore_sql(apps, schema_editor):
    schema_editor.execute(REVERSE_SQL, params=None)
    schema_editor.execute(_build_reverse_restore_sql(), params=None)


REVERSE_SQL = r"""
DROP TRIGGER IF EXISTS capital_recovery_reversal_immutable ON investment_vehiclecapitalrecoveryreversal;
DROP TRIGGER IF EXISTS capital_recovery_reversal_scope_insert ON investment_vehiclecapitalrecoveryreversal;
DROP FUNCTION IF EXISTS capital_recovery_reversal_scope_guard();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("investment", "0065_vehicle_expense_edit_and_reversal"),
        ("vehicles", "0024_vehicle_expense_edit_reversal_triggers"),
    ]

    operations = [
        migrations.RunPython(install_sql, restore_sql),
    ]
