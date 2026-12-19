from django.db import migrations
from django.db.migrations.exceptions import IrreversibleError


def refuse_reverse_with_overtime(apps, schema_editor):
    alias = schema_editor.connection.alias
    if apps.get_model("garage", "LabourOvertime").objects.using(alias).exists() or apps.get_model(
        "garage", "LabourOvertimeRate"
    ).objects.using(alias).exists():
        raise IrreversibleError("Overtime history exists; its integrity guards cannot be removed.")


FORWARD = r"""
CREATE FUNCTION labour_overtime_rate_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE worker_company uuid; revision_company uuid; revision_code text; next_version integer;
BEGIN
    SELECT tenant_id INTO worker_company FROM garage_labourperson WHERE id = NEW.person_id FOR UPDATE;
    SELECT tenant_id, module_code INTO revision_company, revision_code
        FROM tenants_companymodulestate WHERE id = NEW.module_revision_id;
    SELECT COALESCE(MAX(version), 0) + 1 INTO next_version FROM garage_labourovertimerate WHERE person_id = NEW.person_id;
    IF worker_company IS DISTINCT FROM revision_company OR revision_code IS DISTINCT FROM 'labour'
       OR NEW.version IS DISTINCT FROM next_version THEN
        RAISE EXCEPTION 'Overtime rate scope or version mismatch' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER labour_overtime_rate_scope BEFORE INSERT ON garage_labourovertimerate
    FOR EACH ROW EXECUTE FUNCTION labour_overtime_rate_guard();
CREATE TRIGGER labour_overtime_rate_retained BEFORE UPDATE OR DELETE ON garage_labourovertimerate
    FOR EACH ROW EXECUTE FUNCTION garage_history_retained();

CREATE FUNCTION labour_overtime_scope_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE worker_company uuid; worker_branch uuid; revision_company uuid; revision_code text; attendance_status text;
BEGIN
    SELECT tenant_id, branch_id INTO worker_company, worker_branch FROM garage_labourperson WHERE id = NEW.person_id FOR UPDATE;
    SELECT tenant_id, module_code INTO revision_company, revision_code
        FROM tenants_companymodulestate WHERE id = NEW.module_revision_id;
    IF worker_company IS DISTINCT FROM NEW.tenant_id OR worker_branch IS DISTINCT FROM NEW.branch_id
       OR revision_company IS DISTINCT FROM NEW.tenant_id OR revision_code IS DISTINCT FROM 'labour'
       OR NEW.earned_amount IS DISTINCT FROM round(NEW.hours * NEW.hourly_rate, 2) THEN
        RAISE EXCEPTION 'Overtime scope or amount mismatch' USING ERRCODE = '23514';
    END IF;
    IF NOT NEW.is_void THEN
        SELECT status INTO attendance_status FROM garage_labourattendance
          WHERE person_id = NEW.person_id AND tenant_id = NEW.tenant_id AND attendance_date = NEW.work_date;
        IF attendance_status IS NULL OR attendance_status NOT IN ('PRESENT', 'HALF_DAY') THEN
            RAISE EXCEPTION 'Overtime requires attendance' USING ERRCODE = '23514';
        END IF;
    END IF;
    IF TG_OP = 'INSERT' AND NEW.version <> 1 THEN
        RAISE EXCEPTION 'New overtime version must be one' USING ERRCODE = '23514';
    END IF;
    IF TG_OP = 'UPDATE' AND (NEW.tenant_id IS DISTINCT FROM OLD.tenant_id OR NEW.branch_id IS DISTINCT FROM OLD.branch_id
        OR NEW.person_id IS DISTINCT FROM OLD.person_id OR NEW.work_date IS DISTINCT FROM OLD.work_date
        OR NEW.created_by_id IS DISTINCT FROM OLD.created_by_id OR NEW.module_revision_id IS DISTINCT FROM OLD.module_revision_id
        OR NEW.version <> OLD.version + 1) THEN
        RAISE EXCEPTION 'Overtime identity or version mismatch' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER labour_overtime_scope BEFORE INSERT OR UPDATE ON garage_labourovertime
    FOR EACH ROW EXECUTE FUNCTION labour_overtime_scope_guard();
CREATE TRIGGER labour_overtime_retained BEFORE DELETE ON garage_labourovertime
    FOR EACH ROW EXECUTE FUNCTION garage_history_retained();

CREATE FUNCTION labour_overtime_revision_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE entry_company uuid; entry_version integer; revision_company uuid; revision_code text;
BEGIN
    SELECT tenant_id, version INTO entry_company, entry_version FROM garage_labourovertime WHERE id = NEW.overtime_id;
    SELECT tenant_id, module_code INTO revision_company, revision_code
        FROM tenants_companymodulestate WHERE id = NEW.module_revision_id;
    IF entry_company IS DISTINCT FROM revision_company OR revision_code IS DISTINCT FROM 'labour'
       OR NEW.version IS DISTINCT FROM entry_version THEN
        RAISE EXCEPTION 'Overtime revision mismatch' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER labour_overtime_revision_scope BEFORE INSERT ON garage_labourovertimerevision
    FOR EACH ROW EXECUTE FUNCTION labour_overtime_revision_guard();
CREATE TRIGGER labour_overtime_revision_retained BEFORE UPDATE OR DELETE ON garage_labourovertimerevision
    FOR EACH ROW EXECUTE FUNCTION garage_history_retained();

CREATE FUNCTION labour_overtime_absence_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.status = 'ABSENT' AND EXISTS (
        SELECT 1 FROM garage_labourovertime WHERE tenant_id = NEW.tenant_id AND person_id = NEW.person_id
            AND work_date = NEW.attendance_date AND NOT is_void
    ) THEN
        RAISE EXCEPTION 'Remove overtime before marking absence' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER labour_overtime_absence BEFORE INSERT OR UPDATE ON garage_labourattendance
    FOR EACH ROW EXECUTE FUNCTION labour_overtime_absence_guard();
"""

REVERSE = r"""
DROP TRIGGER IF EXISTS labour_overtime_absence ON garage_labourattendance;
DROP FUNCTION IF EXISTS labour_overtime_absence_guard();
DROP TRIGGER IF EXISTS labour_overtime_revision_retained ON garage_labourovertimerevision;
DROP TRIGGER IF EXISTS labour_overtime_revision_scope ON garage_labourovertimerevision;
DROP FUNCTION IF EXISTS labour_overtime_revision_guard();
DROP TRIGGER IF EXISTS labour_overtime_retained ON garage_labourovertime;
DROP TRIGGER IF EXISTS labour_overtime_scope ON garage_labourovertime;
DROP FUNCTION IF EXISTS labour_overtime_scope_guard();
DROP TRIGGER IF EXISTS labour_overtime_rate_retained ON garage_labourovertimerate;
DROP TRIGGER IF EXISTS labour_overtime_rate_scope ON garage_labourovertimerate;
DROP FUNCTION IF EXISTS labour_overtime_rate_guard();
"""


class Migration(migrations.Migration):
    dependencies = [("garage", "0041_labourovertime_labourovertimerate_and_more")]
    operations = [
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_with_overtime),
        migrations.RunSQL(FORWARD, REVERSE),
    ]
