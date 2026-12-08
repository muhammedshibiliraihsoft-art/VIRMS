from decimal import Decimal
from importlib import import_module
import uuid

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


GROSS_AVAILABLE_SQL = r"""
CREATE OR REPLACE FUNCTION investment_credit_gross_available(credit_uuid uuid) RETURNS numeric
LANGUAGE sql STABLE AS $$
    SELECT CASE
        WHEN EXISTS (
            SELECT 1 FROM investment_investorfundcreditreversal r
             WHERE r.credit_id = c.id
        ) THEN 0::numeric
        ELSE COALESCE(
            (
                SELECT a.new_amount
                  FROM investment_investorfundcreditamendment a
                 WHERE a.credit_id = c.id
                 ORDER BY a.version DESC, a.id DESC
                 LIMIT 1
            ),
            c.amount
        )
        - COALESCE((SELECT SUM(x.amount) FROM investment_investorprincipalreturnallocation x WHERE x.credit_id=c.id AND x.tenant_id=c.tenant_id),0)
        - COALESCE((SELECT SUM(x.amount) FROM investment_investorfunduseallocation x WHERE x.credit_id=c.id AND x.tenant_id=c.tenant_id),0)
        - COALESCE((SELECT SUM(x.amount_delta) FROM investment_investorfunduseadjustment x WHERE x.credit_id=c.id AND x.tenant_id=c.tenant_id),0)
        + COALESCE((SELECT SUM(x.amount) FROM investment_vehiclecapitalrecoverycreditallocation x WHERE x.credit_id=c.id AND x.tenant_id=c.tenant_id),0)
        - COALESCE((SELECT SUM(d.amount) FROM investment_vehicleprincipalrefunddebit d
                    WHERE d.fund_credit_id=c.id AND d.tenant_id=c.tenant_id),0)
        - COALESCE((SELECT SUM(x.amount) FROM investment_investorexitlossallocation x WHERE x.credit_id=c.id AND x.tenant_id=c.tenant_id),0)
    END
      FROM investment_investorfundcredit c WHERE c.id=credit_uuid;
$$;
"""

TRIGGERS_SQL = r"""
CREATE OR REPLACE FUNCTION investment_fund_credit_reversal_sync_ref()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM set_config('virms.allow_fund_ref_sync', 'on', true);
    DELETE FROM accounting_fund_credit_reference_key WHERE credit_id = NEW.credit_id;
    PERFORM set_config('virms.allow_fund_ref_sync', 'off', true);
    RETURN NEW;
END;
$$;

CREATE TRIGGER investment_fund_credit_reversal_ref_sync
AFTER INSERT ON investment_investorfundcreditreversal
FOR EACH ROW EXECUTE FUNCTION investment_fund_credit_reversal_sync_ref();

CREATE OR REPLACE FUNCTION investment_fund_credit_amendment_sync_ref()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM set_config('virms.allow_fund_ref_sync', 'on', true);
    UPDATE accounting_fund_credit_reference_key
       SET account_id = NEW.new_account_id,
           normalized_reference = lower(btrim(NEW.new_reference))
     WHERE credit_id = NEW.credit_id;
    PERFORM set_config('virms.allow_fund_ref_sync', 'off', true);
    RETURN NEW;
END;
$$;

CREATE TRIGGER investment_fund_credit_amendment_ref_sync
AFTER INSERT ON investment_investorfundcreditamendment
FOR EACH ROW EXECUTE FUNCTION investment_fund_credit_amendment_sync_ref();

CREATE OR REPLACE FUNCTION investment_fund_credit_edit_immutable()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Investor Fund credit reversals and amendments are append-only'
        USING ERRCODE = '23514';
END;
$$;

CREATE TRIGGER investment_fund_credit_reversal_immutable
BEFORE UPDATE OR DELETE ON investment_investorfundcreditreversal
FOR EACH ROW EXECUTE FUNCTION investment_fund_credit_edit_immutable();

CREATE TRIGGER investment_fund_credit_amendment_immutable
BEFORE UPDATE OR DELETE ON investment_investorfundcreditamendment
FOR EACH ROW EXECUTE FUNCTION investment_fund_credit_edit_immutable();
"""

DROP_TRIGGERS_SQL = r"""
DROP TRIGGER IF EXISTS investment_fund_credit_amendment_immutable ON investment_investorfundcreditamendment;
DROP TRIGGER IF EXISTS investment_fund_credit_reversal_immutable ON investment_investorfundcreditreversal;
DROP FUNCTION IF EXISTS investment_fund_credit_edit_immutable();
DROP TRIGGER IF EXISTS investment_fund_credit_amendment_ref_sync ON investment_investorfundcreditamendment;
DROP FUNCTION IF EXISTS investment_fund_credit_amendment_sync_ref();
DROP TRIGGER IF EXISTS investment_fund_credit_reversal_ref_sync ON investment_investorfundcreditreversal;
DROP FUNCTION IF EXISTS investment_fund_credit_reversal_sync_ref();
"""


