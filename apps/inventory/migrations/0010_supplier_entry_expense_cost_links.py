"""Link SupplierLedgerEntry optionally to VehicleExpense or GarageCustomerCost."""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("garage", "0028_customer_charge_cost_reference"),
        ("inventory", "0009_allow_delete_idempotency"),
        ("vehicles", "0010_vehiclepurchase_investor_share_agreement_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="supplierledgerentry",
            name="vehicle_expense",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="supplier_entries",
                to="vehicles.vehicleexpense",
            ),
        ),
        migrations.AddField(
            model_name="supplierledgerentry",
            name="garage_cost",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="supplier_entries",
                to="garage.garagecustomercost",
            ),
        ),
        migrations.AddConstraint(
            model_name="supplierledgerentry",
            constraint=models.CheckConstraint(
                condition=~(
                    (models.Q(("stock_movement__isnull", False)) & models.Q(("vehicle_expense__isnull", False)))
                    | (models.Q(("stock_movement__isnull", False)) & models.Q(("garage_cost__isnull", False)))
                    | (models.Q(("vehicle_expense__isnull", False)) & models.Q(("garage_cost__isnull", False)))
                ),
                name="supplier_entry_single_source_ck",
            ),
        ),
    ]
