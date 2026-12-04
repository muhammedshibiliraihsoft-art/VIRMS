from django.db import migrations, models
import django.db.models.deletion
from django.db.models import Q


BACKFILL_AND_TRIGGER_FORWARD = r"""
ALTER TABLE garage_garagecustomercharge DISABLE TRIGGER garage_charge_immutable;
ALTER TABLE garage_garagecustomerreceipt DISABLE TRIGGER garage_receipt_immutable;
ALTER TABLE garage_garagecustomercost DISABLE TRIGGER garage_customer_cost_immutable;

UPDATE garage_garagecustomercharge c
   SET tenant_id = j.tenant_id,
       normalized_reference = LOWER(REGEXP_REPLACE(BTRIM(c.reference), '\s+', ' ', 'g'))
  FROM garage_garagejob j
 WHERE j.id = c.job_id;

UPDATE garage_garagecustomerreceipt
   SET normalized_reference = LOWER(REGEXP_REPLACE(BTRIM(reference), '\s+', ' ', 'g'));

UPDATE garage_garagecustomercost c
   SET tenant_id = j.tenant_id,
       normalized_reference = LOWER(REGEXP_REPLACE(BTRIM(c.reference), '\s+', ' ', 'g'))
  FROM garage_garagejob j
 WHERE j.id = c.job_id;

ALTER TABLE garage_garagecustomercost ENABLE TRIGGER garage_customer_cost_immutable;
ALTER TABLE garage_garagecustomerreceipt ENABLE TRIGGER garage_receipt_immutable;
ALTER TABLE garage_garagecustomercharge ENABLE TRIGGER garage_charge_immutable;

CREATE OR REPLACE FUNCTION garage_charge_scope_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE company_id uuid; current_status text; job_context text; rev_company uuid; rev_code text; latest integer;
BEGIN
    SELECT tenant_id, status, context INTO company_id, current_status, job_context FROM garage_garagejob WHERE id=NEW.job_id FOR UPDATE;
    SELECT tenant_id, module_code INTO rev_company, rev_code FROM tenants_companymodulestate WHERE id=NEW.module_revision_id;
    SELECT COALESCE(MAX(version), 0) INTO latest FROM garage_garagecustomercharge WHERE job_id=NEW.job_id;
    IF company_id IS NULL OR NEW.tenant_id IS DISTINCT FROM company_id OR current_status <> 'OPEN' OR job_context <> 'EXTERNAL_CUSTOMER'
       OR rev_company IS DISTINCT FROM company_id OR rev_code IS DISTINCT FROM 'garage' OR NEW.version <> latest + 1 THEN
        RAISE EXCEPTION 'Garage charge requires open external Job, same Company revision and next version' USING ERRCODE='23514';
    END IF;
    IF NEW.normalized_reference <> '' AND EXISTS (
        SELECT 1 FROM garage_garagecustomercharge c
         WHERE c.tenant_id = company_id
           AND c.normalized_reference = NEW.normalized_reference
           AND c.job_id <> NEW.job_id
    ) THEN
        RAISE EXCEPTION 'This charge voucher reference already exists in this Company' USING ERRCODE='23505', CONSTRAINT='garage_charge_v1_norm_ref_uq';
    END IF;
    RETURN NEW;
END; $$;
"""

BACKFILL_AND_TRIGGER_REVERSE = r"""
CREATE OR REPLACE FUNCTION garage_charge_scope_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE company_id uuid; current_status text; job_context text; rev_company uuid; rev_code text; latest integer;
BEGIN
    SELECT tenant_id, status, context INTO company_id, current_status, job_context FROM garage_garagejob WHERE id=NEW.job_id FOR UPDATE;
    SELECT tenant_id, module_code INTO rev_company, rev_code FROM tenants_companymodulestate WHERE id=NEW.module_revision_id;
    SELECT COALESCE(MAX(version), 0) INTO latest FROM garage_garagecustomercharge WHERE job_id=NEW.job_id;
    IF company_id IS NULL OR current_status <> 'OPEN' OR job_context <> 'EXTERNAL_CUSTOMER'
       OR rev_company IS DISTINCT FROM company_id OR rev_code IS DISTINCT FROM 'garage' OR NEW.version <> latest + 1 THEN
        RAISE EXCEPTION 'Garage charge requires open external Job, same Company revision and next version' USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END; $$;
"""


