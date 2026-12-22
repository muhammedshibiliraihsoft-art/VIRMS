"""Backfill EXTERNAL_CUSTOMER GarageJob rows for orphan vehicles registered via Quick Entry."""

from django.db import migrations


def backfill_orphan_customer_vehicles(apps, schema_editor):
    alias = schema_editor.connection.alias
    Vehicle = apps.get_model("vehicles", "Vehicle")
    VehiclePurchase = apps.get_model("vehicles", "VehiclePurchase")
    GarageJob = apps.get_model("garage", "GarageJob")
    CompanyModuleState = apps.get_model("tenants", "CompanyModuleState")

    purchased_vehicle_ids = VehiclePurchase.objects.using(alias).values_list("vehicle_id", flat=True)
    jobbed_vehicle_ids = GarageJob.objects.using(alias).values_list("vehicle_id", flat=True)

    orphans = (
        Vehicle.objects.using(alias)
        .filter(is_active=True, confirmed_sale__isnull=True, created_by__isnull=False)
        .exclude(pk__in=purchased_vehicle_ids)
        .exclude(pk__in=jobbed_vehicle_ids)
        .order_by("created_at", "id")
    )

    garage_rev_by_tenant = {}
    for vehicle in orphans:
        if vehicle.tenant_id not in garage_rev_by_tenant:
            garage_rev_by_tenant[vehicle.tenant_id] = (
                CompanyModuleState.objects.using(alias)
                .filter(tenant_id=vehicle.tenant_id, module_code="garage", state="enabled")
                .order_by("-version", "-id")
                .first()
            )
        garage_rev = garage_rev_by_tenant[vehicle.tenant_id]
        if garage_rev is None:
            continue
        GarageJob.objects.using(alias).create(
            tenant_id=vehicle.tenant_id,
            branch_id=vehicle.current_branch_id,
            vehicle_id=vehicle.pk,
            context="EXTERNAL_CUSTOMER",
            contact_name="Customer",
            contact_phone="",
            status="OPEN",
            status_version=0,
            created_by_id=vehicle.created_by_id,
            module_revision_id=garage_rev.pk,
        )


class Migration(migrations.Migration):
    dependencies = [
        ("garage", "0048_salary_credit_application_integrity"),
        ("vehicles", "0031_vehicle_expected_selling_price"),
    ]

    operations = [
        migrations.RunPython(backfill_orphan_customer_vehicles, migrations.RunPython.noop),
    ]
