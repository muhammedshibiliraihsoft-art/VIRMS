"""Block GarageCustomerCost edits/payments/payment-corrections after RETURN_IN stock restoration."""

from importlib import import_module

from django.db import migrations


def _patch_function_block(func_name: str, old_snippet: str, new_snippet: str) -> str:
    m0032 = import_module(
        "apps.garage.migrations.0032_cost_payment_correction_refund_and_cancellation_guards"
    )
    sql = m0032.FORWARD_SQL
    start = sql.index(f"CREATE OR REPLACE FUNCTION {func_name}()")
    end = sql.index("END; $$;", start) + len("END; $$;")
    fn_sql = sql[start:end]
    assert fn_sql.count(old_snippet) == 1, f"Expected single match for {old_snippet!r} in {func_name}"
    return fn_sql.replace(old_snippet, new_snippet, 1)


def install_sql(apps, schema_editor):
    statements = [
        _patch_function_block(
            "garage_cost_payment_correction_guard",
            "    IF EXISTS (SELECT 1 FROM garage_garagecustomercostcancellation WHERE cost_id=cid) THEN\n"
            "        RAISE EXCEPTION 'Cancelled garage customer cost cannot have payment corrections' USING ERRCODE='23514';\n"
            "    END IF;",
            "    IF EXISTS (SELECT 1 FROM garage_garagecustomercostcancellation WHERE cost_id=cid) THEN\n"
            "        RAISE EXCEPTION 'Cancelled garage customer cost cannot have payment corrections' USING ERRCODE='23514';\n"
            "    END IF;\n"
            "    IF EXISTS (SELECT 1 FROM inventory_stockmovement WHERE garage_cost_id=cid AND movement_type='RETURN_IN') THEN\n"
            "        RAISE EXCEPTION 'Stock-returned garage customer cost cannot have payment corrections' USING ERRCODE='23514';\n"
            "    END IF;",
        ),
        _patch_function_block(
            "garage_cost_payment_guard",
            "       OR EXISTS (SELECT 1 FROM garage_garagecustomercostcancellation WHERE cost_id=NEW.cost_id) THEN",
            "       OR EXISTS (SELECT 1 FROM garage_garagecustomercostcancellation WHERE cost_id=NEW.cost_id)\n"
            "       OR EXISTS (SELECT 1 FROM inventory_stockmovement WHERE garage_cost_id=NEW.cost_id AND movement_type='RETURN_IN') THEN",
        ),
        _patch_function_block(
            "garage_customer_cost_guard",
            "        IF EXISTS (SELECT 1 FROM garage_garagecustomercostcancellation WHERE cost_id=NEW.cost_id) THEN\n"
            "            RAISE EXCEPTION 'Cancelled garage customer cost cannot be corrected' USING ERRCODE='23514';\n"
            "        END IF;",
            "        IF EXISTS (SELECT 1 FROM garage_garagecustomercostcancellation WHERE cost_id=NEW.cost_id) THEN\n"
            "            RAISE EXCEPTION 'Cancelled garage customer cost cannot be corrected' USING ERRCODE='23514';\n"
            "        END IF;\n"
            "        IF EXISTS (SELECT 1 FROM inventory_stockmovement WHERE garage_cost_id=NEW.cost_id AND movement_type='RETURN_IN') THEN\n"
            "            RAISE EXCEPTION 'Stock-returned garage customer cost cannot be corrected' USING ERRCODE='23514';\n"
            "        END IF;",
        ),
    ]
    for statement in statements:
        schema_editor.execute(statement, params=None)


def restore_sql(apps, schema_editor):
    m0032 = import_module(
        "apps.garage.migrations.0032_cost_payment_correction_refund_and_cancellation_guards"
    )
    sql = m0032.FORWARD_SQL
    end = sql.index("CREATE FUNCTION garage_cost_cancellation_guard()")
    schema_editor.execute(sql[:end], params=None)


class Migration(migrations.Migration):
    dependencies = [
        ("garage", "0037_labour_attendance_triggers"),
        ("inventory", "0006_stock_movement_batch_allocation"),
    ]

    operations = [
        migrations.RunPython(install_sql, restore_sql),
    ]
