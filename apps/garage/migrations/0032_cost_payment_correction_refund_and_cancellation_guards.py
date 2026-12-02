from django.db import migrations


FORWARD_SQL = r"""
CREATE OR REPLACE FUNCTION garage_cost_net_paid(cid uuid) RETURNS numeric LANGUAGE sql VOLATILE AS $$
  SELECT COALESCE((SELECT SUM(e.amount) FROM garage_garagecustomercostpayment p JOIN accounting_accountingevent e ON e.id=p.event_id WHERE p.cost_id=cid),0)
       + COALESCE((SELECT SUM(COALESCE(repl.amount,0)-prev.amount) FROM garage_garagecustomercostpaymentcorrection c
          JOIN garage_garagecustomercostpayment p ON p.id=c.payment_id
          JOIN accounting_accountingevent prev ON prev.id=c.previous_event_id
          LEFT JOIN accounting_accountingevent repl ON repl.id=c.replacement_event_id WHERE p.cost_id=cid),0)
       - COALESCE((SELECT SUM(applied_amount) FROM garage_garagecustomercostrefund WHERE cost_id=cid),0)
$$;

CREATE OR REPLACE FUNCTION garage_cost_payment_correction_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE jid uuid; cid uuid; company_id uuid; branch_id uuid; root_event uuid; rev_company uuid; rev_code text;
        old_event record; reversal record; replacement record; old_account uuid; reverse_account uuid;
        latest integer; last_replacement uuid; gross_paid numeric; corrections numeric; prior_refunds numeric;
        new_net_paid numeric; cost_amount numeric;
BEGIN
    SELECT j.id, c.id, j.tenant_id, j.branch_id, p.event_id INTO jid, cid, company_id, branch_id, root_event
      FROM garage_garagecustomercostpayment p JOIN garage_garagecustomercost c ON c.id=p.cost_id
      JOIN garage_garagejob j ON j.id=c.job_id WHERE p.id=NEW.payment_id FOR UPDATE OF j;
    SELECT tenant_id, module_code INTO rev_company, rev_code FROM tenants_companymodulestate WHERE id=NEW.module_revision_id;
    SELECT COALESCE(MAX(version),0) INTO latest FROM garage_garagecustomercostpaymentcorrection WHERE payment_id=NEW.payment_id;
    IF latest>0 THEN SELECT replacement_event_id INTO last_replacement FROM garage_garagecustomercostpaymentcorrection WHERE payment_id=NEW.payment_id AND version=latest; END IF;
    SELECT * INTO old_event FROM accounting_accountingevent WHERE id=NEW.previous_event_id;
    SELECT * INTO reversal FROM accounting_accountingevent WHERE id=NEW.reversal_event_id;
    IF company_id IS NULL OR rev_company IS DISTINCT FROM company_id OR rev_code IS DISTINCT FROM 'garage'
       OR NEW.version <> latest+1 OR (latest=0 AND NEW.previous_event_id IS DISTINCT FROM root_event)
       OR (latest>0 AND (last_replacement IS NULL OR NEW.previous_event_id IS DISTINCT FROM last_replacement))
       OR old_event.tenant_id IS DISTINCT FROM company_id OR old_event.branch_id IS DISTINCT FROM branch_id
       OR old_event.event_type IS DISTINCT FROM 'GARAGE_COST_PAYMENT' OR old_event.effect_sign <> 1
       OR reversal.reversal_of_id IS DISTINCT FROM NEW.previous_event_id OR reversal.actor_id IS DISTINCT FROM NEW.actor_id
       OR reversal.correction_reason IS DISTINCT FROM NEW.reason THEN
        RAISE EXCEPTION 'Garage cost payment correction scope or reversal invalid' USING ERRCODE='23514';
    END IF;
    IF EXISTS (SELECT 1 FROM garage_garagecustomercostcancellation WHERE cost_id=cid) THEN
        RAISE EXCEPTION 'Cancelled garage customer cost cannot have payment corrections' USING ERRCODE='23514';
    END IF;
    SELECT account_id INTO old_account FROM accounting_accountmovement WHERE event_id=NEW.previous_event_id;
    SELECT account_id INTO reverse_account FROM accounting_accountmovement WHERE event_id=NEW.reversal_event_id;
    IF old_account IS NULL OR reverse_account IS DISTINCT FROM old_account THEN RAISE EXCEPTION 'Garage cost reversal account invalid' USING ERRCODE='23514'; END IF;
    SELECT COALESCE(SUM(e.amount), 0) INTO gross_paid
      FROM garage_garagecustomercostpayment p
      JOIN accounting_accountingevent e ON e.id=p.event_id WHERE p.cost_id=cid;
    SELECT COALESCE(SUM(COALESCE(repl.amount, 0)-prev.amount), 0) INTO corrections
      FROM garage_garagecustomercostpaymentcorrection c
      JOIN garage_garagecustomercostpayment p ON p.id=c.payment_id
      JOIN accounting_accountingevent prev ON prev.id=c.previous_event_id
      LEFT JOIN accounting_accountingevent repl ON repl.id=c.replacement_event_id
     WHERE p.cost_id=cid;
    SELECT COALESCE(SUM(applied_amount), 0) INTO prior_refunds
      FROM garage_garagecustomercostrefund WHERE cost_id=cid;
    new_net_paid := gross_paid + corrections - prior_refunds - old_event.amount;
    IF NEW.replacement_event_id IS NOT NULL THEN
        SELECT * INTO replacement FROM accounting_accountingevent WHERE id=NEW.replacement_event_id;
        IF replacement.replaces_event_id IS DISTINCT FROM NEW.previous_event_id OR replacement.actor_id IS DISTINCT FROM NEW.actor_id
           OR replacement.tenant_id IS DISTINCT FROM company_id OR replacement.branch_id IS DISTINCT FROM branch_id
           OR replacement.event_type IS DISTINCT FROM 'GARAGE_COST_PAYMENT' OR replacement.effect_sign <> 1
           OR replacement.source_reference IS DISTINCT FROM old_event.source_reference OR replacement.correction_reason IS DISTINCT FROM NEW.reason THEN
            RAISE EXCEPTION 'Garage cost replacement invalid' USING ERRCODE='23514';
        END IF;
        new_net_paid := new_net_paid + replacement.amount;
    END IF;
    SELECT COALESCE((SELECT amount FROM garage_garagecustomercostcorrection WHERE cost_id=cid ORDER BY version DESC LIMIT 1),
                    (SELECT amount FROM garage_garagecustomercost WHERE id=cid)) INTO cost_amount;
    IF cost_amount IS NULL OR new_net_paid < 0 OR new_net_paid > cost_amount THEN
        RAISE EXCEPTION 'Garage cost payment exceeds cost or falls below refunds' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END; $$;

CREATE OR REPLACE FUNCTION garage_cost_payment_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    j_company uuid; j_branch uuid; j_context text; rev_company uuid; rev_code text;
    ev record; cost_amount numeric; gross_paid numeric; corrections numeric; prior_refunds numeric; net_paid numeric;
BEGIN
    SELECT j.tenant_id, j.branch_id, j.context INTO j_company, j_branch, j_context
      FROM garage_garagecustomercost c JOIN garage_garagejob j ON j.id=c.job_id
     WHERE c.id=NEW.cost_id FOR UPDATE OF j;
    SELECT tenant_id, module_code INTO rev_company, rev_code
      FROM tenants_companymodulestate WHERE id=NEW.module_revision_id;
    SELECT * INTO ev FROM accounting_accountingevent WHERE id=NEW.event_id;
    SELECT COALESCE((SELECT amount FROM garage_garagecustomercostcorrection
                      WHERE cost_id=NEW.cost_id ORDER BY version DESC LIMIT 1),
                    (SELECT amount FROM garage_garagecustomercost WHERE id=NEW.cost_id))
      INTO cost_amount;
    SELECT COALESCE(SUM(e.amount), 0) INTO gross_paid
      FROM garage_garagecustomercostpayment p
      JOIN accounting_accountingevent e ON e.id=p.event_id WHERE p.cost_id=NEW.cost_id;
    SELECT COALESCE(SUM(COALESCE(replacement.amount, 0)-previous.amount), 0)
      INTO corrections
      FROM garage_garagecustomercostpaymentcorrection c
      JOIN garage_garagecustomercostpayment p ON p.id=c.payment_id
      JOIN accounting_accountingevent previous ON previous.id=c.previous_event_id
      LEFT JOIN accounting_accountingevent replacement ON replacement.id=c.replacement_event_id
     WHERE p.cost_id=NEW.cost_id;
    SELECT COALESCE(SUM(applied_amount), 0) INTO prior_refunds
      FROM garage_garagecustomercostrefund WHERE cost_id=NEW.cost_id;
    IF j_company IS NULL OR j_context IS DISTINCT FROM 'EXTERNAL_CUSTOMER'
       OR rev_company IS DISTINCT FROM j_company OR rev_code IS DISTINCT FROM 'garage'
       OR ev.tenant_id IS DISTINCT FROM j_company OR ev.branch_id IS DISTINCT FROM j_branch
       OR ev.event_type IS DISTINCT FROM 'GARAGE_COST_PAYMENT' OR ev.actor_id IS DISTINCT FROM NEW.actor_id
       OR cost_amount IS NULL OR ev.amount <= 0
       OR EXISTS (SELECT 1 FROM garage_garagecustomercostcancellation WHERE cost_id=NEW.cost_id) THEN
        RAISE EXCEPTION 'Garage cost payment scope is invalid' USING ERRCODE='23514';
    END IF;
    SELECT tenant_id, module_code INTO rev_company, rev_code
      FROM tenants_companymodulestate WHERE id=ev.module_revision_id;
    IF rev_company IS DISTINCT FROM j_company OR rev_code IS DISTINCT FROM 'accounting' THEN
        RAISE EXCEPTION 'Garage cost payment requires a same-Company Accounting revision' USING ERRCODE='23514';
    END IF;
    net_paid := gross_paid + corrections - prior_refunds;
    IF net_paid < 0 OR net_paid + ev.amount > cost_amount THEN
        RAISE EXCEPTION 'Garage cost payment exceeds the net payable' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END; $$;

CREATE OR REPLACE FUNCTION garage_customer_cost_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE job_id uuid; company_id uuid; current_status text; job_context text; rev_company uuid; rev_code text; latest integer;
BEGIN
    IF TG_TABLE_NAME = 'garage_garagecustomercost' THEN job_id := NEW.job_id;
    ELSE SELECT c.job_id INTO job_id FROM garage_garagecustomercost c WHERE c.id=NEW.cost_id; END IF;
    SELECT tenant_id, status, context INTO company_id, current_status, job_context FROM garage_garagejob WHERE id=job_id FOR UPDATE;
    SELECT tenant_id, module_code INTO rev_company, rev_code FROM tenants_companymodulestate WHERE id=NEW.module_revision_id;
    IF company_id IS NULL OR current_status <> 'OPEN' OR job_context <> 'EXTERNAL_CUSTOMER'
       OR rev_company IS DISTINCT FROM company_id OR rev_code IS DISTINCT FROM 'garage' THEN
        RAISE EXCEPTION 'Garage customer cost requires an open external Job and matching Company revision' USING ERRCODE='23514';
    END IF;
    IF TG_TABLE_NAME = 'garage_garagecustomercostcorrection' THEN
        IF EXISTS (SELECT 1 FROM garage_garagecustomercostcancellation WHERE cost_id=NEW.cost_id) THEN
            RAISE EXCEPTION 'Cancelled garage customer cost cannot be corrected' USING ERRCODE='23514';
        END IF;
        SELECT COALESCE(MAX(version), 0) INTO latest FROM garage_garagecustomercostcorrection WHERE cost_id=NEW.cost_id;
        IF NEW.version <> latest + 1 THEN RAISE EXCEPTION 'Garage cost correction version invalid' USING ERRCODE='23514'; END IF;
    END IF;
    RETURN NEW;
END; $$;

CREATE FUNCTION garage_cost_cancellation_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE j_company uuid; j_status text; j_context text; rev_company uuid; rev_code text;
        gross_paid numeric; corrections numeric; refunds numeric;
BEGIN
    SELECT j.tenant_id, j.status, j.context INTO j_company, j_status, j_context
      FROM garage_garagecustomercost c JOIN garage_garagejob j ON j.id=c.job_id
     WHERE c.id=NEW.cost_id FOR UPDATE OF j;
    SELECT tenant_id, module_code INTO rev_company, rev_code
      FROM tenants_companymodulestate WHERE id=NEW.module_revision_id;
    IF j_company IS NULL OR j_status IS DISTINCT FROM 'OPEN' OR j_context IS DISTINCT FROM 'EXTERNAL_CUSTOMER'
       OR rev_company IS DISTINCT FROM j_company OR rev_code IS DISTINCT FROM 'garage' THEN
        RAISE EXCEPTION 'Garage customer cost cancellation requires an open external Job and matching Company revision' USING ERRCODE='23514';
    END IF;
    SELECT COALESCE(SUM(e.amount), 0) INTO gross_paid
      FROM garage_garagecustomercostpayment p JOIN accounting_accountingevent e ON e.id=p.event_id
     WHERE p.cost_id=NEW.cost_id;
    SELECT COALESCE(SUM(COALESCE(repl.amount, 0)-prev.amount), 0) INTO corrections
      FROM garage_garagecustomercostpaymentcorrection c
      JOIN garage_garagecustomercostpayment p ON p.id=c.payment_id
      JOIN accounting_accountingevent prev ON prev.id=c.previous_event_id
      LEFT JOIN accounting_accountingevent repl ON repl.id=c.replacement_event_id
     WHERE p.cost_id=NEW.cost_id;
    IF gross_paid + corrections <> 0 OR EXISTS (SELECT 1 FROM garage_garagecustomercostrefund WHERE cost_id=NEW.cost_id) THEN
        RAISE EXCEPTION 'Only an unpaid customer cost without refund history can be cancelled' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END; $$;

CREATE OR REPLACE FUNCTION garage_customer_cost_refund_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    j_company uuid; j_branch uuid; j_context text; rev_company uuid; rev_code text;
    ev record; gross_paid numeric; corrections numeric; paid numeric; prior_refunds numeric;
BEGIN
    SELECT j.tenant_id, j.branch_id, j.context INTO j_company, j_branch, j_context
      FROM garage_garagecustomercost c JOIN garage_garagejob j ON j.id=c.job_id
     WHERE c.id=NEW.cost_id FOR UPDATE OF j;
    SELECT * INTO ev FROM accounting_accountingevent WHERE id=NEW.event_id;
    SELECT tenant_id, module_code INTO rev_company, rev_code
      FROM tenants_companymodulestate WHERE id=NEW.module_revision_id;
    SELECT COALESCE(SUM(e.amount), 0) INTO gross_paid
      FROM garage_garagecustomercostpayment p
      JOIN accounting_accountingevent e ON e.id=p.event_id WHERE p.cost_id=NEW.cost_id;
    SELECT COALESCE(SUM(COALESCE(replacement.amount, 0)-previous.amount), 0)
      INTO corrections
      FROM garage_garagecustomercostpaymentcorrection c
      JOIN garage_garagecustomercostpayment p ON p.id=c.payment_id
      JOIN accounting_accountingevent previous ON previous.id=c.previous_event_id
      LEFT JOIN accounting_accountingevent replacement ON replacement.id=c.replacement_event_id
     WHERE p.cost_id=NEW.cost_id;
    SELECT COALESCE(SUM(applied_amount), 0) INTO prior_refunds
      FROM garage_garagecustomercostrefund WHERE cost_id=NEW.cost_id;
    paid := gross_paid + corrections;
    IF j_company IS NULL OR j_context IS DISTINCT FROM 'EXTERNAL_CUSTOMER'
       OR rev_company IS DISTINCT FROM j_company OR rev_code IS DISTINCT FROM 'garage'
       OR ev.tenant_id IS DISTINCT FROM j_company OR ev.branch_id IS DISTINCT FROM j_branch
       OR ev.event_type IS DISTINCT FROM 'GARAGE_COST_REFUND' OR ev.actor_id IS DISTINCT FROM NEW.actor_id
       OR ev.effect_sign <> 1 OR ev.reversal_of_id IS NOT NULL OR ev.replaces_event_id IS NOT NULL
       OR ev.category_id IS NOT NULL OR ev.amount <= 0
       OR NEW.applied_amount < 0 OR NEW.applied_amount > ev.amount
       OR prior_refunds + NEW.applied_amount > paid
       OR EXISTS (SELECT 1 FROM garage_garagecustomercostcancellation WHERE cost_id=NEW.cost_id) THEN
        RAISE EXCEPTION 'Garage customer cost refund scope or applied amount is invalid' USING ERRCODE='23514';
    END IF;
    SELECT tenant_id, module_code INTO rev_company, rev_code
      FROM tenants_companymodulestate WHERE id=ev.module_revision_id;
    IF rev_company IS DISTINCT FROM j_company OR rev_code IS DISTINCT FROM 'accounting' THEN
        RAISE EXCEPTION 'Garage customer cost refund requires a same-Company Accounting revision' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END; $$;

CREATE TRIGGER garage_cost_cancellation_scope BEFORE INSERT ON garage_garagecustomercostcancellation
    FOR EACH ROW EXECUTE FUNCTION garage_cost_cancellation_guard();
CREATE TRIGGER garage_cost_cancellation_immutable BEFORE UPDATE OR DELETE ON garage_garagecustomercostcancellation
    FOR EACH ROW EXECUTE FUNCTION garage_history_retained();
"""

