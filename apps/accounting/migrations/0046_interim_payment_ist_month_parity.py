"""Align new InvestorInterimPayment.period_month DB checks with Asia/Kolkata."""

from importlib import import_module

from django.db import migrations


OLD = "OR NEW.period_month <> date_trunc('month', NEW.effective_at AT TIME ZONE 'UTC')::date"
NEW = "OR NEW.period_month <> date_trunc('month', NEW.effective_at AT TIME ZONE 'Asia/Kolkata')::date"

PREV = import_module("apps.accounting.migrations.0024_interim_payment_guards").INTERIM_PAYMENT_GUARDS_SQL
START = PREV.index("CREATE FUNCTION investment_interim_payment_scope_guard()")
END = PREV.index("CREATE TRIGGER investment_interim_payment_scope", START)
BASE_FN = PREV[START:END].replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)
if BASE_FN.count(OLD) != 1:
    raise RuntimeError("Expected single UTC period_month check in 0024.")


class Migration(migrations.Migration):
    dependencies = [("accounting", "0045_owner_payment_timestamp_precision")]
    operations = [
        migrations.RunSQL(
            BASE_FN.replace(OLD, NEW, 1),
            reverse_sql=BASE_FN,
        ),
    ]
