"""Phase A SQL parity for Sale reversal, refunds, Inventory RETURN_IN, negative lots, amended credits, and immutability."""

from importlib import import_module

from django.db import migrations


def _build_avail_sql():
    m0067 = import_module("apps.investment.migrations.0067_allow_negative_investor_fund_for_vehicles")
    sql = m0067._build_avail_sql()

    replacements = [
        (
            "       AND NOT EXISTS (SELECT 1 FROM investment_vehiclecapitalrecoverycreditallocation a\n"
            "                       JOIN investment_vehiclecapitalrecovery r ON r.id=a.recovery_id\n"
            "                       WHERE a.tenant_id=company_uuid AND a.credit_id=credit_uuid\n"
            "                         AND NOT EXISTS (SELECT 1 FROM investment_vehiclecapitalrecoveryreversal rr WHERE rr.recovery_id=r.id)) THEN",
            "       AND NOT EXISTS (SELECT 1 FROM investment_vehiclecapitalrecoverycreditallocation a\n"
            "                       JOIN investment_vehiclecapitalrecovery r ON r.id=a.recovery_id\n"
            "                       JOIN vehicles_vehiclesale s ON s.id=r.sale_id\n"
            "                       WHERE a.tenant_id=company_uuid AND a.credit_id=credit_uuid\n"
            "                         AND NOT EXISTS (SELECT 1 FROM investment_vehiclecapitalrecoveryreversal rr WHERE rr.recovery_id=r.id)\n"
            "                         AND NOT EXISTS (SELECT 1 FROM vehicles_vehiclesalereversal sr WHERE sr.sale_id=s.id)) THEN",
        ),
        (
            "    IF EXISTS (SELECT 1 FROM investment_vehiclecapitalrecoverycreditallocation a\n"
            "        JOIN investment_vehiclecapitalrecovery r ON r.id=a.recovery_id\n"
            "        JOIN investment_investorfundcredit c ON c.id=a.credit_id\n"
            "       WHERE a.tenant_id=company_uuid AND NOT EXISTS (SELECT 1 FROM investment_vehiclecapitalrecoveryreversal rr WHERE rr.recovery_id=r.id) AND (r.investor_id=investor_uuid OR",
            "    IF EXISTS (SELECT 1 FROM investment_vehiclecapitalrecoverycreditallocation a\n"
            "        JOIN investment_vehiclecapitalrecovery r ON r.id=a.recovery_id\n"
            "        JOIN vehicles_vehiclesale s ON s.id=r.sale_id\n"
            "        JOIN investment_investorfundcredit c ON c.id=a.credit_id\n"
            "       WHERE a.tenant_id=company_uuid\n"
            "         AND NOT EXISTS (SELECT 1 FROM investment_vehiclecapitalrecoveryreversal rr WHERE rr.recovery_id=r.id)\n"
            "         AND NOT EXISTS (SELECT 1 FROM vehicles_vehiclesalereversal sr WHERE sr.sale_id=s.id)\n"
            "         AND NOT EXISTS (SELECT 1 FROM investment_investorfundcreditreversal cr WHERE cr.credit_id=c.id)\n"
            "         AND (r.investor_id=investor_uuid OR",
        ),
        (
            "    FOR item IN SELECT r.sale_id, MIN(r.created_at) AS first_recovery, SUM(r.investor_principal) AS recovered,\n"
            "                       SUM(r.running_capital) AS recovered_company, s.vehicle_id\n"
            "                  FROM investment_vehiclecapitalrecovery r JOIN vehicles_vehiclesale s ON s.id=r.sale_id\n"
            "                 WHERE r.tenant_id=company_uuid AND r.investor_id=investor_uuid\n"
            "                   AND NOT EXISTS (SELECT 1 FROM investment_vehiclecapitalrecoveryreversal rr WHERE rr.recovery_id=r.id)\n"
            "                 GROUP BY r.sale_id,s.vehicle_id LOOP",
            "    FOR item IN SELECT r.sale_id, MIN(r.created_at) AS first_recovery, SUM(r.investor_principal) AS recovered,\n"
            "                       SUM(r.running_capital) AS recovered_company, s.vehicle_id\n"
            "                  FROM investment_vehiclecapitalrecovery r JOIN vehicles_vehiclesale s ON s.id=r.sale_id\n"
            "                 WHERE r.tenant_id=company_uuid AND r.investor_id=investor_uuid\n"
            "                   AND NOT EXISTS (SELECT 1 FROM investment_vehiclecapitalrecoveryreversal rr WHERE rr.recovery_id=r.id)\n"
            "                   AND NOT EXISTS (SELECT 1 FROM vehicles_vehiclesalereversal sr WHERE sr.sale_id=s.id)\n"
            "                 GROUP BY r.sale_id,s.vehicle_id LOOP",
        ),
        (
            "        IF EXISTS (SELECT 1 FROM vehicles_vehiclepurchasecorrection x WHERE x.purchase_id=purchase_uuid AND x.created_at>item.first_recovery AND NOT x.is_deferred_funding)\n"
            "           OR EXISTS (SELECT 1 FROM vehicles_vehicleexpense e WHERE e.tenant_id=company_uuid AND e.vehicle_id=item.vehicle_id\n"
            "                      AND NOT EXISTS (SELECT 1 FROM vehicles_vehicleexpensereversal er WHERE er.expense_id=e.id)\n"
            "                      AND (e.created_at>item.first_recovery OR EXISTS (SELECT 1 FROM vehicles_vehicleexpensecorrection x\n"
            "                                WHERE x.expense_id=e.id AND x.created_at>item.first_recovery AND NOT x.is_post_recovery_reconciled))) THEN RETURN NULL; END IF;\n"
            "        SELECT running + COALESCE(SUM(COALESCE((SELECT x.running_capital_amount FROM vehicles_vehicleexpensecorrection x\n"
            "                  WHERE x.expense_id=e.id ORDER BY x.version DESC,x.id DESC LIMIT 1),e.running_capital_amount)),0)\n"
            "          INTO running FROM vehicles_vehicleexpense e WHERE e.tenant_id=company_uuid AND e.vehicle_id=item.vehicle_id AND NOT EXISTS (SELECT 1 FROM vehicles_vehicleexpensereversal er WHERE er.expense_id=e.id);",
            "        IF EXISTS (SELECT 1 FROM vehicles_vehiclepurchasecorrection x WHERE x.purchase_id=purchase_uuid AND x.created_at>item.first_recovery AND NOT x.is_deferred_funding)\n"
            "           OR EXISTS (SELECT 1 FROM vehicles_vehicleexpense e WHERE e.tenant_id=company_uuid AND e.vehicle_id=item.vehicle_id\n"
            "                      AND NOT EXISTS (SELECT 1 FROM vehicles_vehicleexpensereversal er WHERE er.expense_id=e.id)\n"
            "                      AND NOT EXISTS (SELECT 1 FROM inventory_stockmovement sm WHERE sm.vehicle_expense_id=e.id AND sm.movement_type='RETURN_IN')\n"
            "                      AND (e.created_at>item.first_recovery OR EXISTS (SELECT 1 FROM vehicles_vehicleexpensecorrection x\n"
            "                                WHERE x.expense_id=e.id AND x.created_at>item.first_recovery AND NOT x.is_post_recovery_reconciled))) THEN RETURN NULL; END IF;\n"
            "        SELECT running + COALESCE(SUM(COALESCE((SELECT x.running_capital_amount FROM vehicles_vehicleexpensecorrection x\n"
            "                  WHERE x.expense_id=e.id ORDER BY x.version DESC,x.id DESC LIMIT 1),e.running_capital_amount)),0)\n"
            "          INTO running FROM vehicles_vehicleexpense e WHERE e.tenant_id=company_uuid AND e.vehicle_id=item.vehicle_id\n"
            "          AND NOT EXISTS (SELECT 1 FROM vehicles_vehicleexpensereversal er WHERE er.expense_id=e.id)\n"
            "          AND NOT EXISTS (SELECT 1 FROM inventory_stockmovement sm WHERE sm.vehicle_expense_id=e.id AND sm.movement_type='RETURN_IN');",
        ),
    ]
    for old, new in replacements:
        assert sql.count(old) == 1, f"Expected 1 match in avail_sql for: {old!r}"
        sql = sql.replace(old, new, 1)
    return sql


