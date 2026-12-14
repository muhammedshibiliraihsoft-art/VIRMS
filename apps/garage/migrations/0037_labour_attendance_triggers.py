from django.db import migrations
from django.db.migrations.exceptions import IrreversibleError


def refuse_reverse_with_attendance_or_wages(apps, schema_editor):
    alias = schema_editor.connection.alias
    if (
        apps.get_model("garage", "LabourAttendance").objects.using(alias).exists()
        or apps.get_model("garage", "LabourWageChange").objects.using(alias).exists()
    ):
        raise IrreversibleError(
            "Labour attendance or wage history exists; integrity triggers cannot be reversed."
        )


FORWARD = r"""
CREATE FUNCTION labour_wage_change_scope_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    p_company uuid;
    rev_company uuid;
    rev_code text;
    next_ver integer;
BEGIN
    SELECT tenant_id INTO p_company FROM garage_labourperson WHERE id = NEW.person_id FOR UPDATE;
    SELECT tenant_id, module_code INTO rev_company, rev_code
    FROM tenants_companymodulestate WHERE id = NEW.module_revision_id;
    IF p_company IS NULL OR rev_company IS DISTINCT FROM p_company OR rev_code IS DISTINCT FROM 'labour' THEN
        RAISE EXCEPTION 'Labour wage history scope or revision mismatch' USING ERRCODE = '23514';
    END IF;
    SELECT COALESCE(MAX(version), 0) + 1 INTO next_ver
    FROM garage_labourwagechange WHERE person_id = NEW.person_id;
    IF NEW.version IS DISTINCT FROM next_ver THEN
        RAISE EXCEPTION 'Labour wage history version mismatch' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END; $$;

CREATE TRIGGER labour_wage_change_scope
    BEFORE INSERT ON garage_labourwagechange
    FOR EACH ROW EXECUTE FUNCTION labour_wage_change_scope_guard();

CREATE TRIGGER labour_wage_change_immutable
    BEFORE UPDATE OR DELETE ON garage_labourwagechange
    FOR EACH ROW EXECUTE FUNCTION garage_history_retained();

CREATE FUNCTION labour_attendance_scope_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    p_company uuid;
    p_branch uuid;
    p_active boolean;
    rev_company uuid;
    rev_code text;
BEGIN
    SELECT tenant_id, branch_id, is_active
    INTO p_company, p_branch, p_active
    FROM garage_labourperson WHERE id = NEW.person_id FOR UPDATE;
    SELECT tenant_id, module_code INTO rev_company, rev_code
    FROM tenants_companymodulestate WHERE id = NEW.module_revision_id;
    IF p_company IS NULL
       OR NEW.tenant_id IS DISTINCT FROM p_company
       OR NEW.branch_id IS DISTINCT FROM p_branch
       OR rev_company IS DISTINCT FROM p_company
       OR rev_code IS DISTINCT FROM 'labour' THEN
        RAISE EXCEPTION 'Labour attendance Company, Branch or revision mismatch' USING ERRCODE = '23514';
    END IF;
    IF TG_OP = 'INSERT' THEN
        IF p_active IS DISTINCT FROM TRUE OR NEW.revision_version <> 1 THEN
            RAISE EXCEPTION 'New Labour attendance requires an active worker and version 1' USING ERRCODE = '23514';
        END IF;
    ELSE
        IF NEW.tenant_id IS DISTINCT FROM OLD.tenant_id
           OR NEW.branch_id IS DISTINCT FROM OLD.branch_id
           OR NEW.person_id IS DISTINCT FROM OLD.person_id
           OR NEW.attendance_date IS DISTINCT FROM OLD.attendance_date
           OR NEW.created_by_id IS DISTINCT FROM OLD.created_by_id
           OR NEW.module_revision_id IS DISTINCT FROM OLD.module_revision_id THEN
            RAISE EXCEPTION 'Labour attendance source identity is immutable' USING ERRCODE = '23514';
        END IF;
        IF NEW.revision_version <> OLD.revision_version + 1 THEN
            RAISE EXCEPTION 'Labour attendance update must increment revision_version' USING ERRCODE = '23514';
        END IF;
    END IF;
    RETURN NEW;
END; $$;

CREATE TRIGGER labour_attendance_scope
    BEFORE INSERT OR UPDATE ON garage_labourattendance
    FOR EACH ROW EXECUTE FUNCTION labour_attendance_scope_guard();

CREATE TRIGGER labour_attendance_no_delete
    BEFORE DELETE ON garage_labourattendance
    FOR EACH ROW EXECUTE FUNCTION garage_history_retained();

CREATE FUNCTION labour_attendance_revision_scope_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    att_company uuid;
    att_ver integer;
    rev_company uuid;
    rev_code text;
BEGIN
    SELECT tenant_id, revision_version INTO att_company, att_ver
    FROM garage_labourattendance WHERE id = NEW.attendance_id FOR UPDATE;
    SELECT tenant_id, module_code INTO rev_company, rev_code
    FROM tenants_companymodulestate WHERE id = NEW.module_revision_id;
    IF att_company IS NULL
       OR rev_company IS DISTINCT FROM att_company
       OR rev_code IS DISTINCT FROM 'labour'
       OR NEW.version IS DISTINCT FROM att_ver THEN
        RAISE EXCEPTION 'Labour attendance revision scope or version mismatch' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END; $$;

CREATE TRIGGER labour_attendance_revision_scope
    BEFORE INSERT ON garage_labourattendancerevision
    FOR EACH ROW EXECUTE FUNCTION labour_attendance_revision_scope_guard();

CREATE TRIGGER labour_attendance_revision_immutable
    BEFORE UPDATE OR DELETE ON garage_labourattendancerevision
    FOR EACH ROW EXECUTE FUNCTION garage_history_retained();
"""

REVERSE = r"""
DROP TRIGGER labour_attendance_revision_immutable ON garage_labourattendancerevision;
DROP TRIGGER labour_attendance_revision_scope ON garage_labourattendancerevision;
DROP FUNCTION labour_attendance_revision_scope_guard();
DROP TRIGGER labour_attendance_no_delete ON garage_labourattendance;
DROP TRIGGER labour_attendance_scope ON garage_labourattendance;
DROP FUNCTION labour_attendance_scope_guard();
DROP TRIGGER labour_wage_change_immutable ON garage_labourwagechange;
DROP TRIGGER labour_wage_change_scope ON garage_labourwagechange;
DROP FUNCTION labour_wage_change_scope_guard();
"""


class Migration(migrations.Migration):
    dependencies = [
        ("garage", "0036_labour_wage_attendance_and_salary"),
    ]

    operations = [
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_with_attendance_or_wages),
        migrations.RunSQL(FORWARD, REVERSE),
    ]
