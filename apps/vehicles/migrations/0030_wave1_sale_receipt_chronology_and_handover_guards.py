from django.db import migrations


FORWARD_SQL = r"""
DO $$
DECLARE
    v_def text;
    v_old text;
    v_new text;
BEGIN
    SELECT pg_get_functiondef('vehicles_phase5_record_insert_guard()'::regprocedure)
      INTO v_def;

    v_old := '        IF NEW.investment_module_revision_id IS NOT NULL
           AND NOT vehicles_phase5_revision_enabled(NEW.investment_module_revision_id, NEW.tenant_id, ''investment'') THEN
            RAISE EXCEPTION ''Buyer Receipt Investment revision is invalid''
                USING ERRCODE = ''23514'';
        END IF;';
    v_new := '        IF COALESCE(v_investor_funded, FALSE) THEN
            IF NEW.investment_module_revision_id IS NULL
               OR NOT vehicles_phase5_revision_enabled(NEW.investment_module_revision_id, NEW.tenant_id, ''investment'') THEN
                RAISE EXCEPTION ''Investor-funded Buyer Receipt requires an enabled Investment revision''
                    USING ERRCODE = ''23514'';
            END IF;
        ELSIF NEW.investment_module_revision_id IS NOT NULL
           AND NOT vehicles_phase5_revision_enabled(NEW.investment_module_revision_id, NEW.tenant_id, ''investment'') THEN
            RAISE EXCEPTION ''Buyer Receipt Investment revision is invalid''
                USING ERRCODE = ''23514'';
        END IF;';
    IF length(v_def) - length(replace(v_def, v_old, '')) <> length(v_old) THEN
        RAISE EXCEPTION 'Expected single Buyer Receipt Investment revision check in vehicles_phase5_record_insert_guard()';
    END IF;
    v_def := replace(v_def, v_old, v_new);

    v_old := '           OR NOT vehicles_phase5_revision_enabled(NEW.vehicle_module_revision_id, NEW.tenant_id, ''vehicle_management'') THEN
            RAISE EXCEPTION ''Confirmed Sale must match an active Stock Vehicle, its Purchase, Branch and enabled Vehicle Management revision''
                USING ERRCODE = ''23514'';
        END IF;
        RETURN NEW;';
    v_new := '           OR NOT vehicles_phase5_revision_enabled(NEW.vehicle_module_revision_id, NEW.tenant_id, ''vehicle_management'') THEN
            RAISE EXCEPTION ''Confirmed Sale must match an active Stock Vehicle, its Purchase, Branch and enabled Vehicle Management revision''
                USING ERRCODE = ''23514'';
        END IF;
        IF NEW.sold_at < COALESCE(
            (SELECT pc.purchased_at
               FROM vehicles_vehiclepurchasecorrection pc
               JOIN vehicles_vehiclepurchase vp ON vp.id = pc.purchase_id
              WHERE vp.vehicle_id = NEW.vehicle_id
                AND vp.tenant_id = NEW.tenant_id
                AND NOT EXISTS (SELECT 1 FROM vehicles_vehiclepurchasereversal pr WHERE pr.purchase_id = vp.id)
                AND pc.purchased_at IS NOT NULL
              ORDER BY pc.version DESC, pc.id DESC
              LIMIT 1),
            (SELECT vp.purchased_at
               FROM vehicles_vehiclepurchase vp
              WHERE vp.vehicle_id = NEW.vehicle_id
                AND vp.tenant_id = NEW.tenant_id
                AND NOT EXISTS (SELECT 1 FROM vehicles_vehiclepurchasereversal pr WHERE pr.purchase_id = vp.id)
              LIMIT 1)
        ) THEN
            RAISE EXCEPTION ''Sale date cannot be earlier than the effective Purchase date''
                USING ERRCODE = ''23514'';
        END IF;
        IF NEW.is_handed_over AND NEW.handover_at IS NOT NULL AND NEW.handover_at < NEW.sold_at THEN
            RAISE EXCEPTION ''Handover date cannot be earlier than Sale date''
                USING ERRCODE = ''23514'';
        END IF;
        RETURN NEW;';
    IF length(v_def) - length(replace(v_def, v_old, '')) <> length(v_old) THEN
        RAISE EXCEPTION 'Expected single Sale insert check in vehicles_phase5_record_insert_guard()';
    END IF;
    v_def := replace(v_def, v_old, v_new);

    EXECUTE v_def;
END;
$$;

CREATE OR REPLACE FUNCTION vehicle_sale_handover_insert_guard()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    s_company uuid;
    s_branch uuid;
    s_handed_over boolean;
    s_sold_at timestamptz;
    s_corr_handed_over boolean;
    s_corr_sold_at timestamptz;
BEGIN
    SELECT tenant_id, branch_id, is_handed_over, sold_at
      INTO s_company, s_branch, s_handed_over, s_sold_at
      FROM vehicles_vehiclesale WHERE id = NEW.sale_id FOR UPDATE;
    IF NOT FOUND OR s_company IS DISTINCT FROM NEW.tenant_id OR s_branch IS DISTINCT FROM NEW.branch_id THEN
        RAISE EXCEPTION 'Vehicle Sale handover scope or source is invalid'
            USING ERRCODE = '23514';
    END IF;
    IF EXISTS (SELECT 1 FROM vehicles_vehiclesalereversal r WHERE r.sale_id = NEW.sale_id) THEN
        RAISE EXCEPTION 'Cannot record handover for a reversed Vehicle Sale'
            USING ERRCODE = '23514';
    END IF;
    SELECT new_is_handed_over
      INTO s_corr_handed_over
      FROM vehicles_vehiclesalecorrection
     WHERE sale_id = NEW.sale_id
       AND has_handover_override
     ORDER BY version DESC, id DESC
     LIMIT 1;
    IF FOUND THEN
        s_handed_over := COALESCE(s_corr_handed_over, FALSE);
    END IF;
    IF s_handed_over THEN
        RAISE EXCEPTION 'Vehicle Sale is already marked handed over'
            USING ERRCODE = '23514';
    END IF;
    SELECT new_sold_at
      INTO s_corr_sold_at
      FROM vehicles_vehiclesalecorrection
     WHERE sale_id = NEW.sale_id
       AND has_sold_at_override
     ORDER BY version DESC, id DESC
     LIMIT 1;
    IF FOUND AND s_corr_sold_at IS NOT NULL THEN
        s_sold_at := s_corr_sold_at;
    END IF;
    IF NEW.handover_at > clock_timestamp()
       OR NEW.handover_at < s_sold_at
       OR NOT vehicles_phase5_revision_enabled(NEW.vehicle_module_revision_id, NEW.tenant_id, 'vehicle_management') THEN
        RAISE EXCEPTION 'Vehicle Sale handover date or module revision is invalid'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;
"""