def _build_cap_assert_sql():
    m0067 = import_module("apps.investment.migrations.0067_allow_negative_investor_fund_for_vehicles")
    sql = m0067._build_cap_assert_sql()
    replacements = [
        (
            "    SELECT * INTO rec FROM investment_vehiclecapitalrecovery WHERE id=rid;\n",
            "    SELECT * INTO rec FROM investment_vehiclecapitalrecovery WHERE id=rid;\n"
            "    IF EXISTS (SELECT 1 FROM investment_vehiclecapitalrecoveryreversal rr WHERE rr.recovery_id = rid) THEN\n"
            "        RETURN NULL;\n"
            "    END IF;\n",
        ),
        (
            "        + COALESCE((SELECT SUM(COALESCE((SELECT c.investor_fund_amount FROM vehicles_vehicleexpensecorrection c\n"
            "                    WHERE c.expense_id=e.id ORDER BY c.version DESC, c.id DESC LIMIT 1),e.investor_fund_amount))\n"
            "                    FROM vehicles_vehicleexpense e WHERE e.tenant_id=rec.tenant_id AND e.vehicle_id=s.vehicle_id AND NOT EXISTS (SELECT 1 FROM vehicles_vehicleexpensereversal er WHERE er.expense_id=e.id)),0),\n"
            "        COALESCE((SELECT c.running_capital_amount FROM vehicles_vehiclepurchasecorrection c\n"
            "                    WHERE c.purchase_id=p.id ORDER BY c.version DESC, c.id DESC LIMIT 1), p.running_capital_amount)\n"
            "        + COALESCE((SELECT SUM(COALESCE((SELECT c.running_capital_amount FROM vehicles_vehicleexpensecorrection c\n"
            "                    WHERE c.expense_id=e.id ORDER BY c.version DESC, c.id DESC LIMIT 1),e.running_capital_amount))\n"
            "                    FROM vehicles_vehicleexpense e WHERE e.tenant_id=rec.tenant_id AND e.vehicle_id=s.vehicle_id AND NOT EXISTS (SELECT 1 FROM vehicles_vehicleexpensereversal er WHERE er.expense_id=e.id)),0),",
            "        + COALESCE((SELECT SUM(COALESCE((SELECT c.investor_fund_amount FROM vehicles_vehicleexpensecorrection c\n"
            "                    WHERE c.expense_id=e.id ORDER BY c.version DESC, c.id DESC LIMIT 1),e.investor_fund_amount))\n"
            "                    FROM vehicles_vehicleexpense e WHERE e.tenant_id=rec.tenant_id AND e.vehicle_id=s.vehicle_id\n"
            "                      AND NOT EXISTS (SELECT 1 FROM vehicles_vehicleexpensereversal er WHERE er.expense_id=e.id)\n"
            "                      AND NOT EXISTS (SELECT 1 FROM inventory_stockmovement sm WHERE sm.vehicle_expense_id=e.id AND sm.movement_type='RETURN_IN')),0),\n"
            "        COALESCE((SELECT c.running_capital_amount FROM vehicles_vehiclepurchasecorrection c\n"
            "                    WHERE c.purchase_id=p.id ORDER BY c.version DESC, c.id DESC LIMIT 1), p.running_capital_amount)\n"
            "        + COALESCE((SELECT SUM(COALESCE((SELECT c.running_capital_amount FROM vehicles_vehicleexpensecorrection c\n"
            "                    WHERE c.expense_id=e.id ORDER BY c.version DESC, c.id DESC LIMIT 1),e.running_capital_amount))\n"
            "                    FROM vehicles_vehicleexpense e WHERE e.tenant_id=rec.tenant_id AND e.vehicle_id=s.vehicle_id\n"
            "                      AND NOT EXISTS (SELECT 1 FROM vehicles_vehicleexpensereversal er WHERE er.expense_id=e.id)\n"
            "                      AND NOT EXISTS (SELECT 1 FROM inventory_stockmovement sm WHERE sm.vehicle_expense_id=e.id AND sm.movement_type='RETURN_IN')),0),",
        ),
        (
            "      FROM vehicles_vehiclesale s JOIN vehicles_vehiclepurchase p ON p.vehicle_id=s.vehicle_id AND p.tenant_id=s.tenant_id\n"
            "     WHERE s.id=rec.sale_id AND s.tenant_id=rec.tenant_id;",
            "      FROM vehicles_vehiclesale s JOIN vehicles_vehiclepurchase p ON p.vehicle_id=s.vehicle_id AND p.tenant_id=s.tenant_id\n"
            "     WHERE s.id=rec.sale_id AND s.tenant_id=rec.tenant_id\n"
            "       AND NOT EXISTS (SELECT 1 FROM vehicles_vehiclesalereversal sr WHERE sr.sale_id=s.id);",
        ),
        (
            "          (SELECT COALESCE(SUM(x.amount),0) FROM investment_vehiclecapitalrecoverycreditallocation x\n"
            "             JOIN investment_vehiclecapitalrecovery r ON r.id=x.recovery_id\n"
            "            WHERE x.credit_id=a.credit_id AND r.sale_id=rec.sale_id\n"
            "              AND NOT EXISTS (SELECT 1 FROM investment_vehiclecapitalrecoveryreversal rr WHERE rr.recovery_id=r.id))",
            "          (SELECT COALESCE(SUM(x.amount),0) FROM investment_vehiclecapitalrecoverycreditallocation x\n"
            "             JOIN investment_vehiclecapitalrecovery r ON r.id=x.recovery_id\n"
            "             JOIN vehicles_vehiclesale s2 ON s2.id=r.sale_id\n"
            "            WHERE x.credit_id=a.credit_id AND s2.vehicle_id=s.vehicle_id\n"
            "              AND NOT EXISTS (SELECT 1 FROM investment_vehiclecapitalrecoveryreversal rr WHERE rr.recovery_id=r.id)\n"
            "              AND NOT EXISTS (SELECT 1 FROM vehicles_vehiclesalereversal sr WHERE sr.sale_id=s2.id))",
        ),
        (
            "             LEFT JOIN vehicles_vehicleexpensereversal er ON er.id=x.expense_reversal_id\n"
            "             LEFT JOIN vehicles_vehicleexpense e2 ON e2.id=er.expense_id\n"
            "            WHERE x.credit_id=a.credit_id AND x.tenant_id=rec.tenant_id\n"
            "              AND (p.vehicle_id=s.vehicle_id OR e.vehicle_id=s.vehicle_id OR e2.vehicle_id=s.vehicle_id))",
            "             LEFT JOIN vehicles_vehicleexpensereversal er ON er.id=x.expense_reversal_id\n"
            "             LEFT JOIN vehicles_vehicleexpense e2 ON e2.id=er.expense_id\n"
            "             LEFT JOIN vehicles_vehicleexpenserefund ef ON ef.id=x.expense_refund_id\n"
            "             LEFT JOIN vehicles_vehicleexpense e3 ON e3.id=ef.expense_id\n"
            "            WHERE x.credit_id=a.credit_id AND x.tenant_id=rec.tenant_id\n"
            "              AND (p.vehicle_id=s.vehicle_id OR e.vehicle_id=s.vehicle_id OR e2.vehicle_id=s.vehicle_id OR e3.vehicle_id=s.vehicle_id))",
        ),
    ]
    for old, new in replacements:
        assert sql.count(old) == 1, f"Expected 1 match in cap_assert_sql for: {old!r}"
        sql = sql.replace(old, new, 1)
    return sql


def _build_period_sql():
    m0066 = import_module("apps.investment.migrations.0066_expense_and_recovery_reversal_sql_parity")
    full_0066 = m0066._build_sql()
    period_sql = full_0066[
        full_0066.index("CREATE OR REPLACE FUNCTION investment_profit_period_source_version(reconciliation_id uuid)") : full_0066.index(
            "CREATE OR REPLACE FUNCTION investment_profit_payment_recovery_guard()"
        )
    ]
    replacements = [
        (
            "    ) > 0\n    ORDER BY v.sale_id,v.version DESC,v.id DESC",
            "    ) > 0\n"
            "      AND NOT EXISTS (SELECT 1 FROM vehicles_vehiclesalereversal sr WHERE sr.sale_id=s.id)\n"
            "    ORDER BY v.sale_id,v.version DESC,v.id DESC",
        ),
        (
            "      OR EXISTS (SELECT 1 FROM vehicles_vehicleexpense c WHERE c.vehicle_id=v.vehicle_id AND c.created_at>v.created_at AND NOT EXISTS (SELECT 1 FROM vehicles_vehicleexpensereversal er WHERE er.expense_id=c.id))\n"
            "      OR EXISTS (SELECT 1 FROM vehicles_vehicleexpensecorrection c JOIN vehicles_vehicleexpense e ON e.id=c.expense_id\n"
            "                 WHERE e.vehicle_id=v.vehicle_id AND c.created_at>v.created_at AND NOT c.is_post_recovery_reconciled AND NOT EXISTS (SELECT 1 FROM vehicles_vehicleexpensereversal er WHERE er.expense_id=e.id))",
            "      OR EXISTS (SELECT 1 FROM vehicles_vehicleexpense c WHERE c.vehicle_id=v.vehicle_id AND c.created_at>v.created_at AND NOT EXISTS (SELECT 1 FROM vehicles_vehicleexpensereversal er WHERE er.expense_id=c.id) AND NOT EXISTS (SELECT 1 FROM inventory_stockmovement sm WHERE sm.vehicle_expense_id=c.id AND sm.movement_type='RETURN_IN'))\n"
            "      OR EXISTS (SELECT 1 FROM vehicles_vehicleexpensecorrection c JOIN vehicles_vehicleexpense e ON e.id=c.expense_id\n"
            "                 WHERE e.vehicle_id=v.vehicle_id AND c.created_at>v.created_at AND NOT c.is_post_recovery_reconciled AND NOT EXISTS (SELECT 1 FROM vehicles_vehicleexpensereversal er WHERE er.expense_id=e.id) AND NOT EXISTS (SELECT 1 FROM inventory_stockmovement sm WHERE sm.vehicle_expense_id=e.id AND sm.movement_type='RETURN_IN'))",
        ),
        (
            "      AND (s.sold_at AT TIME ZONE 'Asia/Kolkata')::date BETWEEN t.period_start AND t.period_end\n"
            "      AND NOT EXISTS (\n"
            "          SELECT 1 FROM investment_vehicleresultconfirmation v\n"
            "          WHERE v.tenant_id=s.tenant_id AND v.sale_id=s.id\n"
            "      )\n"
            "    UNION ALL\n"
            "    SELECT 1\n"
            "    FROM investment_investorvehicleprofitpayment pay\n"
            "    JOIN investment_vehicleresultconfirmation original ON original.id=pay.result_confirmation_id\n"
            "    JOIN current_results v ON v.sale_id=original.sale_id\n"
            "    JOIN target t ON t.tenant_id=pay.tenant_id AND t.investor_id=pay.investor_id\n"
            "    WHERE v.sale_date BETWEEN t.period_start AND t.period_end\n"
            "      AND v.result_kind<>'PROFIT'",
            "      AND (s.sold_at AT TIME ZONE 'Asia/Kolkata')::date BETWEEN t.period_start AND t.period_end\n"
            "      AND NOT EXISTS (SELECT 1 FROM vehicles_vehiclesalereversal sr WHERE sr.sale_id=s.id)\n"
            "      AND NOT EXISTS (\n"
            "          SELECT 1 FROM investment_vehicleresultconfirmation v\n"
            "          WHERE v.tenant_id=s.tenant_id AND v.sale_id=s.id\n"
            "      )",
        ),
        (
            "                    OR EXISTS (SELECT 1 FROM vehicles_vehicleexpense c WHERE c.vehicle_id=l.vehicle_id AND c.created_at>l.created_at AND NOT EXISTS (SELECT 1 FROM vehicles_vehicleexpensereversal er WHERE er.expense_id=c.id))\n"
            "                    OR EXISTS (SELECT 1 FROM vehicles_vehicleexpensecorrection c JOIN vehicles_vehicleexpense e ON e.id=c.expense_id\n"
            "                               WHERE e.vehicle_id=l.vehicle_id AND c.created_at>l.created_at AND NOT c.is_post_recovery_reconciled AND NOT EXISTS (SELECT 1 FROM vehicles_vehicleexpensereversal er WHERE er.expense_id=e.id))",
            "                    OR EXISTS (SELECT 1 FROM vehicles_vehicleexpense c WHERE c.vehicle_id=l.vehicle_id AND c.created_at>l.created_at AND NOT EXISTS (SELECT 1 FROM vehicles_vehicleexpensereversal er WHERE er.expense_id=c.id) AND NOT EXISTS (SELECT 1 FROM inventory_stockmovement sm WHERE sm.vehicle_expense_id=c.id AND sm.movement_type='RETURN_IN'))\n"
            "                    OR EXISTS (SELECT 1 FROM vehicles_vehicleexpensecorrection c JOIN vehicles_vehicleexpense e ON e.id=c.expense_id\n"
            "                               WHERE e.vehicle_id=l.vehicle_id AND c.created_at>l.created_at AND NOT c.is_post_recovery_reconciled AND NOT EXISTS (SELECT 1 FROM vehicles_vehicleexpensereversal er WHERE er.expense_id=e.id) AND NOT EXISTS (SELECT 1 FROM inventory_stockmovement sm WHERE sm.vehicle_expense_id=e.id AND sm.movement_type='RETURN_IN'))",
        ),
        (
            "    JOIN current_results v ON v.sale_id=original.sale_id AND v.result_kind='PROFIT'",
            "    JOIN current_results v ON v.sale_id=original.sale_id",
        ),
    ]
    for old, new in replacements:
        assert period_sql.count(old) == 1, f"Expected 1 match in period_sql for: {old!r}"
        period_sql = period_sql.replace(old, new, 1)
    return period_sql


