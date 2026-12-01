"""Align investment_period_position_net with Exit Profit payments and IST sale dates."""

from importlib import import_module

from django.db import migrations


PREVIOUS = import_module("apps.investment.migrations.0036_future_profit_adjustment")

FORWARD_SQL = r"""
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
 FROM investment_investorprofitperiodposition p
 JOIN investment_investorprofitperiodreconciliation r ON r.id=p.reconciliation_id WHERE p.id=position_uuid;
$$;

CREATE OR REPLACE FUNCTION investment_future_adjustment_scope_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE debt investment_investorprofitperiodreconciliation%ROWTYPE;
        profit investment_investorprofitperiodreconciliation%ROWTYPE;
        result investment_vehicleresultconfirmation%ROWTYPE; revision record;
BEGIN
 PERFORM 1 FROM tenants_tenant WHERE id=NEW.tenant_id FOR UPDATE;
 SELECT r.* INTO debt FROM investment_investorprofitperiodposition p
   JOIN investment_investorprofitperiodreconciliation r ON r.id=p.reconciliation_id WHERE p.id=NEW.recoverable_position_id;
 SELECT r.* INTO profit FROM investment_investorprofitperiodposition p
   JOIN investment_investorprofitperiodreconciliation r ON r.id=p.reconciliation_id WHERE p.id=NEW.profit_position_id;
 SELECT * INTO result FROM investment_vehicleresultconfirmation WHERE id=NEW.profit_result_id;
 IF debt.tenant_id IS DISTINCT FROM NEW.tenant_id OR profit.tenant_id IS DISTINCT FROM NEW.tenant_id
    OR debt.investor_id IS DISTINCT FROM profit.investor_id OR result.tenant_id IS DISTINCT FROM NEW.tenant_id
    OR result.investor_id IS DISTINCT FROM debt.investor_id OR result.result_kind IS DISTINCT FROM 'PROFIT'
    OR profit.period_start<=debt.period_end OR btrim(NEW.reason)=''
    OR NOT EXISTS (SELECT 1 FROM vehicles_vehiclesale s WHERE s.id=result.sale_id
       AND (s.sold_at AT TIME ZONE 'Asia/Kolkata')::date BETWEEN profit.period_start AND profit.period_end)
    OR EXISTS (SELECT 1 FROM investment_vehicleresultconfirmation r WHERE r.sale_id=result.sale_id AND r.version>result.version)
    OR EXISTS (SELECT 1 FROM investment_investorprofitperiodreconciliation r
       WHERE r.investor_id=debt.investor_id AND r.tenant_id=NEW.tenant_id
         AND ((r.period_start=debt.period_start AND r.version>debt.version) OR
              (r.period_start=profit.period_start AND r.version>profit.version)))
    OR investment_period_position_net(NEW.recoverable_position_id)>=0
    OR investment_period_position_net(NEW.profit_position_id)<=0
    OR NEW.amount>LEAST(-investment_period_position_net(NEW.recoverable_position_id),
                       investment_period_position_net(NEW.profit_position_id)) THEN
    RAISE EXCEPTION 'Future Profit adjustment exceeds current same-Investor positions' USING ERRCODE='23514';
 END IF;
 FOR revision IN SELECT * FROM (VALUES (NEW.investment_revision_id,'investment'),
      (NEW.vehicle_revision_id,'vehicle_management'),(NEW.accounting_revision_id,'accounting')) AS modules(id,code)
 LOOP
  IF NOT EXISTS (SELECT 1 FROM tenants_companymodulestate m WHERE m.id=revision.id AND m.tenant_id=NEW.tenant_id
      AND m.module_code=revision.code AND m.state='enabled') THEN
    RAISE EXCEPTION 'Future adjustment module revision mismatch' USING ERRCODE='23514';
  END IF;
 END LOOP;
 RETURN NEW;
END; $$;
"""

_OLD_NET = PREVIOUS.POSITION_NET.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)
_OLD_GUARD = PREVIOUS.GUARDS[:PREVIOUS.GUARDS.index("CREATE TRIGGER investment_future_adjustment_scope")].replace(
    "CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1
)
REVERSE_SQL = _OLD_NET + "\n" + _OLD_GUARD


class Migration(migrations.Migration):
    dependencies = [("investment", "0055_profit_period_loss_side_freshness_parity")]
    operations = [migrations.RunSQL(FORWARD_SQL, reverse_sql=REVERSE_SQL)]
