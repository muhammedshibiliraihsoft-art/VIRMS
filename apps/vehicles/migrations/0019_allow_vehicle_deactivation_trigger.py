from django.db import migrations


FORWARD_SQL = r"""
CREATE OR REPLACE FUNCTION vehicle_scope_guard()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    branch_company uuid;
    from_company uuid;
    to_company uuid;
    vehicle_company uuid;
    vehicle_branch uuid;
    revision_company uuid;
    revision_module text;
BEGIN
    IF TG_TABLE_NAME = 'vehicles_vehicle' THEN
        SELECT tenant_id INTO branch_company FROM tenants_branch WHERE id = NEW.current_branch_id;
        IF branch_company IS DISTINCT FROM NEW.tenant_id THEN
            RAISE EXCEPTION 'Vehicle Branch must belong to the same Company'
                USING ERRCODE = '23514';
        END IF;
        IF TG_OP = 'INSERT' THEN
            IF NEW.is_active IS DISTINCT FROM TRUE THEN
                RAISE EXCEPTION 'Vehicle must be created active'
                    USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END IF;
        IF NEW.tenant_id IS DISTINCT FROM OLD.tenant_id
           OR NEW.created_by_id IS DISTINCT FROM OLD.created_by_id
           OR (OLD.is_active = FALSE AND NEW.is_active IS DISTINCT FROM OLD.is_active) THEN
            RAISE EXCEPTION 'Vehicle Company, creator and deactivated state are immutable'
                USING ERRCODE = '23514';
        END IF;
        IF OLD.is_active = TRUE AND NEW.is_active = FALSE
           AND NOT EXISTS (
               SELECT 1 FROM accounts_accountsecurityevent e
               WHERE e.action = 'vehicle.deactivate'
                 AND e.company_id = NEW.tenant_id
                 AND e.branch_id = NEW.current_branch_id
                 AND e.resource_id = NEW.id
                 AND e.actor_id = NEW.updated_by_id
                 AND e.metadata->>'vehicle_id' = NEW.id::text
           ) THEN
            RAISE EXCEPTION 'Vehicle deactivation requires matching audit evidence'
                USING ERRCODE = '23514';
        END IF;
        IF NEW.current_branch_id IS DISTINCT FROM OLD.current_branch_id
           AND NOT EXISTS (
               SELECT 1 FROM vehicles_vehiclebranchmovement m
               WHERE m.tenant_id = NEW.tenant_id
                 AND m.vehicle_id = NEW.id
                 AND m.from_branch_id = OLD.current_branch_id
                 AND m.to_branch_id = NEW.current_branch_id
                 AND m.actor_id = NEW.updated_by_id
           ) THEN
            RAISE EXCEPTION 'Vehicle Branch changes require an appended movement record'
                USING ERRCODE = '23514';
        END IF;
        RETURN NEW;
    END IF;

    SELECT tenant_id, current_branch_id INTO vehicle_company, vehicle_branch
    FROM vehicles_vehicle WHERE id = NEW.vehicle_id;
    SELECT tenant_id INTO from_company FROM tenants_branch WHERE id = NEW.from_branch_id;
    SELECT tenant_id INTO to_company FROM tenants_branch WHERE id = NEW.to_branch_id;
    SELECT tenant_id, module_code INTO revision_company, revision_module
    FROM tenants_companymodulestate WHERE id = NEW.module_revision_id;
    IF vehicle_company IS DISTINCT FROM NEW.tenant_id
       OR from_company IS DISTINCT FROM NEW.tenant_id
       OR to_company IS DISTINCT FROM NEW.tenant_id
       OR vehicle_branch IS DISTINCT FROM NEW.from_branch_id
       OR NEW.from_branch_id = NEW.to_branch_id
       OR revision_company IS DISTINCT FROM NEW.tenant_id
       OR revision_module IS DISTINCT FROM 'vehicle_management' THEN
        RAISE EXCEPTION 'Vehicle movement Company, current Branch or module revision is invalid'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION vehicle_require_audit()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    ok boolean;
BEGIN
    IF TG_TABLE_NAME = 'vehicles_vehicle' AND TG_OP = 'INSERT' THEN
        SELECT EXISTS (
            SELECT 1 FROM accounts_accountsecurityevent e
            WHERE e.action = 'vehicle.create'
              AND e.company_id = NEW.tenant_id
              AND e.branch_id = NEW.current_branch_id
              AND e.resource_id = NEW.id
              AND e.actor_id = NEW.created_by_id
              AND e.metadata->>'vehicle_id' = NEW.id::text
              AND e.metadata->>'new_registration' = NEW.registration
              AND e.metadata->>'new_model' = NEW.model
        ) INTO ok;
    ELSIF TG_TABLE_NAME = 'vehicles_vehicle' THEN
        IF TG_OP = 'UPDATE'
           AND (OLD.registration IS DISTINCT FROM NEW.registration
                OR OLD.model IS DISTINCT FROM NEW.model) THEN
            SELECT EXISTS (
                SELECT 1 FROM accounts_accountsecurityevent e
                WHERE e.action = 'vehicle.update'
                  AND e.company_id = NEW.tenant_id
                  AND e.branch_id = NEW.current_branch_id
                  AND e.resource_id = NEW.id
                  AND e.actor_id = NEW.updated_by_id
                  AND e.metadata->>'vehicle_id' = NEW.id::text
                  AND e.metadata->>'old_registration' = OLD.registration
                  AND e.metadata->>'new_registration' = NEW.registration
                  AND e.metadata->>'old_model' = OLD.model
                  AND e.metadata->>'new_model' = NEW.model
            ) INTO ok;
        ELSE
            RETURN NULL;
        END IF;
    ELSIF TG_TABLE_NAME = 'vehicles_vehiclebranchmovement' THEN
        SELECT EXISTS (
            SELECT 1 FROM accounts_accountsecurityevent e
            WHERE e.action = 'vehicle.branch.move'
              AND e.company_id = NEW.tenant_id
              AND e.branch_id = NEW.to_branch_id
              AND e.resource_id = NEW.vehicle_id
              AND e.actor_id = NEW.actor_id
              AND e.metadata->>'vehicle_id' = NEW.vehicle_id::text
              AND e.metadata->>'from_branch_id' = NEW.from_branch_id::text
              AND e.metadata->>'to_branch_id' = NEW.to_branch_id::text
        ) INTO ok;
    ELSE
        RETURN NULL;
    END IF;
    IF NOT COALESCE(ok, FALSE) THEN
        RAISE EXCEPTION 'Vehicle mutations require matching immutable audit evidence'
            USING ERRCODE = '23514';
    END IF;
    RETURN NULL;
END;
$$;
"""