def _build_pay_and_review_sql():
    m0066 = import_module("apps.investment.migrations.0066_expense_and_recovery_reversal_sql_parity")
    full_0066 = m0066._build_sql()

    pay_sql = full_0066[
        full_0066.index("CREATE OR REPLACE FUNCTION investment_profit_payment_recovery_guard()") : full_0066.index(
            "CREATE OR REPLACE FUNCTION capital_recovery_review_guard()"
        )
    ]
    pay_replacements = [
        (
            "      INTO investor_capital,company_capital FROM vehicles_vehicleexpense e\n"
            "      WHERE e.vehicle_id=result.vehicle_id AND e.tenant_id=NEW.tenant_id AND NOT EXISTS (SELECT 1 FROM vehicles_vehicleexpensereversal er WHERE er.expense_id=e.id);",
            "      INTO investor_capital,company_capital FROM vehicles_vehicleexpense e\n"
            "      WHERE e.vehicle_id=result.vehicle_id AND e.tenant_id=NEW.tenant_id\n"
            "        AND NOT EXISTS (SELECT 1 FROM vehicles_vehicleexpensereversal er WHERE er.expense_id=e.id)\n"
            "        AND NOT EXISTS (SELECT 1 FROM inventory_stockmovement sm WHERE sm.vehicle_expense_id=e.id AND sm.movement_type='RETURN_IN');",
        ),
        (
            "          WHERE e.vehicle_id=result.vehicle_id AND NOT EXISTS (SELECT 1 FROM vehicles_vehicleexpensereversal er WHERE er.expense_id=e.id) AND (e.created_at>result.created_at OR (c.created_at>result.created_at AND NOT c.is_post_recovery_reconciled)))",
            "          WHERE e.vehicle_id=result.vehicle_id AND NOT EXISTS (SELECT 1 FROM vehicles_vehicleexpensereversal er WHERE er.expense_id=e.id)\n"
            "            AND NOT EXISTS (SELECT 1 FROM inventory_stockmovement sm WHERE sm.vehicle_expense_id=e.id AND sm.movement_type='RETURN_IN')\n"
            "            AND (e.created_at>result.created_at OR (c.created_at>result.created_at AND NOT c.is_post_recovery_reconciled)))",
        ),
    ]
    for old, new in pay_replacements:
        assert pay_sql.count(old) == 1, f"Expected 1 match in pay_sql for: {old!r}"
        pay_sql = pay_sql.replace(old, new, 1)

    rev_sql = full_0066[
        full_0066.index("CREATE OR REPLACE FUNCTION capital_recovery_review_guard()") : full_0066.index(
            "CREATE OR REPLACE FUNCTION capital_recovery_reversal_scope_guard()"
        )
    ]
    rev_replacements = [
        (
            "    IF rec.tenant_id IS DISTINCT FROM NEW.tenant_id OR result.tenant_id IS DISTINCT FROM NEW.tenant_id\n"
            "       OR rec.sale_id IS DISTINCT FROM result.sale_id OR rec.investor_id IS DISTINCT FROM result.investor_id\n"
            "       OR NEW.source_version IS DISTINCT FROM result.source_version\n"
            "       OR result.result_kind NOT IN ('PROFIT','BREAK_EVEN') OR btrim(NEW.reason)='' THEN\n"
            "        RAISE EXCEPTION 'Recovery review requires matching positive or break-even Company sources' USING ERRCODE='23514';\n"
            "    END IF;",
            "    IF rec.tenant_id IS DISTINCT FROM NEW.tenant_id OR result.tenant_id IS DISTINCT FROM NEW.tenant_id\n"
            "       OR rec.sale_id IS DISTINCT FROM result.sale_id OR rec.investor_id IS DISTINCT FROM result.investor_id\n"
            "       OR NEW.source_version IS DISTINCT FROM result.source_version\n"
            "       OR EXISTS (SELECT 1 FROM investment_vehiclecapitalrecoveryreversal rr WHERE rr.recovery_id=rec.id)\n"
            "       OR EXISTS (SELECT 1 FROM vehicles_vehiclesalereversal sr WHERE sr.sale_id=rec.sale_id)\n"
            "       OR result.result_kind NOT IN ('PROFIT','BREAK_EVEN') OR btrim(NEW.reason)='' THEN\n"
            "        RAISE EXCEPTION 'Recovery review requires matching positive or break-even Company sources' USING ERRCODE='23514';\n"
            "    END IF;",
        ),
        (
            "    SELECT COALESCE(SUM(amount),0) INTO collected FROM vehicles_vehiclesalereceipt WHERE sale_id=rec.sale_id;\n"
            "    IF recovered IS DISTINCT FROM result.purchase_cost+result.expense_cost OR collected IS DISTINCT FROM price\n"
            "       OR NEW.sale_correction_version IS DISTINCT FROM (SELECT COALESCE(MAX(version),0) FROM vehicles_vehiclesalecorrection WHERE sale_id=rec.sale_id)\n"
            "       OR EXISTS (SELECT 1 FROM investment_vehicleresultconfirmation WHERE sale_id=rec.sale_id AND version>result.version)\n"
            "       OR EXISTS (SELECT 1 FROM vehicles_vehiclesalecorrection WHERE sale_id=rec.sale_id AND created_at>result.created_at)\n"
            "       OR EXISTS (SELECT 1 FROM vehicles_vehiclesalereceipt WHERE sale_id=rec.sale_id AND created_at>result.created_at)\n"
            "       OR EXISTS (SELECT 1 FROM vehicles_vehiclesalerefund WHERE sale_id=rec.sale_id)\n"
            "       OR EXISTS (SELECT 1 FROM vehicles_vehiclepurchasecorrection WHERE purchase_id=result.purchase_id AND created_at>first_recovery AND NOT is_deferred_funding)\n"
            "       OR EXISTS (SELECT 1 FROM vehicles_vehicleexpense e LEFT JOIN vehicles_vehicleexpensecorrection c ON c.expense_id=e.id\n"
            "          WHERE e.vehicle_id=result.vehicle_id AND NOT EXISTS (SELECT 1 FROM vehicles_vehicleexpensereversal er WHERE er.expense_id=e.id) AND (e.created_at>first_recovery OR (c.created_at>first_recovery AND NOT c.is_post_recovery_reconciled))) THEN",
            "    SELECT COALESCE((SELECT SUM(amount) FROM vehicles_vehiclesalereceipt WHERE sale_id=rec.sale_id),0)\n"
            "         - COALESCE((SELECT SUM(amount) FROM vehicles_vehiclesalerefund WHERE sale_id=rec.sale_id),0)\n"
            "      INTO collected;\n"
            "    IF recovered IS DISTINCT FROM result.purchase_cost+result.expense_cost OR collected IS DISTINCT FROM price\n"
            "       OR NEW.sale_correction_version IS DISTINCT FROM (SELECT COALESCE(MAX(version),0) FROM vehicles_vehiclesalecorrection WHERE sale_id=rec.sale_id)\n"
            "       OR EXISTS (SELECT 1 FROM investment_vehicleresultconfirmation WHERE sale_id=rec.sale_id AND version>result.version)\n"
            "       OR EXISTS (SELECT 1 FROM vehicles_vehiclesalecorrection WHERE sale_id=rec.sale_id AND created_at>result.created_at)\n"
            "       OR EXISTS (SELECT 1 FROM vehicles_vehiclesalereceipt WHERE sale_id=rec.sale_id AND created_at>result.created_at)\n"
            "       OR EXISTS (SELECT 1 FROM vehicles_vehiclesalerefund f WHERE f.sale_id=rec.sale_id\n"
            "                  AND NOT EXISTS (SELECT 1 FROM investment_vehiclerefundprincipalclassification c WHERE c.refund_id=f.id))\n"
            "       OR EXISTS (SELECT 1 FROM vehicles_vehiclepurchasecorrection WHERE purchase_id=result.purchase_id AND created_at>first_recovery AND NOT is_deferred_funding)\n"
            "       OR EXISTS (SELECT 1 FROM vehicles_vehicleexpense e LEFT JOIN vehicles_vehicleexpensecorrection c ON c.expense_id=e.id\n"
            "          WHERE e.vehicle_id=result.vehicle_id\n"
            "            AND NOT EXISTS (SELECT 1 FROM vehicles_vehicleexpensereversal er WHERE er.expense_id=e.id)\n"
            "            AND NOT EXISTS (SELECT 1 FROM inventory_stockmovement sm WHERE sm.vehicle_expense_id=e.id AND sm.movement_type='RETURN_IN')\n"
            "            AND (e.created_at>first_recovery OR (c.created_at>first_recovery AND NOT c.is_post_recovery_reconciled))) THEN",
        ),
    ]
    for old, new in rev_replacements:
        assert rev_sql.count(old) == 1, f"Expected 1 match in rev_sql for: {old!r}"
        rev_sql = rev_sql.replace(old, new, 1)

    return pay_sql + "\n" + rev_sql


