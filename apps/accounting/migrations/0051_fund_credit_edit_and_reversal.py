from django.conf import settings
from django.db import migrations, models


EVENT_TYPES = (
    "INCOME",
    "EXPENSE",
    "RECEIPT",
    "PAYMENT",
    "OPENING_BALANCE",
    "TRANSFER",
    "CAPITAL_INFLOW",
    "CAPITAL_OUTFLOW",
    "VEHICLE_PAYMENT",
    "VEHICLE_RECEIPT",
    "VEHICLE_REFUND_IN",
    "PURCHASE_REFUND_IN",
    "VEHICLE_SALE_RECEIPT",
    "VEHICLE_SALE_REFUND",
    "VEHICLE_COMPANY_SHARE",
    "INVESTOR_PROFIT_PAYMENT",
    "INVESTOR_INTERIM_PAYMENT",
    "INVESTOR_PROFIT_RECOVERY",
    "INVESTOR_EXIT_LOSS_RECOVERY",
    "INVESTOR_EXIT_PROFIT_PAYMENT",
    "GARAGE_RECEIPT",
    "GARAGE_COST_PAYMENT",
    "GARAGE_COST_REFUND",
    "LABOUR_PAYMENT",
    "OWNER_DISTRIBUTION_PAYMENT",
    "EXIT_OVERPAY_REPAY",
    "EXIT_OVERPAY_REFUND",
    "INVESTOR_INTERIM_REVERSAL",
    "CAPITAL_INFLOW_REVERSAL",
    "CAPITAL_INFLOW_AMENDMENT",
)

NON_CATEGORY_TYPES = tuple(item for item in EVENT_TYPES if item not in ("INCOME", "EXPENSE"))

FORWARD_REF_SYNC_SQL = r"""
CREATE OR REPLACE FUNCTION accounting_fund_credit_reference_guard_mutation()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF current_setting('virms.allow_fund_ref_sync', true) = 'on' THEN
        IF TG_OP = 'DELETE' THEN
            RETURN OLD;
        END IF;
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'Historical records cannot be modified or deleted'
        USING ERRCODE = '23514';
END;
$$;

DROP TRIGGER IF EXISTS accounting_fund_credit_reference_immutable ON accounting_fund_credit_reference_key;
CREATE TRIGGER accounting_fund_credit_reference_immutable
BEFORE UPDATE OR DELETE ON accounting_fund_credit_reference_key
FOR EACH ROW EXECUTE FUNCTION accounting_fund_credit_reference_guard_mutation();
"""

REVERSE_REF_SYNC_SQL = r"""
DROP TRIGGER IF EXISTS accounting_fund_credit_reference_immutable ON accounting_fund_credit_reference_key;
CREATE TRIGGER accounting_fund_credit_reference_immutable
BEFORE UPDATE OR DELETE ON accounting_fund_credit_reference_key
FOR EACH ROW EXECUTE FUNCTION accounting_reject_history_mutation();
DROP FUNCTION IF EXISTS accounting_fund_credit_reference_guard_mutation();
"""


class Migration(migrations.Migration):

    dependencies = [
        ("accounting", "0050_remove_accountingcategory_acct_category_kind_ck_and_more"),
        ("tenants", "0004_branch_is_active"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="accountingevent",
            name="acct_event_type_ck",
        ),
        migrations.RemoveConstraint(
            model_name="accountingevent",
            name="acct_event_category_ck",
        ),
        migrations.AlterField(
            model_name="accountingevent",
            name="event_type",
            field=models.CharField(
                choices=[
                    ("INCOME", "Income"),
                    ("EXPENSE", "Expense"),
                    ("RECEIPT", "Receipt"),
                    ("PAYMENT", "Payment"),
                    ("OPENING_BALANCE", "Opening Balance"),
                    ("TRANSFER", "Transfer"),
                    ("CAPITAL_INFLOW", "Capital Inflow"),
                    ("CAPITAL_OUTFLOW", "Capital Outflow"),
                    ("VEHICLE_PAYMENT", "Vehicle Payment"),
                    ("VEHICLE_RECEIPT", "Vehicle Receipt"),
                    ("VEHICLE_REFUND_IN", "Vehicle Refund Received"),
                    ("PURCHASE_REFUND_IN", "Vehicle Purchase Refund Received"),
                    ("VEHICLE_SALE_RECEIPT", "Vehicle Sale Receipt"),
                    ("VEHICLE_SALE_REFUND", "Vehicle Sale Refund"),
                    ("VEHICLE_COMPANY_SHARE", "Vehicle Company Share"),
                    ("INVESTOR_PROFIT_PAYMENT", "Investor Vehicle Profit Payment"),
                    ("INVESTOR_INTERIM_PAYMENT", "Investor Monthly Interim Payment"),
                    ("INVESTOR_PROFIT_RECOVERY", "Investor Profit Recovery Receipt"),
                    ("INVESTOR_EXIT_LOSS_RECOVERY", "Investor Exit Loss Recovery Receipt"),
                    ("INVESTOR_EXIT_PROFIT_PAYMENT", "Investor Exit Profit Payment"),
                    ("GARAGE_RECEIPT", "Garage Receipt"),
                    ("GARAGE_COST_PAYMENT", "Garage Cost Payment"),
                    ("GARAGE_COST_REFUND", "Garage Cost Refund"),
                    ("LABOUR_PAYMENT", "Labour Payment"),
                    ("OWNER_DISTRIBUTION_PAYMENT", "Owner Distribution Payment"),
                    ("EXIT_OVERPAY_REPAY", "Exit Overpayment Repayment"),
                    ("EXIT_OVERPAY_REFUND", "Exit Overpayment Refund"),
                    ("INVESTOR_INTERIM_REVERSAL", "Investor Monthly Interim Reversal"),
                    ("CAPITAL_INFLOW_REVERSAL", "Capital Inflow Reversal"),
                    ("CAPITAL_INFLOW_AMENDMENT", "Capital Inflow Amendment"),
                ],
                max_length=32,
            ),
        ),
        migrations.AddConstraint(
            model_name="accountingevent",
            constraint=models.CheckConstraint(
                condition=models.Q(("event_type__in", EVENT_TYPES)),
                name="acct_event_type_ck",
            ),
        ),
        migrations.AddConstraint(
            model_name="accountingevent",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("category__isnull", False),
                        ("event_type__in", ("INCOME", "EXPENSE")),
                    ),
                    models.Q(
                        ("category__isnull", True),
                        ("event_type__in", NON_CATEGORY_TYPES),
                    ),
                    _connector="OR",
                ),
                name="acct_event_category_ck",
            ),
        ),
        migrations.RunSQL(FORWARD_REF_SYNC_SQL, REVERSE_REF_SYNC_SQL),
    ]
