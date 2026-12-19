from django.db import migrations
from django.db.migrations.exceptions import IrreversibleError


def refuse_reverse_with_vehicle_work(apps, schema_editor):
    if apps.get_model("garage", "VehicleWorkDay").objects.using(schema_editor.connection.alias).exists():
        raise IrreversibleError("Vehicle work history exists; its integrity guards cannot be removed.")


FORWARD = r"""
CREATE FUNCTION vehicle_work_day_scope_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE vehicle_company uuid; branch_company uuid; revision_company uuid; revision_code text;
BEGIN
    SELECT tenant_id INTO vehicle_company FROM vehicles_vehicle WHERE id = NEW.vehicle_id;
    SELECT tenant_id INTO branch_company FROM tenants_branch WHERE id = NEW.branch_id;
    SELECT tenant_id, module_code INTO revision_company, revision_code
        FROM tenants_companymodulestate WHERE id = NEW.module_revision_id;
    IF vehicle_company IS DISTINCT FROM NEW.tenant_id OR branch_company IS DISTINCT FROM NEW.tenant_id
       OR revision_company IS DISTINCT FROM NEW.tenant_id OR revision_code IS DISTINCT FROM 'labour' THEN
        RAISE EXCEPTION 'Vehicle work scope mismatch' USING ERRCODE = '23514';
    END IF;
    IF TG_OP = 'UPDATE' AND (
        NEW.tenant_id IS DISTINCT FROM OLD.tenant_id OR NEW.branch_id IS DISTINCT FROM OLD.branch_id
        OR NEW.vehicle_id IS DISTINCT FROM OLD.vehicle_id OR NEW.work_date IS DISTINCT FROM OLD.work_date
        OR NEW.created_by_id IS DISTINCT FROM OLD.created_by_id OR NEW.module_revision_id IS DISTINCT FROM OLD.module_revision_id
        OR NEW.version <> OLD.version + 1
    ) THEN
        RAISE EXCEPTION 'Vehicle work identity or version is invalid' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER vehicle_work_day_scope BEFORE INSERT OR UPDATE ON garage_vehicleworkday
    FOR EACH ROW EXECUTE FUNCTION vehicle_work_day_scope_guard();
CREATE TRIGGER vehicle_work_day_retained BEFORE DELETE ON garage_vehicleworkday
    FOR EACH ROW EXECUTE FUNCTION garage_history_retained();

CREATE FUNCTION vehicle_work_member_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE work_company uuid; worker_company uuid; target_date date; attendance_status text;
BEGIN
    SELECT tenant_id, work_date INTO work_company, target_date FROM garage_vehicleworkday WHERE id = NEW.work_day_id;
    SELECT tenant_id INTO worker_company FROM garage_labourperson WHERE id = NEW.person_id FOR UPDATE;
    IF worker_company IS DISTINCT FROM work_company THEN
        RAISE EXCEPTION 'Vehicle worker Company mismatch' USING ERRCODE = '23514';
    END IF;
    IF TG_OP = 'UPDATE' AND (NEW.work_day_id IS DISTINCT FROM OLD.work_day_id OR NEW.person_id IS DISTINCT FROM OLD.person_id) THEN
        RAISE EXCEPTION 'Vehicle worker identity is immutable' USING ERRCODE = '23514';
    END IF;
    IF NEW.is_active THEN
        SELECT status INTO attendance_status FROM garage_labourattendance
          WHERE person_id = NEW.person_id AND tenant_id = work_company AND attendance_date = target_date;
        IF attendance_status IS NULL OR attendance_status NOT IN ('PRESENT', 'HALF_DAY') THEN
            RAISE EXCEPTION 'Vehicle worker needs attendance' USING ERRCODE = '23514';
        END IF;
    END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER vehicle_work_member_scope BEFORE INSERT OR UPDATE ON garage_vehicleworkmember
    FOR EACH ROW EXECUTE FUNCTION vehicle_work_member_guard();
CREATE TRIGGER vehicle_work_member_retained BEFORE DELETE ON garage_vehicleworkmember
    FOR EACH ROW EXECUTE FUNCTION garage_history_retained();

CREATE FUNCTION vehicle_work_revision_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE work_company uuid; worker_company uuid; revision_company uuid; revision_code text; work_version integer;
BEGIN
    SELECT tenant_id, version INTO work_company, work_version FROM garage_vehicleworkday WHERE id = NEW.work_day_id;
    SELECT tenant_id INTO worker_company FROM garage_labourperson WHERE id = NEW.person_id;
    SELECT tenant_id, module_code INTO revision_company, revision_code
        FROM tenants_companymodulestate WHERE id = NEW.module_revision_id;
    IF worker_company IS DISTINCT FROM work_company OR revision_company IS DISTINCT FROM work_company
       OR revision_code IS DISTINCT FROM 'labour' OR NEW.version IS DISTINCT FROM work_version THEN
        RAISE EXCEPTION 'Vehicle work revision mismatch' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER vehicle_work_revision_scope BEFORE INSERT ON garage_vehicleworkrevision
    FOR EACH ROW EXECUTE FUNCTION vehicle_work_revision_guard();
CREATE TRIGGER vehicle_work_revision_retained BEFORE UPDATE OR DELETE ON garage_vehicleworkrevision
    FOR EACH ROW EXECUTE FUNCTION garage_history_retained();

CREATE FUNCTION vehicle_work_absence_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.status = 'ABSENT' AND EXISTS (
        SELECT 1 FROM garage_vehicleworkmember m
        JOIN garage_vehicleworkday d ON d.id = m.work_day_id
        WHERE m.person_id = NEW.person_id AND m.is_active
          AND d.tenant_id = NEW.tenant_id AND d.work_date = NEW.attendance_date
    ) THEN
        RAISE EXCEPTION 'Remove vehicle work before marking absence' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER vehicle_work_absence BEFORE INSERT OR UPDATE ON garage_labourattendance
    FOR EACH ROW EXECUTE FUNCTION vehicle_work_absence_guard();
"""

REVERSE = r"""
DROP TRIGGER IF EXISTS vehicle_work_absence ON garage_labourattendance;
DROP FUNCTION IF EXISTS vehicle_work_absence_guard();
DROP TRIGGER IF EXISTS vehicle_work_revision_retained ON garage_vehicleworkrevision;
DROP TRIGGER IF EXISTS vehicle_work_revision_scope ON garage_vehicleworkrevision;
DROP FUNCTION IF EXISTS vehicle_work_revision_guard();
DROP TRIGGER IF EXISTS vehicle_work_member_retained ON garage_vehicleworkmember;
DROP TRIGGER IF EXISTS vehicle_work_member_scope ON garage_vehicleworkmember;
DROP FUNCTION IF EXISTS vehicle_work_member_guard();
DROP TRIGGER IF EXISTS vehicle_work_day_retained ON garage_vehicleworkday;
DROP TRIGGER IF EXISTS vehicle_work_day_scope ON garage_vehicleworkday;
DROP FUNCTION IF EXISTS vehicle_work_day_scope_guard();
"""


class Migration(migrations.Migration):
    dependencies = [("garage", "0039_vehicleworkday_vehicleworkmember_vehicleworkrevision_and_more")]

    operations = [
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_with_vehicle_work),
        migrations.RunSQL(FORWARD, REVERSE),
    ]