def _build_other_investment_guards_sql():
    m0060 = import_module("apps.investment.migrations.0060_part2_sql_trigger_parity").FORWARD_SQL
    m0062 = import_module("apps.investment.migrations.0062_fund_credit_edit_and_reversal")
    patched_0061 = m0062._build_patched_0061_sql()

    # 1. investment_vehicle_result_scope_guard (from 0060)
    res_scope = m0060[
        m0060.index("CREATE OR REPLACE FUNCTION investment_vehicle_result_scope_guard()") : m0060.index(
            "CREATE OR REPLACE FUNCTION investment_credit_available("
        )
    ]
    res_old = "       OR vr_module IS DISTINCT FROM 'vehicle_management'"
    res_new = (
        "       OR vr_module IS DISTINCT FROM 'vehicle_management'\n"
        "       OR EXISTS (SELECT 1 FROM vehicles_vehiclesalereversal sr WHERE sr.sale_id = NEW.sale_id)"
    )
    assert res_scope.count(res_old) == 1
    res_scope = res_scope.replace(res_old, res_new, 1)

    # 2. investor_exit_profit_payment_guard & investor_exit_loss_application_guard & investment_assert_profit_loss_offset_bounds (from 0062 patched 0061)
    exit_and_offset = patched_0061[
        patched_0061.index("CREATE OR REPLACE FUNCTION investor_exit_profit_payment_guard()") :
    ]
    eo_replacements = [
        # investor_exit_profit_payment_guard: exclude reversed credits from principal available checks + exclude reversed sales in v_loss_due
        (
            "    IF EXISTS (\n"
            "        SELECT 1 FROM investment_investorfundcredit c\n"
            "        WHERE c.tenant_id=NEW.tenant_id\n"
            "          AND COALESCE((SELECT x.to_investor_id FROM investment_investorfundcreditcorrection x\n"
            "                        WHERE x.credit_id=c.id ORDER BY x.version DESC,x.id DESC LIMIT 1), c.investor_id)=position_investor\n"
            "          AND investment_credit_available(c.id) IS NULL\n"
            "    ) THEN\n"
            "        RAISE EXCEPTION 'Exit Profit payment requires Fund source review' USING ERRCODE='23514';\n"
            "    END IF;\n"
            "    SELECT COALESCE(SUM(investment_credit_available(c.id)),0) INTO v_principal_available\n"
            "      FROM investment_investorfundcredit c\n"
            "      WHERE c.tenant_id=NEW.tenant_id\n"
            "        AND COALESCE((SELECT x.to_investor_id FROM investment_investorfundcreditcorrection x\n"
            "                      WHERE x.credit_id=c.id ORDER BY x.version DESC,x.id DESC LIMIT 1), c.investor_id)=position_investor;\n"
            "    SELECT COALESCE(SUM(GREATEST(ABS(v.investor_share_amount)\n"
            "        - COALESCE((SELECT SUM(o.amount) FROM investment_investorprofitlossoffset o WHERE o.tenant_id=NEW.tenant_id AND o.loss_result_id=v.id),0)\n"
            "        - COALESCE((SELECT SUM(a.amount) FROM investment_investorexitlossapplication a\n"
            "                    WHERE a.tenant_id=NEW.tenant_id AND a.loss_result_id=v.id),0),0)),0)\n"
            "      INTO v_loss_due\n"
            "      FROM investment_vehicleresultconfirmation v\n"
            "      WHERE v.tenant_id=NEW.tenant_id AND v.investor_id=position_investor AND v.result_kind='LOSS'\n"
            "        AND NOT EXISTS (SELECT 1 FROM investment_vehicleresultconfirmation newer\n"
            "                        WHERE newer.tenant_id=v.tenant_id AND newer.sale_id=v.sale_id AND newer.version>v.version);",
            "    IF EXISTS (\n"
            "        SELECT 1 FROM investment_investorfundcredit c\n"
            "        WHERE c.tenant_id=NEW.tenant_id\n"
            "          AND NOT EXISTS (SELECT 1 FROM investment_investorfundcreditreversal cr WHERE cr.credit_id=c.id)\n"
            "          AND COALESCE((SELECT x.to_investor_id FROM investment_investorfundcreditcorrection x\n"
            "                        WHERE x.credit_id=c.id ORDER BY x.version DESC,x.id DESC LIMIT 1), c.investor_id)=position_investor\n"
            "          AND investment_credit_available(c.id) IS NULL\n"
            "    ) THEN\n"
            "        RAISE EXCEPTION 'Exit Profit payment requires Fund source review' USING ERRCODE='23514';\n"
            "    END IF;\n"
            "    SELECT COALESCE(SUM(investment_credit_available(c.id)),0) INTO v_principal_available\n"
            "      FROM investment_investorfundcredit c\n"
            "      WHERE c.tenant_id=NEW.tenant_id\n"
            "        AND NOT EXISTS (SELECT 1 FROM investment_investorfundcreditreversal cr WHERE cr.credit_id=c.id)\n"
            "        AND COALESCE((SELECT x.to_investor_id FROM investment_investorfundcreditcorrection x\n"
            "                      WHERE x.credit_id=c.id ORDER BY x.version DESC,x.id DESC LIMIT 1), c.investor_id)=position_investor;\n"
            "    SELECT COALESCE(SUM(GREATEST(ABS(v.investor_share_amount)\n"
            "        - COALESCE((SELECT SUM(o.amount) FROM investment_investorprofitlossoffset o WHERE o.tenant_id=NEW.tenant_id AND o.loss_result_id=v.id),0)\n"
            "        - COALESCE((SELECT SUM(a.amount) FROM investment_investorexitlossapplication a\n"
            "                    WHERE a.tenant_id=NEW.tenant_id AND a.loss_result_id=v.id),0),0)),0)\n"
            "      INTO v_loss_due\n"
            "      FROM investment_vehicleresultconfirmation v\n"
            "      WHERE v.tenant_id=NEW.tenant_id AND v.investor_id=position_investor AND v.result_kind='LOSS'\n"
            "        AND NOT EXISTS (SELECT 1 FROM vehicles_vehiclesalereversal sr WHERE sr.sale_id=v.sale_id)\n"
            "        AND NOT EXISTS (SELECT 1 FROM investment_vehicleresultconfirmation newer\n"
            "                        WHERE newer.tenant_id=v.tenant_id AND newer.sale_id=v.sale_id AND newer.version>v.version);",
        ),
        # investor_exit_loss_application_guard: exclude reversed credits
        (
            "        IF EXISTS (SELECT 1 FROM investment_investorfundcredit c\n"
            "                   WHERE c.tenant_id=NEW.tenant_id\n"
            "                     AND COALESCE((SELECT x.to_investor_id FROM investment_investorfundcreditcorrection x\n"
            "                                   WHERE x.credit_id=c.id ORDER BY x.version DESC,x.id DESC LIMIT 1), c.investor_id)=exit_investor\n"
            "                     AND investment_credit_available(c.id) IS NULL) THEN\n"
            "            RAISE EXCEPTION 'Exit Loss direct receipt requires Fund source review' USING ERRCODE='23514';\n"
            "        END IF;\n"
            "        SELECT COALESCE(SUM(investment_credit_available(c.id)),0) INTO fund_available\n"
            "          FROM investment_investorfundcredit c\n"
            "          WHERE c.tenant_id=NEW.tenant_id\n"
            "            AND COALESCE((SELECT x.to_investor_id FROM investment_investorfundcreditcorrection x\n"
            "                          WHERE x.credit_id=c.id ORDER BY x.version DESC,x.id DESC LIMIT 1), c.investor_id)=exit_investor;",
            "        IF EXISTS (SELECT 1 FROM investment_investorfundcredit c\n"
            "                   WHERE c.tenant_id=NEW.tenant_id\n"
            "                     AND NOT EXISTS (SELECT 1 FROM investment_investorfundcreditreversal cr WHERE cr.credit_id=c.id)\n"
            "                     AND COALESCE((SELECT x.to_investor_id FROM investment_investorfundcreditcorrection x\n"
            "                                   WHERE x.credit_id=c.id ORDER BY x.version DESC,x.id DESC LIMIT 1), c.investor_id)=exit_investor\n"
            "                     AND investment_credit_available(c.id) IS NULL) THEN\n"
            "            RAISE EXCEPTION 'Exit Loss direct receipt requires Fund source review' USING ERRCODE='23514';\n"
            "        END IF;\n"
            "        SELECT COALESCE(SUM(investment_credit_available(c.id)),0) INTO fund_available\n"
            "          FROM investment_investorfundcredit c\n"
            "          WHERE c.tenant_id=NEW.tenant_id\n"
            "            AND NOT EXISTS (SELECT 1 FROM investment_investorfundcreditreversal cr WHERE cr.credit_id=c.id)\n"
            "            AND COALESCE((SELECT x.to_investor_id FROM investment_investorfundcreditcorrection x\n"
            "                          WHERE x.credit_id=c.id ORDER BY x.version DESC,x.id DESC LIMIT 1), c.investor_id)=exit_investor;",
        ),
        # investment_assert_profit_loss_offset_bounds: exclude reversed sales + include deal profit payments across all current results
        (
            "         WHERE current_loss.id = v_loss_result_id AND current_loss.tenant_id = v_tenant_id\n"
            "           AND current_loss.investor_id = v_investor_id AND current_loss.result_kind = 'LOSS'",
            "         WHERE current_loss.id = v_loss_result_id AND current_loss.tenant_id = v_tenant_id\n"
            "           AND current_loss.investor_id = v_investor_id AND current_loss.result_kind = 'LOSS'\n"
            "           AND NOT EXISTS (SELECT 1 FROM vehicles_vehiclesalereversal sr WHERE sr.sale_id = current_loss.sale_id)",
        ),
        (
            "         WHERE result.id = v_profit_result_id AND result.tenant_id = v_tenant_id\n"
            "           AND result.investor_id = v_investor_id AND result.result_kind = 'PROFIT';",
            "         WHERE result.id = v_profit_result_id AND result.tenant_id = v_tenant_id\n"
            "           AND result.investor_id = v_investor_id AND result.result_kind = 'PROFIT'\n"
            "           AND NOT EXISTS (SELECT 1 FROM vehicles_vehiclesalereversal sr WHERE sr.sale_id = result.sale_id);",
        ),
        (
            "                WHERE v.tenant_id = v_tenant_id\n"
            "                  AND v.investor_id = v_investor_id\n"
            "                  AND (s.sold_at AT TIME ZONE 'Asia/Kolkata')::date BETWEEN v_period_start AND v_period_end\n"
            "                ORDER BY v.sale_id, v.version DESC, v.id DESC\n"
            "            )\n"
            "            SELECT\n"
            "                COALESCE((SELECT SUM(pl.investor_share_amount) FROM period_latest pl WHERE pl.result_kind = 'PROFIT'), 0),\n"
            "                COALESCE((SELECT SUM(p.amount)\n"
            "                          FROM investment_investorvehicleprofitpayment p\n"
            "                          JOIN investment_vehicleresultconfirmation res ON res.id = p.result_confirmation_id\n"
            "                          WHERE p.tenant_id = v_tenant_id AND p.investor_id = v_investor_id\n"
            "                            AND res.sale_id IN (SELECT pl.sale_id FROM period_latest pl WHERE pl.result_kind = 'PROFIT')), 0),",
            "                WHERE v.tenant_id = v_tenant_id\n"
            "                  AND v.investor_id = v_investor_id\n"
            "                  AND NOT EXISTS (SELECT 1 FROM vehicles_vehiclesalereversal sr WHERE sr.sale_id = s.id)\n"
            "                  AND (s.sold_at AT TIME ZONE 'Asia/Kolkata')::date BETWEEN v_period_start AND v_period_end\n"
            "                ORDER BY v.sale_id, v.version DESC, v.id DESC\n"
            "            )\n"
            "            SELECT\n"
            "                COALESCE((SELECT SUM(pl.investor_share_amount) FROM period_latest pl WHERE pl.result_kind = 'PROFIT'), 0),\n"
            "                COALESCE((SELECT SUM(p.amount)\n"
            "                          FROM investment_investorvehicleprofitpayment p\n"
            "                          JOIN investment_vehicleresultconfirmation res ON res.id = p.result_confirmation_id\n"
            "                          WHERE p.tenant_id = v_tenant_id AND p.investor_id = v_investor_id\n"
            "                            AND res.sale_id IN (SELECT pl.sale_id FROM period_latest pl)), 0),",
        ),
    ]
    for old, new in eo_replacements:
        assert exit_and_offset.count(old) == 1, f"Expected 1 match in exit_and_offset for: {old!r}"
        exit_and_offset = exit_and_offset.replace(old, new, 1)

    return res_scope + "\n" + exit_and_offset


