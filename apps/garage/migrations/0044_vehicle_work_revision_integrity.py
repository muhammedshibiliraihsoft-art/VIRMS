from django.db import migrations, models
from django.db.migrations.exceptions import IrreversibleError
from django.db.models import Q


def backfill_member_versions(apps, schema_editor):
    schema_editor.execute("""
        UPDATE garage_vehicleworkmember AS member
        SET version = latest.version
        FROM (
            SELECT DISTINCT ON (work_day_id, person_id)
                work_day_id, person_id, version, is_active
            FROM garage_vehicleworkrevision
            ORDER BY work_day_id, person_id, version DESC
        ) AS latest
        WHERE latest.work_day_id = member.work_day_id
          AND latest.person_id = member.person_id
          AND latest.is_active = member.is_active
    """)
    member = apps.get_model("garage", "VehicleWorkMember")
    if member.objects.using(schema_editor.connection.alias).filter(version__isnull=True).exists():
        raise RuntimeError("Vehicle work membership is missing matching history; review it before migration.")


def refuse_reverse_with_vehicle_work(apps, schema_editor):
    if apps.get_model("garage", "VehicleWorkMember").objects.using(schema_editor.connection.alias).exists():
        raise IrreversibleError("Vehicle work history exists; revision integrity cannot be removed.")


FORWARD = r"""
CREATE FUNCTION vehicle_work_member_version_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE day_version integer;
BEGIN
    SELECT version INTO day_version FROM garage_vehicleworkday WHERE id = NEW.work_day_id;
    IF NEW.version IS DISTINCT FROM day_version OR
       (TG_OP = 'UPDATE' AND NEW.version <= OLD.version) THEN
        RAISE EXCEPTION 'Vehicle worker version mismatch' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END; $$;
CREATE TRIGGER vehicle_work_member_version BEFORE INSERT OR UPDATE ON garage_vehicleworkmember
    FOR EACH ROW EXECUTE FUNCTION vehicle_work_member_version_guard();

CREATE FUNCTION vehicle_work_member_require_revision() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM garage_vehicleworkrevision r
        WHERE r.work_day_id = NEW.work_day_id AND r.person_id = NEW.person_id
          AND r.version = NEW.version AND r.is_active = NEW.is_active
    ) THEN
        RAISE EXCEPTION 'Vehicle worker changes require matching history' USING ERRCODE = '23514';
    END IF;
    RETURN NULL;
END; $$;
CREATE CONSTRAINT TRIGGER vehicle_work_member_revision_required
    AFTER INSERT OR UPDATE ON garage_vehicleworkmember
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION vehicle_work_member_require_revision();
"""

REVERSE = r"""
DROP TRIGGER IF EXISTS vehicle_work_member_revision_required ON garage_vehicleworkmember;
DROP FUNCTION IF EXISTS vehicle_work_member_require_revision();
DROP TRIGGER IF EXISTS vehicle_work_member_version ON garage_vehicleworkmember;
DROP FUNCTION IF EXISTS vehicle_work_member_version_guard();
"""


class Migration(migrations.Migration):
    dependencies = [("garage", "0043_overtime_revision_integrity")]
    operations = [
        migrations.AddField(
            model_name="vehicleworkmember",
            name="version",
            field=models.PositiveIntegerField(null=True),
        ),
        migrations.RunPython(backfill_member_versions, refuse_reverse_with_vehicle_work),
        migrations.AlterField(
            model_name="vehicleworkmember",
            name="version",
            field=models.PositiveIntegerField(),
        ),
        migrations.AddConstraint(
            model_name="vehicleworkmember",
            constraint=models.CheckConstraint(condition=Q(version__gt=0), name="vehicle_work_member_version_ck"),
        ),
        migrations.RunSQL(FORWARD, REVERSE),
    ]
