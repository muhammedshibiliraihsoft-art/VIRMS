"""Phase A SQL guard parity for VEHICLE_COMPANY_LOSS, Owner Distribution period cap, and prior-period losses."""

from importlib import import_module

from django.db import migrations


def _base_source_guard_sql_0032():
    base = import_module("apps.accounting.migrations.0026_investor_profit_repayment").source_guard()
    count_loss = "                  + (NEW.investor_profit_recovery_receipt_id IS NOT NULL)::integer;"
    branch_loss = "    ELSIF NEW.investor_profit_recovery_receipt_id IS NOT NULL THEN"
    assert base.count(count_loss) == 1 and base.count(branch_loss) == 1
    sql = base.replace(
        count_loss,
        count_loss[:-1] + "\n                  + (NEW.investor_exit_loss_application_id IS NOT NULL)::integer;",
    )
    sql = sql.replace(
        branch_loss,
        """    ELSIF NEW.investor_exit_loss_application_id IS NOT NULL THEN
        SELECT tenant_id,branch_id,amount,actor_id,account_id
          INTO s_company,s_branch,s_amount,s_actor,s_account
          FROM investment_investorexitlossapplication WHERE id=NEW.investor_exit_loss_application_id;
        expected_type := 'INVESTOR_EXIT_LOSS_RECOVERY'; expected_delta := e_amount;
"""
        + branch_loss,
    )
    count_profit = "                  + (NEW.investor_exit_loss_application_id IS NOT NULL)::integer;"
    branch_profit = "    ELSIF NEW.investor_exit_loss_application_id IS NOT NULL THEN"
    assert sql.count(count_profit) == 1 and sql.count(branch_profit) == 1
    sql = sql.replace(
        count_profit,
        count_profit[:-1] + "\n                  + (NEW.investor_exit_profit_payment_id IS NOT NULL)::integer;",
    )
    sql = sql.replace(
        branch_profit,
        """    ELSIF NEW.investor_exit_profit_payment_id IS NOT NULL THEN
        SELECT tenant_id,branch_id,amount,actor_id,account_id
          INTO s_company,s_branch,s_amount,s_actor,s_account
          FROM investment_investorexitprofitpayment WHERE id=NEW.investor_exit_profit_payment_id;
        expected_type := 'INVESTOR_EXIT_PROFIT_PAYMENT'; expected_delta := -e_amount;
"""
        + branch_profit,
    )
    return sql