NEW_GUARDS_SQL = r"""
CREATE OR REPLACE FUNCTION capital_recovery_scope_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE sale_company uuid; investor_company uuid; v_module text; v_state text; v_company uuid;
BEGIN
    SELECT tenant_id INTO sale_company FROM vehicles_vehiclesale WHERE id = NEW.sale_id FOR UPDATE;
    IF sale_company IS DISTINCT FROM NEW.tenant_id
       OR EXISTS (SELECT 1 FROM vehicles_vehiclesalereversal sr WHERE sr.sale_id = NEW.sale_id) THEN
        RAISE EXCEPTION 'Capital recovery source or Sale status is invalid' USING ERRCODE='23514';
    END IF;
    IF NEW.investor_id IS NOT NULL THEN
        SELECT tenant_id INTO investor_company FROM investment_investor WHERE id = NEW.investor_id;
    END IF;
    IF (NEW.investor_id IS NOT NULL AND investor_company IS DISTINCT FROM NEW.tenant_id) OR
       NEW.source_version !~ '^[0-9a-f]{64}$' OR NEW.funding_version !~ '^[0-9a-f]{64}$' OR btrim(NEW.reason) = '' THEN
        RAISE EXCEPTION 'Capital recovery source, Company, Investor or reason is invalid' USING ERRCODE='23514';
    END IF;
    SELECT tenant_id, module_code, state INTO v_company, v_module, v_state FROM tenants_companymodulestate WHERE id=NEW.investment_revision_id;
    IF v_company IS DISTINCT FROM NEW.tenant_id OR v_module IS DISTINCT FROM 'investment' OR v_state IS DISTINCT FROM 'enabled' THEN
        RAISE EXCEPTION 'Recovery requires enabled same-Company Investment revision' USING ERRCODE='23514';
    END IF;
    SELECT tenant_id, module_code, state INTO v_company, v_module, v_state FROM tenants_companymodulestate WHERE id=NEW.vehicle_revision_id;
    IF v_company IS DISTINCT FROM NEW.tenant_id OR v_module IS DISTINCT FROM 'vehicle_management' OR v_state IS DISTINCT FROM 'enabled' THEN
        RAISE EXCEPTION 'Recovery requires enabled same-Company Vehicle revision' USING ERRCODE='23514';
    END IF;
    SELECT tenant_id, module_code, state INTO v_company, v_module, v_state FROM tenants_companymodulestate WHERE id=NEW.accounting_revision_id;
    IF v_company IS DISTINCT FROM NEW.tenant_id OR v_module IS DISTINCT FROM 'accounting' OR v_state IS DISTINCT FROM 'enabled' THEN
        RAISE EXCEPTION 'Recovery requires enabled same-Company Accounting revision' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END; $$;

CREATE OR REPLACE FUNCTION principal_refund_debit_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE refund_company uuid; refund_sale uuid; recovery_company uuid; recovery_sale uuid;
        recovery_investor uuid; fund_company uuid; fund_owner uuid;
BEGIN
    SELECT tenant_id, sale_id INTO refund_company, refund_sale FROM vehicles_vehiclesalerefund WHERE id=NEW.refund_id;
    SELECT r.tenant_id, r.sale_id, r.investor_id INTO recovery_company, recovery_sale, recovery_investor
      FROM investment_vehiclecapitalrecoverycreditallocation a
      JOIN investment_vehiclecapitalrecovery r ON r.id=a.recovery_id
     WHERE a.id=NEW.recovery_allocation_id
       AND NOT EXISTS (SELECT 1 FROM investment_vehiclecapitalrecoveryreversal rr WHERE rr.recovery_id=r.id);
    SELECT c.tenant_id, COALESCE((SELECT x.to_investor_id FROM investment_investorfundcreditcorrection x
        WHERE x.credit_id=c.id ORDER BY x.version DESC,x.id DESC LIMIT 1),c.investor_id)
      INTO fund_company, fund_owner FROM investment_investorfundcredit c WHERE c.id=NEW.fund_credit_id FOR UPDATE;
    IF refund_company IS DISTINCT FROM NEW.tenant_id OR recovery_company IS DISTINCT FROM NEW.tenant_id
       OR fund_company IS DISTINCT FROM NEW.tenant_id OR fund_owner IS DISTINCT FROM recovery_investor
       OR refund_sale IS DISTINCT FROM recovery_sale
       OR EXISTS (SELECT 1 FROM vehicles_vehiclesalereversal sr WHERE sr.sale_id=refund_sale)
       OR EXISTS (SELECT 1 FROM investment_investorfundcreditreversal cr WHERE cr.credit_id=NEW.fund_credit_id) THEN
        RAISE EXCEPTION 'Principal refund debit must link active same-Company Sale and credit sources' USING ERRCODE='23514';
    END IF;
    PERFORM 1 FROM vehicles_vehiclesale WHERE id=refund_sale FOR UPDATE;
    RETURN NEW;
END; $$;

CREATE OR REPLACE FUNCTION principal_refund_class_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM vehicles_vehiclesalerefund r
         WHERE r.id=NEW.refund_id AND r.tenant_id=NEW.tenant_id AND r.actor_id=NEW.actor_id
           AND NOT EXISTS (SELECT 1 FROM vehicles_vehiclesalereversal sr WHERE sr.sale_id=r.sale_id)
    ) THEN
        RAISE EXCEPTION 'Refund classification requires active matching Company Sale refund and actor' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END; $$;

CREATE OR REPLACE FUNCTION principal_refund_review_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE sale_uuid uuid; principal numeric; debited numeric; payable numeric;
BEGIN
 PERFORM 1 FROM tenants_tenant WHERE id=NEW.tenant_id FOR UPDATE;
 SELECT r.sale_id INTO sale_uuid FROM investment_vehiclecapitalrecovery r
   WHERE r.id=NEW.recovery_id AND r.tenant_id=NEW.tenant_id AND r.investor_principal>0
     AND NOT EXISTS (SELECT 1 FROM investment_vehiclecapitalrecoveryreversal rr WHERE rr.recovery_id=r.id)
     AND NOT EXISTS (SELECT 1 FROM vehicles_vehiclesalereversal sr WHERE sr.sale_id=r.sale_id);
 IF sale_uuid IS NULL OR NOT EXISTS (SELECT 1 FROM vehicles_vehiclesalecorrection c
    WHERE c.id=NEW.sale_correction_id AND c.sale_id=sale_uuid AND c.tenant_id=NEW.tenant_id
      AND c.version=(SELECT MAX(version) FROM vehicles_vehiclesalecorrection WHERE sale_id=sale_uuid))
    OR NEW.source_version !~ '^[0-9a-f]{64}$' OR btrim(NEW.reason)='' THEN
  RAISE EXCEPTION 'Principal refund review source mismatch' USING ERRCODE='23514';
 END IF;
 SELECT COALESCE(SUM(r.investor_principal),0) INTO principal FROM investment_vehiclecapitalrecovery r
   WHERE r.sale_id=sale_uuid AND NOT EXISTS (SELECT 1 FROM investment_vehiclecapitalrecoveryreversal rr WHERE rr.recovery_id=r.id);
 SELECT COALESCE(SUM(d.amount),0) INTO debited FROM investment_vehicleprincipalrefunddebit d
   JOIN vehicles_vehiclesalerefund r ON r.id=d.refund_id WHERE r.sale_id=sale_uuid;
 SELECT GREATEST((SELECT COALESCE(SUM(amount),0) FROM vehicles_vehiclesalereceipt WHERE sale_id=sale_uuid)
   -(SELECT COALESCE(SUM(amount),0) FROM vehicles_vehiclesalerefund WHERE sale_id=sale_uuid)-c.sale_price,0)
   INTO payable FROM vehicles_vehiclesalecorrection c WHERE id=NEW.sale_correction_id;
 IF NEW.principal_debited_before IS DISTINCT FROM debited OR NEW.principal_amount>LEAST(principal-debited,payable) THEN
  RAISE EXCEPTION 'Principal refund review exceeds current obligation' USING ERRCODE='23514';
 END IF;
 RETURN NEW;
END; $$;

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
    IF EXISTS (
        SELECT 1 FROM investment_vehicleprincipalrefunddebit d
        LEFT JOIN vehicles_vehiclesalerefund f ON f.id = d.refund_id
        LEFT JOIN investment_vehiclecapitalrecoverycreditallocation a ON a.id = d.recovery_allocation_id
        WHERE d.tenant_id = NEW.tenant_id AND (a.recovery_id = NEW.recovery_id OR f.sale_id = NEW.sale_id)
    ) OR EXISTS (
        SELECT 1 FROM investment_vehiclecapitalrecoveryreview cr
        JOIN investment_vehiclecapitalrecovery r ON r.id = cr.recovery_id
        WHERE cr.tenant_id = NEW.tenant_id AND (cr.recovery_id = NEW.recovery_id OR r.sale_id = NEW.sale_id)
    ) THEN
        RAISE EXCEPTION 'Cannot reverse Capital recovery after principal refund debits or recovery reviews'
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

CREATE OR REPLACE FUNCTION capital_recovery_reversal_review_guard()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM investment_vehicleprincipalrefundreview pr
        JOIN investment_vehiclecapitalrecovery r ON r.id = pr.recovery_id
        WHERE pr.tenant_id = NEW.tenant_id
          AND (pr.recovery_id = NEW.recovery_id OR r.sale_id = NEW.sale_id)
    ) AND NOT EXISTS (
        SELECT 1 FROM vehicles_vehiclesalereversal sr
        WHERE sr.sale_id = NEW.sale_id
    ) THEN
        RAISE EXCEPTION 'Cannot reverse Capital recovery with Sale principal refund review unless the Sale is reversed'
            USING ERRCODE = '23514';
    END IF;
    RETURN NULL;
END;
$$;

CREATE CONSTRAINT TRIGGER capital_recovery_reversal_review_deferred
AFTER INSERT ON investment_vehiclecapitalrecoveryreversal
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION capital_recovery_reversal_review_guard();

CREATE OR REPLACE FUNCTION investment_recovery_lot_allocation_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE company_uuid uuid; owner_uuid uuid; available numeric; net_available numeric; has_null boolean;
BEGIN
    SELECT c.tenant_id, COALESCE((SELECT x.to_investor_id FROM investment_investorfundcreditcorrection x
           WHERE x.credit_id=c.id ORDER BY x.version DESC,x.id DESC LIMIT 1),c.investor_id)
      INTO company_uuid,owner_uuid FROM investment_investorfundcredit c WHERE c.id=NEW.credit_id;
    IF company_uuid IS NULL OR company_uuid IS DISTINCT FROM NEW.tenant_id THEN
        RAISE EXCEPTION 'Fund allocation Company mismatch' USING ERRCODE='23514';
    END IF;
    IF EXISTS (SELECT 1 FROM investment_investorfundcreditreversal cr WHERE cr.credit_id=NEW.credit_id) THEN
        RAISE EXCEPTION 'Cannot allocate to a reversed Fund credit' USING ERRCODE='23514';
    END IF;
    PERFORM 1 FROM tenants_tenant WHERE id=company_uuid FOR UPDATE;
    PERFORM 1 FROM investment_investorfundcredit WHERE id=NEW.credit_id FOR UPDATE;
    IF TG_TABLE_NAME = 'investment_investorprincipalreturnallocation' THEN
        available := investment_credit_available(NEW.credit_id);
        SELECT COALESCE(bool_or(investment_credit_available(c.id) IS NULL), FALSE),
               COALESCE(SUM(investment_credit_available(c.id)), 0)
          INTO has_null, net_available
          FROM investment_investorfundcredit c
         WHERE c.tenant_id = company_uuid
           AND NOT EXISTS (SELECT 1 FROM investment_investorfundcreditreversal cr WHERE cr.credit_id = c.id)
           AND COALESCE((SELECT x.to_investor_id FROM investment_investorfundcreditcorrection x
                         WHERE x.credit_id=c.id ORDER BY x.version DESC,x.id DESC LIMIT 1), c.investor_id) = owner_uuid;
        IF available IS NULL OR available <= 0 OR NEW.amount > available
           OR has_null OR net_available <= 0 OR NEW.amount > net_available THEN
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

CREATE OR REPLACE FUNCTION investor_exit_loss_allocation_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE app_company uuid; credit_company uuid; app_investor uuid; app_source text; app_actor uuid; owner_uuid uuid;
        available numeric; net_available numeric; has_null boolean;
BEGIN
    SELECT a.tenant_id,e.investor_id,a.source,a.actor_id INTO app_company,app_investor,app_source,app_actor
      FROM investment_investorexitlossapplication a JOIN investment_investorexitrequest e ON e.id=a.exit_request_id
      WHERE a.id=NEW.application_id;
    SELECT c.tenant_id,COALESCE((SELECT x.to_investor_id FROM investment_investorfundcreditcorrection x
      WHERE x.credit_id=c.id ORDER BY x.version DESC,x.id DESC LIMIT 1),c.investor_id)
      INTO credit_company,owner_uuid FROM investment_investorfundcredit c WHERE c.id=NEW.credit_id;
    IF app_source IS DISTINCT FROM 'AVAILABLE_FUND' OR app_company IS DISTINCT FROM NEW.tenant_id
       OR credit_company IS DISTINCT FROM NEW.tenant_id OR owner_uuid IS DISTINCT FROM app_investor
       OR app_actor IS DISTINCT FROM NEW.actor_id
       OR EXISTS (SELECT 1 FROM investment_investorfundcreditreversal cr WHERE cr.credit_id=NEW.credit_id) THEN
        RAISE EXCEPTION 'Exit Loss Fund allocation source, credit state, or owner mismatch' USING ERRCODE='23514';
    END IF;
    PERFORM 1 FROM tenants_tenant WHERE id=NEW.tenant_id FOR UPDATE;
    PERFORM 1 FROM investment_investorfundcredit WHERE id=NEW.credit_id FOR UPDATE;
    available := investment_credit_available(NEW.credit_id);
    SELECT COALESCE(bool_or(investment_credit_available(c.id) IS NULL), FALSE),
           COALESCE(SUM(investment_credit_available(c.id)), 0)
      INTO has_null, net_available
      FROM investment_investorfundcredit c
     WHERE c.tenant_id = NEW.tenant_id
       AND NOT EXISTS (SELECT 1 FROM investment_investorfundcreditreversal cr WHERE cr.credit_id = c.id)
       AND COALESCE((SELECT x.to_investor_id FROM investment_investorfundcreditcorrection x
                     WHERE x.credit_id=c.id ORDER BY x.version DESC,x.id DESC LIMIT 1), c.investor_id) = owner_uuid;
    IF available IS NULL OR available <= 0 OR NEW.amount > available
       OR has_null OR net_available <= 0 OR NEW.amount > net_available THEN
        RAISE EXCEPTION 'Exit Loss allocation exceeds unreserved Available Fund' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END; $$;

CREATE OR REPLACE FUNCTION investor_fund_use_allocation_current_owner_guard()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    u_company uuid;
    u_investor uuid;
    c_company uuid;
    c_owner uuid;
    c_branch uuid;
    c_original_owner uuid;
BEGIN
    SELECT tenant_id, investor_id INTO u_company, u_investor
      FROM investment_investorfunduse WHERE id = NEW.fund_use_id;
    SELECT tenant_id, investor_id, branch_id
      INTO c_company, c_original_owner, c_branch
      FROM investment_investorfundcredit WHERE id = NEW.credit_id FOR UPDATE;
    SELECT COALESCE((
        SELECT correction.to_investor_id
          FROM investment_investorfundcreditcorrection correction
         WHERE correction.credit_id = NEW.credit_id
         ORDER BY correction.version DESC LIMIT 1
    ), c_original_owner) INTO c_owner;
    IF u_company IS DISTINCT FROM NEW.tenant_id
       OR c_company IS DISTINCT FROM NEW.tenant_id
       OR u_investor IS DISTINCT FROM c_owner
       OR EXISTS (SELECT 1 FROM investment_investorfundcreditreversal cr WHERE cr.credit_id = NEW.credit_id) THEN
        RAISE EXCEPTION 'Fund-use allocation must link active same-Company records under the current credit attribution'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION investor_fund_use_adjustment_current_owner_guard()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    v_credit_company uuid;
    v_credit_investor uuid;
    v_credit_original_investor uuid;
    v_credit_amount numeric;
    v_revision_company uuid;
    v_revision_module text;
    v_revision_state text;
    v_source_company uuid;
    v_source_investor uuid;
    v_prior_source_investor uuid;
    v_source_purchase uuid;
    v_source_expense uuid;
    v_source_used numeric;
BEGIN
    SELECT tenant_id, investor_id, amount
      INTO v_credit_company, v_credit_original_investor, v_credit_amount
      FROM investment_investorfundcredit WHERE id = NEW.credit_id FOR UPDATE;
    IF EXISTS (SELECT 1 FROM investment_investorfundcreditreversal cr WHERE cr.credit_id = NEW.credit_id) THEN
        RAISE EXCEPTION 'Cannot adjust Fund-use on a reversed Fund credit'
            USING ERRCODE = '23514';
    END IF;
    SELECT COALESCE((
        SELECT correction.to_investor_id FROM investment_investorfundcreditcorrection correction
         WHERE correction.credit_id = NEW.credit_id ORDER BY correction.version DESC LIMIT 1
    ), v_credit_original_investor) INTO v_credit_investor;
    SELECT tenant_id, module_code, state
      INTO v_revision_company, v_revision_module, v_revision_state
      FROM tenants_companymodulestate WHERE id = NEW.module_revision_id;
    IF v_revision_company IS DISTINCT FROM NEW.tenant_id
       OR v_revision_module IS DISTINCT FROM 'investment'
       OR v_revision_state IS DISTINCT FROM 'enabled'
       OR v_credit_company IS DISTINCT FROM NEW.tenant_id THEN
        RAISE EXCEPTION 'Fund-use correction requires a same-Company credit and enabled Investment revision'
            USING ERRCODE = '23514';
    END IF;
    v_prior_source_investor := NULL;
    IF NEW.purchase_correction_id IS NOT NULL THEN
        SELECT c.tenant_id, c.purchase_id,
               CASE WHEN c.has_investor_override THEN c.investor_id
                    ELSE COALESCE((
                        SELECT pc.investor_id
                          FROM vehicles_vehiclepurchasecorrection pc
                         WHERE pc.purchase_id = c.purchase_id AND pc.has_investor_override
                           AND (pc.version < c.version OR (pc.version = c.version AND pc.id < c.id))
                         ORDER BY pc.version DESC, pc.id DESC LIMIT 1
                    ), p.investor_id) END,
               CASE WHEN c.has_investor_override THEN COALESCE((
                        SELECT pc.investor_id
                          FROM vehicles_vehiclepurchasecorrection pc
                         WHERE pc.purchase_id = c.purchase_id AND pc.has_investor_override
                           AND (pc.version < c.version OR (pc.version = c.version AND pc.id < c.id))
                         ORDER BY pc.version DESC, pc.id DESC LIMIT 1
                    ), p.investor_id)
                    ELSE NULL END
          INTO v_source_company, v_source_purchase, v_source_investor, v_prior_source_investor
          FROM vehicles_vehiclepurchasecorrection c
          JOIN vehicles_vehiclepurchase p ON p.id = c.purchase_id
         WHERE c.id = NEW.purchase_correction_id;
    ELSIF NEW.expense_correction_id IS NOT NULL THEN
        SELECT c.tenant_id, c.expense_id,
               CASE WHEN c.has_investor_override THEN c.investor_id
                    ELSE COALESCE((
                        SELECT ec.investor_id
                          FROM vehicles_vehicleexpensecorrection ec
                         WHERE ec.expense_id = c.expense_id AND ec.has_investor_override
                           AND (ec.version < c.version OR (ec.version = c.version AND ec.id < c.id))
                         ORDER BY ec.version DESC, ec.id DESC LIMIT 1
                    ), e.investor_id) END,
               CASE WHEN c.has_investor_override THEN COALESCE((
                        SELECT ec.investor_id
                          FROM vehicles_vehicleexpensecorrection ec
                         WHERE ec.expense_id = c.expense_id AND ec.has_investor_override
                           AND (ec.version < c.version OR (ec.version = c.version AND ec.id < c.id))
                         ORDER BY ec.version DESC, ec.id DESC LIMIT 1
                    ), e.investor_id)
                    ELSE NULL END
          INTO v_source_company, v_source_expense, v_source_investor, v_prior_source_investor
          FROM vehicles_vehicleexpensecorrection c
          JOIN vehicles_vehicleexpense e ON e.id = c.expense_id
         WHERE c.id = NEW.expense_correction_id;
    ELSIF NEW.expense_reversal_id IS NOT NULL THEN
        SELECT er.tenant_id, er.expense_id, NULL,
               COALESCE((
                   SELECT ec.investor_id
                     FROM vehicles_vehicleexpensecorrection ec
                    WHERE ec.expense_id = er.expense_id AND ec.has_investor_override
                    ORDER BY ec.version DESC, ec.id DESC LIMIT 1
               ), e.investor_id)
          INTO v_source_company, v_source_expense, v_source_investor, v_prior_source_investor
          FROM vehicles_vehicleexpensereversal er
          JOIN vehicles_vehicleexpense e ON e.id = er.expense_id
         WHERE er.id = NEW.expense_reversal_id;
    ELSE
        SELECT ef.tenant_id, ef.expense_id, NULL,
               COALESCE((
                   SELECT ec.investor_id
                     FROM vehicles_vehicleexpensecorrection ec
                    WHERE ec.expense_id = ef.expense_id AND ec.has_investor_override
                    ORDER BY ec.version DESC, ec.id DESC LIMIT 1
               ), e.investor_id)
          INTO v_source_company, v_source_expense, v_source_investor, v_prior_source_investor
          FROM vehicles_vehicleexpenserefund ef
          JOIN vehicles_vehicleexpense e ON e.id = ef.expense_id
         WHERE ef.id = NEW.expense_refund_id;
    END IF;
    IF v_source_company IS DISTINCT FROM NEW.tenant_id
       OR (
           NEW.amount_delta >= 0
           AND v_credit_investor IS DISTINCT FROM v_source_investor
       )
       OR (
           NEW.amount_delta < 0
           AND v_credit_investor IS DISTINCT FROM v_source_investor
           AND (v_prior_source_investor IS NULL OR v_credit_investor IS DISTINCT FROM v_prior_source_investor)
       ) THEN
        RAISE EXCEPTION 'Fund-use correction credit must match the source Company and current Investor attribution'
            USING ERRCODE = '23514';
    END IF;
    SELECT COALESCE(SUM(a.amount), 0) + COALESCE((
               SELECT SUM(x.amount_delta) FROM investment_investorfunduseadjustment x
               LEFT JOIN vehicles_vehiclepurchasecorrection pc ON pc.id = x.purchase_correction_id
               LEFT JOIN vehicles_vehicleexpensecorrection ec ON ec.id = x.expense_correction_id
               LEFT JOIN vehicles_vehicleexpensereversal er ON er.id = x.expense_reversal_id
               LEFT JOIN vehicles_vehicleexpenserefund ef ON ef.id = x.expense_refund_id
               WHERE x.tenant_id = NEW.tenant_id AND x.credit_id = NEW.credit_id
                 AND ((v_source_purchase IS NOT NULL AND pc.purchase_id = v_source_purchase)
                   OR (v_source_expense IS NOT NULL AND (ec.expense_id = v_source_expense OR er.expense_id = v_source_expense OR ef.expense_id = v_source_expense)))), 0)
      INTO v_source_used
      FROM investment_investorfunduseallocation a
      JOIN investment_investorfunduse u ON u.id = a.fund_use_id
     WHERE a.tenant_id = NEW.tenant_id AND a.credit_id = NEW.credit_id
       AND ((v_source_purchase IS NOT NULL AND u.purchase_id = v_source_purchase)
         OR (v_source_expense IS NOT NULL AND u.expense_id = v_source_expense));
    IF NEW.amount_delta < 0 AND -NEW.amount_delta > v_source_used THEN
        RAISE EXCEPTION 'Fund-use release exceeds this Vehicle source allocation'
            USING ERRCODE = '23514';
    END IF;
    IF NEW.amount_delta > 0 THEN
        IF investment_credit_available(NEW.credit_id) IS NULL THEN
            RAISE EXCEPTION 'Fund-use increase requires resolved Investor Fund review'
                USING ERRCODE = '23514';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION investor_fund_credit_correction_insert_guard()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    v_company uuid;
    v_branch uuid;
    v_original_investor uuid;
    v_current_investor uuid;
    v_amount numeric;
    v_effective_at timestamptz;
    v_expected_version integer;
    v_from_company uuid;
    v_to_company uuid;
    v_revision_company uuid;
    v_revision_module text;
    v_revision_state text;
BEGIN
    SELECT c.tenant_id, c.branch_id, c.investor_id,
           COALESCE((SELECT a.new_amount FROM investment_investorfundcreditamendment a
                      WHERE a.credit_id = c.id ORDER BY a.version DESC, a.id DESC LIMIT 1), c.amount),
           COALESCE((SELECT a.new_effective_at FROM investment_investorfundcreditamendment a
                      WHERE a.credit_id = c.id ORDER BY a.version DESC, a.id DESC LIMIT 1), c.effective_at)
      INTO v_company, v_branch, v_original_investor, v_amount, v_effective_at
      FROM investment_investorfundcredit c WHERE c.id = NEW.credit_id FOR UPDATE;
    IF EXISTS (SELECT 1 FROM investment_investorfundcreditreversal cr WHERE cr.credit_id = NEW.credit_id) THEN
        RAISE EXCEPTION 'Cannot correct attribution of a reversed Fund credit'
            USING ERRCODE = '23514';
    END IF;
    SELECT COALESCE((
        SELECT correction.to_investor_id
          FROM investment_investorfundcreditcorrection correction
         WHERE correction.credit_id = NEW.credit_id
         ORDER BY correction.version DESC
         LIMIT 1
    ), v_original_investor) INTO v_current_investor;
    SELECT COALESCE(MAX(version), 0) + 1 INTO v_expected_version
      FROM investment_investorfundcreditcorrection
     WHERE credit_id = NEW.credit_id;
    SELECT tenant_id INTO v_from_company FROM investment_investor WHERE id = NEW.from_investor_id;
    SELECT tenant_id INTO v_to_company FROM investment_investor WHERE id = NEW.to_investor_id;
    SELECT tenant_id, module_code, state
      INTO v_revision_company, v_revision_module, v_revision_state
      FROM tenants_companymodulestate WHERE id = NEW.module_revision_id;

    IF v_company IS DISTINCT FROM NEW.tenant_id
       OR v_from_company IS DISTINCT FROM NEW.tenant_id
       OR v_to_company IS DISTINCT FROM NEW.tenant_id
       OR NEW.from_investor_id IS DISTINCT FROM v_current_investor
       OR NEW.from_investor_id = NEW.to_investor_id
       OR NEW.amount IS DISTINCT FROM v_amount
       OR NEW.effective_at IS DISTINCT FROM v_effective_at
       OR NEW.version IS DISTINCT FROM v_expected_version
       OR btrim(NEW.reason) = ''
       OR v_revision_company IS DISTINCT FROM NEW.tenant_id
       OR v_revision_module IS DISTINCT FROM 'investment'
       OR v_revision_state IS DISTINCT FROM 'enabled'
       OR NOT EXISTS (
           SELECT 1 FROM accounting_accountingsourcelink source_link
            WHERE source_link.investor_fund_credit_id = NEW.credit_id
              AND source_link.tenant_id = NEW.tenant_id
       ) THEN
        RAISE EXCEPTION 'Fund Credit correction must be a full same-Company, audited correction of a linked enabled credit'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION investment_assert_return_shape()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    v_return_id uuid;
    v_return_amount numeric;
    v_allocation_total numeric;
    v_allocation_count bigint;
    v_credit_id uuid;
    v_credit_amount numeric;
    v_credited numeric;
BEGIN
    IF TG_TABLE_NAME = 'investment_investorprincipalreturn' THEN
        v_return_id := NEW.id;
    ELSE
        v_return_id := NEW.principal_return_id;
    END IF;
    SELECT amount INTO v_return_amount
    FROM investment_investorprincipalreturn WHERE id = v_return_id;
    SELECT COALESCE(SUM(amount), 0), COUNT(*)
      INTO v_allocation_total, v_allocation_count
    FROM investment_investorprincipalreturnallocation
    WHERE principal_return_id = v_return_id;
    IF v_allocation_count = 0 OR v_allocation_total <> v_return_amount THEN
        RAISE EXCEPTION 'Principal return must be fully allocated to source Fund credits'
            USING ERRCODE = '23514';
    END IF;
    FOR v_credit_id IN
        SELECT DISTINCT allocation.credit_id
        FROM investment_investorprincipalreturnallocation allocation
        WHERE allocation.principal_return_id = v_return_id
        ORDER BY allocation.credit_id
    LOOP
        PERFORM credit.id FROM investment_investorfundcredit credit
        WHERE credit.id = v_credit_id FOR UPDATE;
        IF EXISTS (SELECT 1 FROM investment_investorfundcreditreversal cr WHERE cr.credit_id = v_credit_id) THEN
            RAISE EXCEPTION 'Principal returns cannot reference a reversed Fund credit'
                USING ERRCODE = '23514';
        END IF;
        SELECT COALESCE(
            (SELECT a.new_amount FROM investment_investorfundcreditamendment a
              WHERE a.credit_id = credit.id ORDER BY a.version DESC, a.id DESC LIMIT 1),
            credit.amount
        ) INTO v_credit_amount
        FROM investment_investorfundcredit credit WHERE credit.id = v_credit_id;
        SELECT COALESCE(SUM(allocation.amount), 0) INTO v_credited
        FROM investment_investorprincipalreturnallocation allocation
        WHERE allocation.credit_id = v_credit_id;
        IF v_credited > v_credit_amount THEN
            RAISE EXCEPTION 'Principal returns cannot exceed their source Fund credit'
                USING ERRCODE = '23514';
        END IF;
    END LOOP;
    RETURN NULL;
END;
$$;

CREATE OR REPLACE FUNCTION investment_append_only_immutable()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Investment history is append-only'
        USING ERRCODE = '23514';
END;
$$;

CREATE TRIGGER investor_profit_share_agreement_immutable
BEFORE UPDATE OR DELETE ON investment_investorprofitshareagreement
FOR EACH ROW EXECUTE FUNCTION investment_append_only_immutable();

CREATE TRIGGER exit_overpayment_disposition_immutable
BEFORE UPDATE OR DELETE ON investment_investorexitoverpaymentdisposition
FOR EACH ROW EXECUTE FUNCTION investment_append_only_immutable();

CREATE TRIGGER exit_overpayment_excess_choice_immutable
BEFORE UPDATE OR DELETE ON investment_investorexitoverpaymentexcesschoice
FOR EACH ROW EXECUTE FUNCTION investment_append_only_immutable();

CREATE TRIGGER exit_overpayment_refund_immutable
BEFORE UPDATE OR DELETE ON investment_investorexitoverpaymentrefund
FOR EACH ROW EXECUTE FUNCTION investment_append_only_immutable();

CREATE TRIGGER exit_overpayment_repayment_immutable
BEFORE UPDATE OR DELETE ON investment_investorexitoverpaymentrepayment
FOR EACH ROW EXECUTE FUNCTION investment_append_only_immutable();

CREATE TRIGGER exit_overpayment_repayment_corr_immutable
BEFORE UPDATE OR DELETE ON investment_investorexitoverpaymentrepaymentcorrection
FOR EACH ROW EXECUTE FUNCTION investment_append_only_immutable();

CREATE TRIGGER investor_interim_reversal_immutable
BEFORE UPDATE OR DELETE ON investment_investorinterimpaymentreversal
FOR EACH ROW EXECUTE FUNCTION investment_append_only_immutable();

CREATE TRIGGER investor_interim_schedule_action_immutable
BEFORE UPDATE OR DELETE ON investment_investorinterimscheduleaction
FOR EACH ROW EXECUTE FUNCTION investment_append_only_immutable();
"""


