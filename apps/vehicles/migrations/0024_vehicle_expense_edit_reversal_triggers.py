"""Add PostgreSQL immutability, guard, and Fund-use parity triggers for Vehicle Expense edit & reversal."""

from importlib import import_module

from django.db import migrations


FORWARD_SQL = r"""
CREATE OR REPLACE FUNCTION vehicle_expense_reversal_insert_guard()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    e_company uuid;
    e_branch uuid;
    e_investor uuid;
    v_corr_investor uuid;
    v_has_corr_investor boolean;
    v_latest_amount numeric;
    v_latest_fund numeric;
    v_latest_running numeric;
    v_corr_amount numeric;
    v_corr_fund numeric;
    v_corr_running numeric;
BEGIN
    SELECT tenant_id, branch_id, investor_id, amount, investor_fund_amount, running_capital_amount
      INTO e_company, e_branch, e_investor, v_latest_amount, v_latest_fund, v_latest_running
      FROM vehicles_vehicleexpense WHERE id = NEW.expense_id FOR UPDATE;
    IF NOT FOUND OR e_company IS DISTINCT FROM NEW.tenant_id OR e_branch IS DISTINCT FROM NEW.branch_id THEN
        RAISE EXCEPTION 'Vehicle Expense reversal scope or source is invalid'
            USING ERRCODE = '23514';
    END IF;
    SELECT c.amount, c.investor_fund_amount, c.running_capital_amount
      INTO v_corr_amount, v_corr_fund, v_corr_running
      FROM vehicles_vehicleexpensecorrection c
     WHERE c.expense_id = NEW.expense_id
     ORDER BY c.version DESC, c.id DESC LIMIT 1;
    IF FOUND THEN
        v_latest_amount := v_corr_amount;
        v_latest_fund := v_corr_fund;
        v_latest_running := v_corr_running;
    END IF;
    SELECT c.investor_id, c.has_investor_override
      INTO v_corr_investor, v_has_corr_investor
      FROM vehicles_vehicleexpensecorrection c
     WHERE c.expense_id = NEW.expense_id AND c.has_investor_override
     ORDER BY c.version DESC, c.id DESC LIMIT 1;
    IF FOUND AND v_has_corr_investor THEN
        e_investor := v_corr_investor;
    END IF;
    IF EXISTS (SELECT 1 FROM vehicles_vehicleexpenserefund r WHERE r.expense_id = NEW.expense_id) THEN
        RAISE EXCEPTION 'Cannot reverse a Vehicle Expense with recorded Vendor refunds'
            USING ERRCODE = '23514';
    END IF;
    IF NEW.reversed_amount IS DISTINCT FROM v_latest_amount
       OR NEW.reversed_investor_fund_amount IS DISTINCT FROM v_latest_fund
       OR NEW.reversed_running_capital_amount IS DISTINCT FROM v_latest_running
       OR NEW.reversed_amount IS DISTINCT FROM NEW.reversed_investor_fund_amount + NEW.reversed_running_capital_amount
       OR btrim(NEW.reason) = ''
       OR NEW.effective_at > clock_timestamp()
       OR NOT vehicles_phase5_revision_enabled(NEW.vehicle_module_revision_id, NEW.tenant_id, 'vehicle_management')
       OR NOT vehicles_phase5_revision_enabled(NEW.accounting_module_revision_id, NEW.tenant_id, 'accounting')
       OR (
           (e_investor IS NOT NULL OR NEW.reversed_investor_fund_amount > 0 OR NEW.investment_module_revision_id IS NOT NULL)
           AND (NEW.investment_module_revision_id IS NULL OR NOT vehicles_phase5_revision_enabled(NEW.investment_module_revision_id, NEW.tenant_id, 'investment'))
       ) THEN
        RAISE EXCEPTION 'Vehicle Expense reversal amounts, reason, date or module revisions are invalid'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER vehicle_expense_reversal_insert_guard
BEFORE INSERT ON vehicles_vehicleexpensereversal
FOR EACH ROW EXECUTE FUNCTION vehicle_expense_reversal_insert_guard();

CREATE TRIGGER vehicle_expense_reversal_immutable
BEFORE UPDATE OR DELETE ON vehicles_vehicleexpensereversal
FOR EACH ROW EXECUTE FUNCTION vehicle_expense_reject_mutation();

CREATE OR REPLACE FUNCTION vehicle_expense_correction_override_guard()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    cat_company uuid;
    cat_kind text;
    inv_company uuid;
BEGIN
    IF EXISTS (SELECT 1 FROM vehicles_vehicleexpensereversal r WHERE r.expense_id = NEW.expense_id) THEN
        RAISE EXCEPTION 'Cannot correct a reversed Vehicle Expense'
            USING ERRCODE = '23514';
    END IF;
    IF NEW.has_category_override AND NEW.category_id IS NOT NULL THEN
        SELECT tenant_id, kind INTO cat_company, cat_kind
          FROM accounting_accountingcategory WHERE id = NEW.category_id;
        IF cat_company IS DISTINCT FROM NEW.tenant_id OR cat_kind IS DISTINCT FROM 'VEHICLE_EXPENSE' THEN
            RAISE EXCEPTION 'Vehicle Expense correction category scope or kind is invalid'
                USING ERRCODE = '23514';
        END IF;
    END IF;
    IF NEW.has_investor_override AND NEW.investor_id IS NOT NULL THEN
        SELECT tenant_id INTO inv_company FROM investment_investor WHERE id = NEW.investor_id;
        IF inv_company IS DISTINCT FROM NEW.tenant_id THEN
            RAISE EXCEPTION 'Vehicle Expense correction Investor scope is invalid'
                USING ERRCODE = '23514';
        END IF;
    END IF;
    IF NEW.new_effective_at IS NOT NULL AND NEW.new_effective_at > clock_timestamp() THEN
        RAISE EXCEPTION 'Vehicle Expense correction date cannot be future-dated'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER vehicle_expense_correction_override_insert
BEFORE INSERT ON vehicles_vehicleexpensecorrection
FOR EACH ROW EXECUTE FUNCTION vehicle_expense_correction_override_guard();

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
    ELSE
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
               WHERE x.tenant_id = NEW.tenant_id AND x.credit_id = NEW.credit_id
                 AND ((v_source_purchase IS NOT NULL AND pc.purchase_id = v_source_purchase)
                   OR (v_source_expense IS NOT NULL AND (ec.expense_id = v_source_expense OR er.expense_id = v_source_expense)))), 0)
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
    v_expense_reversal_id uuid;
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
    ELSIF TG_TABLE_NAME = 'vehicles_vehicleexpensereversal' THEN
        v_expense_reversal_id := NEW.id;
    ELSE
        v_purchase_correction_id := NEW.purchase_correction_id;
        v_expense_correction_id := NEW.expense_correction_id;
        v_expense_reversal_id := NEW.expense_reversal_id;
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
    ELSIF v_expense_correction_id IS NOT NULL THEN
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
        IF EXISTS (SELECT 1 FROM vehicles_vehicleexpensereversal er WHERE er.expense_id = v_expense_id) THEN
            v_latest_fund := 0;
        ELSE
            SELECT c.investor_fund_amount INTO v_latest_fund
              FROM vehicles_vehicleexpensecorrection c
             WHERE c.expense_id = v_expense_id
             ORDER BY c.version DESC, c.id DESC LIMIT 1;
        END IF;
        SELECT COALESCE(SUM(a.amount), 0) INTO v_source_base
          FROM investment_investorfunduse u
          JOIN investment_investorfunduseallocation a ON a.fund_use_id = u.id
         WHERE u.expense_id = v_expense_id;
        SELECT COALESCE(SUM(a.amount_delta), 0) INTO v_source_adjustments
          FROM investment_investorfunduseadjustment a
          LEFT JOIN vehicles_vehicleexpensecorrection c ON c.id = a.expense_correction_id
          LEFT JOIN vehicles_vehicleexpensereversal er ON er.id = a.expense_reversal_id
         WHERE c.expense_id = v_expense_id OR er.expense_id = v_expense_id;
        IF v_source_base + v_source_adjustments IS DISTINCT FROM v_latest_fund THEN
            RAISE EXCEPTION 'Vehicle Expense Fund-use ledger must equal its latest corrected Investor Fund allocation'
                USING ERRCODE = '23514';
        END IF;
        SELECT EXISTS (
            SELECT 1 FROM accounts_accountsecurityevent e
             WHERE e.action = 'vehicle.expense.correct' AND e.company_id = v_company
               AND e.branch_id = v_branch AND e.resource_id = v_resource AND e.actor_id = v_actor
        ) INTO v_security_exists;
    ELSE
        SELECT er.expense_id, er.tenant_id, er.branch_id, er.actor_id, er.reversed_investor_fund_amount
          INTO v_expense_id, v_company, v_branch, v_actor, v_old_fund
          FROM vehicles_vehicleexpensereversal er WHERE er.id = v_expense_reversal_id;
        v_resource := v_expense_reversal_id;
        SELECT COALESCE(SUM(amount_delta), 0) INTO v_correction_delta
          FROM investment_investorfunduseadjustment
         WHERE expense_reversal_id = v_expense_reversal_id;
        IF v_correction_delta IS DISTINCT FROM -v_old_fund THEN
            RAISE EXCEPTION 'Vehicle Expense reversal Fund-use adjustments must release the full Investor allocation'
                USING ERRCODE = '23514';
        END IF;
        SELECT COALESCE(SUM(a.amount), 0) INTO v_source_base
          FROM investment_investorfunduse u
          JOIN investment_investorfunduseallocation a ON a.fund_use_id = u.id
         WHERE u.expense_id = v_expense_id;
        SELECT COALESCE(SUM(a.amount_delta), 0) INTO v_source_adjustments
          FROM investment_investorfunduseadjustment a
          LEFT JOIN vehicles_vehicleexpensecorrection c ON c.id = a.expense_correction_id
          LEFT JOIN vehicles_vehicleexpensereversal er ON er.id = a.expense_reversal_id
         WHERE c.expense_id = v_expense_id OR er.expense_id = v_expense_id;
        IF v_source_base + v_source_adjustments IS DISTINCT FROM 0 THEN
            RAISE EXCEPTION 'Reversed Vehicle Expense Fund-use ledger must net to zero'
                USING ERRCODE = '23514';
        END IF;
        SELECT EXISTS (
            SELECT 1 FROM accounts_accountsecurityevent e
             WHERE e.action = 'vehicle.expense.reverse' AND e.company_id = v_company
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

CREATE CONSTRAINT TRIGGER investor_expense_reversal_fund_complete
AFTER INSERT ON vehicles_vehicleexpensereversal
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION investor_fund_use_adjustment_assert_complete();

DO $$
DECLARE
    v_definition text;
    v_old text;
    v_new text;
BEGIN
    SELECT pg_get_functiondef('vehicles_phase5_record_insert_guard()'::regprocedure)
      INTO v_definition;

    v_old := '        SELECT tenant_id, branch_id, amount, investor_fund_amount,
               running_capital_amount, investor_id
          INTO v_company, v_branch, v_current_amount, v_current_fund,
               v_current_running, v_investor
          FROM vehicles_vehicleexpense WHERE id = NEW.expense_id FOR UPDATE;';
    v_new := '        SELECT tenant_id, branch_id, amount, investor_fund_amount,
               running_capital_amount, investor_id
          INTO v_company, v_branch, v_current_amount, v_current_fund,
               v_current_running, v_investor
          FROM vehicles_vehicleexpense WHERE id = NEW.expense_id FOR UPDATE;
        IF EXISTS (
            SELECT 1 FROM vehicles_vehicleexpensecorrection ec
             WHERE ec.expense_id = NEW.expense_id AND ec.has_investor_override
        ) THEN
            SELECT ec.investor_id INTO v_investor
              FROM vehicles_vehicleexpensecorrection ec
             WHERE ec.expense_id = NEW.expense_id AND ec.has_investor_override
             ORDER BY ec.version DESC, ec.id DESC LIMIT 1;
        END IF;';
    IF length(v_definition) - length(replace(v_definition, v_old, '')) <> length(v_old) THEN
        RAISE EXCEPTION 'Expected exactly one Vehicle Expense correction source lookup in vehicles_phase5_record_insert_guard';
    END IF;
    v_definition := replace(v_definition, v_old, v_new);

    EXECUTE v_definition;
END;
$$;
"""