class Migration(migrations.Migration):

    dependencies = [
        ("garage", "0032_cost_payment_correction_refund_and_cancellation_guards"),
        ("tenants", "0004_branch_is_active"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="garagecustomercharge",
            name="garage_charge_reference_ck",
        ),
        migrations.RemoveConstraint(
            model_name="garagecustomerreceipt",
            name="garage_receipt_reference_uq",
        ),
        migrations.RemoveConstraint(
            model_name="garagecustomerreceipt",
            name="garage_receipt_reference_ck",
        ),
        migrations.RemoveConstraint(
            model_name="garagecustomercost",
            name="garage_customer_cost_reference_ck",
        ),
        migrations.AddField(
            model_name="garagecustomercharge",
            name="tenant",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="garage_customer_charges",
                to="tenants.tenant",
            ),
        ),
        migrations.AddField(
            model_name="garagecustomercharge",
            name="normalized_reference",
            field=models.CharField(blank=True, default="", editable=False, max_length=200),
        ),
        migrations.AddField(
            model_name="garagecustomerreceipt",
            name="normalized_reference",
            field=models.CharField(default="", editable=False, max_length=200),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="garagecustomercost",
            name="tenant",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="garage_customer_costs",
                to="tenants.tenant",
            ),
        ),
        migrations.AddField(
            model_name="garagecustomercost",
            name="normalized_reference",
            field=models.CharField(blank=True, default="", editable=False, max_length=200),
        ),
        migrations.RunSQL(BACKFILL_AND_TRIGGER_FORWARD, BACKFILL_AND_TRIGGER_REVERSE),
        migrations.AlterField(
            model_name="garagecustomercharge",
            name="tenant",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="garage_customer_charges",
                to="tenants.tenant",
            ),
        ),
        migrations.AlterField(
            model_name="garagecustomercost",
            name="tenant",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="garage_customer_costs",
                to="tenants.tenant",
            ),
        ),
        migrations.AddConstraint(
            model_name="garagecustomercharge",
            constraint=models.UniqueConstraint(
                condition=Q(("version", 1)) & ~Q(("normalized_reference", "")),
                fields=("tenant", "normalized_reference"),
                name="garage_charge_v1_norm_ref_uq",
            ),
        ),
        migrations.AddConstraint(
            model_name="garagecustomercharge",
            constraint=models.CheckConstraint(
                condition=(Q(("normalized_reference", ""), ("reference", "")) | (Q(("reference__regex", r"\S")) & Q(("normalized_reference__regex", r"\S")))),
                name="garage_charge_reference_ck",
            ),
        ),
        migrations.AddConstraint(
            model_name="garagecustomerreceipt",
            constraint=models.UniqueConstraint(
                fields=("tenant", "normalized_reference"),
                name="garage_receipt_norm_ref_uq",
            ),
        ),
        migrations.AddConstraint(
            model_name="garagecustomerreceipt",
            constraint=models.CheckConstraint(
                condition=Q(("reference__regex", r"\S")) & Q(("normalized_reference__regex", r"\S")),
                name="garage_receipt_reference_ck",
            ),
        ),
        migrations.AddConstraint(
            model_name="garagecustomercost",
            constraint=models.CheckConstraint(
                condition=(Q(("normalized_reference", ""), ("reference", "")) | (Q(("reference__regex", r"\S")) & Q(("normalized_reference__regex", r"\S")))),
                name="garage_customer_cost_reference_ck",
            ),
        ),
        migrations.AddConstraint(
            model_name="garagecustomercost",
            constraint=models.UniqueConstraint(
                condition=~Q(("normalized_reference", "")),
                fields=("tenant", "normalized_reference"),
                name="garage_cost_norm_ref_uq",
            ),
        ),
    ]
