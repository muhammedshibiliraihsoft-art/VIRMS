from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

from django.db import close_old_connections
from django.test import TransactionTestCase
from rest_framework.exceptions import ValidationError

from apps.accounts.tests.test_users import make_user
from apps.inventory.models import InventoryProduct, StockMovement
from apps.inventory.services import consume_stock_for_expense
from apps.tenants.models import Branch, Tenant


class InventoryConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.company = Tenant.objects.create(name="Conc Co", slug="conc-inv-co")
        self.branch = Branch.objects.create(tenant=self.company, name="Main")
        self.actor = make_user("conc-inv-user", role="accountant", tenant=self.company)
        self.product = InventoryProduct.objects.create(
            company=self.company,
            branch=self.branch,
            name="Limited Clutch",
            sku="CL-1",
            purchase_price=Decimal("1000.00"),
            retail_price=Decimal("1500.00"),
            stock_qty=Decimal("1.00"),
        )

    def test_concurrent_consumption_prevents_overselling(self):
        def worker():
            close_old_connections()
            try:
                consume_stock_for_expense(
                    self.actor,
                    self.product.pk,
                    self.company,
                    self.branch,
                    quantity=Decimal("1.00"),
                    price_type="PURCHASE",
                    fitting_charge=Decimal("0.00"),
                    movement_type=StockMovement.MovementType.VEHICLE_OUT,
                    reference="CONC-TEST",
                )
                return "ok"
            except ValidationError:
                return "rejected"
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(worker)
            f2 = pool.submit(worker)
            results = sorted([f1.result(), f2.result()])

        self.assertEqual(results, ["ok", "rejected"])
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock_qty, Decimal("0.00"))
        self.assertEqual(
            StockMovement.objects.filter(
                product=self.product,
                movement_type=StockMovement.MovementType.VEHICLE_OUT,
            ).count(),
            1,
        )
