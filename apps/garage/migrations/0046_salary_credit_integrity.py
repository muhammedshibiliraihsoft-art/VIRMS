from django.db import migrations
from django.db.migrations.exceptions import IrreversibleError


def refuse_reverse_with_salary_credit(apps, schema_editor):
    if apps.get_model("garage", "LabourSalaryCreditChoice").objects.using(schema_editor.connection.alias).exists():
        raise IrreversibleError("Salary credit decisions exist; integrity guards cannot be removed.")


FORWARD = r"""
CREATE FUNCTION labour_salary_credit_scope_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE worker_company uuid; worker_branch uuid; revision_company uuid; revision_code text;
        source_person uuid; source_actor uuid;
BEGIN
    SELECT tenant_id, branch_id INTO worker_company, worker_branch
      FROM garage_labourperson WHERE id = NEW.person_id FOR UPDATE;
    SELECT tenant_id, module_code INTO revision_company, revision_code
      FROM tenants_companymodulestate WHERE id = NEW.module_revision_id;
    IF NEW.overtime_revision_id IS NOT NULL THEN
        SELECT o.person_id, r.actor_id INTO source_person, source_actor
          FROM garage_labourovertimerevision r
          JOIN garage_labourovertime o ON o.id = r.overtime_id
          WHERE r.id = NEW.overtime_revision_id;
    ELSE
        SELECT a.person_id, r.actor_id INTO source_person, source_actor
          FROM garage_labourattendancerevision r
          JOIN garage_labourattendance a ON a.id = r.attendance_id
          WHERE r.id = NEW.attendance_revision_id;
    END IF;
    IF worker_company IS DISTINCT FROM NEW.tenant_id OR worker_branch IS DISTINCT FROM NEW.branch_id
       OR revision_company IS DISTINCT FROM NEW.tenant_id OR revision_code IS DISTINCT FROM 'labour'
       OR source_person IS DISTINCT FROM NEW.person_id OR source_actor IS DISTINCT FROM NEW.actor_id THEN
        RAISE EXCEPTION 'Salary credit scope or source mismatch' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER labour_salary_credit_scope BEFORE INSERT ON garage_laboursalarycreditchoice
    FOR EACH ROW EXECUTE FUNCTION labour_salary_credit_scope_guard();
CREATE TRIGGER labour_salary_credit_retained BEFORE UPDATE OR DELETE ON garage_laboursalarycreditchoice
    FOR EACH ROW EXECUTE FUNCTION garage_history_retained();
"""

REVERSE = r"""
DROP TRIGGER IF EXISTS labour_salary_credit_retained ON garage_laboursalarycreditchoice;
DROP TRIGGER IF EXISTS labour_salary_credit_scope ON garage_laboursalarycreditchoice;
DROP FUNCTION IF EXISTS labour_salary_credit_scope_guard();
"""


class Migration(migrations.Migration):
    dependencies = [("garage", "0045_laboursalarycreditchoice")]
    operations = [
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_with_salary_credit),
        migrations.RunSQL(FORWARD, REVERSE),
    ]
