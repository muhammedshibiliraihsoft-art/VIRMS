"""Add nullable default_supplier FK to InventoryProduct."""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("inventory", "0007_suppliers_and_credit_ledger"),
    ]

    operations = [
        migrations.AddField(
            model_name="inventoryproduct",
            name="default_supplier",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="default_products",
                to="inventory.supplier",
            ),
        ),
    ]