REVERSE_SQL = r"""
DO $$
DECLARE
    v_def text;
    v_old text;
    v_new text;
BEGIN
    SELECT pg_get_functiondef('vehicles_phase5_record_insert_guard()'::regprocedure)
      INTO v_def;

    v_old := '        IF COALESCE(v_investor_funded, FALSE) THEN
            IF NEW.investment_module_revision_id IS NULL
               OR NOT vehicles_phase5_revision_enabled(NEW.investment_module_revision_id, NEW.tenant_id, ''investment'') THEN
                RAISE EXCEPTION ''Investor-funded Buyer Receipt requires an enabled Investment revision''
                    USING ERRCODE = ''23514'';
            END IF;
        ELSIF NEW.investment_module_revision_id IS NOT NULL
           AND NOT vehicles_phase5_revision_enabled(NEW.investment_module_revision_id, NEW.tenant_id, ''investment'') THEN
            RAISE EXCEPTION ''Buyer Receipt Investment revision is invalid''
                USING ERRCODE = ''23514'';
        END IF;';
    v_new := '        IF NEW.investment_module_revision_id IS NOT NULL
           AND NOT vehicles_phase5_revision_enabled(NEW.investment_module_revision_id, NEW.tenant_id, ''investment'') THEN
            RAISE EXCEPTION ''Buyer Receipt Investment revision is invalid''
                USING ERRCODE = ''23514'';
        END IF;';
    IF length(v_def) - length(replace(v_def, v_old, '')) <> length(v_old) THEN
        RAISE EXCEPTION 'Expected single Buyer Receipt Investment revision check in vehicles_phase5_record_insert_guard()';
    END IF;
    v_def := replace(v_def, v_old, v_new);

    v_old := '           OR NOT vehicles_phase5_revision_enabled(NEW.vehicle_module_revision_id, NEW.tenant_id, ''vehicle_management'') THEN
            RAISE EXCEPTION ''Confirmed Sale must match an active Stock Vehicle, its Purchase, Branch and enabled Vehicle Management revision''
                USING ERRCODE = ''23514'';
        END IF;
        IF NEW.sold_at < COALESCE(
            (SELECT pc.purchased_at
               FROM vehicles_vehiclepurchasecorrection pc
               JOIN vehicles_vehiclepurchase vp ON vp.id = pc.purchase_id
              WHERE vp.vehicle_id = NEW.vehicle_id
                AND vp.tenant_id = NEW.tenant_id
                AND NOT EXISTS (SELECT 1 FROM vehicles_vehiclepurchasereversal pr WHERE pr.purchase_id = vp.id)
                AND pc.purchased_at IS NOT NULL
              ORDER BY pc.version DESC, pc.id DESC
              LIMIT 1),
            (SELECT vp.purchased_at
               FROM vehicles_vehiclepurchase vp
              WHERE vp.vehicle_id = NEW.vehicle_id
                AND vp.tenant_id = NEW.tenant_id
                AND NOT EXISTS (SELECT 1 FROM vehicles_vehiclepurchasereversal pr WHERE pr.purchase_id = vp.id)
              LIMIT 1)
        ) THEN
            RAISE EXCEPTION ''Sale date cannot be earlier than the effective Purchase date''
                USING ERRCODE = ''23514'';
        END IF;
        IF NEW.is_handed_over AND NEW.handover_at IS NOT NULL AND NEW.handover_at < NEW.sold_at THEN
            RAISE EXCEPTION ''Handover date cannot be earlier than Sale date''
                USING ERRCODE = ''23514'';
        END IF;
        RETURN NEW;';
    v_new := '           OR NOT vehicles_phase5_revision_enabled(NEW.vehicle_module_revision_id, NEW.tenant_id, ''vehicle_management'') THEN
            RAISE EXCEPTION ''Confirmed Sale must match an active Stock Vehicle, its Purchase, Branch and enabled Vehicle Management revision''
                USING ERRCODE = ''23514'';
        END IF;
        RETURN NEW;';
    IF length(v_def) - length(replace(v_def, v_old, '')) <> length(v_old) THEN
        RAISE EXCEPTION 'Expected single Sale insert check in vehicles_phase5_record_insert_guard()';
    END IF;
    v_def := replace(v_def, v_old, v_new);

    EXECUTE v_def;
END;
$$;

CREATE OR REPLACE FUNCTION vehicle_sale_handover_insert_guard()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    s_company uuid;
    s_branch uuid;
    s_handed_over boolean;
BEGIN
    SELECT tenant_id, branch_id, is_handed_over
      INTO s_company, s_branch, s_handed_over
      FROM vehicles_vehiclesale WHERE id = NEW.sale_id FOR UPDATE;
    IF NOT FOUND OR s_company IS DISTINCT FROM NEW.tenant_id OR s_branch IS DISTINCT FROM NEW.branch_id THEN
        RAISE EXCEPTION 'Vehicle Sale handover scope or source is invalid'
            USING ERRCODE = '23514';
    END IF;
    IF EXISTS (SELECT 1 FROM vehicles_vehiclesalereversal r WHERE r.sale_id = NEW.sale_id) THEN
        RAISE EXCEPTION 'Cannot record handover for a reversed Vehicle Sale'
            USING ERRCODE = '23514';
    END IF;
    IF s_handed_over THEN
        RAISE EXCEPTION 'Vehicle Sale is already marked handed over'
            USING ERRCODE = '23514';
    END IF;
    IF NEW.handover_at > clock_timestamp()
       OR NOT vehicles_phase5_revision_enabled(NEW.vehicle_module_revision_id, NEW.tenant_id, 'vehicle_management') THEN
        RAISE EXCEPTION 'Vehicle Sale handover date or module revision is invalid'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("vehicles", "0029_phase_c_dealership_flexibility"),
    ]

    operations = [
        migrations.RunSQL(FORWARD_SQL, REVERSE_SQL),
    ]