def _build_patched_0061_sql():
    sql = import_module("apps.investment.migrations.0061_part2_settlement_caps_and_sql_parity").FORWARD_SQL

    replacements = [
        (
            "SELECT c.tenant_id, c.effective_at,",
            "SELECT c.tenant_id, COALESCE((SELECT a.new_effective_at FROM investment_investorfundcreditamendment a WHERE a.credit_id=c.id ORDER BY a.version DESC,a.id DESC LIMIT 1), c.effective_at),",
        ),
        (
            "IF NOT FOUND THEN RETURN NULL; END IF;",
            "IF NOT FOUND THEN RETURN NULL; END IF;\n    IF EXISTS (SELECT 1 FROM investment_investorfundcreditreversal r WHERE r.credit_id=credit_uuid) THEN RETURN 0; END IF;",
        ),
        (
            "FILTER (WHERE (c.effective_at,c.id)<(target_effective,credit_uuid)),0)",
            "FILTER (WHERE (COALESCE((SELECT a.new_effective_at FROM investment_investorfundcreditamendment a WHERE a.credit_id=c.id ORDER BY a.version DESC,a.id DESC LIMIT 1),c.effective_at),c.id)<(target_effective,credit_uuid)),0)",
        ),
        (
            "WHERE c.tenant_id=company_uuid AND COALESCE((SELECT x.to_investor_id FROM investment_investorfundcreditcorrection x\n         WHERE x.credit_id=c.id ORDER BY x.version DESC,x.id DESC LIMIT 1),c.investor_id)=investor_uuid;",
            "WHERE c.tenant_id=company_uuid AND NOT EXISTS (SELECT 1 FROM investment_investorfundcreditreversal r WHERE r.credit_id=c.id) AND COALESCE((SELECT x.to_investor_id FROM investment_investorfundcreditcorrection x\n         WHERE x.credit_id=c.id ORDER BY x.version DESC,x.id DESC LIMIT 1),c.investor_id)=investor_uuid;",
        ),
        (
            "AND investment_credit_gross_available(c.id)<0) THEN RETURN NULL; END IF;",
            "AND NOT EXISTS (SELECT 1 FROM investment_investorfundcreditreversal r WHERE r.credit_id=c.id) AND investment_credit_gross_available(c.id)<0) THEN RETURN NULL; END IF;",
        ),
        (
            "SELECT (fc.effective_at AT TIME ZONE 'Asia/Kolkata')::date,6,0,1,fc.id",
            "SELECT (COALESCE((SELECT a.new_effective_at FROM investment_investorfundcreditamendment a WHERE a.credit_id=fc.id ORDER BY a.version DESC,a.id DESC LIMIT 1),fc.effective_at) AT TIME ZONE 'Asia/Kolkata')::date,6,0,1,fc.id",
        ),
        (
            "WHERE fc.tenant_id=r.tenant_id\n                  AND COALESCE(owner.to_investor_id,fc.investor_id)=r.investor_id",
            "WHERE fc.tenant_id=r.tenant_id\n                  AND NOT EXISTS (SELECT 1 FROM investment_investorfundcreditreversal rev WHERE rev.credit_id=fc.id)\n                  AND COALESCE(owner.to_investor_id,fc.investor_id)=r.investor_id",
        ),
        (
            "SELECT (fc.effective_at AT TIME ZONE 'Asia/Kolkata')::date, 6, 0, 1, fc.id",
            "SELECT (COALESCE((SELECT a.new_effective_at FROM investment_investorfundcreditamendment a WHERE a.credit_id=fc.id ORDER BY a.version DESC,a.id DESC LIMIT 1),fc.effective_at) AT TIME ZONE 'Asia/Kolkata')::date, 6, 0, 1, fc.id",
        ),
        (
            "WHERE fc.tenant_id = v_tenant_id\n                AND COALESCE(owner.to_investor_id, fc.investor_id) = v_investor_id",
            "WHERE fc.tenant_id = v_tenant_id\n                AND NOT EXISTS (SELECT 1 FROM investment_investorfundcreditreversal rev WHERE rev.credit_id = fc.id)\n                AND COALESCE(owner.to_investor_id, fc.investor_id) = v_investor_id",
        ),
    ]
    for old, new in replacements:
        if sql.count(old) != 1:
            raise RuntimeError(f"Expected 1 occurrence in 0061 FORWARD_SQL for: {old!r}, found {sql.count(old)}")
        sql = sql.replace(old, new, 1)
    return sql


def install_sql(apps, schema_editor):
    schema_editor.execute(GROSS_AVAILABLE_SQL, params=None)
    schema_editor.execute(_build_patched_0061_sql(), params=None)
    schema_editor.execute(TRIGGERS_SQL, params=None)


