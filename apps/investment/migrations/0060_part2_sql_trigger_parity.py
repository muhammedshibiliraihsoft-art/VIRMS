"""Align PostgreSQL triggers and functions with Part 2 Investor Finance fixes."""

from django.db import migrations


FORWARD_SQL = r"""
CREATE OR REPLACE FUNCTION investment_vehicle_result_scope_guard()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    v_company uuid;
    p_company uuid;
    p_vehicle uuid;
    p_investor uuid;
    s_company uuid;
    s_vehicle uuid;
    i_company uuid;
    vr_company uuid;
    vr_module text;
    ir_company uuid;
    ir_module text;
BEGIN
    SELECT tenant_id INTO v_company FROM vehicles_vehicle WHERE id = NEW.vehicle_id;
    SELECT p.tenant_id, p.vehicle_id,
           COALESCE(
               (SELECT pc.investor_id FROM vehicles_vehiclepurchasecorrection pc
                WHERE pc.purchase_id = p.id AND pc.has_investor_override
                ORDER BY pc.version DESC, pc.id DESC LIMIT 1),
               p.investor_id
           )
      INTO p_company, p_vehicle, p_investor
      FROM vehicles_vehiclepurchase p WHERE p.id = NEW.purchase_id;
    SELECT tenant_id, vehicle_id INTO s_company, s_vehicle
      FROM vehicles_vehiclesale WHERE id = NEW.sale_id;
    SELECT tenant_id INTO i_company FROM investment_investor WHERE id = NEW.investor_id;
    SELECT tenant_id, module_code INTO vr_company, vr_module
      FROM tenants_companymodulestate WHERE id = NEW.vehicle_module_revision_id;
    IF v_company IS DISTINCT FROM NEW.tenant_id
       OR p_company IS DISTINCT FROM NEW.tenant_id
       OR p_vehicle IS DISTINCT FROM NEW.vehicle_id
       OR s_company IS DISTINCT FROM NEW.tenant_id
       OR s_vehicle IS DISTINCT FROM NEW.vehicle_id
       OR vr_company IS DISTINCT FROM NEW.tenant_id
       OR vr_module IS DISTINCT FROM 'vehicle_management'
       OR (NEW.investor_id IS NOT NULL AND p_investor IS DISTINCT FROM NEW.investor_id)
       OR (NEW.investor_id IS NOT NULL AND i_company IS DISTINCT FROM NEW.tenant_id)
       OR (NEW.investor_id IS NULL AND NEW.investor_share_percentage IS NOT NULL)
       OR (NEW.investor_id IS NOT NULL AND NEW.investor_share_percentage IS NULL) THEN
        RAISE EXCEPTION 'Vehicle result confirmation source or Company scope is invalid'
            USING ERRCODE = '23514';
    END IF;
    IF NEW.investor_id IS NOT NULL THEN
        SELECT tenant_id, module_code INTO ir_company, ir_module
          FROM tenants_companymodulestate WHERE id = NEW.investment_module_revision_id;
        IF ir_company IS DISTINCT FROM NEW.tenant_id OR ir_module IS DISTINCT FROM 'investment' THEN
            RAISE EXCEPTION 'Vehicle result Investment revision is invalid'
                USING ERRCODE = '23514';
        END IF;
    ELSIF NEW.investment_module_revision_id IS NOT NULL THEN
        RAISE EXCEPTION 'Company-funded Vehicle result cannot carry an Investment revision'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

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
    IF EXISTS (SELECT 1 FROM investment_investorfundcreditcorrection x
        WHERE x.tenant_id=company_uuid AND x.credit_id=credit_uuid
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

CREATE OR REPLACE FUNCTION capital_recovery_assert_complete() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE rid uuid; rec record; inv numeric; company_part numeric; credit_total numeric;
    funded_investor numeric; funded_company numeric; recovered_investor numeric; recovered_company numeric;
    purchase_investor uuid; current_price numeric; net_received numeric;
BEGIN
    IF TG_TABLE_NAME = 'investment_vehiclecapitalrecovery' THEN rid := NEW.id; ELSE rid := NEW.recovery_id; END IF;
    SELECT * INTO rec FROM investment_vehiclecapitalrecovery WHERE id=rid;
    SELECT COALESCE(SUM(investor_principal),0), COALESCE(SUM(running_capital),0) INTO inv, company_part
      FROM investment_vehiclecapitalrecoveryreceiptallocation WHERE recovery_id=rid AND tenant_id=rec.tenant_id;
    SELECT COALESCE(SUM(amount),0) INTO credit_total FROM investment_vehiclecapitalrecoverycreditallocation
      WHERE recovery_id=rid AND tenant_id=rec.tenant_id;
    IF inv IS DISTINCT FROM rec.investor_principal OR company_part IS DISTINCT FROM rec.running_capital OR credit_total IS DISTINCT FROM rec.investor_principal THEN
        RAISE EXCEPTION 'Recovery receipt and credit allocations must reconcile' USING ERRCODE='23514';
    END IF;
    IF EXISTS (SELECT 1 FROM investment_vehiclecapitalrecoveryreceiptallocation a
        JOIN vehicles_vehiclesalereceipt r ON r.id=a.receipt_id
        WHERE a.recovery_id=rid AND (SELECT COALESCE(SUM(x.investor_principal+x.running_capital),0)
          FROM investment_vehiclecapitalrecoveryreceiptallocation x WHERE x.receipt_id=r.id) > r.amount) THEN
        RAISE EXCEPTION 'Recovery exceeds Buyer receipt' USING ERRCODE='23514';
    END IF;
    SELECT
        COALESCE(
            (SELECT pc.investor_id FROM vehicles_vehiclepurchasecorrection pc
             WHERE pc.purchase_id=p.id AND pc.has_investor_override
             ORDER BY pc.version DESC, pc.id DESC LIMIT 1),
            p.investor_id
        ),
        COALESCE((SELECT c.investor_fund_amount FROM vehicles_vehiclepurchasecorrection c
                    WHERE c.purchase_id=p.id ORDER BY c.version DESC, c.id DESC LIMIT 1), p.investor_fund_amount)
        + COALESCE((SELECT SUM(COALESCE((SELECT c.investor_fund_amount FROM vehicles_vehicleexpensecorrection c
                    WHERE c.expense_id=e.id ORDER BY c.version DESC, c.id DESC LIMIT 1),e.investor_fund_amount))
                    FROM vehicles_vehicleexpense e WHERE e.tenant_id=rec.tenant_id AND e.vehicle_id=s.vehicle_id),0),
        COALESCE((SELECT c.running_capital_amount FROM vehicles_vehiclepurchasecorrection c
                    WHERE c.purchase_id=p.id ORDER BY c.version DESC, c.id DESC LIMIT 1), p.running_capital_amount)
        + COALESCE((SELECT SUM(COALESCE((SELECT c.running_capital_amount FROM vehicles_vehicleexpensecorrection c
                    WHERE c.expense_id=e.id ORDER BY c.version DESC, c.id DESC LIMIT 1),e.running_capital_amount))
                    FROM vehicles_vehicleexpense e WHERE e.tenant_id=rec.tenant_id AND e.vehicle_id=s.vehicle_id),0),
        COALESCE((SELECT c.sale_price FROM vehicles_vehiclesalecorrection c WHERE c.sale_id=s.id
                    ORDER BY c.version DESC, c.id DESC LIMIT 1),s.sale_price),
        (SELECT COALESCE(SUM(x.amount),0) FROM vehicles_vehiclesalereceipt x WHERE x.sale_id=s.id)
        - (SELECT COALESCE(SUM(x.amount),0) FROM vehicles_vehiclesalerefund x WHERE x.sale_id=s.id)
      INTO purchase_investor, funded_investor, funded_company, current_price, net_received
      FROM vehicles_vehiclesale s JOIN vehicles_vehiclepurchase p ON p.vehicle_id=s.vehicle_id AND p.tenant_id=s.tenant_id
     WHERE s.id=rec.sale_id AND s.tenant_id=rec.tenant_id;
    SELECT COALESCE(SUM(investor_principal),0), COALESCE(SUM(running_capital),0)
      INTO recovered_investor, recovered_company FROM investment_vehiclecapitalrecovery
     WHERE sale_id=rec.sale_id AND tenant_id=rec.tenant_id;
    IF funded_investor IS NULL OR (rec.investor_principal > 0 AND rec.investor_id IS DISTINCT FROM purchase_investor)
       OR recovered_investor > funded_investor OR recovered_company > funded_company
       OR (recovered_company > 0 AND funded_investor > 0 AND recovered_investor < funded_investor)
       OR (funded_investor > 0 AND funded_company > 0 AND net_received < current_price) THEN
        RAISE EXCEPTION 'Recovery exceeds Vehicle capital or violates collection and principal-first rules' USING ERRCODE='23514';
    END IF;
    IF EXISTS (
        SELECT 1 FROM investment_vehiclecapitalrecoverycreditallocation a
        JOIN vehicles_vehiclesale s ON s.id=rec.sale_id
        WHERE a.recovery_id=rid AND
          (SELECT COALESCE(SUM(x.amount),0) FROM investment_vehiclecapitalrecoverycreditallocation x
             JOIN investment_vehiclecapitalrecovery r ON r.id=x.recovery_id
            WHERE x.credit_id=a.credit_id AND r.sale_id=rec.sale_id)
          >
          (SELECT COALESCE(SUM(u.amount),0) FROM investment_investorfunduseallocation u
             JOIN investment_investorfunduse f ON f.id=u.fund_use_id
             LEFT JOIN vehicles_vehiclepurchase p ON p.id=f.purchase_id
             LEFT JOIN vehicles_vehicleexpense e ON e.id=f.expense_id
            WHERE u.credit_id=a.credit_id AND u.tenant_id=rec.tenant_id
              AND (p.vehicle_id=s.vehicle_id OR e.vehicle_id=s.vehicle_id))
          +
          (SELECT COALESCE(SUM(x.amount_delta),0) FROM investment_investorfunduseadjustment x
             LEFT JOIN vehicles_vehiclepurchasecorrection pc ON pc.id=x.purchase_correction_id
             LEFT JOIN vehicles_vehiclepurchase p ON p.id=pc.purchase_id
             LEFT JOIN vehicles_vehicleexpensecorrection ec ON ec.id=x.expense_correction_id
             LEFT JOIN vehicles_vehicleexpense e ON e.id=ec.expense_id
            WHERE x.credit_id=a.credit_id AND x.tenant_id=rec.tenant_id
              AND (p.vehicle_id=s.vehicle_id OR e.vehicle_id=s.vehicle_id))
    ) THEN
        RAISE EXCEPTION 'Recovered principal exceeds this Vehicle credit-lot usage' USING ERRCODE='23514';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM accounts_accountsecurityevent e WHERE e.action='investment.capital.recovery.confirm'
       AND e.company_id=rec.tenant_id AND e.resource_id=rec.id AND e.actor_id=rec.actor_id AND e.reason=rec.reason
       AND e.branch_id=(SELECT branch_id FROM vehicles_vehiclesale WHERE id=rec.sale_id)
       AND e.metadata->>'sale_id'=rec.sale_id::text
       AND (e.metadata->>'investor_principal')::numeric=rec.investor_principal
       AND (e.metadata->>'running_capital')::numeric=rec.running_capital) THEN
        RAISE EXCEPTION 'Capital recovery requires matching audit' USING ERRCODE='23514';
    END IF;
    RETURN NULL;
END; $$;

CREATE OR REPLACE FUNCTION investment_period_position_net(position_uuid uuid) RETURNS numeric LANGUAGE sql STABLE AS $$
 SELECT r.net_position
  - COALESCE((SELECT SUM(x.amount) FROM investment_investorexitprofitpayment x
      JOIN investment_investorprofitperiodposition p1 ON p1.id=x.position_id
      JOIN investment_investorprofitperiodreconciliation r1 ON r1.id=p1.reconciliation_id
      WHERE x.tenant_id=p.tenant_id AND r1.investor_id=r.investor_id
        AND r1.period_start=r.period_start AND r1.period_end=r.period_end),0)
  + COALESCE((SELECT SUM(x.amount) FROM investment_investorprofitrecoveryreceipt x
      JOIN investment_investorprofitperiodposition p1 ON p1.id=x.position_id
      JOIN investment_investorprofitperiodreconciliation r1 ON r1.id=p1.reconciliation_id
      WHERE x.tenant_id=p.tenant_id AND r1.investor_id=r.investor_id
        AND r1.period_start=r.period_start AND r1.period_end=r.period_end),0)
  + COALESCE((SELECT SUM(x.amount) FROM investment_investorprofitfutureadjustment x
      JOIN investment_investorprofitperiodposition p1 ON p1.id=x.recoverable_position_id
      JOIN investment_investorprofitperiodreconciliation r1 ON r1.id=p1.reconciliation_id
      WHERE x.tenant_id=p.tenant_id AND r1.investor_id=r.investor_id
        AND r1.period_start=r.period_start AND r1.period_end=r.period_end),0)
  - COALESCE((SELECT SUM(x.amount) FROM investment_investorprofitfutureadjustment x
      JOIN investment_investorprofitperiodposition p1 ON p1.id=x.profit_position_id
      JOIN investment_investorprofitperiodreconciliation r1 ON r1.id=p1.reconciliation_id
      WHERE x.tenant_id=p.tenant_id AND r1.investor_id=r.investor_id
        AND r1.period_start=r.period_start AND r1.period_end=r.period_end),0)
  + COALESCE((SELECT SUM(d.original_amount) FROM investment_investorexitoverpaymentdisposition d
      JOIN investment_investorprofitperiodposition p1 ON p1.id=d.position_id
      JOIN investment_investorprofitperiodreconciliation r1 ON r1.id=p1.reconciliation_id
      WHERE d.tenant_id=p.tenant_id AND d.disposition='WAIVE'
        AND r1.investor_id=r.investor_id AND r1.period_start=r.period_start AND r1.period_end=r.period_end),0)
  + COALESCE((SELECT SUM(COALESCE((
        SELECT c.applied_amount FROM investment_investorexitoverpaymentrepaymentcorrection c
        WHERE c.repayment_id=rep.id ORDER BY c.version DESC, c.id DESC LIMIT 1
      ), rep.amount))
      FROM investment_investorexitoverpaymentrepayment rep
      JOIN investment_investorexitoverpaymentdisposition d ON d.id=rep.disposition_id
      JOIN investment_investorprofitperiodposition p1 ON p1.id=d.position_id
      JOIN investment_investorprofitperiodreconciliation r1 ON r1.id=p1.reconciliation_id
      WHERE rep.tenant_id=p.tenant_id AND r1.investor_id=r.investor_id
        AND r1.period_start=r.period_start AND r1.period_end=r.period_end),0)
  - COALESCE((SELECT SUM(ref.amount) FROM investment_investorexitoverpaymentrefund ref
      JOIN investment_investorexitoverpaymentdisposition d ON d.id=ref.disposition_id
      JOIN investment_investorprofitperiodposition p1 ON p1.id=d.position_id
      JOIN investment_investorprofitperiodreconciliation r1 ON r1.id=p1.reconciliation_id
      WHERE ref.tenant_id=p.tenant_id AND r1.investor_id=r.investor_id
        AND r1.period_start=r.period_start AND r1.period_end=r.period_end),0)
 FROM investment_investorprofitperiodposition p
 JOIN investment_investorprofitperiodreconciliation r ON r.id=p.reconciliation_id WHERE p.id=position_uuid;
$$;

CREATE OR REPLACE FUNCTION investment_profit_period_source_version(reconciliation_id uuid)
RETURNS text LANGUAGE sql STABLE AS $$
WITH target AS (
    SELECT r.* FROM investment_investorprofitperiodreconciliation r WHERE r.id=reconciliation_id
), current_results AS (
    SELECT DISTINCT ON (v.sale_id) v.id,v.sale_id,v.vehicle_id,v.created_at,v.investor_id,v.source_version,
           v.result_kind,v.investor_share_amount,
           (s.sold_at AT TIME ZONE 'Asia/Kolkata')::date AS sale_date
    FROM investment_vehicleresultconfirmation v
    JOIN vehicles_vehiclesale s ON s.id=v.sale_id
    JOIN vehicles_vehiclepurchase p ON p.id=v.purchase_id
    JOIN target t ON t.tenant_id=v.tenant_id AND t.investor_id=v.investor_id
    WHERE COALESCE(
        (SELECT pc.investor_id FROM vehicles_vehiclepurchasecorrection pc
         WHERE pc.purchase_id=p.id AND pc.has_investor_override
         ORDER BY pc.version DESC, pc.id DESC LIMIT 1),
        p.investor_id
    ) = t.investor_id
      AND COALESCE(
        (SELECT pc.investor_fund_amount FROM vehicles_vehiclepurchasecorrection pc
         WHERE pc.purchase_id=p.id
         ORDER BY pc.version DESC, pc.id DESC LIMIT 1),
        p.investor_fund_amount
    ) > 0
    ORDER BY v.sale_id,v.version DESC,v.id DESC
), stale_results AS (
    SELECT 1 FROM current_results v JOIN target t ON v.sale_date BETWEEN t.period_start AND t.period_end WHERE
      EXISTS (SELECT 1 FROM vehicles_vehiclebranchmovement c WHERE c.vehicle_id=v.vehicle_id AND c.created_at>v.created_at)
      OR EXISTS (SELECT 1 FROM vehicles_vehiclesalecorrection c WHERE c.sale_id=v.sale_id AND c.created_at>v.created_at)
      OR EXISTS (SELECT 1 FROM vehicles_vehiclesalereceipt c WHERE c.sale_id=v.sale_id AND c.created_at>v.created_at)
      OR EXISTS (SELECT 1 FROM vehicles_vehiclesalerefund c WHERE c.sale_id=v.sale_id AND c.created_at>v.created_at)
      OR EXISTS (SELECT 1 FROM vehicles_vehiclepurchasecorrection c JOIN vehicles_vehiclepurchase p ON p.id=c.purchase_id
                 WHERE p.vehicle_id=v.vehicle_id AND c.created_at>v.created_at)
      OR EXISTS (SELECT 1 FROM vehicles_vehicleexpense c WHERE c.vehicle_id=v.vehicle_id AND c.created_at>v.created_at)
      OR EXISTS (SELECT 1 FROM vehicles_vehicleexpensecorrection c JOIN vehicles_vehicleexpense e ON e.id=c.expense_id
                 WHERE e.vehicle_id=v.vehicle_id AND c.created_at>v.created_at)
    UNION ALL
    SELECT 1
    FROM vehicles_vehiclesale s
    JOIN vehicles_vehiclepurchase p ON p.vehicle_id=s.vehicle_id AND p.tenant_id=s.tenant_id
    JOIN target t ON t.tenant_id=s.tenant_id
      AND t.investor_id=COALESCE(
          (SELECT pc.investor_id FROM vehicles_vehiclepurchasecorrection pc
           WHERE pc.purchase_id=p.id AND pc.has_investor_override
           ORDER BY pc.version DESC, pc.id DESC LIMIT 1),
          p.investor_id
      )
    WHERE COALESCE(
          (SELECT pc.investor_fund_amount FROM vehicles_vehiclepurchasecorrection pc
           WHERE pc.purchase_id=p.id
           ORDER BY pc.version DESC, pc.id DESC LIMIT 1),
          p.investor_fund_amount
      ) > 0
      AND (s.sold_at AT TIME ZONE 'Asia/Kolkata')::date BETWEEN t.period_start AND t.period_end
      AND NOT EXISTS (
          SELECT 1 FROM investment_vehicleresultconfirmation v
          WHERE v.tenant_id=s.tenant_id AND v.sale_id=s.id
      )
    UNION ALL
    SELECT 1
    FROM investment_investorvehicleprofitpayment pay
    JOIN investment_vehicleresultconfirmation original ON original.id=pay.result_confirmation_id
    JOIN current_results v ON v.sale_id=original.sale_id
    JOIN target t ON t.tenant_id=pay.tenant_id AND t.investor_id=pay.investor_id
    WHERE v.sale_date BETWEEN t.period_start AND t.period_end
      AND v.result_kind<>'PROFIT'
    UNION ALL
    SELECT 1
    FROM investment_investorprofitlossoffset o
    JOIN investment_vehicleresultconfirmation orig_p ON orig_p.id=o.profit_result_id
    JOIN current_results p ON p.sale_id=orig_p.sale_id
    JOIN target t ON t.tenant_id=o.tenant_id AND t.investor_id=o.investor_id
    WHERE p.sale_date BETWEEN t.period_start AND t.period_end
      AND (
          p.id<>o.profit_result_id
          OR p.result_kind<>'PROFIT'
          OR NOT EXISTS (SELECT 1 FROM current_results l WHERE l.id=o.loss_result_id AND l.result_kind='LOSS')
          OR EXISTS (
              SELECT 1 FROM current_results l
              WHERE l.id=o.loss_result_id AND l.result_kind='LOSS'
                AND (
                    EXISTS (SELECT 1 FROM vehicles_vehiclebranchmovement c WHERE c.vehicle_id=l.vehicle_id AND c.created_at>l.created_at)
                    OR EXISTS (SELECT 1 FROM vehicles_vehiclesalecorrection c WHERE c.sale_id=l.sale_id AND c.created_at>l.created_at)
                    OR EXISTS (SELECT 1 FROM vehicles_vehiclesalereceipt c WHERE c.sale_id=l.sale_id AND c.created_at>l.created_at)
                    OR EXISTS (SELECT 1 FROM vehicles_vehiclesalerefund c WHERE c.sale_id=l.sale_id AND c.created_at>l.created_at)
                    OR EXISTS (SELECT 1 FROM vehicles_vehiclepurchasecorrection c JOIN vehicles_vehiclepurchase vp ON vp.id=c.purchase_id
                               WHERE vp.vehicle_id=l.vehicle_id AND c.created_at>l.created_at)
                    OR EXISTS (SELECT 1 FROM vehicles_vehicleexpense c WHERE c.vehicle_id=l.vehicle_id AND c.created_at>l.created_at)
                    OR EXISTS (SELECT 1 FROM vehicles_vehicleexpensecorrection c JOIN vehicles_vehicleexpense e ON e.id=c.expense_id
                               WHERE e.vehicle_id=l.vehicle_id AND c.created_at>l.created_at)
                )
          )
      )
), sources AS (
    SELECT 'VEHICLE_RESULT'::text AS kind,v.id::text AS source_id,
      jsonb_build_object('kind','VEHICLE_RESULT','id',v.id::text,
        'source_version',v.source_version,'sale_date',v.sale_date::text,
        'result_kind',v.result_kind,'investor_share_amount',v.investor_share_amount::text) AS item
    FROM current_results v JOIN target t ON v.sale_date BETWEEN t.period_start AND t.period_end
    UNION ALL
    SELECT 'DEAL_PROFIT_PAYMENT',p.id::text,
      jsonb_build_object('kind','DEAL_PROFIT_PAYMENT','id',p.id::text,
        'result_id',v.id::text,
        'amount',p.amount::text,
        'effective_at',
        to_char(p.effective_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS') ||
        CASE WHEN EXTRACT(MICROSECONDS FROM p.effective_at AT TIME ZONE 'UTC')::bigint % 1000000 = 0
             THEN ''
             ELSE to_char(p.effective_at AT TIME ZONE 'UTC', '.US')
        END || '+00:00')
    FROM investment_investorvehicleprofitpayment p
    JOIN investment_vehicleresultconfirmation original ON original.id=p.result_confirmation_id
    JOIN current_results v ON v.sale_id=original.sale_id AND v.result_kind='PROFIT'
    JOIN target t ON t.tenant_id=p.tenant_id AND t.investor_id=p.investor_id
    WHERE v.sale_date BETWEEN t.period_start AND t.period_end
    UNION ALL
    SELECT 'INTERIM_PAYMENT',p.id::text,
      jsonb_build_object('kind','INTERIM_PAYMENT','id',p.id::text,
        'amount',p.amount::text,
        'effective_payment_date',(p.effective_at AT TIME ZONE 'Asia/Kolkata')::date::text)
    FROM investment_investorinterimpayment p
    JOIN target t ON t.tenant_id=p.tenant_id AND t.investor_id=p.investor_id
    WHERE (p.effective_at AT TIME ZONE 'Asia/Kolkata')::date BETWEEN t.period_start AND t.period_end
      AND NOT EXISTS (SELECT 1 FROM investment_investorinterimpaymentreversal rev WHERE rev.payment_id=p.id)
    UNION ALL
    SELECT 'LOSS_OFFSET',o.id::text,
      jsonb_build_object('kind','LOSS_OFFSET','id',o.id::text,
        'loss_result_id',o.loss_result_id::text,'profit_result_id',o.profit_result_id::text,
        'amount',o.amount::text)
    FROM investment_investorprofitlossoffset o
    JOIN investment_vehicleresultconfirmation profit ON profit.id=o.profit_result_id
    JOIN current_results v ON v.id=profit.id AND v.result_kind='PROFIT'
    JOIN current_results l ON l.id=o.loss_result_id AND l.result_kind='LOSS'
    JOIN target t ON t.tenant_id=o.tenant_id AND t.investor_id=o.investor_id
    WHERE v.sale_date BETWEEN t.period_start AND t.period_end
)
SELECT CASE WHEN EXISTS (SELECT 1 FROM stale_results) THEN NULL ELSE encode(sha256(convert_to(investment_canonical_source_json(
  jsonb_build_object('period_start',t.period_start::text,'period_end',t.period_end::text,
    'duration_months',t.duration_months,'sources',
    COALESCE((SELECT jsonb_agg(item ORDER BY kind,source_id) FROM sources),'[]'::jsonb))
), 'UTF8')), 'hex') END FROM target t;
$$;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("investment", "0059_investorinterimpaymentreversal_and_more"),
        ("vehicles", "0017_fix_fund_use_adjustment_triggers_for_investor_override"),
    ]
    operations = [
        migrations.RunSQL(FORWARD_SQL, reverse_sql=migrations.RunSQL.noop),
    ]