REVERSE_SQL = r"""
DROP TRIGGER garage_cost_cancellation_immutable ON garage_garagecustomercostcancellation;
DROP TRIGGER garage_cost_cancellation_scope ON garage_garagecustomercostcancellation;
DROP FUNCTION garage_cost_cancellation_guard();

CREATE OR REPLACE FUNCTION garage_customer_cost_refund_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    j_company uuid; j_branch uuid; j_context text; rev_company uuid; rev_code text;
    ev record; gross_paid numeric; corrections numeric; paid numeric; prior_refunds numeric;
BEGIN
    SELECT j.tenant_id, j.branch_id, j.context INTO j_company, j_branch, j_context
      FROM garage_garagecustomercost c JOIN garage_garagejob j ON j.id=c.job_id
     WHERE c.id=NEW.cost_id FOR UPDATE OF j;
    SELECT * INTO ev FROM accounting_accountingevent WHERE id=NEW.event_id;
    SELECT tenant_id, module_code INTO rev_company, rev_code
      FROM tenants_companymodulestate WHERE id=NEW.module_revision_id;
    SELECT COALESCE(SUM(e.amount), 0) INTO gross_paid
      FROM garage_garagecustomercostpayment p
      JOIN accounting_accountingevent e ON e.id=p.event_id WHERE p.cost_id=NEW.cost_id;
    SELECT COALESCE(SUM(COALESCE(replacement.amount, 0)-previous.amount), 0)
      INTO corrections
      FROM garage_garagecustomercostpaymentcorrection c
      JOIN garage_garagecustomercostpayment p ON p.id=c.payment_id
      JOIN accounting_accountingevent previous ON previous.id=c.previous_event_id
      LEFT JOIN accounting_accountingevent replacement ON replacement.id=c.replacement_event_id
     WHERE p.cost_id=NEW.cost_id;
    SELECT COALESCE(SUM(applied_amount), 0) INTO prior_refunds
      FROM garage_garagecustomercostrefund WHERE cost_id=NEW.cost_id;
    paid := gross_paid + corrections;
    IF j_company IS NULL OR j_context IS DISTINCT FROM 'EXTERNAL_CUSTOMER'
       OR rev_company IS DISTINCT FROM j_company OR rev_code IS DISTINCT FROM 'garage'
       OR ev.tenant_id IS DISTINCT FROM j_company OR ev.branch_id IS DISTINCT FROM j_branch
       OR ev.event_type IS DISTINCT FROM 'GARAGE_COST_REFUND' OR ev.actor_id IS DISTINCT FROM NEW.actor_id
       OR ev.effect_sign <> 1 OR ev.reversal_of_id IS NOT NULL OR ev.replaces_event_id IS NOT NULL
       OR ev.category_id IS NOT NULL OR ev.amount <= 0
       OR NEW.applied_amount < 0 OR NEW.applied_amount > ev.amount
       OR prior_refunds + NEW.applied_amount > paid THEN
        RAISE EXCEPTION 'Garage customer cost refund scope or applied amount is invalid' USING ERRCODE='23514';
    END IF;
    SELECT tenant_id, module_code INTO rev_company, rev_code
      FROM tenants_companymodulestate WHERE id=ev.module_revision_id;
    IF rev_company IS DISTINCT FROM j_company OR rev_code IS DISTINCT FROM 'accounting' THEN
        RAISE EXCEPTION 'Garage customer cost refund requires a same-Company Accounting revision' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END; $$;

CREATE OR REPLACE FUNCTION garage_customer_cost_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE job_id uuid; company_id uuid; current_status text; job_context text; rev_company uuid; rev_code text; latest integer;
BEGIN
    IF TG_TABLE_NAME = 'garage_garagecustomercost' THEN job_id := NEW.job_id;
    ELSE SELECT c.job_id INTO job_id FROM garage_garagecustomercost c WHERE c.id=NEW.cost_id; END IF;
    SELECT tenant_id, status, context INTO company_id, current_status, job_context FROM garage_garagejob WHERE id=job_id FOR UPDATE;
    SELECT tenant_id, module_code INTO rev_company, rev_code FROM tenants_companymodulestate WHERE id=NEW.module_revision_id;
    IF company_id IS NULL OR current_status <> 'OPEN' OR job_context <> 'EXTERNAL_CUSTOMER'
       OR rev_company IS DISTINCT FROM company_id OR rev_code IS DISTINCT FROM 'garage' THEN
        RAISE EXCEPTION 'Garage customer cost requires an open external Job and matching Company revision' USING ERRCODE='23514';
    END IF;
    IF TG_TABLE_NAME = 'garage_garagecustomercostcorrection' THEN
        SELECT COALESCE(MAX(version), 0) INTO latest FROM garage_garagecustomercostcorrection WHERE cost_id=NEW.cost_id;
        IF NEW.version <> latest + 1 THEN RAISE EXCEPTION 'Garage cost correction version invalid' USING ERRCODE='23514'; END IF;
    END IF;
    RETURN NEW;
END; $$;

CREATE OR REPLACE FUNCTION garage_cost_payment_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    j_company uuid; j_branch uuid; j_context text; rev_company uuid; rev_code text;
    ev record; cost_amount numeric; gross_paid numeric; corrections numeric; prior_refunds numeric; net_paid numeric;
BEGIN
    SELECT j.tenant_id, j.branch_id, j.context INTO j_company, j_branch, j_context
      FROM garage_garagecustomercost c JOIN garage_garagejob j ON j.id=c.job_id
     WHERE c.id=NEW.cost_id FOR UPDATE OF j;
    SELECT tenant_id, module_code INTO rev_company, rev_code
      FROM tenants_companymodulestate WHERE id=NEW.module_revision_id;
    SELECT * INTO ev FROM accounting_accountingevent WHERE id=NEW.event_id;
    SELECT COALESCE((SELECT amount FROM garage_garagecustomercostcorrection
                      WHERE cost_id=NEW.cost_id ORDER BY version DESC LIMIT 1),
                    (SELECT amount FROM garage_garagecustomercost WHERE id=NEW.cost_id))
      INTO cost_amount;
    SELECT COALESCE(SUM(e.amount), 0) INTO gross_paid
      FROM garage_garagecustomercostpayment p
      JOIN accounting_accountingevent e ON e.id=p.event_id WHERE p.cost_id=NEW.cost_id;
    SELECT COALESCE(SUM(COALESCE(replacement.amount, 0)-previous.amount), 0)
      INTO corrections
      FROM garage_garagecustomercostpaymentcorrection c
      JOIN garage_garagecustomercostpayment p ON p.id=c.payment_id
      JOIN accounting_accountingevent previous ON previous.id=c.previous_event_id
      LEFT JOIN accounting_accountingevent replacement ON replacement.id=c.replacement_event_id
     WHERE p.cost_id=NEW.cost_id;
    SELECT COALESCE(SUM(applied_amount), 0) INTO prior_refunds
      FROM garage_garagecustomercostrefund WHERE cost_id=NEW.cost_id;
    IF j_company IS NULL OR j_context IS DISTINCT FROM 'EXTERNAL_CUSTOMER'
       OR rev_company IS DISTINCT FROM j_company OR rev_code IS DISTINCT FROM 'garage'
       OR ev.tenant_id IS DISTINCT FROM j_company OR ev.branch_id IS DISTINCT FROM j_branch
       OR ev.event_type IS DISTINCT FROM 'GARAGE_COST_PAYMENT' OR ev.actor_id IS DISTINCT FROM NEW.actor_id
       OR cost_amount IS NULL OR ev.amount <= 0 THEN
        RAISE EXCEPTION 'Garage cost payment scope is invalid' USING ERRCODE='23514';
    END IF;
    SELECT tenant_id, module_code INTO rev_company, rev_code
      FROM tenants_companymodulestate WHERE id=ev.module_revision_id;
    IF rev_company IS DISTINCT FROM j_company OR rev_code IS DISTINCT FROM 'accounting' THEN
        RAISE EXCEPTION 'Garage cost payment requires a same-Company Accounting revision' USING ERRCODE='23514';
    END IF;
    net_paid := gross_paid + corrections - prior_refunds;
    IF net_paid < 0 OR net_paid + ev.amount > cost_amount THEN
        RAISE EXCEPTION 'Garage cost payment exceeds the net payable' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END; $$;

CREATE OR REPLACE FUNCTION garage_cost_net_paid(cid uuid) RETURNS numeric LANGUAGE sql VOLATILE AS $$
  SELECT COALESCE((SELECT SUM(e.amount) FROM garage_garagecustomercostpayment p JOIN accounting_accountingevent e ON e.id=p.event_id WHERE p.cost_id=cid),0)
       + COALESCE((SELECT SUM(COALESCE(repl.amount,0)-prev.amount) FROM garage_garagecustomercostpaymentcorrection c
          JOIN garage_garagecustomercostpayment p ON p.id=c.payment_id
          JOIN accounting_accountingevent prev ON prev.id=c.previous_event_id
          LEFT JOIN accounting_accountingevent repl ON repl.id=c.replacement_event_id WHERE p.cost_id=cid),0)
$$;

CREATE OR REPLACE FUNCTION garage_cost_payment_correction_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE jid uuid; cid uuid; company_id uuid; branch_id uuid; root_event uuid; rev_company uuid; rev_code text;
        old_event record; reversal record; replacement record; old_account uuid; reverse_account uuid;
        latest integer; last_replacement uuid; new_total numeric; cost_amount numeric;
BEGIN
    SELECT j.id, c.id, j.tenant_id, j.branch_id, p.event_id INTO jid, cid, company_id, branch_id, root_event
      FROM garage_garagecustomercostpayment p JOIN garage_garagecustomercost c ON c.id=p.cost_id
      JOIN garage_garagejob j ON j.id=c.job_id WHERE p.id=NEW.payment_id FOR UPDATE OF j;
    SELECT tenant_id, module_code INTO rev_company, rev_code FROM tenants_companymodulestate WHERE id=NEW.module_revision_id;
    SELECT COALESCE(MAX(version),0) INTO latest FROM garage_garagecustomercostpaymentcorrection WHERE payment_id=NEW.payment_id;
    IF latest>0 THEN SELECT replacement_event_id INTO last_replacement FROM garage_garagecustomercostpaymentcorrection WHERE payment_id=NEW.payment_id AND version=latest; END IF;
    SELECT * INTO old_event FROM accounting_accountingevent WHERE id=NEW.previous_event_id;
    SELECT * INTO reversal FROM accounting_accountingevent WHERE id=NEW.reversal_event_id;
    IF company_id IS NULL OR rev_company IS DISTINCT FROM company_id OR rev_code IS DISTINCT FROM 'garage'
       OR NEW.version <> latest+1 OR (latest=0 AND NEW.previous_event_id IS DISTINCT FROM root_event)
       OR (latest>0 AND (last_replacement IS NULL OR NEW.previous_event_id IS DISTINCT FROM last_replacement))
       OR old_event.tenant_id IS DISTINCT FROM company_id OR old_event.branch_id IS DISTINCT FROM branch_id
       OR old_event.event_type IS DISTINCT FROM 'GARAGE_COST_PAYMENT' OR old_event.effect_sign <> 1
       OR reversal.reversal_of_id IS DISTINCT FROM NEW.previous_event_id OR reversal.actor_id IS DISTINCT FROM NEW.actor_id
       OR reversal.correction_reason IS DISTINCT FROM NEW.reason THEN
        RAISE EXCEPTION 'Garage cost payment correction scope or reversal invalid' USING ERRCODE='23514';
    END IF;
    SELECT account_id INTO old_account FROM accounting_accountmovement WHERE event_id=NEW.previous_event_id;
    SELECT account_id INTO reverse_account FROM accounting_accountmovement WHERE event_id=NEW.reversal_event_id;
    IF old_account IS NULL OR reverse_account IS DISTINCT FROM old_account THEN RAISE EXCEPTION 'Garage cost reversal account invalid' USING ERRCODE='23514'; END IF;
    new_total := garage_cost_net_paid(cid)-old_event.amount;
    IF NEW.replacement_event_id IS NOT NULL THEN
        SELECT * INTO replacement FROM accounting_accountingevent WHERE id=NEW.replacement_event_id;
        IF replacement.replaces_event_id IS DISTINCT FROM NEW.previous_event_id OR replacement.actor_id IS DISTINCT FROM NEW.actor_id
           OR replacement.tenant_id IS DISTINCT FROM company_id OR replacement.branch_id IS DISTINCT FROM branch_id
           OR replacement.event_type IS DISTINCT FROM 'GARAGE_COST_PAYMENT' OR replacement.effect_sign <> 1
           OR replacement.source_reference IS DISTINCT FROM old_event.source_reference OR replacement.correction_reason IS DISTINCT FROM NEW.reason THEN
            RAISE EXCEPTION 'Garage cost replacement invalid' USING ERRCODE='23514';
        END IF;
        new_total := new_total+replacement.amount;
    END IF;
    SELECT COALESCE((SELECT amount FROM garage_garagecustomercostcorrection WHERE cost_id=cid ORDER BY version DESC LIMIT 1),
                    (SELECT amount FROM garage_garagecustomercost WHERE id=cid)) INTO cost_amount;
    IF cost_amount IS NULL OR new_total < 0 OR new_total > cost_amount THEN RAISE EXCEPTION 'Garage cost payment exceeds cost' USING ERRCODE='23514'; END IF;
    RETURN NEW;
END; $$;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("garage", "0031_garagecustomercostcancellation"),
    ]
    operations = [
        migrations.RunSQL(FORWARD_SQL, REVERSE_SQL),
    ]
