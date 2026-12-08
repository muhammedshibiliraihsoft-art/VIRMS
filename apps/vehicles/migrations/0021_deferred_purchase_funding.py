# Generated for Option 1: Deferred / Unfunded Seller Payable & Payment-Time Funding Allocation

from django.db import migrations, models
from django.db.models import F, Q


FORWARD_GUARD_SQL = r"""
DO $$
DECLARE
    v_definition text;
    v_old text;
    v_new text;
BEGIN
    SELECT pg_get_functiondef('vehicles_phase5_record_insert_guard()'::regprocedure)
      INTO v_definition;

    v_old := '           OR NEW.purchase_cost < v_paid - v_refunded
           OR NEW.purchase_cost IS DISTINCT FROM NEW.investor_fund_amount + NEW.running_capital_amount';
    v_new := '           OR NEW.purchase_cost < v_paid - v_refunded
           OR NEW.investor_fund_amount + NEW.running_capital_amount > NEW.purchase_cost
           OR NEW.investor_fund_amount + NEW.running_capital_amount < v_paid - v_refunded';
    IF length(v_definition) - length(replace(v_definition, v_old, '')) <> length(v_old) THEN
        RAISE EXCEPTION 'Expected exactly one Purchase correction funded-total guard in vehicles_phase5_record_insert_guard';
    END IF;
    v_definition := replace(v_definition, v_old, v_new);

    EXECUTE v_definition;
END;
$$;
"""


REVERSE_GUARD_SQL = r"""
DO $$
DECLARE
    v_definition text;
    v_old text;
    v_new text;
BEGIN
    SELECT pg_get_functiondef('vehicles_phase5_record_insert_guard()'::regprocedure)
      INTO v_definition;

    v_old := '           OR NEW.purchase_cost < v_paid - v_refunded
           OR NEW.investor_fund_amount + NEW.running_capital_amount > NEW.purchase_cost
           OR NEW.investor_fund_amount + NEW.running_capital_amount < v_paid - v_refunded';
    v_new := '           OR NEW.purchase_cost < v_paid - v_refunded
           OR NEW.purchase_cost IS DISTINCT FROM NEW.investor_fund_amount + NEW.running_capital_amount';
    IF length(v_definition) - length(replace(v_definition, v_old, '')) = length(v_old) THEN
        v_definition := replace(v_definition, v_old, v_new);
    END IF;

    EXECUTE v_definition;
END;
$$;
"""


class Migration(migrations.Migration):

    dependencies = [
        ("vehicles", "0020_vehicleexpense_category"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="vehiclepurchase",
            name="vehicle_purchase_sources_ck",
        ),
        migrations.AddConstraint(
            model_name="vehiclepurchase",
            constraint=models.CheckConstraint(
                condition=Q(purchase_cost__gt=0)
                & Q(investor_fund_amount__gte=0)
                & Q(running_capital_amount__gte=0)
                & Q(purchase_cost__gte=F("investor_fund_amount") + F("running_capital_amount")),
                name="vehicle_purchase_sources_ck",
            ),
        ),
        migrations.RemoveConstraint(
            model_name="vehiclepurchasecorrection",
            name="vehicle_purchase_correction_sources_ck",
        ),
        migrations.AddConstraint(
            model_name="vehiclepurchasecorrection",
            constraint=models.CheckConstraint(
                condition=Q(purchase_cost__gt=0)
                & Q(investor_fund_amount__gte=0)
                & Q(running_capital_amount__gte=0)
                & Q(purchase_cost__gte=F("investor_fund_amount") + F("running_capital_amount")),
                name="vehicle_purchase_correction_sources_ck",
            ),
        ),
        migrations.RemoveConstraint(
            model_name="vehiclepurchasecorrection",
            name="vehicle_purchase_correction_previous_ck",
        ),
        migrations.AddConstraint(
            model_name="vehiclepurchasecorrection",
            constraint=models.CheckConstraint(
                condition=Q(previous_purchase_cost__gt=0)
                & Q(previous_investor_fund_amount__gte=0)
                & Q(previous_running_capital_amount__gte=0)
                & Q(previous_purchase_cost__gte=F("previous_investor_fund_amount") + F("previous_running_capital_amount")),
                name="vehicle_purchase_correction_previous_ck",
            ),
        ),
        migrations.RunSQL(FORWARD_GUARD_SQL, REVERSE_GUARD_SQL),
    ]
