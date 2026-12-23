"""Allow DELETE method in InventoryIdempotencyRecord constraint."""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("inventory", "0008_inventoryproduct_default_supplier"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="inventoryidempotencyrecord",
            name="inventory_idem_method_ck",
        ),
        migrations.AddConstraint(
            model_name="inventoryidempotencyrecord",
            constraint=models.CheckConstraint(
                condition=models.Q(("method__in", ("POST", "PATCH", "DELETE"))),
                name="inventory_idem_method_ck",
            ),
        ),
    ]
