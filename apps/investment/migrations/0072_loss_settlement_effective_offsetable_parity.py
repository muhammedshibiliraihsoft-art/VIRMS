"""Wave 2 W2-F04: align PostgreSQL loss settlement triggers with _effective_offsetable_investor_loss."""

from importlib import import_module

from django.db import migrations


EFFECTIVE_OFFSETABLE_LOSS_SQL = """
CREATE OR REPLACE FUNCTION investment_effective_offsetable_investor_loss(loss_result_uuid uuid)
RETURNS numeric LANGUAGE plpgsql AS $$
DECLARE
    v_tenant_id uuid;
    v_vehicle_id uuid;
    v_sale_id uuid;
    v_result_kind text;
    v_raw_investor_loss numeric;
    v_investor_fund_cost numeric;
    v_recovered_investor numeric;
    v_refund_debited numeric;
    v_company_loss_restored numeric;
    v_net_fund_recovered numeric;
    v_principal_loss_in_fund numeric;
BEGIN
    SELECT r.tenant_id, r.vehicle_id, r.sale_id, r.result_kind, ABS(r.investor_share_amount)
      INTO v_tenant_id, v_vehicle_id, v_sale_id, v_result_kind, v_raw_investor_loss
      FROM investment_vehicleresultconfirmation r
     WHERE r.id = loss_result_uuid;

    IF v_tenant_id IS NULL OR v_result_kind IS DISTINCT FROM 'LOSS' THEN
        RETURN 0;
    END IF;

    IF NOT EXISTS (
        SELECT 1
          FROM investment_vehiclecapitalrecovery cr
         WHERE cr.tenant_id = v_tenant_id
           AND cr.sale_id = v_sale_id
           AND NOT EXISTS (
               SELECT 1 FROM investment_vehiclecapitalrecoveryreversal crr
               WHERE crr.recovery_id = cr.id
           )
    ) THEN
        RETURN COALESCE(v_raw_investor_loss, 0);
    END IF;

    SELECT
        COALESCE((
            SELECT SUM(a.amount)
              FROM investment_investorfunduseallocation a
              JOIN investment_investorfunduse u ON u.id = a.fund_use_id
              LEFT JOIN vehicles_vehiclepurchase vp ON vp.id = u.purchase_id
              LEFT JOIN vehicles_vehicleexpense ve ON ve.id = u.expense_id
             WHERE a.tenant_id = v_tenant_id
               AND COALESCE(vp.vehicle_id, ve.vehicle_id) = v_vehicle_id
        ), 0)
        + COALESCE((
            SELECT SUM(adj.amount_delta)
              FROM investment_investorfunduseadjustment adj
              LEFT JOIN vehicles_vehiclepurchasecorrection vpc ON vpc.id = adj.purchase_correction_id
              LEFT JOIN vehicles_vehiclepurchase vp_c ON vp_c.id = vpc.purchase_id
              LEFT JOIN vehicles_vehiclepurchasereversal vpr ON vpr.id = adj.purchase_reversal_id
              LEFT JOIN vehicles_vehiclepurchase vp_r ON vp_r.id = vpr.purchase_id
              LEFT JOIN vehicles_vehicleexpensecorrection vec ON vec.id = adj.expense_correction_id
              LEFT JOIN vehicles_vehicleexpense ve_c ON ve_c.id = vec.expense_id
              LEFT JOIN vehicles_vehicleexpensereversal ver ON ver.id = adj.expense_reversal_id
              LEFT JOIN vehicles_vehicleexpense ve_r ON ve_r.id = ver.expense_id
              LEFT JOIN vehicles_vehicleexpenserefund vef ON vef.id = adj.expense_refund_id
              LEFT JOIN vehicles_vehicleexpense ve_f ON ve_f.id = vef.expense_id
             WHERE adj.tenant_id = v_tenant_id
               AND COALESCE(vp_c.vehicle_id, vp_r.vehicle_id, ve_c.vehicle_id, ve_r.vehicle_id, ve_f.vehicle_id) = v_vehicle_id
        ), 0)
      INTO v_investor_fund_cost;

    SELECT COALESCE(SUM(cr.investor_principal), 0)
      INTO v_recovered_investor
      FROM investment_vehiclecapitalrecovery cr
     WHERE cr.tenant_id = v_tenant_id
       AND cr.sale_id = v_sale_id
       AND NOT EXISTS (
           SELECT 1 FROM investment_vehiclecapitalrecoveryreversal crr
           WHERE crr.recovery_id = cr.id
       );

    SELECT COALESCE(SUM(d.amount), 0)
      INTO v_refund_debited
      FROM investment_vehicleprincipalrefunddebit d
      JOIN vehicles_vehiclesalerefund ref ON ref.id = d.refund_id
      JOIN investment_vehiclecapitalrecoverycreditallocation ca ON ca.id = d.recovery_allocation_id
      JOIN investment_vehiclecapitalrecovery cr ON cr.id = ca.recovery_id
     WHERE d.tenant_id = v_tenant_id
       AND ref.sale_id = v_sale_id
       AND NOT EXISTS (
           SELECT 1 FROM investment_vehiclecapitalrecoveryreversal crr
           WHERE crr.recovery_id = cr.id
       );

    SELECT COALESCE(SUM(cl.amount), 0)
      INTO v_company_loss_restored
      FROM investment_vehiclecompanylossfundallocation cl
      JOIN investment_vehiclecapitalrecovery cr ON cr.id = cl.recovery_id
     WHERE cl.tenant_id = v_tenant_id
       AND cr.sale_id = v_sale_id
       AND cl.result_confirmation_id = loss_result_uuid
       AND NOT EXISTS (
           SELECT 1 FROM investment_vehiclecapitalrecoveryreversal crr
           WHERE crr.recovery_id = cr.id
       );

    v_net_fund_recovered := v_recovered_investor - v_refund_debited + v_company_loss_restored;
    v_principal_loss_in_fund := GREATEST(0, v_investor_fund_cost - v_net_fund_recovered);
    RETURN GREATEST(0, COALESCE(v_raw_investor_loss, 0) - v_principal_loss_in_fund);
END;
$$;
"""


