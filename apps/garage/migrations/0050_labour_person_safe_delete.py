from django.db import migrations


FORWARD = r"""
DROP TRIGGER labour_person_no_delete ON garage_labourperson;

CREATE FUNCTION labour_person_delete_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM garage_labourpayment WHERE person_id = OLD.id)
       OR EXISTS (SELECT 1 FROM garage_labourattendance WHERE person_id = OLD.id)
       OR EXISTS (SELECT 1 FROM garage_labourovertime WHERE person_id = OLD.id)
       OR EXISTS (SELECT 1 FROM garage_labourovertimerate WHERE person_id = OLD.id)
       OR EXISTS (SELECT 1 FROM garage_laboursalarycreditchoice WHERE person_id = OLD.id)
       OR EXISTS (SELECT 1 FROM garage_vehicleworkmember WHERE person_id = OLD.id)
       OR EXISTS (SELECT 1 FROM garage_vehicleworkrevision WHERE person_id = OLD.id)
       OR EXISTS (SELECT 1 FROM garage_labourwagechange WHERE person_id = OLD.id)
       OR EXISTS (SELECT 1 FROM garage_labourstatuschange WHERE person_id = OLD.id) THEN
        RAISE EXCEPTION 'Labour person has history and cannot be deleted' USING ERRCODE = '23503';
    END IF;
    RETURN OLD;
END; $$;

CREATE TRIGGER labour_person_no_delete
    BEFORE DELETE ON garage_labourperson
    FOR EACH ROW EXECUTE FUNCTION labour_person_delete_guard();

DROP TRIGGER labour_wage_change_immutable ON garage_labourwagechange;

CREATE FUNCTION labour_wage_change_delete_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.version <> 1
       OR OLD.note IS DISTINCT FROM 'Initial wage rate'
       OR EXISTS (
           SELECT 1 FROM garage_labourwagechange w2
           WHERE w2.person_id = OLD.person_id AND w2.id <> OLD.id
       )
       OR EXISTS (SELECT 1 FROM garage_labourpayment WHERE person_id = OLD.person_id)
       OR EXISTS (SELECT 1 FROM garage_labourattendance WHERE person_id = OLD.person_id)
       OR EXISTS (SELECT 1 FROM garage_labourovertime WHERE person_id = OLD.person_id)
       OR EXISTS (SELECT 1 FROM garage_labourovertimerate WHERE person_id = OLD.person_id)
       OR EXISTS (SELECT 1 FROM garage_laboursalarycreditchoice WHERE person_id = OLD.person_id)
       OR EXISTS (SELECT 1 FROM garage_vehicleworkmember WHERE person_id = OLD.person_id)
       OR EXISTS (SELECT 1 FROM garage_vehicleworkrevision WHERE person_id = OLD.person_id)
       OR EXISTS (SELECT 1 FROM garage_labourstatuschange WHERE person_id = OLD.person_id) THEN
        RAISE EXCEPTION 'Labour wage history is retained' USING ERRCODE = '23514';
    END IF;
    RETURN OLD;
END; $$;

CREATE TRIGGER labour_wage_change_no_update
    BEFORE UPDATE ON garage_labourwagechange
    FOR EACH ROW EXECUTE FUNCTION garage_history_retained();

CREATE TRIGGER labour_wage_change_delete_guard_trg
    BEFORE DELETE ON garage_labourwagechange
    FOR EACH ROW EXECUTE FUNCTION labour_wage_change_delete_guard();
"""

REVERSE = r"""
DROP TRIGGER labour_wage_change_delete_guard_trg ON garage_labourwagechange;
DROP TRIGGER labour_wage_change_no_update ON garage_labourwagechange;
DROP FUNCTION labour_wage_change_delete_guard();

CREATE TRIGGER labour_wage_change_immutable
    BEFORE UPDATE OR DELETE ON garage_labourwagechange
    FOR EACH ROW EXECUTE FUNCTION garage_history_retained();

DROP TRIGGER labour_person_no_delete ON garage_labourperson;
DROP FUNCTION labour_person_delete_guard();

CREATE TRIGGER labour_person_no_delete
    BEFORE DELETE ON garage_labourperson
    FOR EACH ROW EXECUTE FUNCTION garage_history_retained();
"""


class Migration(migrations.Migration):
    dependencies = [("garage", "0049_backfill_orphan_customer_vehicles")]
    operations = [migrations.RunSQL(FORWARD, REVERSE)]
