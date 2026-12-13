"""Phase A SQL guard parity for Sale reversal, expense payment/refund guards, RETURN_IN, and has_investor_override."""

from importlib import import_module

from django.db import migrations


FORWARD_SQL = r"""
CREATE OR REPLACE FUNCTION vehicles_block_move_after_sale()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.current_branch_id IS DISTINCT FROM OLD.current_branch_id
       AND EXISTS (
           SELECT 1 FROM vehicles_vehiclesale s
            WHERE s.vehicle_id = OLD.id
              AND NOT EXISTS (SELECT 1 FROM vehicles_vehiclesalereversal sr WHERE sr.sale_id = s.id)
       ) THEN
        RAISE EXCEPTION 'A Vehicle with an active confirmed Sale cannot be moved between Branches'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION vehicle_sale_reversal_insert_guard()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    s_company uuid;
    s_branch uuid;
    v_vehicle uuid;
    v_active_sale uuid;
    v_current_price numeric;
    v_corr_price numeric;
    v_received numeric;
    v_refunded numeric;
    v_net_received numeric;
    v_sold_at timestamptz;
    v_latest_receipt_at timestamptz;
BEGIN
    SELECT tenant_id, branch_id, sale_price, vehicle_id, sold_at
      INTO s_company, s_branch, v_current_price, v_vehicle, v_sold_at
      FROM vehicles_vehiclesale WHERE id = NEW.sale_id FOR UPDATE;
    IF NOT FOUND OR s_company IS DISTINCT FROM NEW.tenant_id OR s_branch IS DISTINCT FROM NEW.branch_id THEN
        RAISE EXCEPTION 'Vehicle Sale reversal scope or source is invalid'
            USING ERRCODE = '23514';
    END IF;
    SELECT confirmed_sale_id INTO v_active_sale
      FROM vehicles_vehicle WHERE id = v_vehicle FOR UPDATE;
    IF v_active_sale IS DISTINCT FROM NEW.sale_id THEN
        RAISE EXCEPTION 'Vehicle Sale is not the active Sale for this Vehicle'
            USING ERRCODE = '23514';
    END IF;
    SELECT sale_price INTO v_corr_price
      FROM vehicles_vehiclesalecorrection
     WHERE sale_id = NEW.sale_id
     ORDER BY version DESC, id DESC LIMIT 1;
    IF FOUND THEN
        v_current_price := v_corr_price;
    END IF;
    SELECT COALESCE(SUM(amount), 0), MAX(effective_at)
      INTO v_received, v_latest_receipt_at
      FROM vehicles_vehiclesalereceipt WHERE sale_id = NEW.sale_id;
    SELECT COALESCE(SUM(amount), 0) INTO v_refunded
      FROM vehicles_vehiclesalerefund WHERE sale_id = NEW.sale_id;
    v_net_received := v_received - v_refunded;
    IF NEW.reversed_sale_price IS DISTINCT FROM v_current_price
       OR NEW.reversed_received_amount IS DISTINCT FROM v_net_received
       OR btrim(NEW.reason) = ''
       OR NEW.effective_at > clock_timestamp()
       OR NEW.effective_at < v_sold_at
       OR (NEW.reversed_received_amount > 0 AND v_latest_receipt_at IS NOT NULL AND NEW.effective_at < v_latest_receipt_at)
       OR NOT vehicles_phase5_revision_enabled(NEW.vehicle_module_revision_id, NEW.tenant_id, 'vehicle_management')
       OR (
           NEW.reversed_received_amount > 0
           AND (NEW.accounting_module_revision_id IS NULL OR NOT vehicles_phase5_revision_enabled(NEW.accounting_module_revision_id, NEW.tenant_id, 'accounting'))
       )
       OR (
           NEW.investment_module_revision_id IS NOT NULL
           AND NOT vehicles_phase5_revision_enabled(NEW.investment_module_revision_id, NEW.tenant_id, 'investment')
       ) THEN
        RAISE EXCEPTION 'Vehicle Sale reversal amounts, reason, date or module revisions are invalid'
            USING ERRCODE = '23514';
    END IF;
    IF EXISTS (
        SELECT 1 FROM investment_vehiclecapitalrecovery r
         WHERE r.tenant_id = NEW.tenant_id AND r.sale_id = NEW.sale_id
           AND NOT EXISTS (SELECT 1 FROM investment_vehiclecapitalrecoveryreversal rr WHERE rr.recovery_id = r.id)
    ) THEN
        RAISE EXCEPTION 'Cannot reverse a Vehicle Sale that has unreversed Capital Recoveries'
            USING ERRCODE = '23514';
    END IF;
    IF EXISTS (
        SELECT 1 FROM investment_vehicleresultconfirmation v
         WHERE v.tenant_id = NEW.tenant_id AND v.sale_id = NEW.sale_id
    ) OR EXISTS (
        SELECT 1 FROM investment_investorvehicleprofitpayment p
        JOIN investment_vehicleresultconfirmation v ON v.id = p.result_confirmation_id
        WHERE p.tenant_id = NEW.tenant_id AND v.sale_id = NEW.sale_id
    ) OR EXISTS (
        SELECT 1 FROM investment_investorprofitlossoffset o
        JOIN investment_vehicleresultconfirmation v ON v.id = o.profit_result_id OR v.id = o.loss_result_id
        WHERE o.tenant_id = NEW.tenant_id AND v.sale_id = NEW.sale_id
    ) OR EXISTS (
        SELECT 1 FROM investment_vehicleprincipalrefunddebit d
        LEFT JOIN vehicles_vehiclesalerefund f ON f.id = d.refund_id
        LEFT JOIN investment_vehiclecapitalrecoverycreditallocation a ON a.id = d.recovery_allocation_id
        LEFT JOIN investment_vehiclecapitalrecovery r ON r.id = a.recovery_id
        WHERE d.tenant_id = NEW.tenant_id AND (f.sale_id = NEW.sale_id OR r.sale_id = NEW.sale_id)
    ) OR EXISTS (
        SELECT 1 FROM investment_vehiclecapitalrecoveryreview cr
        JOIN investment_vehiclecapitalrecovery r ON r.id = cr.recovery_id
        WHERE cr.tenant_id = NEW.tenant_id AND r.sale_id = NEW.sale_id
          AND NOT EXISTS (SELECT 1 FROM investment_vehiclecapitalrecoveryreversal rr WHERE rr.recovery_id = r.id)
    ) THEN
        RAISE EXCEPTION 'Cannot reverse a Vehicle Sale that has result confirmations, reviews or principal refund debits'
            USING ERRCODE = '23514';
    END IF;
    IF EXISTS (
        SELECT 1
          FROM (
              SELECT COALESCE(
                         (SELECT pc.investor_id FROM vehicles_vehiclepurchasecorrection pc
                           WHERE pc.purchase_id = p.id AND pc.has_investor_override
                           ORDER BY pc.version DESC, pc.id DESC LIMIT 1),
                         p.investor_id
                     ) AS inv_id
                FROM vehicles_vehiclepurchase p
               WHERE p.tenant_id = NEW.tenant_id AND p.vehicle_id = v_vehicle
              UNION
              SELECT COALESCE(
                         (SELECT ec.investor_id FROM vehicles_vehicleexpensecorrection ec
                           WHERE ec.expense_id = e.id AND ec.has_investor_override
                           ORDER BY ec.version DESC, ec.id DESC LIMIT 1),
                         e.investor_id
                     ) AS inv_id
                FROM vehicles_vehicleexpense e
               WHERE e.tenant_id = NEW.tenant_id AND e.vehicle_id = v_vehicle
                 AND NOT EXISTS (SELECT 1 FROM vehicles_vehicleexpensereversal er WHERE er.expense_id = e.id)
                 AND NOT EXISTS (SELECT 1 FROM inventory_stockmovement sm WHERE sm.vehicle_expense_id = e.id AND sm.movement_type = 'RETURN_IN')
              UNION
              SELECT r.investor_id AS inv_id
                FROM investment_vehiclecapitalrecovery r
               WHERE r.tenant_id = NEW.tenant_id AND r.sale_id = NEW.sale_id
          ) involved
         WHERE involved.inv_id IS NOT NULL
           AND (
               EXISTS (
                   SELECT 1 FROM investment_investorexitrequest erq
                    WHERE erq.tenant_id = NEW.tenant_id AND erq.investor_id = involved.inv_id
                      AND erq.status IN ('REQUESTED', 'CANCELLATION_PENDING', 'SETTLED')
               )
               OR EXISTS (
                   SELECT 1 FROM investment_investorexitsettlementclosure esc
                   JOIN investment_investorexitrequest erq ON erq.id = esc.exit_request_id
                    WHERE esc.tenant_id = NEW.tenant_id AND erq.investor_id = involved.inv_id
               )
           )
    ) THEN
        RAISE EXCEPTION 'Cannot reverse a Vehicle Sale while an involved Investor has an open or settled Exit'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION vehicle_sale_reversal_assert_complete()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    v_vehicle_id uuid;
    v_confirmed_sale uuid;
BEGIN
    SELECT s.vehicle_id INTO v_vehicle_id
      FROM vehicles_vehiclesale s WHERE s.id = NEW.sale_id;
    SELECT v.confirmed_sale_id INTO v_confirmed_sale
      FROM vehicles_vehicle v WHERE v.id = v_vehicle_id;
    IF v_confirmed_sale = NEW.sale_id THEN
        RAISE EXCEPTION 'Vehicle Sale reversal must clear confirmed_sale_id'
            USING ERRCODE = '23514';
    END IF;
    IF NEW.reversed_received_amount > 0 AND NOT EXISTS (
        SELECT 1 FROM vehicles_vehiclesalerefund f
         WHERE f.tenant_id = NEW.tenant_id
           AND f.sale_id = NEW.sale_id
           AND f.sale_reversal_id = NEW.id
           AND f.amount = NEW.reversed_received_amount
    ) THEN
        RAISE EXCEPTION 'Vehicle Sale reversal requires a matching Buyer refund'
            USING ERRCODE = '23514';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM accounts_accountsecurityevent e
         WHERE e.action = 'vehicle.sale.reverse'
           AND e.company_id = NEW.tenant_id
           AND e.branch_id = NEW.branch_id
           AND e.resource_id = NEW.sale_id
           AND e.actor_id = NEW.actor_id
           AND e.reason = NEW.reason
           AND e.metadata->>'sale_reversal_id' = NEW.id::text
           AND e.metadata->>'sale_id' = NEW.sale_id::text
    ) THEN
        RAISE EXCEPTION 'Vehicle Sale reversal requires matching audit evidence'
            USING ERRCODE = '23514';
    END IF;
    RETURN NULL;
END;
$$;

CREATE CONSTRAINT TRIGGER vehicle_sale_reversal_complete
AFTER INSERT ON vehicles_vehiclesalereversal
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION vehicle_sale_reversal_assert_complete();

CREATE OR REPLACE FUNCTION vehicle_expense_payment_guard()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    e_company uuid;
    e_branch uuid;
    v_company uuid;
    v_module text;
    v_state text;
    a_company uuid;
    a_active boolean;
    c_company uuid;
    c_module text;
    c_state text;
BEGIN
    SELECT tenant_id, branch_id INTO e_company, e_branch
      FROM vehicles_vehicleexpense WHERE id = NEW.expense_id FOR UPDATE;
    IF EXISTS (SELECT 1 FROM vehicles_vehicleexpensereversal er WHERE er.expense_id = NEW.expense_id)
       OR EXISTS (SELECT 1 FROM inventory_stockmovement sm WHERE sm.vehicle_expense_id = NEW.expense_id AND sm.movement_type = 'RETURN_IN') THEN
        RAISE EXCEPTION 'Cannot record payment on a reversed or stock-returned Vehicle Expense'
            USING ERRCODE = '23514';
    END IF;
    SELECT tenant_id, module_code, state INTO v_company, v_module, v_state
      FROM tenants_companymodulestate WHERE id = NEW.vehicle_module_revision_id;
    SELECT tenant_id, is_active INTO a_company, a_active
      FROM accounting_accountingaccount WHERE id = NEW.account_id;
    SELECT tenant_id, module_code, state INTO c_company, c_module, c_state
      FROM tenants_companymodulestate WHERE id = NEW.accounting_module_revision_id;
    IF e_company IS DISTINCT FROM NEW.tenant_id
       OR e_branch IS DISTINCT FROM NEW.branch_id
       OR v_company IS DISTINCT FROM NEW.tenant_id
       OR v_module IS DISTINCT FROM 'vehicle_management'
       OR v_state IS DISTINCT FROM 'enabled'
       OR a_company IS DISTINCT FROM NEW.tenant_id
       OR a_active IS DISTINCT FROM TRUE
       OR c_company IS DISTINCT FROM NEW.tenant_id
       OR c_module IS DISTINCT FROM 'accounting'
       OR c_state IS DISTINCT FROM 'enabled'
       OR NEW.effective_at > clock_timestamp() THEN
        RAISE EXCEPTION 'Vehicle Expense payment scope, account, modules or date is invalid'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION vehicle_expense_refund_guard()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    e_company uuid;
    e_branch uuid;
    e_investor uuid;
    e_fund numeric;
    e_corr_fund numeric;
    e_corr_investor uuid;
    e_has_override boolean;
    a_company uuid;
    a_active boolean;
    c_company uuid;
    c_module text;
    c_state text;
    v_company uuid;
    v_module text;
    v_state text;
    i_company uuid;
    i_module text;
    i_state text;
    income_company uuid;
    income_branch uuid;
    income_amount numeric;
    income_category uuid;
    income_actor uuid;
    income_type text;
BEGIN
    SELECT tenant_id, branch_id, investor_id, investor_fund_amount
      INTO e_company, e_branch, e_investor, e_fund
      FROM vehicles_vehicleexpense WHERE id = NEW.expense_id FOR UPDATE;
    IF EXISTS (SELECT 1 FROM vehicles_vehicleexpensereversal er WHERE er.expense_id = NEW.expense_id)
       OR EXISTS (SELECT 1 FROM inventory_stockmovement sm WHERE sm.vehicle_expense_id = NEW.expense_id AND sm.movement_type = 'RETURN_IN') THEN
        RAISE EXCEPTION 'Cannot refund a reversed or stock-returned Vehicle Expense'
            USING ERRCODE = '23514';
    END IF;
    SELECT investor_fund_amount INTO e_corr_fund
      FROM vehicles_vehicleexpensecorrection
     WHERE expense_id = NEW.expense_id ORDER BY version DESC, id DESC LIMIT 1;
    IF FOUND THEN
        e_fund := e_corr_fund;
    END IF;
    SELECT ec.investor_id, ec.has_investor_override
      INTO e_corr_investor, e_has_override
      FROM vehicles_vehicleexpensecorrection ec
     WHERE ec.expense_id = NEW.expense_id AND ec.has_investor_override
     ORDER BY ec.version DESC, ec.id DESC LIMIT 1;
    IF FOUND AND e_has_override THEN
        e_investor := e_corr_investor;
    END IF;
    SELECT tenant_id, is_active INTO a_company, a_active
      FROM accounting_accountingaccount WHERE id = NEW.account_id;
    SELECT tenant_id, module_code, state INTO c_company, c_module, c_state
      FROM tenants_companymodulestate WHERE id = NEW.accounting_module_revision_id;
    SELECT tenant_id, module_code, state INTO v_company, v_module, v_state
      FROM tenants_companymodulestate WHERE id = NEW.vehicle_module_revision_id;
    IF e_company IS DISTINCT FROM NEW.tenant_id
       OR e_branch IS DISTINCT FROM NEW.branch_id
       OR a_company IS DISTINCT FROM NEW.tenant_id
       OR a_active IS DISTINCT FROM TRUE
       OR c_company IS DISTINCT FROM NEW.tenant_id
       OR c_module IS DISTINCT FROM 'accounting'
       OR c_state IS DISTINCT FROM 'enabled'
       OR v_company IS DISTINCT FROM NEW.tenant_id
       OR v_module IS DISTINCT FROM 'vehicle_management'
       OR v_state IS DISTINCT FROM 'enabled'
       OR NEW.effective_at > clock_timestamp() THEN
        RAISE EXCEPTION 'Vehicle Expense refund scope, account, modules or date is invalid'
            USING ERRCODE = '23514';
    END IF;
    IF e_investor IS NOT NULL OR COALESCE(e_fund, 0) > 0 OR NEW.investment_module_revision_id IS NOT NULL THEN
        IF NEW.investment_module_revision_id IS NULL THEN
            RAISE EXCEPTION 'Vehicle Expense refund scope, account, modules or date is invalid'
                USING ERRCODE = '23514';
        END IF;
        SELECT tenant_id, module_code, state INTO i_company, i_module, i_state
          FROM tenants_companymodulestate WHERE id = NEW.investment_module_revision_id;
        IF i_company IS DISTINCT FROM NEW.tenant_id
           OR i_module IS DISTINCT FROM 'investment'
           OR i_state IS DISTINCT FROM 'enabled' THEN
            RAISE EXCEPTION 'Vehicle Expense refund scope, account, modules or date is invalid'
                USING ERRCODE = '23514';
        END IF;
    END IF;
    IF NEW.applied_amount < NEW.amount THEN
        SELECT tenant_id, branch_id, amount, category_id, actor_id, event_type
          INTO income_company, income_branch, income_amount, income_category, income_actor, income_type
          FROM accounting_accountingevent WHERE id = NEW.excess_income_event_id;
        IF income_company IS DISTINCT FROM NEW.tenant_id
           OR income_branch IS DISTINCT FROM NEW.branch_id
           OR income_amount IS DISTINCT FROM (NEW.amount - NEW.applied_amount)
           OR income_category IS DISTINCT FROM NEW.excess_income_category_id
           OR income_actor IS DISTINCT FROM NEW.actor_id
           OR income_type IS DISTINCT FROM 'INCOME'
           OR NOT EXISTS (
                SELECT 1 FROM accounting_accountingcategory
                 WHERE id = NEW.excess_income_category_id
                   AND tenant_id = NEW.tenant_id AND kind = 'INCOME'
           ) THEN
            RAISE EXCEPTION 'Vehicle Expense refund excess Income classification does not reconcile'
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
    v_expense_refund_id uuid;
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
    v_is_stock_returned boolean;
BEGIN
    IF TG_TABLE_NAME = 'vehicles_vehiclepurchasecorrection' THEN
        v_purchase_correction_id := NEW.id;
    ELSIF TG_TABLE_NAME = 'vehicles_vehicleexpensecorrection' THEN
        v_expense_correction_id := NEW.id;
    ELSIF TG_TABLE_NAME = 'vehicles_vehicleexpensereversal' THEN
        v_expense_reversal_id := NEW.id;
    ELSIF TG_TABLE_NAME = 'vehicles_vehicleexpenserefund' THEN
        v_expense_refund_id := NEW.id;
    ELSE
        v_purchase_correction_id := NEW.purchase_correction_id;
        v_expense_correction_id := NEW.expense_correction_id;
        v_expense_reversal_id := NEW.expense_reversal_id;
        v_expense_refund_id := NEW.expense_refund_id;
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
        IF EXISTS (SELECT 1 FROM vehicles_vehicleexpensereversal er WHERE er.expense_id = v_expense_id)
           OR EXISTS (SELECT 1 FROM inventory_stockmovement sm WHERE sm.vehicle_expense_id = v_expense_id AND sm.movement_type = 'RETURN_IN') THEN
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
          LEFT JOIN vehicles_vehicleexpenserefund ef ON ef.id = a.expense_refund_id
         WHERE c.expense_id = v_expense_id OR er.expense_id = v_expense_id OR ef.expense_id = v_expense_id;
        IF v_source_base + v_source_adjustments IS DISTINCT FROM v_latest_fund THEN
            RAISE EXCEPTION 'Vehicle Expense Fund-use ledger must equal its latest corrected Investor Fund allocation'
                USING ERRCODE = '23514';
        END IF;
        SELECT EXISTS (
            SELECT 1 FROM accounts_accountsecurityevent e
             WHERE e.action = 'vehicle.expense.correct' AND e.company_id = v_company
               AND e.branch_id = v_branch AND e.resource_id = v_resource AND e.actor_id = v_actor
        ) INTO v_security_exists;
    ELSIF v_expense_reversal_id IS NOT NULL THEN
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
          LEFT JOIN vehicles_vehicleexpenserefund ef ON ef.id = a.expense_refund_id
         WHERE c.expense_id = v_expense_id OR er.expense_id = v_expense_id OR ef.expense_id = v_expense_id;
        IF v_source_base + v_source_adjustments IS DISTINCT FROM 0 THEN
            RAISE EXCEPTION 'Reversed Vehicle Expense Fund-use ledger must net to zero'
                USING ERRCODE = '23514';
        END IF;
        SELECT EXISTS (
            SELECT 1 FROM accounts_accountsecurityevent e
             WHERE e.action = 'vehicle.expense.reverse' AND e.company_id = v_company
               AND e.branch_id = v_branch AND e.resource_id = v_resource AND e.actor_id = v_actor
        ) INTO v_security_exists;
    ELSE
        SELECT ef.expense_id, ef.tenant_id, ef.branch_id, ef.actor_id
          INTO v_expense_id, v_company, v_branch, v_actor
          FROM vehicles_vehicleexpenserefund ef WHERE ef.id = v_expense_refund_id;
        SELECT EXISTS (
            SELECT 1 FROM inventory_stockmovement sm
             WHERE sm.vehicle_expense_id = v_expense_id AND sm.movement_type = 'RETURN_IN'
        ) INTO v_is_stock_returned;
        IF NOT v_is_stock_returned THEN
            IF EXISTS (SELECT 1 FROM investment_investorfunduseadjustment WHERE expense_refund_id = v_expense_refund_id) THEN
                RAISE EXCEPTION 'Expense refund Fund-use adjustment requires Inventory RETURN_IN'
                    USING ERRCODE = '23514';
            END IF;
            RETURN NULL;
        END IF;
        SELECT COALESCE(SUM(a.amount), 0) INTO v_source_base
          FROM investment_investorfunduse u
          JOIN investment_investorfunduseallocation a ON a.fund_use_id = u.id
         WHERE u.expense_id = v_expense_id;
        SELECT COALESCE(SUM(a.amount_delta), 0) INTO v_source_adjustments
          FROM investment_investorfunduseadjustment a
          LEFT JOIN vehicles_vehicleexpensecorrection c ON c.id = a.expense_correction_id
          LEFT JOIN vehicles_vehicleexpensereversal er ON er.id = a.expense_reversal_id
          LEFT JOIN vehicles_vehicleexpenserefund ef ON ef.id = a.expense_refund_id
         WHERE c.expense_id = v_expense_id OR er.expense_id = v_expense_id OR ef.expense_id = v_expense_id;
        IF v_source_base + v_source_adjustments IS DISTINCT FROM 0 THEN
            RAISE EXCEPTION 'Stock-returned Vehicle Expense Fund-use ledger must net to zero'
                USING ERRCODE = '23514';
        END IF;
        SELECT EXISTS (
            SELECT 1 FROM accounts_accountsecurityevent e
             WHERE e.action = 'vehicle.expense.refund' AND e.company_id = v_company
               AND e.branch_id = v_branch AND e.resource_id = v_expense_id AND e.actor_id = v_actor
               AND e.metadata->>'refund_id' = v_expense_refund_id::text
        ) INTO v_security_exists;
    END IF;
    IF NOT v_security_exists THEN
        RAISE EXCEPTION 'Fund-use correction requires a matching audited Vehicle correction'
            USING ERRCODE = '23514';
    END IF;
    RETURN NULL;
END;
$$;

CREATE CONSTRAINT TRIGGER investor_expense_refund_fund_complete
AFTER INSERT ON vehicles_vehicleexpenserefund
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION investor_fund_use_adjustment_assert_complete();

DO $$
DECLARE
    v_definition text;
    v_old text;
    v_new text;
BEGIN
    SELECT pg_get_functiondef('vehicles_phase5_record_insert_guard()'::regprocedure)
      INTO v_definition;

    v_old := '    IF TG_TABLE_NAME = ''vehicles_vehiclepurchasecorrection'' THEN
        SELECT tenant_id, branch_id, purchase_cost, investor_fund_amount,
               running_capital_amount, investor_id
          INTO v_company, v_branch, v_current_amount, v_current_fund,
               v_current_running, v_investor
          FROM vehicles_vehiclepurchase WHERE id = NEW.purchase_id FOR UPDATE;';
    v_new := '    IF TG_TABLE_NAME = ''vehicles_vehiclepurchasecorrection'' THEN
        SELECT tenant_id, branch_id, purchase_cost, investor_fund_amount,
               running_capital_amount, investor_id
          INTO v_company, v_branch, v_current_amount, v_current_fund,
               v_current_running, v_investor
          FROM vehicles_vehiclepurchase WHERE id = NEW.purchase_id FOR UPDATE;
        IF EXISTS (
            SELECT 1 FROM vehicles_vehiclepurchasecorrection pc
             WHERE pc.purchase_id = NEW.purchase_id AND pc.has_investor_override
        ) THEN
            SELECT pc.investor_id INTO v_investor
              FROM vehicles_vehiclepurchasecorrection pc
             WHERE pc.purchase_id = NEW.purchase_id AND pc.has_investor_override
             ORDER BY pc.version DESC, pc.id DESC LIMIT 1;
        END IF;';
    IF length(v_definition) - length(replace(v_definition, v_old, '')) <> length(v_old) THEN
        RAISE EXCEPTION 'Expected exactly one Purchase correction lookup in vehicles_phase5_record_insert_guard';
    END IF;
    v_definition := replace(v_definition, v_old, v_new);

    v_old := '        SELECT EXISTS (
            SELECT 1
              FROM vehicles_vehiclepurchase p
             WHERE p.vehicle_id = v_vehicle
               AND COALESCE(
                   (SELECT pc.investor_fund_amount
                      FROM vehicles_vehiclepurchasecorrection pc
                     WHERE pc.purchase_id = p.id
                     ORDER BY pc.version DESC, pc.id DESC
                     LIMIT 1),
                   p.investor_fund_amount
               ) > 0
            UNION ALL
            SELECT 1
              FROM vehicles_vehicleexpense e
             WHERE e.vehicle_id = v_vehicle
               AND COALESCE(
                   (SELECT ec.investor_fund_amount
                      FROM vehicles_vehicleexpensecorrection ec
                     WHERE ec.expense_id = e.id
                     ORDER BY ec.version DESC, ec.id DESC
                     LIMIT 1),
                   e.investor_fund_amount
               ) > 0
        ) INTO v_investor_funded;';
    v_new := '        SELECT EXISTS (
            SELECT 1
              FROM vehicles_vehiclepurchase p
             WHERE p.vehicle_id = v_vehicle
               AND (
                   COALESCE(
                       (SELECT pc.investor_fund_amount
                          FROM vehicles_vehiclepurchasecorrection pc
                         WHERE pc.purchase_id = p.id
                         ORDER BY pc.version DESC, pc.id DESC
                         LIMIT 1),
                       p.investor_fund_amount
                   ) > 0
                   OR COALESCE(
                       (SELECT pc.investor_id
                          FROM vehicles_vehiclepurchasecorrection pc
                         WHERE pc.purchase_id = p.id AND pc.has_investor_override
                         ORDER BY pc.version DESC, pc.id DESC
                         LIMIT 1),
                       p.investor_id
                   ) IS NOT NULL
               )
            UNION ALL
            SELECT 1
              FROM vehicles_vehicleexpense e
             WHERE e.vehicle_id = v_vehicle
               AND NOT EXISTS (SELECT 1 FROM vehicles_vehicleexpensereversal er WHERE er.expense_id = e.id)
               AND NOT EXISTS (SELECT 1 FROM inventory_stockmovement sm WHERE sm.vehicle_expense_id = e.id AND sm.movement_type = ''RETURN_IN'')
               AND (
                   COALESCE(
                       (SELECT ec.investor_fund_amount
                          FROM vehicles_vehicleexpensecorrection ec
                         WHERE ec.expense_id = e.id
                         ORDER BY ec.version DESC, ec.id DESC
                         LIMIT 1),
                       e.investor_fund_amount
                   ) > 0
                   OR COALESCE(
                       (SELECT ec.investor_id
                          FROM vehicles_vehicleexpensecorrection ec
                         WHERE ec.expense_id = e.id AND ec.has_investor_override
                         ORDER BY ec.version DESC, ec.id DESC
                         LIMIT 1),
                       e.investor_id
                   ) IS NOT NULL
               )
        ) INTO v_investor_funded;';
    IF length(v_definition) - length(replace(v_definition, v_old, '')) <> length(v_old) THEN
        RAISE EXCEPTION 'Expected exactly one Sale receipt investor check in vehicles_phase5_record_insert_guard';
    END IF;
    v_definition := replace(v_definition, v_old, v_new);

    EXECUTE v_definition;
END;
$$;
"""


