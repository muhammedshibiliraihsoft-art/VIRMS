from django.db import migrations


FORWARD_SQL = r"""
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
    ELSE
        SELECT c.tenant_id, c.expense_id, e.investor_id
          INTO v_source_company, v_source_expense, v_source_investor
          FROM vehicles_vehicleexpensecorrection c
          JOIN vehicles_vehicleexpense e ON e.id = c.expense_id
         WHERE c.id = NEW.expense_correction_id;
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
               WHERE x.tenant_id = NEW.tenant_id AND x.credit_id = NEW.credit_id
                 AND ((v_source_purchase IS NOT NULL AND pc.purchase_id = v_source_purchase)
                   OR (v_source_expense IS NOT NULL AND ec.expense_id = v_source_expense))), 0)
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
        IF investment_credit_available(NEW.credit_id) IS NULL OR NEW.amount_delta > investment_credit_available(NEW.credit_id) THEN
            RAISE EXCEPTION 'Fund-use increase exceeds currently available Investor Fund'
                USING ERRCODE = '23514';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION investor_fund_use_adjustment_assert_complete()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    v_purchase_correction_id uuid;
    v_expense_correction_id uuid;
    v_purchase_id uuid;
    v_expense_id uuid;
    v_company uuid;
    v_branch uuid;
    v_actor uuid;
    v_old_fund numeric;
    v_new_fund numeric;
    v_latest_fund numeric;
    v_correction_delta numeric;
    v_source_base numeric;
    v_source_adjustments numeric;
    v_security_exists boolean;
    v_resource uuid;
BEGIN
    IF TG_TABLE_NAME = 'vehicles_vehiclepurchasecorrection' THEN
        v_purchase_correction_id := NEW.id;
    ELSIF TG_TABLE_NAME = 'vehicles_vehicleexpensecorrection' THEN
        v_expense_correction_id := NEW.id;
    ELSE
        v_purchase_correction_id := NEW.purchase_correction_id;
        v_expense_correction_id := NEW.expense_correction_id;
    END IF;

    IF v_purchase_correction_id IS NOT NULL THEN
        SELECT c.purchase_id, c.tenant_id, c.branch_id, c.actor_id,
               c.previous_investor_fund_amount, c.investor_fund_amount
          INTO v_purchase_id, v_company, v_branch, v_actor, v_old_fund, v_new_fund
          FROM vehicles_vehiclepurchasecorrection c WHERE c.id = v_purchase_correction_id;
        v_resource := v_purchase_id;
        SELECT COALESCE(SUM(amount_delta), 0) INTO v_correction_delta
          FROM investment_investorfunduseadjustment
         WHERE purchase_correction_id = v_purchase_correction_id;
        IF v_correction_delta IS DISTINCT FROM v_new_fund - v_old_fund THEN
            RAISE EXCEPTION 'Purchase correction Fund-use adjustments must equal the source allocation change'
                USING ERRCODE = '23514';
        END IF;
        SELECT c.investor_fund_amount INTO v_latest_fund
          FROM vehicles_vehiclepurchasecorrection c
         WHERE c.purchase_id = v_purchase_id
         ORDER BY c.version DESC, c.id DESC LIMIT 1;
        SELECT COALESCE(SUM(a.amount), 0) INTO v_source_base
          FROM investment_investorfunduse u
          JOIN investment_investorfunduseallocation a ON a.fund_use_id = u.id
         WHERE u.purchase_id = v_purchase_id;
        SELECT COALESCE(SUM(a.amount_delta), 0) INTO v_source_adjustments
          FROM investment_investorfunduseadjustment a
          JOIN vehicles_vehiclepurchasecorrection c ON c.id = a.purchase_correction_id
         WHERE c.purchase_id = v_purchase_id;
        IF v_source_base + v_source_adjustments IS DISTINCT FROM v_latest_fund THEN
            RAISE EXCEPTION 'Purchase Fund-use ledger must equal its latest corrected Investor Fund allocation'
                USING ERRCODE = '23514';
        END IF;
        SELECT EXISTS (
            SELECT 1 FROM accounts_accountsecurityevent e
             WHERE e.action = 'vehicle.purchase.correct' AND e.company_id = v_company
               AND e.branch_id = v_branch AND e.resource_id = v_resource AND e.actor_id = v_actor
        ) INTO v_security_exists;
    ELSE
        SELECT c.expense_id, c.tenant_id, c.branch_id, c.actor_id,
               c.previous_investor_fund_amount, c.investor_fund_amount
          INTO v_expense_id, v_company, v_branch, v_actor, v_old_fund, v_new_fund
          FROM vehicles_vehicleexpensecorrection c WHERE c.id = v_expense_correction_id;
        v_resource := v_expense_id;
        SELECT COALESCE(SUM(amount_delta), 0) INTO v_correction_delta
          FROM investment_investorfunduseadjustment
         WHERE expense_correction_id = v_expense_correction_id;
        IF v_correction_delta IS DISTINCT FROM v_new_fund - v_old_fund THEN
            RAISE EXCEPTION 'Vehicle Expense correction Fund-use adjustments must equal the source allocation change'
                USING ERRCODE = '23514';
        END IF;
        SELECT c.investor_fund_amount INTO v_latest_fund
          FROM vehicles_vehicleexpensecorrection c
         WHERE c.expense_id = v_expense_id
         ORDER BY c.version DESC, c.id DESC LIMIT 1;
        SELECT COALESCE(SUM(a.amount), 0) INTO v_source_base
          FROM investment_investorfunduse u
          JOIN investment_investorfunduseallocation a ON a.fund_use_id = u.id
         WHERE u.expense_id = v_expense_id;
        SELECT COALESCE(SUM(a.amount_delta), 0) INTO v_source_adjustments
          FROM investment_investorfunduseadjustment a
          JOIN vehicles_vehicleexpensecorrection c ON c.id = a.expense_correction_id
         WHERE c.expense_id = v_expense_id;
        IF v_source_base + v_source_adjustments IS DISTINCT FROM v_latest_fund THEN
            RAISE EXCEPTION 'Vehicle Expense Fund-use ledger must equal its latest corrected Investor Fund allocation'
                USING ERRCODE = '23514';
        END IF;
        SELECT EXISTS (
            SELECT 1 FROM accounts_accountsecurityevent e
             WHERE e.action = 'vehicle.expense.correct' AND e.company_id = v_company
               AND e.branch_id = v_branch AND e.resource_id = v_resource AND e.actor_id = v_actor
        ) INTO v_security_exists;
    END IF;
    IF NOT v_security_exists THEN
        RAISE EXCEPTION 'Fund-use correction requires a matching audited Vehicle correction'
            USING ERRCODE = '23514';
    END IF;
    RETURN NULL;
END;
$$;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("vehicles", "0016_company_only_corrections_refunds_and_purchase_constraint"),
        ("investment", "0030_vehicle_capital_recovery"),
    ]

    operations = [
        migrations.RunSQL(FORWARD_SQL, reverse_sql=migrations.RunSQL.noop),
    ]