REVERSE_DROP_SQL = r"""
DROP TRIGGER IF EXISTS investor_interim_schedule_action_immutable ON investment_investorinterimscheduleaction;
DROP TRIGGER IF EXISTS investor_interim_reversal_immutable ON investment_investorinterimpaymentreversal;
DROP TRIGGER IF EXISTS exit_overpayment_repayment_corr_immutable ON investment_investorexitoverpaymentrepaymentcorrection;
DROP TRIGGER IF EXISTS exit_overpayment_repayment_immutable ON investment_investorexitoverpaymentrepayment;
DROP TRIGGER IF EXISTS exit_overpayment_refund_immutable ON investment_investorexitoverpaymentrefund;
DROP TRIGGER IF EXISTS exit_overpayment_excess_choice_immutable ON investment_investorexitoverpaymentexcesschoice;
DROP TRIGGER IF EXISTS exit_overpayment_disposition_immutable ON investment_investorexitoverpaymentdisposition;
DROP TRIGGER IF EXISTS investor_profit_share_agreement_immutable ON investment_investorprofitshareagreement;
DROP FUNCTION IF EXISTS investment_append_only_immutable();
DROP TRIGGER IF EXISTS capital_recovery_reversal_review_deferred ON investment_vehiclecapitalrecoveryreversal;
DROP FUNCTION IF EXISTS capital_recovery_reversal_review_guard();
"""