def restore_sql(apps, schema_editor):
    schema_editor.execute(DROP_TRIGGERS_SQL, params=None)
    previous_0061 = import_module("apps.investment.migrations.0061_part2_settlement_caps_and_sql_parity").FORWARD_SQL
    schema_editor.execute(previous_0061, params=None)
    previous_0041 = import_module("apps.investment.migrations.0041_investorexitlossapplication_and_more")
    previous_0041.install_guards(apps, schema_editor)


class Migration(migrations.Migration):

    dependencies = [
        ("accounting", "0051_fund_credit_edit_and_reversal"),
        ("investment", "0061_part2_settlement_caps_and_sql_parity"),
        ("tenants", "0004_branch_is_active"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="InvestorFundCreditReversal",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("amount", models.DecimalField(decimal_places=2, max_digits=38)),
                ("effective_at", models.DateTimeField()),
                ("reason", models.CharField(max_length=500)),
                ("account", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="investor_fund_credit_reversals", to="accounting.accountingaccount")),
                ("accounting_event", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="fund_credit_reversal", to="accounting.accountingevent")),
                ("accounting_module_revision", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="investor_fund_credit_reversal_accounting_revisions", to="tenants.companymodulestate")),
                ("actor", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="investor_fund_credit_reversals_recorded", to=settings.AUTH_USER_MODEL)),
                ("branch", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="investor_fund_credit_reversals", to="tenants.branch")),
                ("credit", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="reversal", to="investment.investorfundcredit")),
                ("investment_module_revision", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="investor_fund_credit_reversals", to="tenants.companymodulestate")),
                ("investor", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="fund_credit_reversals", to="investment.investor")),
                ("tenant", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="investor_fund_credit_reversals", to="tenants.tenant")),
            ],
        ),
        migrations.AddConstraint(
            model_name="investorfundcreditreversal",
            constraint=models.CheckConstraint(condition=models.Q(("amount__gt", Decimal("0.00"))), name="invest_credit_rev_amount_ck"),
        ),
        migrations.AddConstraint(
            model_name="investorfundcreditreversal",
            constraint=models.CheckConstraint(condition=models.Q(("reason__gt", "")), name="invest_credit_rev_reason_ck"),
        ),
        migrations.CreateModel(
            name="InvestorFundCreditAmendment",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("version", models.PositiveIntegerField()),
                ("previous_amount", models.DecimalField(decimal_places=2, max_digits=38)),
                ("new_amount", models.DecimalField(decimal_places=2, max_digits=38)),
                ("previous_effective_at", models.DateTimeField()),
                ("new_effective_at", models.DateTimeField()),
                ("previous_reference", models.CharField(max_length=200)),
                ("new_reference", models.CharField(max_length=200)),
                ("reason", models.CharField(max_length=500)),
                ("accounting_module_revision", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="investor_fund_credit_amendment_accounting_revisions", to="tenants.companymodulestate")),
                ("actor", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="investor_fund_credit_amendments_recorded", to=settings.AUTH_USER_MODEL)),
                ("credit", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="amendments", to="investment.investorfundcredit")),
                ("investment_module_revision", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="investor_fund_credit_amendments", to="tenants.companymodulestate")),
                ("new_account", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="fund_credit_amendments_to", to="accounting.accountingaccount")),
                ("previous_account", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="fund_credit_amendments_from", to="accounting.accountingaccount")),
                ("replacement_event", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="fund_credit_amendment_replacement", to="accounting.accountingevent")),
                ("reversal_event", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="fund_credit_amendment_reversal", to="accounting.accountingevent")),
                ("tenant", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="investor_fund_credit_amendments", to="tenants.tenant")),
            ],
        ),
        migrations.AddConstraint(
            model_name="investorfundcreditamendment",
            constraint=models.CheckConstraint(condition=models.Q(("previous_amount__gt", Decimal("0.00")), ("new_amount__gt", Decimal("0.00"))), name="invest_credit_amend_amount_ck"),
        ),
        migrations.AddConstraint(
            model_name="investorfundcreditamendment",
            constraint=models.CheckConstraint(condition=models.Q(("previous_reference__gt", ""), ("new_reference__gt", "")), name="invest_credit_amend_ref_ck"),
        ),
        migrations.AddConstraint(
            model_name="investorfundcreditamendment",
            constraint=models.CheckConstraint(condition=models.Q(("reason__gt", "")), name="invest_credit_amend_reason_ck"),
        ),
        migrations.AddConstraint(
            model_name="investorfundcreditamendment",
            constraint=models.UniqueConstraint(fields=("credit", "version"), name="invest_credit_amend_version_uq"),
        ),
        migrations.AddIndex(
            model_name="investorfundcreditamendment",
            index=models.Index(fields=("tenant", "credit", "version"), name="invest_credit_amend_scope_idx"),
        ),
        migrations.RunPython(install_sql, restore_sql),
    ]