def _build_loss_settlement_guards_sql():
    m0071 = import_module("apps.investment.migrations.0071_phase_c_investor_flexibility")
    sql = m0071._build_profit_and_exit_guards_sql()
    replacements = [
        (
            "    SELECT COALESCE(SUM(GREATEST(ABS(v.investor_share_amount)",
            "    SELECT COALESCE(SUM(GREATEST(investment_effective_offsetable_investor_loss(v.id)",
        ),
        (
            "    SELECT tenant_id,investor_id,version,abs(investor_share_amount) INTO loss_company,loss_investor,loss_version,loss_amount",
            "    SELECT tenant_id,investor_id,version,investment_effective_offsetable_investor_loss(id) INTO loss_company,loss_investor,loss_version,loss_amount",
        ),
        (
            "           OR loss_share IS NULL OR loss_offset_total + exit_loss_total > ABS(loss_share) THEN",
            "           OR loss_share IS NULL OR loss_offset_total + exit_loss_total > investment_effective_offsetable_investor_loss(v_loss_result_id) THEN",
        ),
    ]
    for old, new in replacements:
        assert sql.count(old) == 1, f"Expected 1 match in 0071 guards for: {old!r}"
        sql = sql.replace(old, new, 1)
    return "\n".join([EFFECTIVE_OFFSETABLE_LOSS_SQL, sql])


def install_sql(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    schema_editor.execute(_build_loss_settlement_guards_sql(), params=None)


def restore_sql(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    m0071 = import_module("apps.investment.migrations.0071_phase_c_investor_flexibility")
    schema_editor.execute(m0071._build_profit_and_exit_guards_sql(), params=None)
    schema_editor.execute("DROP FUNCTION IF EXISTS investment_effective_offsetable_investor_loss(uuid);", params=None)


class Migration(migrations.Migration):

    dependencies = [
        ("investment", "0071_phase_c_investor_flexibility"),
    ]

    operations = [
        migrations.RunPython(install_sql, restore_sql),
    ]