REVERSE_SQL_STATIC = r"""
DROP TRIGGER IF EXISTS investor_expense_refund_fund_complete ON vehicles_vehicleexpenserefund;
DROP TRIGGER IF EXISTS vehicle_sale_reversal_complete ON vehicles_vehiclesalereversal;
DROP FUNCTION IF EXISTS vehicle_sale_reversal_assert_complete();

CREATE OR REPLACE FUNCTION vehicles_block_move_after_sale()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.current_branch_id IS DISTINCT FROM OLD.current_branch_id
       AND EXISTS (SELECT 1 FROM vehicles_vehiclesale WHERE vehicle_id = OLD.id) THEN
        RAISE EXCEPTION 'A Vehicle with a confirmed Sale cannot be moved between Branches'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

DO $$
DECLARE
    v_definition text;
    v_old text;
    v_new text;
BEGIN
    SELECT pg_get_functiondef('vehicles_phase5_record_insert_guard()'::regprocedure)
      INTO v_definition;

    v_old := '    IF TG_TABLE_NAME = ''vehicles_vehiclepurchasecorrection'' THEN
        SELECT tenant_id, branch_id, purchase_cost, investor_fund_amount,
               running_capital_amount, investor_id
          INTO v_company, v_branch, v_current_amount, v_current_fund,
               v_current_running, v_investor
          FROM vehicles_vehiclepurchase WHERE id = NEW.purchase_id FOR UPDATE;
        IF EXISTS (
            SELECT 1 FROM vehicles_vehiclepurchasecorrection pc
             WHERE pc.purchase_id = NEW.purchase_id AND pc.has_investor_override
        ) THEN
            SELECT pc.investor_id INTO v_investor
              FROM vehicles_vehiclepurchasecorrection pc
             WHERE pc.purchase_id = NEW.purchase_id AND pc.has_investor_override
             ORDER BY pc.version DESC, pc.id DESC LIMIT 1;
        END IF;';
    v_new := '    IF TG_TABLE_NAME = ''vehicles_vehiclepurchasecorrection'' THEN
        SELECT tenant_id, branch_id, purchase_cost, investor_fund_amount,
               running_capital_amount, investor_id
          INTO v_company, v_branch, v_current_amount, v_current_fund,
               v_current_running, v_investor
          FROM vehicles_vehiclepurchase WHERE id = NEW.purchase_id FOR UPDATE;';
    IF length(v_definition) - length(replace(v_definition, v_old, '')) = length(v_old) THEN
        v_definition := replace(v_definition, v_old, v_new);
    END IF;

    v_old := '        SELECT EXISTS (
            SELECT 1
              FROM vehicles_vehiclepurchase p
             WHERE p.vehicle_id = v_vehicle
               AND (
                   COALESCE(
                       (SELECT pc.investor_fund_amount
                          FROM vehicles_vehiclepurchasecorrection pc
                         WHERE pc.purchase_id = p.id
                         ORDER BY pc.version DESC, pc.id DESC
                         LIMIT 1),
                       p.investor_fund_amount
                   ) > 0
                   OR COALESCE(
                       (SELECT pc.investor_id
                          FROM vehicles_vehiclepurchasecorrection pc
                         WHERE pc.purchase_id = p.id AND pc.has_investor_override
                         ORDER BY pc.version DESC, pc.id DESC
                         LIMIT 1),
                       p.investor_id
                   ) IS NOT NULL
               )
            UNION ALL
            SELECT 1
              FROM vehicles_vehicleexpense e
             WHERE e.vehicle_id = v_vehicle
               AND NOT EXISTS (SELECT 1 FROM vehicles_vehicleexpensereversal er WHERE er.expense_id = e.id)
               AND NOT EXISTS (SELECT 1 FROM inventory_stockmovement sm WHERE sm.vehicle_expense_id = e.id AND sm.movement_type = ''RETURN_IN'')
               AND (
                   COALESCE(
                       (SELECT ec.investor_fund_amount
                          FROM vehicles_vehicleexpensecorrection ec
                         WHERE ec.expense_id = e.id
                         ORDER BY ec.version DESC, ec.id DESC
                         LIMIT 1),
                       e.investor_fund_amount
                   ) > 0
                   OR COALESCE(
                       (SELECT ec.investor_id
                          FROM vehicles_vehicleexpensecorrection ec
                         WHERE ec.expense_id = e.id AND ec.has_investor_override
                         ORDER BY ec.version DESC, ec.id DESC
                         LIMIT 1),
                       e.investor_id
                   ) IS NOT NULL
               )
        ) INTO v_investor_funded;';
    v_new := '        SELECT EXISTS (
            SELECT 1
              FROM vehicles_vehiclepurchase p
             WHERE p.vehicle_id = v_vehicle
               AND COALESCE(
                   (SELECT pc.investor_fund_amount
                      FROM vehicles_vehiclepurchasecorrection pc
                     WHERE pc.purchase_id = p.id
                     ORDER BY pc.version DESC, pc.id DESC
                     LIMIT 1),
                   p.investor_fund_amount
               ) > 0
            UNION ALL
            SELECT 1
              FROM vehicles_vehicleexpense e
             WHERE e.vehicle_id = v_vehicle
               AND COALESCE(
                   (SELECT ec.investor_fund_amount
                      FROM vehicles_vehicleexpensecorrection ec
                     WHERE ec.expense_id = e.id
                     ORDER BY ec.version DESC, ec.id DESC
                     LIMIT 1),
                   e.investor_fund_amount
               ) > 0
        ) INTO v_investor_funded;';
    IF length(v_definition) - length(replace(v_definition, v_old, '')) = length(v_old) THEN
        v_definition := replace(v_definition, v_old, v_new);
    END IF;

    EXECUTE v_definition;
END;
$$;
"""