def _build_forward_sql():
    m0019 = import_module("apps.accounting.migrations.0019_vehicle_company_share_guards")
    m0044 = import_module("apps.accounting.migrations.0044_owner_payment_source_freshness")
    m0045 = import_module("apps.accounting.migrations.0045_owner_payment_timestamp_precision")

    source_guard_sql = _base_source_guard_sql_0032()
    old_source_block = """        expected_type := 'VEHICLE_COMPANY_SHARE';
        expected_delta := NULL;
        SELECT tenant_id, module_code, state
          INTO revision_company, revision_module, revision_state
          FROM tenants_companymodulestate WHERE id = e_module_revision;
        IF revision_company IS DISTINCT FROM NEW.tenant_id
           OR revision_module IS DISTINCT FROM 'accounting'
           OR revision_state IS DISTINCT FROM 'enabled'
           OR s_result_kind IS DISTINCT FROM 'PROFIT'
           OR s_amount <= 0
           OR s_effective_at IS DISTINCT FROM e_effective_at THEN
            RAISE EXCEPTION 'Vehicle Company Share requires a positive verified result, Sale date, and enabled Accounting revision'
                USING ERRCODE = '23514';
        END IF;"""
    new_source_block = """        IF s_result_kind = 'PROFIT' AND s_amount > 0 THEN
            expected_type := 'VEHICLE_COMPANY_SHARE';
        ELSIF s_result_kind = 'LOSS' AND s_amount < 0 THEN
            expected_type := 'VEHICLE_COMPANY_LOSS';
            s_amount := ABS(s_amount);
        ELSE
            RAISE EXCEPTION 'Vehicle Company Share/Loss requires a non-zero verified PROFIT or LOSS result'
                USING ERRCODE = '23514';
        END IF;
        expected_delta := NULL;
        SELECT tenant_id, module_code, state
          INTO revision_company, revision_module, revision_state
          FROM tenants_companymodulestate WHERE id = e_module_revision;
        IF revision_company IS DISTINCT FROM NEW.tenant_id
           OR revision_module IS DISTINCT FROM 'accounting'
           OR revision_state IS DISTINCT FROM 'enabled'
           OR s_effective_at IS DISTINCT FROM e_effective_at THEN
            RAISE EXCEPTION 'Vehicle Company Share/Loss requires a verified result, Sale date, and enabled Accounting revision'
                USING ERRCODE = '23514';
        END IF;"""
    assert source_guard_sql.count(old_source_block) == 1
    source_guard_sql = source_guard_sql.replace(old_source_block, new_source_block, 1)

    # Extract function body only (without CREATE CONSTRAINT TRIGGER statements which already exist)
    shape_full = m0019.COMPANY_SHARE_SHAPE_SQL
    shape_sql = shape_full[: shape_full.index("CREATE CONSTRAINT TRIGGER accounting_vehicle_company_share_event_shape_v1")]
    shape_sql = shape_sql.replace(
        "CREATE FUNCTION accounting_assert_vehicle_company_share_shape_v1()",
        "CREATE OR REPLACE FUNCTION accounting_assert_vehicle_company_share_shape_v1()",
        1,
    )
    shape_replacements = [
        (
            """        IF NEW.result_kind = 'PROFIT' AND NEW.company_share_amount > 0 AND NOT EXISTS (
            SELECT 1
              FROM accounting_accountingsourcelink link
              JOIN accounting_accountingevent event ON event.id = link.event_id
             WHERE link.vehicle_result_confirmation_id = NEW.id
               AND event.event_type = 'VEHICLE_COMPANY_SHARE'
               AND event.effect_sign = 1
               AND event.amount = NEW.company_share_amount
               AND event.actor_id = NEW.confirmed_by_id
               AND event.module_revision_id = NEW.accounting_module_revision_id
        ) THEN
            RAISE EXCEPTION 'Positive Vehicle result confirmation requires linked Company Share recognition'
                USING ERRCODE = '23514';
        END IF;""",
            """        IF NEW.result_kind = 'PROFIT' AND NEW.company_share_amount > 0 AND NOT EXISTS (
            SELECT 1
              FROM accounting_accountingsourcelink link
              JOIN accounting_accountingevent event ON event.id = link.event_id
             WHERE link.vehicle_result_confirmation_id = NEW.id
               AND event.event_type = 'VEHICLE_COMPANY_SHARE'
               AND event.effect_sign = 1
               AND event.amount = NEW.company_share_amount
               AND event.actor_id = NEW.confirmed_by_id
               AND event.module_revision_id = NEW.accounting_module_revision_id
        ) THEN
            RAISE EXCEPTION 'Positive Vehicle result confirmation requires linked Company Share recognition'
                USING ERRCODE = '23514';
        END IF;
        IF NEW.result_kind = 'LOSS' AND NEW.company_share_amount < 0 AND NOT EXISTS (
            SELECT 1
              FROM accounting_accountingsourcelink link
              JOIN accounting_accountingevent event ON event.id = link.event_id
             WHERE link.vehicle_result_confirmation_id = NEW.id
               AND event.event_type = 'VEHICLE_COMPANY_LOSS'
               AND event.effect_sign = 1
               AND event.amount = ABS(NEW.company_share_amount)
               AND event.actor_id = NEW.confirmed_by_id
               AND event.module_revision_id = NEW.accounting_module_revision_id
        ) THEN
            RAISE EXCEPTION 'Negative Vehicle result confirmation requires linked Company Loss recognition'
                USING ERRCODE = '23514';
        END IF;""",
        ),
        (
            "IF v_type <> 'VEHICLE_COMPANY_SHARE' THEN",
            "IF v_type NOT IN ('VEHICLE_COMPANY_SHARE', 'VEHICLE_COMPANY_LOSS') THEN",
        ),
        (
            """        IF v_result_tenant IS DISTINCT FROM v_tenant
           OR v_result_kind IS DISTINCT FROM 'PROFIT'
           OR v_result_share IS DISTINCT FROM v_amount
           OR v_result_share <= 0
           OR v_result_actor IS DISTINCT FROM v_actor
           OR v_result_revision IS DISTINCT FROM v_revision
           OR v_sale_branch IS DISTINCT FROM v_branch
           OR v_sale_date IS DISTINCT FROM v_effective_at THEN
            RAISE EXCEPTION 'Vehicle Company Share must match its verified result, Sale, Branch, amount, actor, and Accounting revision'
                USING ERRCODE = '23514';
        END IF;
        SELECT COUNT(*) INTO v_positive_count
          FROM accounting_accountingsourcelink link
          JOIN accounting_accountingevent event ON event.id = link.event_id
         WHERE link.vehicle_result_confirmation_id = v_result_id
           AND event.event_type = 'VEHICLE_COMPANY_SHARE'
           AND event.effect_sign = 1;""",
            """        IF v_result_tenant IS DISTINCT FROM v_tenant
           OR (v_type = 'VEHICLE_COMPANY_SHARE' AND (v_result_kind IS DISTINCT FROM 'PROFIT' OR v_result_share <= 0 OR v_result_share IS DISTINCT FROM v_amount))
           OR (v_type = 'VEHICLE_COMPANY_LOSS' AND (v_result_kind IS DISTINCT FROM 'LOSS' OR v_result_share >= 0 OR ABS(v_result_share) IS DISTINCT FROM v_amount))
           OR v_result_actor IS DISTINCT FROM v_actor
           OR v_result_revision IS DISTINCT FROM v_revision
           OR v_sale_branch IS DISTINCT FROM v_branch
           OR v_sale_date IS DISTINCT FROM v_effective_at THEN
            RAISE EXCEPTION 'Vehicle Company Share/Loss must match its verified result, Sale, Branch, amount, actor, and Accounting revision'
                USING ERRCODE = '23514';
        END IF;
        SELECT COUNT(*) INTO v_positive_count
          FROM accounting_accountingsourcelink link
          JOIN accounting_accountingevent event ON event.id = link.event_id
         WHERE link.vehicle_result_confirmation_id = v_result_id
           AND event.event_type = v_type
           AND event.effect_sign = 1;""",
        ),
        (
            "OR v_original_type IS DISTINCT FROM 'VEHICLE_COMPANY_SHARE'",
            "OR v_original_type IS DISTINCT FROM v_type",
        ),
    ]
    for old, new in shape_replacements:
        assert shape_sql.count(old) == 1, f"Expected 1 match in shape_sql for: {old!r}"
        shape_sql = shape_sql.replace(old, new, 1)

    owner_and_period_sql = m0044.FORWARD_SQL
    assert owner_and_period_sql.count(m0045.OLD_TIMESTAMP) == 1
    owner_and_period_sql = owner_and_period_sql.replace(m0045.OLD_TIMESTAMP, m0045.UTC_TIMESTAMP, 1)
    period_old = """CREATE OR REPLACE FUNCTION accounting_period_confirmation_current(
    confirmation_id uuid, pending_payment_event_id uuid
) RETURNS boolean LANGUAGE plpgsql STABLE AS $$
DECLARE c record; predecessor_id uuid; split_id uuid;
BEGIN"""
    period_new = """CREATE OR REPLACE FUNCTION accounting_period_confirmation_current(
    confirmation_id uuid, pending_payment_event_id uuid
) RETURNS boolean LANGUAGE plpgsql STABLE AS $$
DECLARE c record; predecessor_id uuid; split_id uuid;
        unconfirmed_income numeric; unconfirmed_expense numeric; expected_prior_loss numeric;
BEGIN"""
    assert owner_and_period_sql.count(period_old) == 1
    owner_and_period_sql = owner_and_period_sql.replace(period_old, period_new, 1)

    predecessor_old = """  IF c.carryforward_source_id IS DISTINCT FROM predecessor_id THEN RETURN false; END IF;
  RETURN predecessor_id IS NULL OR accounting_period_confirmation_current(predecessor_id,pending_payment_event_id);"""
    predecessor_new = """  IF c.carryforward_source_id IS DISTINCT FROM predecessor_id THEN RETURN false; END IF;
  SELECT COALESCE(SUM(
           CASE
             WHEN e.event_type IN ('INCOME', 'VEHICLE_COMPANY_SHARE', 'GARAGE_RECEIPT') THEN e.amount * e.effect_sign
             ELSE 0
           END
         ), 0),
         COALESCE(SUM(
           CASE
             WHEN e.event_type IN ('EXPENSE', 'GARAGE_COST_PAYMENT', 'LABOUR_PAYMENT', 'VEHICLE_COMPANY_LOSS') THEN e.amount * e.effect_sign
             WHEN e.event_type = 'GARAGE_COST_REFUND' THEN -(COALESCE((SELECT gcr.applied_amount FROM garage_garagecustomercostrefund gcr WHERE gcr.event_id = e.id), 0) * e.effect_sign)
             ELSE 0
           END
         ), 0)
    INTO unconfirmed_income, unconfirmed_expense
    FROM accounting_accountingevent e
   WHERE e.tenant_id = c.tenant_id
     AND e.effective_at < (c.period_start::timestamp AT TIME ZONE 'Asia/Kolkata')
     AND e.id IS DISTINCT FROM pending_payment_event_id
     AND NOT EXISTS (SELECT 1 FROM accounting_ownerdistributionpayment p WHERE p.accounting_event_id = e.id)
     AND NOT EXISTS (
         SELECT 1 FROM accounting_companyperiodconfirmation cp
          WHERE cp.tenant_id = c.tenant_id
            AND cp.period_end <= c.period_start
            AND (cp.period_start, cp.period_end) <> (c.period_start, c.period_end)
            AND e.effective_at >= (cp.period_start::timestamp AT TIME ZONE 'Asia/Kolkata')
            AND e.effective_at < (cp.period_end::timestamp AT TIME ZONE 'Asia/Kolkata')
     );
  expected_prior_loss := COALESCE(
      (SELECT prior.loss_carried_forward FROM accounting_companyperiodconfirmation prior WHERE prior.id = predecessor_id),
      0
  ) + GREATEST(unconfirmed_expense - unconfirmed_income, 0);
  IF c.prior_loss_carried_forward IS DISTINCT FROM expected_prior_loss THEN RETURN false; END IF;
  RETURN predecessor_id IS NULL OR accounting_period_confirmation_current(predecessor_id,pending_payment_event_id);"""
    assert owner_and_period_sql.count(predecessor_old) == 1
    owner_and_period_sql = owner_and_period_sql.replace(predecessor_old, predecessor_new, 1)

    owner_decl_old = "branch_company uuid; allocated numeric; paid numeric; movement_count bigint;"
    owner_decl_new = "branch_company uuid; allocated numeric; paid numeric; period_paid numeric; movement_count bigint;"
    assert owner_and_period_sql.count(owner_decl_old) == 1
    owner_and_period_sql = owner_and_period_sql.replace(owner_decl_old, owner_decl_new, 1)

    owner_cap_old = "IF allocated<=0 OR paid>allocated OR NEW.amount>allocated-paid THEN RAISE EXCEPTION 'Owner payment exceeds the remaining confirmed allocation' USING ERRCODE='23514'; END IF;"
    owner_cap_new = """SELECT COALESCE(SUM(p.amount),0) INTO period_paid
   FROM accounting_ownerdistributionpayment p
   JOIN accounting_companyperiodconfirmation prior_confirmation ON prior_confirmation.id=p.confirmation_id
   WHERE p.tenant_id=NEW.tenant_id AND prior_confirmation.period_start=c_start AND prior_confirmation.period_end=c_end;
 IF allocated<=0 OR paid>allocated OR NEW.amount>allocated-paid OR period_paid>c_amount OR NEW.amount>c_amount-period_paid THEN
    RAISE EXCEPTION 'Owner payment exceeds the remaining confirmed allocation or period distributable cap' USING ERRCODE='23514';
 END IF;"""
    assert owner_and_period_sql.count(owner_cap_old) == 1
    owner_and_period_sql = owner_and_period_sql.replace(owner_cap_old, owner_cap_new, 1)

    return "\n".join([source_guard_sql, shape_sql, owner_and_period_sql])


