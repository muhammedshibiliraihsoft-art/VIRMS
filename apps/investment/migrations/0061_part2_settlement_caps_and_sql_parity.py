"""Consolidate Part 2 settlement caps, manual review isolation, and SQL trigger parity."""

from importlib import import_module

from django.db import migrations


PREVIOUS_0053 = import_module("apps.investment.migrations.0053_exit_profit_period_source_parity")
PREVIOUS_0060 = import_module("apps.investment.migrations.0060_part2_sql_trigger_parity")


FORWARD_SQL = r"""

CREATE OR REPLACE FUNCTION investment_credit_available(credit_uuid uuid) RETURNS numeric
LANGUAGE plpgsql STABLE AS $$
DECLARE
    company_uuid uuid; investor_uuid uuid; target_effective timestamptz;
    target_gross numeric; total_gross numeric; prior_gross numeric; principal_due numeric := 0;
    held_reserve numeric; item record; sale_price numeric; received numeric; running numeric;
    purchase_uuid uuid; purchase_investor uuid; refunded numeric; principal_refunded numeric; reviewed_due numeric;
BEGIN
    SELECT c.tenant_id, c.effective_at,
           COALESCE((SELECT x.to_investor_id FROM investment_investorfundcreditcorrection x
                      WHERE x.credit_id=c.id ORDER BY x.version DESC,x.id DESC LIMIT 1),c.investor_id)
      INTO company_uuid, target_effective, investor_uuid FROM investment_investorfundcredit c WHERE c.id=credit_uuid;
    IF NOT FOUND THEN RETURN NULL; END IF;
    -- Fail closed for all credits of an investor involved in a reassigned-after-allocation correction.
    IF EXISTS (SELECT 1 FROM investment_investorfundcreditcorrection x
        WHERE x.tenant_id=company_uuid
          AND (x.from_investor_id=investor_uuid OR x.to_investor_id=investor_uuid)
          AND (EXISTS (SELECT 1 FROM investment_investorfunduseallocation u WHERE u.credit_id=x.credit_id)
            OR EXISTS (SELECT 1 FROM investment_investorprincipalreturnallocation p WHERE p.credit_id=x.credit_id))) THEN
        RETURN NULL;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM investment_vehiclecapitalrecovery r
                   WHERE r.tenant_id=company_uuid AND r.investor_id=investor_uuid)
       AND NOT EXISTS (SELECT 1 FROM investment_vehiclecapitalrecoverycreditallocation a
                       WHERE a.tenant_id=company_uuid AND a.credit_id=credit_uuid) THEN
        RETURN investment_credit_gross_available(credit_uuid);
    END IF;
    IF EXISTS (SELECT 1 FROM investment_vehiclecapitalrecoverycreditallocation a
        JOIN investment_vehiclecapitalrecovery r ON r.id=a.recovery_id
        JOIN investment_investorfundcredit c ON c.id=a.credit_id
       WHERE a.tenant_id=company_uuid AND (r.investor_id=investor_uuid OR
          COALESCE((SELECT x.to_investor_id FROM investment_investorfundcreditcorrection x
                    WHERE x.credit_id=c.id ORDER BY x.version DESC,x.id DESC LIMIT 1),c.investor_id)=investor_uuid)
         AND r.investor_id IS DISTINCT FROM COALESCE((SELECT x.to_investor_id FROM investment_investorfundcreditcorrection x
                    WHERE x.credit_id=c.id ORDER BY x.version DESC,x.id DESC LIMIT 1),c.investor_id)) THEN
        RETURN NULL;
    END IF;
    SELECT investment_credit_gross_available(credit_uuid) INTO target_gross;
    SELECT COALESCE(SUM(investment_credit_gross_available(c.id)),0),
           COALESCE(SUM(investment_credit_gross_available(c.id)) FILTER (WHERE (c.effective_at,c.id)<(target_effective,credit_uuid)),0)
      INTO total_gross, prior_gross FROM investment_investorfundcredit c
     WHERE c.tenant_id=company_uuid AND COALESCE((SELECT x.to_investor_id FROM investment_investorfundcreditcorrection x
         WHERE x.credit_id=c.id ORDER BY x.version DESC,x.id DESC LIMIT 1),c.investor_id)=investor_uuid;
    IF EXISTS (SELECT 1 FROM investment_investorfundcredit c WHERE c.tenant_id=company_uuid
       AND COALESCE((SELECT x.to_investor_id FROM investment_investorfundcreditcorrection x
           WHERE x.credit_id=c.id ORDER BY x.version DESC,x.id DESC LIMIT 1),c.investor_id)=investor_uuid
       AND investment_credit_gross_available(c.id)<0) THEN RETURN NULL; END IF;

    FOR item IN SELECT r.sale_id, MIN(r.created_at) AS first_recovery, SUM(r.investor_principal) AS recovered,
                       SUM(r.running_capital) AS recovered_company, s.vehicle_id
                  FROM investment_vehiclecapitalrecovery r JOIN vehicles_vehiclesale s ON s.id=r.sale_id
                 WHERE r.tenant_id=company_uuid AND r.investor_id=investor_uuid
                 GROUP BY r.sale_id,s.vehicle_id LOOP
        SELECT p.id,
               COALESCE(
                   (SELECT pc.investor_id FROM vehicles_vehiclepurchasecorrection pc
                    WHERE pc.purchase_id=p.id AND pc.has_investor_override
                    ORDER BY pc.version DESC, pc.id DESC LIMIT 1),
                   p.investor_id
               ),
               COALESCE((SELECT x.running_capital_amount FROM vehicles_vehiclepurchasecorrection x
                         WHERE x.purchase_id=p.id ORDER BY x.version DESC,x.id DESC LIMIT 1),p.running_capital_amount)
          INTO purchase_uuid,purchase_investor,running FROM vehicles_vehiclepurchase p
         WHERE p.tenant_id=company_uuid AND p.vehicle_id=item.vehicle_id;
        IF NOT FOUND OR purchase_investor IS DISTINCT FROM investor_uuid THEN RETURN NULL; END IF;
        IF EXISTS (SELECT 1 FROM vehicles_vehiclepurchasecorrection x WHERE x.purchase_id=purchase_uuid AND x.created_at>item.first_recovery)
           OR EXISTS (SELECT 1 FROM vehicles_vehicleexpense e WHERE e.tenant_id=company_uuid AND e.vehicle_id=item.vehicle_id
                      AND (e.created_at>item.first_recovery OR EXISTS (SELECT 1 FROM vehicles_vehicleexpensecorrection x
                                WHERE x.expense_id=e.id AND x.created_at>item.first_recovery))) THEN RETURN NULL; END IF;
        SELECT running + COALESCE(SUM(COALESCE((SELECT x.running_capital_amount FROM vehicles_vehicleexpensecorrection x
                  WHERE x.expense_id=e.id ORDER BY x.version DESC,x.id DESC LIMIT 1),e.running_capital_amount)),0)
          INTO running FROM vehicles_vehicleexpense e WHERE e.tenant_id=company_uuid AND e.vehicle_id=item.vehicle_id;
        IF EXISTS (SELECT 1 FROM vehicles_vehiclesalerefund x WHERE x.tenant_id=company_uuid AND x.sale_id=item.sale_id
                   AND NOT EXISTS (SELECT 1 FROM investment_vehiclerefundprincipalclassification z WHERE z.refund_id=x.id)) THEN RETURN NULL; END IF;
        IF running>0 AND EXISTS (SELECT 1 FROM vehicles_vehiclesalecorrection x WHERE x.sale_id=item.sale_id AND x.created_at>item.first_recovery)
           AND NOT EXISTS (SELECT 1 FROM investment_vehicleprincipalrefundreview v
             JOIN vehicles_vehiclesalecorrection c ON c.id=v.sale_correction_id
             WHERE c.sale_id=item.sale_id AND v.tenant_id=company_uuid
               AND c.version=(SELECT MAX(version) FROM vehicles_vehiclesalecorrection WHERE sale_id=item.sale_id))
           AND NOT EXISTS (SELECT 1 FROM investment_vehiclecapitalrecoveryreview v
             JOIN investment_vehiclecapitalrecovery r ON r.id=v.recovery_id
             WHERE r.sale_id=item.sale_id AND v.tenant_id=company_uuid
               AND v.sale_correction_version=(SELECT COALESCE(MAX(version),0) FROM vehicles_vehiclesalecorrection WHERE sale_id=item.sale_id))
           THEN RETURN NULL; END IF;
        SELECT COALESCE((SELECT x.sale_price FROM vehicles_vehiclesalecorrection x WHERE x.sale_id=s.id
                  ORDER BY x.version DESC,x.id DESC LIMIT 1),s.sale_price)
          INTO sale_price FROM vehicles_vehiclesale s WHERE s.id=item.sale_id AND s.tenant_id=company_uuid;
        SELECT COALESCE(SUM(x.amount),0) INTO received FROM vehicles_vehiclesalereceipt x
         WHERE x.tenant_id=company_uuid AND x.sale_id=item.sale_id;
        SELECT COALESCE(SUM(x.amount),0) INTO refunded FROM vehicles_vehiclesalerefund x
         WHERE x.tenant_id=company_uuid AND x.sale_id=item.sale_id;
        SELECT COALESCE(SUM(d.amount),0) INTO principal_refunded FROM investment_vehicleprincipalrefunddebit d
          JOIN vehicles_vehiclesalerefund x ON x.id=d.refund_id
         WHERE d.tenant_id=company_uuid AND x.sale_id=item.sale_id;
        IF principal_refunded > item.recovered OR received < refunded THEN RETURN NULL; END IF;
        IF running>0 THEN
            SELECT v.principal_amount+v.principal_debited_before-principal_refunded INTO reviewed_due
              FROM investment_vehicleprincipalrefundreview v
              JOIN vehicles_vehiclesalecorrection c ON c.id=v.sale_correction_id
              WHERE c.sale_id=item.sale_id AND v.tenant_id=company_uuid
                AND c.version=(SELECT MAX(version) FROM vehicles_vehiclesalecorrection WHERE sale_id=item.sale_id);
            IF reviewed_due IS NOT NULL THEN
                IF reviewed_due<0 OR reviewed_due>GREATEST(received-refunded-sale_price,0) THEN RETURN NULL; END IF;
                principal_due := principal_due+reviewed_due;
            ELSIF received-refunded>sale_price THEN RETURN NULL;
            END IF;
        END IF;
        IF running=0 THEN
            principal_due := principal_due + LEAST(GREATEST(received-refunded-sale_price,0),
                GREATEST(item.recovered-principal_refunded-LEAST(received-refunded,sale_price),0));
        END IF;
    END LOOP;
    held_reserve := LEAST(principal_due,total_gross);
    RETURN target_gross - LEAST(target_gross,GREATEST(held_reserve-prior_gross,0));
END; $$;


CREATE OR REPLACE FUNCTION investor_exit_profit_payment_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE exit_company uuid; exit_investor uuid; position_company uuid; position_investor uuid;
        v_period_start date; v_period_end date; v_amount_due numeric;
        v_principal_available numeric; v_loss_due numeric;
BEGIN
    PERFORM 1 FROM tenants_tenant WHERE id=NEW.tenant_id FOR UPDATE;
    SELECT e.tenant_id,e.investor_id INTO exit_company,exit_investor
      FROM investment_investorexitrequest e WHERE e.id=NEW.exit_request_id AND e.status='REQUESTED';
    SELECT r.tenant_id,r.investor_id,r.period_start,r.period_end,r.net_position
      INTO position_company,position_investor,v_period_start,v_period_end,v_amount_due
      FROM investment_investorprofitperiodposition p
      JOIN investment_investorprofitperiodreconciliation r ON r.id=p.reconciliation_id
      WHERE p.id=NEW.position_id;
    IF exit_company IS DISTINCT FROM NEW.tenant_id OR position_company IS DISTINCT FROM NEW.tenant_id
       OR exit_investor IS DISTINCT FROM position_investor OR NEW.effective_at>clock_timestamp() OR btrim(NEW.reason)=''
       OR NOT EXISTS (SELECT 1 FROM tenants_branch WHERE id=NEW.branch_id AND tenant_id=NEW.tenant_id AND is_active)
       OR NOT EXISTS (SELECT 1 FROM accounting_accountingaccount WHERE id=NEW.account_id AND tenant_id=NEW.tenant_id AND is_active)
       OR EXISTS (SELECT 1 FROM investment_investorprofitperiodreconciliation n JOIN investment_investorprofitperiodreconciliation c
                  ON c.id=(SELECT reconciliation_id FROM investment_investorprofitperiodposition WHERE id=NEW.position_id)
                  WHERE n.tenant_id=NEW.tenant_id AND n.investor_id=position_investor AND n.period_start=v_period_start AND n.period_end=v_period_end AND n.version>c.version) THEN
        RAISE EXCEPTION 'Exit Profit payment requires current same-Company sources' USING ERRCODE='23514';
    END IF;
    IF v_amount_due IS NOT NULL AND EXISTS (
        SELECT 1 FROM investment_investorprofitperiodposition p
        JOIN investment_investorprofitperiodreconciliation r ON r.id=p.reconciliation_id
        LEFT JOIN LATERAL (
            SELECT candidate.effective_start,candidate.duration_months
            FROM (
                SELECT c.effective_start,c.duration_months,1 AS priority,c.version,c.id
                FROM investment_investorprofitcalendarconfiguration c
                WHERE c.tenant_id=r.tenant_id AND c.investor_id=r.investor_id
                  AND c.effective_start<=r.period_start
                UNION ALL
                SELECT (fc.effective_at AT TIME ZONE 'Asia/Kolkata')::date,6,0,1,fc.id
                FROM investment_investorfundcredit fc
                LEFT JOIN LATERAL (
                    SELECT cc.to_investor_id FROM investment_investorfundcreditcorrection cc
                    WHERE cc.credit_id=fc.id ORDER BY cc.version DESC,cc.id DESC LIMIT 1
                ) owner ON TRUE
                WHERE fc.tenant_id=r.tenant_id
                  AND COALESCE(owner.to_investor_id,fc.investor_id)=r.investor_id
                  AND NOT EXISTS (
                    SELECT 1 FROM investment_investorprofitcalendarconfiguration c
                    WHERE c.tenant_id=r.tenant_id AND c.investor_id=r.investor_id
                  )
            ) candidate
            ORDER BY candidate.priority DESC,
                     CASE WHEN candidate.priority=0 THEN candidate.effective_start END ASC,
                     CASE WHEN candidate.priority=1 THEN candidate.effective_start END DESC,
                     candidate.version DESC,candidate.id DESC LIMIT 1
        ) calendar ON TRUE
        WHERE p.id=NEW.position_id AND (
            calendar.effective_start IS NULL
            OR r.duration_months<>calendar.duration_months
            OR r.period_start<> (
                calendar.effective_start + make_interval(months => (
                    ((extract(year from r.period_start)::integer-extract(year from calendar.effective_start)::integer)*12
                     +extract(month from r.period_start)::integer-extract(month from calendar.effective_start)::integer)
                    /calendar.duration_months)*calendar.duration_months
                ))::date
            OR r.period_end<> (
                calendar.effective_start + make_interval(months => (
                    (((extract(year from r.period_start)::integer-extract(year from calendar.effective_start)::integer)*12
                     +extract(month from r.period_start)::integer-extract(month from calendar.effective_start)::integer)
                    /calendar.duration_months)+1)*calendar.duration_months
                ))::date-1
        )
    ) THEN
        RAISE EXCEPTION 'Exit Profit payment requires current same-Company sources' USING ERRCODE='23514';
    END IF;
    IF v_amount_due IS NOT NULL AND (
       SELECT r.source_version IS DISTINCT FROM investment_profit_period_source_version(r.id)
       FROM investment_investorprofitperiodposition p
       JOIN investment_investorprofitperiodreconciliation r ON r.id=p.reconciliation_id
       WHERE p.id=NEW.position_id
    ) THEN
       RAISE EXCEPTION 'Exit Profit payment requires current same-Company sources' USING ERRCODE='23514';
    END IF;
    IF v_amount_due IS NULL THEN
        RAISE EXCEPTION 'Exit Profit payment requires a current confirmed position' USING ERRCODE='23514';
    END IF;
    IF EXISTS (
        SELECT 1 FROM investment_investorfundcredit c
        WHERE c.tenant_id=NEW.tenant_id
          AND COALESCE((SELECT x.to_investor_id FROM investment_investorfundcreditcorrection x
                        WHERE x.credit_id=c.id ORDER BY x.version DESC,x.id DESC LIMIT 1), c.investor_id)=position_investor
          AND investment_credit_available(c.id) IS NULL
    ) THEN
        RAISE EXCEPTION 'Exit Profit payment requires Fund source review' USING ERRCODE='23514';
    END IF;
    SELECT COALESCE(SUM(investment_credit_available(c.id)),0) INTO v_principal_available
      FROM investment_investorfundcredit c
      WHERE c.tenant_id=NEW.tenant_id
        AND COALESCE((SELECT x.to_investor_id FROM investment_investorfundcreditcorrection x
                      WHERE x.credit_id=c.id ORDER BY x.version DESC,x.id DESC LIMIT 1), c.investor_id)=position_investor;
    SELECT COALESCE(SUM(GREATEST(ABS(v.investor_share_amount)
        - COALESCE((SELECT SUM(o.amount) FROM investment_investorprofitlossoffset o WHERE o.tenant_id=NEW.tenant_id AND o.loss_result_id=v.id),0)
        - COALESCE((SELECT SUM(a.amount) FROM investment_investorexitlossapplication a
                    WHERE a.tenant_id=NEW.tenant_id AND a.loss_result_id=v.id),0),0)),0)
      INTO v_loss_due
      FROM investment_vehicleresultconfirmation v
      WHERE v.tenant_id=NEW.tenant_id AND v.investor_id=position_investor AND v.result_kind='LOSS'
        AND NOT EXISTS (SELECT 1 FROM investment_vehicleresultconfirmation newer
                        WHERE newer.tenant_id=v.tenant_id AND newer.sale_id=v.sale_id AND newer.version>v.version);
    IF v_principal_available>0 OR v_loss_due>0 THEN
        RAISE EXCEPTION 'Exit Profit payment requires Principal and confirmed Loss settlement first' USING ERRCODE='23514';
    END IF;
    IF NEW.amount > GREATEST(COALESCE(investment_period_position_net(NEW.position_id), 0), 0) THEN
        RAISE EXCEPTION 'Exit Profit payment exceeds current confirmed payable' USING ERRCODE='23514';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM tenants_companymodulestate m WHERE m.id=NEW.accounting_revision_id
       AND m.tenant_id=NEW.tenant_id AND m.module_code='accounting' AND m.state='enabled') THEN
        RAISE EXCEPTION 'Exit Profit payment requires Accounting enabled' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END; $$;


CREATE OR REPLACE FUNCTION investor_exit_loss_application_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE exit_company uuid; exit_investor uuid; loss_company uuid; loss_investor uuid; loss_version integer;
        loss_amount numeric; used_amount numeric; prior_offsets numeric; module record; fund_available numeric;
BEGIN
    PERFORM 1 FROM tenants_tenant WHERE id=NEW.tenant_id FOR UPDATE;
    SELECT tenant_id,investor_id INTO exit_company,exit_investor FROM investment_investorexitrequest
      WHERE id=NEW.exit_request_id AND status='REQUESTED';
    SELECT tenant_id,investor_id,version,abs(investor_share_amount) INTO loss_company,loss_investor,loss_version,loss_amount
      FROM investment_vehicleresultconfirmation WHERE id=NEW.loss_result_id AND result_kind='LOSS';
    PERFORM 1 FROM investment_investor WHERE id=loss_investor AND tenant_id=loss_company FOR UPDATE;
    IF exit_company IS DISTINCT FROM NEW.tenant_id OR loss_company IS DISTINCT FROM NEW.tenant_id
       OR exit_investor IS DISTINCT FROM loss_investor OR NEW.effective_at>clock_timestamp() OR btrim(NEW.reason)=''
       OR NOT EXISTS (SELECT 1 FROM tenants_branch WHERE id=NEW.branch_id AND tenant_id=NEW.tenant_id AND is_active)
       OR NOT EXISTS (SELECT 1 FROM investment_vehicleresultconfirmation x WHERE x.id=NEW.loss_result_id
                      AND NOT EXISTS (SELECT 1 FROM investment_vehicleresultconfirmation n WHERE n.tenant_id=x.tenant_id AND n.sale_id=x.sale_id AND n.version>x.version)) THEN
        RAISE EXCEPTION 'Exit Loss application requires current same-Company sources' USING ERRCODE='23514';
    END IF;
    IF EXISTS (SELECT 1 FROM investment_vehicleresultconfirmation older
               JOIN investment_investorprofitlossoffset o ON o.loss_result_id=older.id
               WHERE older.tenant_id=NEW.tenant_id AND older.sale_id=(SELECT sale_id FROM investment_vehicleresultconfirmation WHERE id=NEW.loss_result_id)
                 AND older.investor_id=loss_investor AND older.id<>NEW.loss_result_id)
       OR EXISTS (SELECT 1 FROM investment_vehicleresultconfirmation older
                  JOIN investment_investorexitlossapplication a ON a.loss_result_id=older.id
                  WHERE older.tenant_id=NEW.tenant_id AND older.sale_id=(SELECT sale_id FROM investment_vehicleresultconfirmation WHERE id=NEW.loss_result_id)
                    AND older.investor_id=loss_investor AND older.id<>NEW.loss_result_id) THEN
        RAISE EXCEPTION 'Earlier Loss settlement requires review after Vehicle correction' USING ERRCODE='23514';
    END IF;
    SELECT COALESCE(SUM(x.amount),0) INTO prior_offsets FROM investment_investorprofitlossoffset x
      WHERE x.tenant_id=NEW.tenant_id AND x.loss_result_id=NEW.loss_result_id;
    SELECT COALESCE(SUM(x.amount),0) INTO used_amount FROM investment_investorexitlossapplication x
      WHERE x.tenant_id=NEW.tenant_id AND x.loss_result_id=NEW.loss_result_id;
    IF NEW.amount+used_amount>GREATEST(loss_amount-prior_offsets,0) THEN
        RAISE EXCEPTION 'Exit Loss application exceeds confirmed current Loss' USING ERRCODE='23514';
    END IF;
    FOR module IN SELECT * FROM (VALUES (NEW.accounting_revision_id,'accounting')) AS m(id,code)
    LOOP
        IF NOT EXISTS (SELECT 1 FROM tenants_companymodulestate s WHERE s.id=module.id AND s.tenant_id=NEW.tenant_id
          AND s.module_code=module.code AND s.state='enabled') THEN
            RAISE EXCEPTION 'Exit Loss application requires Accounting enabled' USING ERRCODE='23514';
        END IF;
    END LOOP;
    IF NEW.source='DIRECT_RECEIPT' THEN
        IF NOT EXISTS (SELECT 1 FROM accounting_accountingaccount
                       WHERE id=NEW.account_id AND tenant_id=NEW.tenant_id AND is_active) THEN
            RAISE EXCEPTION 'Exit Loss receipt requires an active same-Company account' USING ERRCODE='23514';
        END IF;
        IF EXISTS (SELECT 1 FROM investment_investorfundcredit c
                   WHERE c.tenant_id=NEW.tenant_id
                     AND COALESCE((SELECT x.to_investor_id FROM investment_investorfundcreditcorrection x
                                   WHERE x.credit_id=c.id ORDER BY x.version DESC,x.id DESC LIMIT 1), c.investor_id)=exit_investor
                     AND investment_credit_available(c.id) IS NULL) THEN
            RAISE EXCEPTION 'Exit Loss direct receipt requires Fund source review' USING ERRCODE='23514';
        END IF;
        SELECT COALESCE(SUM(investment_credit_available(c.id)),0) INTO fund_available
          FROM investment_investorfundcredit c
          WHERE c.tenant_id=NEW.tenant_id
            AND COALESCE((SELECT x.to_investor_id FROM investment_investorfundcreditcorrection x
                          WHERE x.credit_id=c.id ORDER BY x.version DESC,x.id DESC LIMIT 1), c.investor_id)=exit_investor;
        IF fund_available>0 THEN
            RAISE EXCEPTION 'Exit Loss must use eligible Available Fund before direct receipt' USING ERRCODE='23514';
        END IF;
    END IF;
    IF NEW.source='AVAILABLE_FUND' AND NEW.account_id IS NOT NULL OR NEW.source='DIRECT_RECEIPT' AND NEW.account_id IS NULL THEN
        RAISE EXCEPTION 'Exit Loss source and account do not match' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END; $$;


CREATE OR REPLACE FUNCTION investment_assert_profit_loss_offset_bounds()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    v_investor_id uuid;
    v_tenant_id uuid;
    v_loss_result_id uuid;
    v_profit_result_id uuid;
    v_sale_id uuid;
    v_sale_date date;
    v_cal_start date;
    v_cal_months integer;
    v_period_idx integer;
    v_period_start date;
    v_period_end date;
    loss_share numeric;
    profit_share numeric;
    loss_offset_total numeric;
    exit_loss_total numeric;
    loss_sale_id uuid;
    profit_offset_total numeric;
    profit_payment_total numeric;
    v_period_gross_profit numeric;
    v_period_deal_paid numeric;
    v_period_offsets numeric;
    v_period_interim numeric;
    v_period_future_applied numeric;
    v_period_recovery numeric;
    v_period_future_recovered numeric;
    v_period_exit_paid numeric;
    v_period_overpayment_settled numeric;
BEGIN
    IF TG_TABLE_NAME = 'investment_investorprofitlossoffset' THEN
        v_investor_id := NEW.investor_id;
        v_tenant_id := NEW.tenant_id;
        v_loss_result_id := NEW.loss_result_id;
        v_profit_result_id := NEW.profit_result_id;
    ELSE
        v_investor_id := NEW.investor_id;
        v_tenant_id := NEW.tenant_id;
        v_profit_result_id := NEW.result_confirmation_id;
    END IF;

    PERFORM 1 FROM investment_investor
     WHERE id = v_investor_id AND tenant_id = v_tenant_id
     FOR UPDATE;

    IF v_loss_result_id IS NOT NULL THEN
        SELECT current_loss.investor_share_amount, current_loss.sale_id
          INTO loss_share, loss_sale_id
          FROM investment_vehicleresultconfirmation current_loss
         WHERE current_loss.id = v_loss_result_id AND current_loss.tenant_id = v_tenant_id
           AND current_loss.investor_id = v_investor_id AND current_loss.result_kind = 'LOSS'
           AND NOT EXISTS (SELECT 1 FROM investment_vehicleresultconfirmation newer
                           WHERE newer.tenant_id = v_tenant_id AND newer.sale_id = current_loss.sale_id
                             AND newer.version > current_loss.version);
        SELECT COALESCE(SUM(amount), 0) INTO loss_offset_total
          FROM investment_investorprofitlossoffset
         WHERE tenant_id = v_tenant_id AND investor_id = v_investor_id
           AND loss_result_id = v_loss_result_id;
        SELECT COALESCE(SUM(amount), 0) INTO exit_loss_total
          FROM investment_investorexitlossapplication
         WHERE tenant_id = v_tenant_id AND loss_result_id = v_loss_result_id;
        IF EXISTS (SELECT 1 FROM investment_vehicleresultconfirmation older
                   WHERE older.tenant_id = v_tenant_id AND older.investor_id = v_investor_id
                     AND older.sale_id = loss_sale_id AND older.id <> v_loss_result_id
                     AND (EXISTS (SELECT 1 FROM investment_investorprofitlossoffset o WHERE o.loss_result_id = older.id)
                       OR EXISTS (SELECT 1 FROM investment_investorexitlossapplication a WHERE a.loss_result_id = older.id)))
           OR loss_share IS NULL OR loss_offset_total + exit_loss_total > ABS(loss_share) THEN
            RAISE EXCEPTION 'Investor Loss settlements exceed the current confirmed Loss share or require review'
                USING ERRCODE = '23514';
        END IF;
    END IF;

    IF v_profit_result_id IS NOT NULL THEN
        SELECT result.investor_share_amount, result.sale_id, (s.sold_at AT TIME ZONE 'Asia/Kolkata')::date
          INTO profit_share, v_sale_id, v_sale_date
          FROM investment_vehicleresultconfirmation result
          JOIN vehicles_vehiclesale s ON s.id = result.sale_id
         WHERE result.id = v_profit_result_id AND result.tenant_id = v_tenant_id
           AND result.investor_id = v_investor_id AND result.result_kind = 'PROFIT';
        SELECT COALESCE(SUM(loss_offset.amount), 0) INTO profit_offset_total
          FROM investment_investorprofitlossoffset loss_offset
          JOIN investment_vehicleresultconfirmation result
            ON result.id = loss_offset.profit_result_id
         WHERE loss_offset.tenant_id = v_tenant_id AND loss_offset.investor_id = v_investor_id
           AND result.sale_id = v_sale_id;
        SELECT COALESCE(SUM(payment.amount), 0) INTO profit_payment_total
          FROM investment_investorvehicleprofitpayment payment
          JOIN investment_vehicleresultconfirmation result
            ON result.id = payment.result_confirmation_id
         WHERE payment.tenant_id = v_tenant_id AND payment.investor_id = v_investor_id
           AND result.sale_id = v_sale_id;
        IF profit_share IS NULL OR profit_offset_total + profit_payment_total > profit_share THEN
            RAISE EXCEPTION 'Investor Loss offsets and Profit payments exceed the confirmed Profit share'
                USING ERRCODE = '23514';
        END IF;

        -- Cap deal-level profit payments and loss offsets against period-level net remaining after interim advances.
        SELECT candidate.effective_start, candidate.duration_months
          INTO v_cal_start, v_cal_months
          FROM (
              SELECT c.effective_start, c.duration_months, 1 AS priority, c.version, c.id
              FROM investment_investorprofitcalendarconfiguration c
              WHERE c.tenant_id = v_tenant_id AND c.investor_id = v_investor_id
                AND c.effective_start <= v_sale_date
              UNION ALL
              SELECT (fc.effective_at AT TIME ZONE 'Asia/Kolkata')::date, 6, 0, 1, fc.id
              FROM investment_investorfundcredit fc
              LEFT JOIN LATERAL (
                  SELECT cc.to_investor_id FROM investment_investorfundcreditcorrection cc
                  WHERE cc.credit_id = fc.id ORDER BY cc.version DESC, cc.id DESC LIMIT 1
              ) owner ON TRUE
              WHERE fc.tenant_id = v_tenant_id
                AND COALESCE(owner.to_investor_id, fc.investor_id) = v_investor_id
                AND NOT EXISTS (
                    SELECT 1 FROM investment_investorprofitcalendarconfiguration c
                    WHERE c.tenant_id = v_tenant_id AND c.investor_id = v_investor_id
                )
          ) candidate
          ORDER BY candidate.priority DESC,
                   CASE WHEN candidate.priority = 0 THEN candidate.effective_start END ASC,
                   CASE WHEN candidate.priority = 1 THEN candidate.effective_start END DESC,
                   candidate.version DESC, candidate.id DESC
          LIMIT 1;

        IF v_cal_start IS NOT NULL AND v_sale_date >= v_cal_start THEN
            v_period_idx := ((extract(year from v_sale_date)::integer - extract(year from v_cal_start)::integer) * 12
                             + extract(month from v_sale_date)::integer - extract(month from v_cal_start)::integer)
                            / v_cal_months;
            v_period_start := (v_cal_start + make_interval(months => v_period_idx * v_cal_months))::date;
            IF v_period_start > v_sale_date THEN
                v_period_idx := v_period_idx - 1;
                v_period_start := (v_cal_start + make_interval(months => v_period_idx * v_cal_months))::date;
            END IF;
            v_period_end := (v_cal_start + make_interval(months => (v_period_idx + 1) * v_cal_months))::date - 1;

            WITH period_latest AS (
                SELECT DISTINCT ON (v.sale_id) v.sale_id, v.result_kind, v.investor_share_amount
                FROM investment_vehicleresultconfirmation v
                JOIN vehicles_vehiclesale s ON s.id = v.sale_id
                WHERE v.tenant_id = v_tenant_id
                  AND v.investor_id = v_investor_id
                  AND (s.sold_at AT TIME ZONE 'Asia/Kolkata')::date BETWEEN v_period_start AND v_period_end
                ORDER BY v.sale_id, v.version DESC, v.id DESC
            )
            SELECT
                COALESCE((SELECT SUM(pl.investor_share_amount) FROM period_latest pl WHERE pl.result_kind = 'PROFIT'), 0),
                COALESCE((SELECT SUM(p.amount)
                          FROM investment_investorvehicleprofitpayment p
                          JOIN investment_vehicleresultconfirmation res ON res.id = p.result_confirmation_id
                          WHERE p.tenant_id = v_tenant_id AND p.investor_id = v_investor_id
                            AND res.sale_id IN (SELECT pl.sale_id FROM period_latest pl WHERE pl.result_kind = 'PROFIT')), 0),
                COALESCE((SELECT SUM(o.amount)
                          FROM investment_investorprofitlossoffset o
                          JOIN investment_vehicleresultconfirmation res ON res.id = o.profit_result_id
                          WHERE o.tenant_id = v_tenant_id AND o.investor_id = v_investor_id
                            AND res.sale_id IN (SELECT pl.sale_id FROM period_latest pl WHERE pl.result_kind = 'PROFIT')), 0)
            INTO v_period_gross_profit, v_period_deal_paid, v_period_offsets;

            SELECT COALESCE(SUM(ip.amount), 0) INTO v_period_interim
              FROM investment_investorinterimpayment ip
             WHERE ip.tenant_id = v_tenant_id
               AND ip.investor_id = v_investor_id
               AND (ip.effective_at AT TIME ZONE 'Asia/Kolkata')::date BETWEEN v_period_start AND v_period_end
               AND NOT EXISTS (
                   SELECT 1 FROM investment_investorinterimpaymentreversal rev
                   WHERE rev.payment_id = ip.id
               );

            SELECT COALESCE(SUM(x.amount), 0) INTO v_period_recovery
              FROM investment_investorprofitrecoveryreceipt x
              JOIN investment_investorprofitperiodposition p ON p.id = x.position_id
              JOIN investment_investorprofitperiodreconciliation r ON r.id = p.reconciliation_id
             WHERE x.tenant_id = v_tenant_id AND r.investor_id = v_investor_id
               AND r.period_start = v_period_start AND r.period_end = v_period_end;

            SELECT COALESCE(SUM(x.amount), 0) INTO v_period_future_applied
              FROM investment_investorprofitfutureadjustment x
              JOIN investment_investorprofitperiodposition p ON p.id = x.profit_position_id
              JOIN investment_investorprofitperiodreconciliation r ON r.id = p.reconciliation_id
             WHERE x.tenant_id = v_tenant_id AND r.investor_id = v_investor_id
               AND r.period_start = v_period_start AND r.period_end = v_period_end;

            SELECT COALESCE(SUM(x.amount), 0) INTO v_period_future_recovered
              FROM investment_investorprofitfutureadjustment x
              JOIN investment_investorprofitperiodposition p ON p.id = x.recoverable_position_id
              JOIN investment_investorprofitperiodreconciliation r ON r.id = p.reconciliation_id
             WHERE x.tenant_id = v_tenant_id AND r.investor_id = v_investor_id
               AND r.period_start = v_period_start AND r.period_end = v_period_end;

            SELECT COALESCE(SUM(x.amount), 0) INTO v_period_exit_paid
              FROM investment_investorexitprofitpayment x
              JOIN investment_investorprofitperiodposition p ON p.id = x.position_id
              JOIN investment_investorprofitperiodreconciliation r ON r.id = p.reconciliation_id
             WHERE x.tenant_id = v_tenant_id AND r.investor_id = v_investor_id
               AND r.period_start = v_period_start AND r.period_end = v_period_end;

            SELECT
                COALESCE((SELECT SUM(d.original_amount)
                          FROM investment_investorexitoverpaymentdisposition d
                          JOIN investment_investorprofitperiodposition p1 ON p1.id = d.position_id
                          JOIN investment_investorprofitperiodreconciliation r1 ON r1.id = p1.reconciliation_id
                          WHERE d.tenant_id = v_tenant_id AND d.disposition = 'WAIVE'
                            AND r1.investor_id = v_investor_id
                            AND r1.period_start = v_period_start AND r1.period_end = v_period_end), 0)
                + COALESCE((SELECT SUM(COALESCE((
                            SELECT c.applied_amount FROM investment_investorexitoverpaymentrepaymentcorrection c
                            WHERE c.repayment_id = rep.id ORDER BY c.version DESC, c.id DESC LIMIT 1
                          ), rep.amount))
                          FROM investment_investorexitoverpaymentrepayment rep
                          JOIN investment_investorexitoverpaymentdisposition d ON d.id = rep.disposition_id
                          JOIN investment_investorprofitperiodposition p1 ON p1.id = d.position_id
                          JOIN investment_investorprofitperiodreconciliation r1 ON r1.id = p1.reconciliation_id
                          WHERE rep.tenant_id = v_tenant_id
                            AND r1.investor_id = v_investor_id
                            AND r1.period_start = v_period_start AND r1.period_end = v_period_end), 0)
                - COALESCE((SELECT SUM(ref.amount)
                          FROM investment_investorexitoverpaymentrefund ref
                          JOIN investment_investorexitoverpaymentdisposition d ON d.id = ref.disposition_id
                          JOIN investment_investorprofitperiodposition p1 ON p1.id = d.position_id
                          JOIN investment_investorprofitperiodreconciliation r1 ON r1.id = p1.reconciliation_id
                          WHERE ref.tenant_id = v_tenant_id
                            AND r1.investor_id = v_investor_id
                            AND r1.period_start = v_period_start AND r1.period_end = v_period_end), 0)
            INTO v_period_overpayment_settled;

            IF v_period_deal_paid + v_period_offsets + v_period_interim + v_period_future_applied + v_period_exit_paid
               > v_period_gross_profit + v_period_recovery + v_period_future_recovered + v_period_overpayment_settled THEN
                RAISE EXCEPTION 'Investor Loss offsets and Profit payments exceed the confirmed Profit share'
                    USING ERRCODE = '23514';
            END IF;
        END IF;
    END IF;
    RETURN NULL;
END;
$$;
"""


REVERSE_SQL = PREVIOUS_0053.FORWARD_SQL + "\n" + PREVIOUS_0060.FORWARD_SQL


class Migration(migrations.Migration):
    dependencies = [
        ("investment", "0060_part2_sql_trigger_parity"),
    ]

    operations = [
        migrations.RunSQL(FORWARD_SQL, reverse_sql=REVERSE_SQL),
    ]