def install_sql(apps, schema_editor):
    schema_editor.execute(FORWARD_SQL, params=None)


def restore_sql(apps, schema_editor):
    schema_editor.execute(REVERSE_SQL_STATIC, params=None)
    m0004 = import_module("apps.vehicles.migrations.0004_vehicleexpensepayment_vehicleexpenserefund").FORWARD_SQL
    m0016 = import_module("apps.vehicles.migrations.0016_company_only_corrections_refunds_and_purchase_constraint").FORWARD_GUARD_SQL
    m0024 = import_module("apps.vehicles.migrations.0024_vehicle_expense_edit_reversal_triggers").FORWARD_SQL
    m0026 = import_module("apps.vehicles.migrations.0026_vehicle_sale_reversal").FORWARD_TRIGGERS_SQL

    pay_guard = m0004[
        m0004.index("CREATE FUNCTION vehicle_expense_payment_guard()") : m0004.index(
            "CREATE TRIGGER vehicle_expense_payment_insert_guard"
        )
    ].replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)
    refund_guard = m0016[m0016.index("CREATE OR REPLACE FUNCTION vehicle_expense_refund_guard()") :]
    adj_complete = m0024[
        m0024.index("CREATE OR REPLACE FUNCTION investor_fund_use_adjustment_assert_complete()") : m0024.index(
            "CREATE CONSTRAINT TRIGGER investor_expense_reversal_fund_complete"
        )
    ]
    sale_rev_guard = m0026[
        m0026.index("CREATE OR REPLACE FUNCTION vehicle_sale_reversal_insert_guard()") : m0026.index(
            "CREATE TRIGGER vehicle_sale_reversal_insert_guard"
        )
    ]
    schema_editor.execute("\n".join([pay_guard, refund_guard, adj_complete, sale_rev_guard]), params=None)


class Migration(migrations.Migration):

    dependencies = [
        ("investment", "0069_phase_a_sql_parity"),
        ("vehicles", "0026_vehicle_sale_reversal"),
    ]

    operations = [
        migrations.RunPython(install_sql, restore_sql),
    ]
