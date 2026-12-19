from django.db import migrations
from django.db.migrations.exceptions import IrreversibleError


def refuse_reverse_with_applications(apps, schema_editor):
    if apps.get_model("garage", "LabourSalaryCreditApplication").objects.using(schema_editor.connection.alias).exists():
        raise IrreversibleError("Salary credit applications exist; their integrity guards cannot be removed.")


FORWARD = r"""
CREATE FUNCTION labour_salary_credit_application_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE credit_company uuid; credit_choice text; revision_company uuid; revision_code text;
BEGIN
    SELECT tenant_id, choice INTO credit_company, credit_choice
      FROM garage_laboursalarycreditchoice WHERE id = NEW.credit_id FOR UPDATE;
    SELECT tenant_id, module_code INTO revision_company, revision_code
      FROM tenants_companymodulestate WHERE id = NEW.module_revision_id;
    IF credit_choice IS DISTINCT FROM 'OPEN' OR credit_company IS DISTINCT FROM revision_company
       OR revision_code IS DISTINCT FROM 'labour' THEN
        RAISE EXCEPTION 'Salary credit application scope or choice mismatch' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER labour_salary_credit_application_scope BEFORE INSERT ON garage_laboursalarycreditapplication
    FOR EACH ROW EXECUTE FUNCTION labour_salary_credit_application_guard();
CREATE TRIGGER labour_salary_credit_application_retained BEFORE UPDATE OR DELETE ON garage_laboursalarycreditapplication
    FOR EACH ROW EXECUTE FUNCTION garage_history_retained();
"""

REVERSE = r"""
DROP TRIGGER IF EXISTS labour_salary_credit_application_retained ON garage_laboursalarycreditapplication;
DROP TRIGGER IF EXISTS labour_salary_credit_application_scope ON garage_laboursalarycreditapplication;
DROP FUNCTION IF EXISTS labour_salary_credit_application_guard();
"""


class Migration(migrations.Migration):
    dependencies = [("garage", "0047_laboursalarycreditapplication")]
    operations = [
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_with_applications),
        migrations.RunSQL(FORWARD, REVERSE),
    ]