def _build_reverse_restore_sql():
    m0002 = import_module("apps.investment.migrations.0002_integrity_guards").FORWARD_SQL
    m0007 = import_module("apps.investment.migrations.0007_fund_credit_attribution_correction").FORWARD_SQL
    m0030 = import_module("apps.investment.migrations.0030_vehicle_capital_recovery").FORWARD_SQL
    m0037 = import_module("apps.investment.migrations.0037_principal_refund_review").GUARDS
    m0041 = import_module("apps.investment.migrations.0041_investorexitlossapplication_and_more")
    m0060 = import_module("apps.investment.migrations.0060_part2_sql_trigger_parity").FORWARD_SQL
    m0062 = import_module("apps.investment.migrations.0062_fund_credit_edit_and_reversal")
    m0066 = import_module("apps.investment.migrations.0066_expense_and_recovery_reversal_sql_parity")
    m0067 = import_module("apps.investment.migrations.0067_allow_negative_investor_fund_for_vehicles")

    full_0066 = m0066._build_sql()
    period_to_rev_0066 = full_0066[
        full_0066.index("CREATE OR REPLACE FUNCTION investment_profit_period_source_version(reconciliation_id uuid)") : full_0066.index(
            "CREATE TRIGGER capital_recovery_reversal_scope_insert"
        )
    ]
    res_scope_0060 = m0060[
        m0060.index("CREATE OR REPLACE FUNCTION investment_vehicle_result_scope_guard()") : m0060.index(
            "CREATE OR REPLACE FUNCTION investment_credit_available("
        )
    ]
    patched_0061 = m0062._build_patched_0061_sql()
    exit_offset_0062 = patched_0061[
        patched_0061.index("CREATE OR REPLACE FUNCTION investor_exit_profit_payment_guard()") :
    ]
    cap_scope_0030 = m0030[
        m0030.index("CREATE FUNCTION capital_recovery_scope_guard()") : m0030.index("CREATE TRIGGER capital_recovery_scope_insert")
    ].replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)
    pr_debit_0030 = m0030[
        m0030.index("CREATE FUNCTION principal_refund_debit_guard()") : m0030.index("CREATE TRIGGER principal_refund_debit_insert")
    ].replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)
    pr_class_0030 = m0030[
        m0030.index("CREATE FUNCTION principal_refund_class_guard()") : m0030.index("CREATE TRIGGER principal_refund_class_insert")
    ].replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)
    pr_review_0037 = m0037[
        m0037.index("CREATE FUNCTION principal_refund_review_guard()") : m0037.index("CREATE TRIGGER principal_refund_review_scope")
    ].replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)
    alloc_owner_0007 = m0007[
        m0007.index("CREATE FUNCTION investor_fund_use_allocation_current_owner_guard()") : m0007.index(
            "CREATE TRIGGER investor_fund_use_allocation_current_owner_guard"
        )
    ].replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)
    credit_corr_0007 = m0007[
        m0007.index("CREATE FUNCTION investor_fund_credit_correction_insert_guard()") : m0007.index(
            "CREATE TRIGGER investor_fund_credit_correction_insert_guard"
        )
    ].replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)
    return_shape_0002 = m0002[
        m0002.index("CREATE FUNCTION investment_assert_return_shape()") : m0002.index(
            "CREATE CONSTRAINT TRIGGER investor_return_shape_deferred"
        )
    ].replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)
    exit_loss_alloc_0041 = r"""
CREATE OR REPLACE FUNCTION investor_exit_loss_allocation_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE app_company uuid; credit_company uuid; app_investor uuid; app_source text; app_actor uuid; owner_uuid uuid; available numeric;
BEGIN
    SELECT a.tenant_id,e.investor_id,a.source,a.actor_id INTO app_company,app_investor,app_source,app_actor
      FROM investment_investorexitlossapplication a JOIN investment_investorexitrequest e ON e.id=a.exit_request_id
      WHERE a.id=NEW.application_id;
    SELECT c.tenant_id,COALESCE((SELECT x.to_investor_id FROM investment_investorfundcreditcorrection x
      WHERE x.credit_id=c.id ORDER BY x.version DESC,x.id DESC LIMIT 1),c.investor_id)
      INTO credit_company,owner_uuid FROM investment_investorfundcredit c WHERE c.id=NEW.credit_id;
    IF app_source IS DISTINCT FROM 'AVAILABLE_FUND' OR app_company IS DISTINCT FROM NEW.tenant_id
       OR credit_company IS DISTINCT FROM NEW.tenant_id OR owner_uuid IS DISTINCT FROM app_investor
       OR app_actor IS DISTINCT FROM NEW.actor_id THEN
        RAISE EXCEPTION 'Exit Loss Fund allocation source or owner mismatch' USING ERRCODE='23514';
    END IF;
    PERFORM 1 FROM tenants_tenant WHERE id=NEW.tenant_id FOR UPDATE;
    PERFORM 1 FROM investment_investorfundcredit WHERE id=NEW.credit_id FOR UPDATE;
    available := investment_credit_available(NEW.credit_id);
    IF available IS NULL OR NEW.amount>available THEN
        RAISE EXCEPTION 'Exit Loss allocation exceeds unreserved Available Fund' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END; $$;
"""

    return "\n".join([
        m0067._build_avail_sql(),
        m0067._build_cap_assert_sql(),
        m0067.LOT_GUARD_SQL,
        m0067._build_adj_guard_sql(),
        period_to_rev_0066,
        res_scope_0060,
        exit_offset_0062,
        cap_scope_0030,
        pr_debit_0030,
        pr_class_0030,
        pr_review_0037,
        alloc_owner_0007,
        credit_corr_0007,
        return_shape_0002,
        exit_loss_alloc_0041,
    ])


def install_sql(apps, schema_editor):
    sql = "\n".join([
        _build_avail_sql(),
        _build_cap_assert_sql(),
        _build_period_sql(),
        _build_pay_and_review_sql(),
        _build_other_investment_guards_sql(),
        NEW_GUARDS_SQL,
    ])
    schema_editor.execute(sql, params=None)


def restore_sql(apps, schema_editor):
    schema_editor.execute(REVERSE_DROP_SQL, params=None)
    schema_editor.execute(_build_reverse_restore_sql(), params=None)


class Migration(migrations.Migration):

    dependencies = [
        ("accounting", "0054_phase_a_accounting_guards"),
        ("investment", "0068_remove_investorfunduseadjustment_invest_use_adj_source_ck_and_more"),
        ("vehicles", "0026_vehicle_sale_reversal"),
    ]

    operations = [
        migrations.RunPython(install_sql, restore_sql),
    ]
