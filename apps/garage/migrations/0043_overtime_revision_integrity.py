from django.db import migrations
from django.db.migrations.exceptions import IrreversibleError


def refuse_reverse_with_overtime(apps, schema_editor):
    if apps.get_model("garage", "LabourOvertime").objects.using(schema_editor.connection.alias).exists():
        raise IrreversibleError("Overtime history exists; revision integrity cannot be removed.")


FORWARD = r"""
CREATE FUNCTION labour_overtime_require_revision() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM garage_labourovertimerevision r
        WHERE r.overtime_id = NEW.id AND r.version = NEW.version
          AND r.hours = NEW.hours AND r.hourly_rate = NEW.hourly_rate
          AND r.earned_amount = NEW.earned_amount AND r.is_void = NEW.is_void
          AND r.actor_id = NEW.updated_by_id
    ) THEN
        RAISE EXCEPTION 'Overtime changes require matching history' USING ERRCODE = '23514';
    END IF;
    RETURN NULL;
END; $$;
CREATE CONSTRAINT TRIGGER labour_overtime_revision_required
    AFTER INSERT OR UPDATE ON garage_labourovertime
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION labour_overtime_require_revision();
"""

REVERSE = r"""
DROP TRIGGER IF EXISTS labour_overtime_revision_required ON garage_labourovertime;
DROP FUNCTION IF EXISTS labour_overtime_require_revision();
"""


class Migration(migrations.Migration):
    dependencies = [("garage", "0042_overtime_integrity")]
    operations = [
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_with_overtime),
        migrations.RunSQL(FORWARD, REVERSE),
    ]