REVERSE_SQL = r"""
CREATE OR REPLACE FUNCTION vehicle_scope_guard()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    branch_company uuid;
    from_company uuid;
    to_company uuid;
    vehicle_company uuid;
    vehicle_branch uuid;
    revision_company uuid;
    revision_module text;
BEGIN
    IF TG_TABLE_NAME = 'vehicles_vehicle' THEN
        SELECT tenant_id INTO branch_company FROM tenants_branch WHERE id = NEW.current_branch_id;
        IF branch_company IS DISTINCT FROM NEW.tenant_id THEN
            RAISE EXCEPTION 'Vehicle Branch must belong to the same Company'
                USING ERRCODE = '23514';
        END IF;
        IF TG_OP = 'INSERT' THEN
            IF NEW.is_active IS DISTINCT FROM TRUE THEN
                RAISE EXCEPTION 'Vehicle must be created active'
                    USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END IF;
        IF NEW.tenant_id IS DISTINCT FROM OLD.tenant_id
           OR NEW.created_by_id IS DISTINCT FROM OLD.created_by_id
           OR NEW.is_active IS DISTINCT FROM OLD.is_active THEN
            RAISE EXCEPTION 'Vehicle Company, creator and active state are immutable in this phase'
                USING ERRCODE = '23514';
        END IF;
        IF NEW.current_branch_id IS DISTINCT FROM OLD.current_branch_id
           AND NOT EXISTS (
               SELECT 1 FROM vehicles_vehiclebranchmovement m
               WHERE m.tenant_id = NEW.tenant_id
                 AND m.vehicle_id = NEW.id
                 AND m.from_branch_id = OLD.current_branch_id
                 AND m.to_branch_id = NEW.current_branch_id
                 AND m.actor_id = NEW.updated_by_id
           ) THEN
            RAISE EXCEPTION 'Vehicle Branch changes require an appended movement record'
                USING ERRCODE = '23514';
        END IF;
        RETURN NEW;
    END IF;

    SELECT tenant_id, current_branch_id INTO vehicle_company, vehicle_branch
    FROM vehicles_vehicle WHERE id = NEW.vehicle_id;
    SELECT tenant_id INTO from_company FROM tenants_branch WHERE id = NEW.from_branch_id;
    SELECT tenant_id INTO to_company FROM tenants_branch WHERE id = NEW.to_branch_id;
    SELECT tenant_id, module_code INTO revision_company, revision_module
    FROM tenants_companymodulestate WHERE id = NEW.module_revision_id;
    IF vehicle_company IS DISTINCT FROM NEW.tenant_id
       OR from_company IS DISTINCT FROM NEW.tenant_id
       OR to_company IS DISTINCT FROM NEW.tenant_id
       OR vehicle_branch IS DISTINCT FROM NEW.from_branch_id
       OR NEW.from_branch_id = NEW.to_branch_id
       OR revision_company IS DISTINCT FROM NEW.tenant_id
       OR revision_module IS DISTINCT FROM 'vehicle_management' THEN
        RAISE EXCEPTION 'Vehicle movement Company, current Branch or module revision is invalid'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION vehicle_require_audit()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    ok boolean;
BEGIN
    IF TG_TABLE_NAME = 'vehicles_vehicle' AND TG_OP = 'INSERT' THEN
        SELECT EXISTS (
            SELECT 1 FROM accounts_accountsecurityevent e
            WHERE e.action = 'vehicle.create'
              AND e.company_id = NEW.tenant_id
              AND e.branch_id = NEW.current_branch_id
              AND e.resource_id = NEW.id
              AND e.actor_id = NEW.created_by_id
              AND e.metadata->>'vehicle_id' = NEW.id::text
              AND e.metadata->>'new_registration' = NEW.registration
              AND e.metadata->>'new_model' = NEW.model
        ) INTO ok;
    ELSIF TG_TABLE_NAME = 'vehicles_vehicle' THEN
        IF TG_OP = 'UPDATE'
           AND (OLD.registration IS DISTINCT FROM NEW.registration
                OR OLD.model IS DISTINCT FROM NEW.model) THEN
            SELECT EXISTS (
                SELECT 1 FROM accounts_accountsecurityevent e
                WHERE e.action = 'vehicle.update'
                  AND e.company_id = NEW.tenant_id
                  AND e.branch_id = NEW.current_branch_id
                  AND e.resource_id = NEW.id
                  AND e.actor_id = NEW.updated_by_id
                  AND e.metadata->>'vehicle_id' = NEW.id::text
                  AND e.metadata->>'old_registration' = OLD.registration
                  AND e.metadata->>'new_registration' = NEW.registration
                  AND e.metadata->>'old_model' = OLD.model
                  AND e.metadata->>'new_model' = NEW.model
            ) INTO ok;
        ELSE
            RETURN NULL;
        END IF;
    ELSIF TG_TABLE_NAME = 'vehicles_vehiclebranchmovement' THEN
        SELECT EXISTS (
            SELECT 1 FROM accounts_accountsecurityevent e
            WHERE e.action = 'vehicle.branch.move'
              AND e.company_id = NEW.tenant_id
              AND e.branch_id = NEW.to_branch_id
              AND e.resource_id = NEW.vehicle_id
              AND e.actor_id = NEW.actor_id
              AND e.metadata->>'vehicle_id' = NEW.vehicle_id::text
              AND e.metadata->>'from_branch_id' = NEW.from_branch_id::text
              AND e.metadata->>'to_branch_id' = NEW.to_branch_id::text
        ) INTO ok;
    ELSE
        RETURN NULL;
    END IF;
    IF NOT COALESCE(ok, FALSE) THEN
        RAISE EXCEPTION 'Vehicle mutations require matching immutable audit evidence'
            USING ERRCODE = '23514';
    END IF;
    RETURN NULL;
END;
$$;
"""


class Migration(migrations.Migration):

    dependencies = [
        ("vehicles", "0018_remove_vehicleinvestorresponsibility_vehicle_inv_resp_state_ck_and_more"),
    ]

    operations = [
        migrations.RunSQL(FORWARD_SQL, REVERSE_SQL),
    ]