REVERSE_SQL = r"""
DO $$
DECLARE
    v_definition text;
    v_old text;
    v_new text;
BEGIN
    SELECT pg_get_functiondef('vehicles_phase5_record_insert_guard()'::regprocedure)
      INTO v_definition;

    v_old := '        SELECT tenant_id, branch_id, amount, investor_fund_amount,
               running_capital_amount, investor_id
          INTO v_company, v_branch, v_current_amount, v_current_fund,
               v_current_running, v_investor
          FROM vehicles_vehicleexpense WHERE id = NEW.expense_id FOR UPDATE;
        IF EXISTS (
            SELECT 1 FROM vehicles_vehicleexpensecorrection ec
             WHERE ec.expense_id = NEW.expense_id AND ec.has_investor_override
        ) THEN
            SELECT ec.investor_id INTO v_investor
              FROM vehicles_vehicleexpensecorrection ec
             WHERE ec.expense_id = NEW.expense_id AND ec.has_investor_override
             ORDER BY ec.version DESC, ec.id DESC LIMIT 1;
        END IF;';
    v_new := '        SELECT tenant_id, branch_id, amount, investor_fund_amount,
               running_capital_amount, investor_id
          INTO v_company, v_branch, v_current_amount, v_current_fund,
               v_current_running, v_investor
          FROM vehicles_vehicleexpense WHERE id = NEW.expense_id FOR UPDATE;';
    IF length(v_definition) - length(replace(v_definition, v_old, '')) = length(v_old) THEN
        v_definition := replace(v_definition, v_old, v_new);
        EXECUTE v_definition;
    END IF;
END;
$$;
DROP TRIGGER IF EXISTS investor_expense_reversal_fund_complete ON vehicles_vehicleexpensereversal;
DROP TRIGGER IF EXISTS vehicle_expense_correction_override_insert ON vehicles_vehicleexpensecorrection;
DROP FUNCTION IF EXISTS vehicle_expense_correction_override_guard();
DROP TRIGGER IF EXISTS vehicle_expense_reversal_immutable ON vehicles_vehicleexpensereversal;
DROP TRIGGER IF EXISTS vehicle_expense_reversal_insert_guard ON vehicles_vehicleexpensereversal;
DROP FUNCTION IF EXISTS vehicle_expense_reversal_insert_guard();
"""


def install_sql(apps, schema_editor):
    schema_editor.execute(FORWARD_SQL, params=None)


def restore_sql(apps, schema_editor):
    schema_editor.execute(REVERSE_SQL, params=None)
    previous_0017 = import_module(
        "apps.vehicles.migrations.0017_fix_fund_use_adjustment_triggers_for_investor_override"
    ).FORWARD_SQL
    schema_editor.execute(previous_0017, params=None)


class Migration(migrations.Migration):
    dependencies = [
        ("vehicles", "0023_vehicle_expense_edit_and_reversal"),
        ("investment", "0065_vehicle_expense_edit_and_reversal"),
    ]

    operations = [
        migrations.RunPython(install_sql, restore_sql),
    ]