def _build_reverse_sql():
    m0019 = import_module("apps.accounting.migrations.0019_vehicle_company_share_guards")
    m0044 = import_module("apps.accounting.migrations.0044_owner_payment_source_freshness")
    m0045 = import_module("apps.accounting.migrations.0045_owner_payment_timestamp_precision")
    shape_full = m0019.COMPANY_SHARE_SHAPE_SQL
    shape_sql = shape_full[: shape_full.index("CREATE CONSTRAINT TRIGGER accounting_vehicle_company_share_event_shape_v1")]
    shape_sql = shape_sql.replace(
        "CREATE FUNCTION accounting_assert_vehicle_company_share_shape_v1()",
        "CREATE OR REPLACE FUNCTION accounting_assert_vehicle_company_share_shape_v1()",
        1,
    )
    prev_0045_sql = m0044.FORWARD_SQL
    assert prev_0045_sql.count(m0045.OLD_TIMESTAMP) == 1
    prev_0045_sql = prev_0045_sql.replace(m0045.OLD_TIMESTAMP, m0045.UTC_TIMESTAMP, 1)
    return "\n".join([_base_source_guard_sql_0032(), shape_sql, prev_0045_sql])


def install_sql(apps, schema_editor):
    schema_editor.execute(_build_forward_sql(), params=None)


def restore_sql(apps, schema_editor):
    schema_editor.execute(_build_reverse_sql(), params=None)


class Migration(migrations.Migration):

    dependencies = [
        ("accounting", "0053_remove_accountingevent_acct_event_type_ck_and_more"),
        ("investment", "0068_remove_investorfunduseadjustment_invest_use_adj_source_ck_and_more"),
    ]

    operations = [
        migrations.RunPython(install_sql, restore_sql),
    ]
