from decimal import Decimal

from django.test import TransactionTestCase
from rest_framework.test import APIClient

from apps.accounts.models import CompanyRoleGrant
from apps.accounts.tests.test_users import make_user
from apps.inventory.models import InventoryProduct, StockMovement
from apps.tenants.models import Branch, BranchAssignment, Tenant


class InventoryApiTests(TransactionTestCase):
    def setUp(self):
        self.company = Tenant.objects.create(name="Inv Co", slug="inv-co")
        self.other_company = Tenant.objects.create(name="Other Inv Co", slug="other-inv-co")
        self.branch = Branch.objects.create(tenant=self.company, name="Central")
        self.other_branch = Branch.objects.create(tenant=self.company, name="West")
        self.foreign_branch = Branch.objects.create(
            tenant=self.other_company, name="Foreign"
        )

        self.company_accountant = make_user(
            "inv-company-accountant", role="accountant", tenant=self.company
        )
        self.branch_accountant = make_user(
            "inv-branch-accountant", tenant=self.company
        )
        membership = self.branch_accountant.tenant_memberships.get(tenant=self.company)
        CompanyRoleGrant.objects.create(
            membership=membership,
            role=CompanyRoleGrant.Role.ACCOUNTANT,
            branch=self.branch,
            assigned_by=self.branch_accountant,
        )
        BranchAssignment.objects.create(
            membership=membership,
            branch=self.branch,
            assigned_by=self.branch_accountant,
        )
        self.foreign_user = make_user(
            "inv-foreign-accountant", role="accountant", tenant=self.other_company
        )

        self.client = APIClient()
        self.client.force_authenticate(user=self.company_accountant)
        self.products_url = "/api/v1/inventory/products/"
        self.movements_url = "/api/v1/inventory/movements/"

    def test_create_product_with_zero_and_positive_opening_stock(self):
        r1 = self.client.post(
            self.products_url,
            {
                "company_id": str(self.company.pk),
                "branch_id": str(self.branch.pk),
                "name": "Oil Filter",
                "sku": "OF-001",
                "unit": "pcs",
                "purchase_price": "150.00",
                "retail_price": "250.00",
                "default_fitting_charge": "0.00",
                "opening_stock": "0.00",
            },
            format="json",
        )
        self.assertEqual(r1.status_code, 201, r1.content)
        self.assertEqual(r1.data["margin"], "100.00")
        self.assertEqual(r1.data["stock_qty"], "0.00")
        self.assertEqual(
            StockMovement.objects.filter(product_id=r1.data["id"]).count(), 0
        )

        r2 = self.client.post(
            self.products_url,
            {
                "company_id": str(self.company.pk),
                "branch_id": str(self.branch.pk),
                "name": "Power Steering Pump",
                "sku": "PS-100",
                "unit": "pcs",
                "purchase_price": "4000.00",
                "retail_price": "5500.00",
                "default_fitting_charge": "750.00",
                "opening_stock": "5.00",
                "reference": "OPEN-01",
            },
            format="json",
        )
        self.assertEqual(r2.status_code, 201, r2.content)
        self.assertEqual(r2.data["default_fitting_charge"], "750.00")
        self.assertEqual(r2.data["stock_qty"], "5.00")
        mv = StockMovement.objects.get(product_id=r2.data["id"])
        self.assertEqual(mv.movement_type, StockMovement.MovementType.OPENING)
        self.assertEqual(mv.quantity, Decimal("5.00"))
        self.assertEqual(mv.balance_after, Decimal("5.00"))

    def test_reject_negative_values_and_blank_name(self):
        for field, value in [
            ("purchase_price", "-1.00"),
            ("retail_price", "-0.01"),
            ("default_fitting_charge", "-10.00"),
            ("opening_stock", "-1.00"),
            ("name", "   "),
        ]:
            payload = {
                "company_id": str(self.company.pk),
                "branch_id": str(self.branch.pk),
                "name": "Valid Part",
                "purchase_price": "10.00",
                "retail_price": "20.00",
            }
            payload[field] = value
            res = self.client.post(self.products_url, payload, format="json")
            self.assertEqual(res.status_code, 400, f"Expected 400 for {field}: {res.content}")

    def test_sku_auto_generation_and_custom_uniqueness(self):
        base = {
            "company_id": str(self.company.pk),
            "branch_id": str(self.branch.pk),
            "purchase_price": "10.00",
            "retail_price": "15.00",
        }
        r1 = self.client.post(
            self.products_url, {**base, "name": "Blank A", "sku": ""}, format="json"
        )
        r2 = self.client.post(
            self.products_url, {**base, "name": "Blank B"}, format="json"
        )
        self.assertEqual(r1.status_code, 201)
        self.assertEqual(r2.status_code, 201)
        self.assertEqual(r1.data["sku"], "INV-0001")
        self.assertEqual(r2.data["sku"], "INV-0002")

        r3 = self.client.post(
            self.products_url, {**base, "name": "SKU A", "sku": "UNQ-1"}, format="json"
        )
        r4 = self.client.post(
            self.products_url, {**base, "name": "SKU B", "sku": "UNQ-1"}, format="json"
        )
        self.assertEqual(r3.status_code, 201)
        self.assertEqual(r3.data["sku"], "UNQ-1")
        self.assertEqual(r4.status_code, 400)

        # Skips past higher existing INV-xxxx SKU
        r5 = self.client.post(
            self.products_url, {**base, "name": "SKU 5", "sku": "INV-0005"}, format="json"
        )
        r6 = self.client.post(
            self.products_url, {**base, "name": "Blank C"}, format="json"
        )
        self.assertEqual(r5.status_code, 201)
        self.assertEqual(r6.status_code, 201)
        self.assertEqual(r6.data["sku"], "INV-0006")

    def test_unit_defaults_and_choices_validation(self):
        base = {
            "company_id": str(self.company.pk),
            "branch_id": str(self.branch.pk),
            "name": "Engine Oil",
            "purchase_price": "400.00",
            "retail_price": "550.00",
        }
        default_res = self.client.post(self.products_url, base, format="json")
        self.assertEqual(default_res.status_code, 201)
        self.assertEqual(default_res.data["unit"], "pcs")

        valid_res = self.client.post(
            self.products_url, {**base, "name": "Coolant", "unit": "ltr"}, format="json"
        )
        self.assertEqual(valid_res.status_code, 201)
        self.assertEqual(valid_res.data["unit"], "ltr")

        bad_res = self.client.post(
            self.products_url, {**base, "name": "Bad Unit", "unit": "gallons"}, format="json"
        )
        self.assertEqual(bad_res.status_code, 400)

    def test_patch_updates_and_rejects_stock_qty(self):
        created = self.client.post(
            self.products_url,
            {
                "company_id": str(self.company.pk),
                "branch_id": str(self.branch.pk),
                "name": "Brake Pad",
                "purchase_price": "500.00",
                "retail_price": "800.00",
            },
            format="json",
        ).data
        detail_url = f"{self.products_url}{created['id']}/?company_id={self.company.pk}"

        tamper = self.client.patch(detail_url, {"stock_qty": "99.00"}, format="json")
        self.assertEqual(tamper.status_code, 400)

        ok = self.client.patch(
            detail_url,
            {
                "purchase_price": "550.00",
                "retail_price": "900.00",
                "default_fitting_charge": "200.00",
                "is_active": False,
            },
            format="json",
        )
        self.assertEqual(ok.status_code, 200, ok.content)
        self.assertEqual(ok.data["purchase_price"], "550.00")
        self.assertEqual(ok.data["retail_price"], "900.00")
        self.assertEqual(ok.data["default_fitting_charge"], "200.00")
        self.assertEqual(ok.data["margin"], "350.00")
        self.assertFalse(ok.data["is_active"])

    def test_stock_in_and_filters_and_pagination(self):
        p1 = self.client.post(
            self.products_url,
            {
                "company_id": str(self.company.pk),
                "branch_id": str(self.branch.pk),
                "name": "Spark Plug",
                "sku": "SP-1",
                "purchase_price": "100.00",
                "retail_price": "180.00",
                "opening_stock": "2.00",
            },
            format="json",
        ).data
        p2 = self.client.post(
            self.products_url,
            {
                "company_id": str(self.company.pk),
                "branch_id": str(self.branch.pk),
                "name": "Air Filter",
                "sku": "AF-1",
                "purchase_price": "200.00",
                "retail_price": "300.00",
                "opening_stock": "10.00",
            },
            format="json",
        ).data

        stock_in_res = self.client.post(
            f"{self.products_url}{p1['id']}/stock-in/",
            {
                "company_id": str(self.company.pk),
                "quantity": "3.00",
                "purchase_price": "110.00",
                "reference": "PO-101",
            },
            format="json",
        )
        self.assertEqual(stock_in_res.status_code, 201, stock_in_res.content)
        self.assertEqual(stock_in_res.data["product"]["stock_qty"], "5.00")
        self.assertEqual(stock_in_res.data["product"]["purchase_price"], "100.00")
        self.assertEqual(stock_in_res.data["movement"]["unit_purchase_price"], "110.00")
        self.assertEqual(stock_in_res.data["movement"]["movement_type"], "PURCHASE_IN")
        self.assertEqual(stock_in_res.data["movement"]["balance_after"], "5.00")

        search_res = self.client.get(
            f"{self.products_url}?company_id={self.company.pk}&search=Spark"
        )
        self.assertEqual(search_res.status_code, 200)
        self.assertEqual(search_res.data["count"], 1)
        self.assertEqual(search_res.data["results"][0]["id"], p1["id"])

        low_res = self.client.get(
            f"{self.products_url}?company_id={self.company.pk}&low_stock_lte=5.00"
        )
        self.assertEqual(low_res.status_code, 200)
        self.assertEqual(low_res.data["count"], 1)

        mv_res = self.client.get(
            f"{self.movements_url}?company_id={self.company.pk}&product_id={p1['id']}&movement_type=PURCHASE_IN"
        )
        self.assertEqual(mv_res.status_code, 200)
        self.assertEqual(mv_res.data["count"], 1)
        self.assertEqual(mv_res.data["results"][0]["reference"], "PO-101")

    def test_cross_company_and_cross_branch_isolation(self):
        west_prod = InventoryProduct.objects.create(
            company=self.company,
            branch=self.other_branch,
            name="West Part",
            purchase_price=Decimal("10.00"),
            retail_price=Decimal("20.00"),
            stock_qty=Decimal("5.00"),
        )
        foreign_prod = InventoryProduct.objects.create(
            company=self.other_company,
            branch=self.foreign_branch,
            name="Foreign Part",
            purchase_price=Decimal("10.00"),
            retail_price=Decimal("20.00"),
            stock_qty=Decimal("5.00"),
        )

        # Branch accountant restricted to self.branch cannot see or mutate other_branch
        self.client.force_authenticate(user=self.branch_accountant)
        list_res = self.client.get(f"{self.products_url}?company_id={self.company.pk}")
        self.assertEqual(list_res.status_code, 200)
        self.assertEqual(list_res.data["count"], 0)

        get_west = self.client.get(
            f"{self.products_url}{west_prod.pk}/?company_id={self.company.pk}"
        )
        self.assertIn(get_west.status_code, (403, 404))

        patch_west = self.client.patch(
            f"{self.products_url}{west_prod.pk}/?company_id={self.company.pk}",
            {"name": "Hack"},
            format="json",
        )
        self.assertIn(patch_west.status_code, (403, 404))

        stockin_west = self.client.post(
            f"{self.products_url}{west_prod.pk}/stock-in/",
            {"company_id": str(self.company.pk), "quantity": "1.00"},
            format="json",
        )
        self.assertIn(stockin_west.status_code, (403, 404))

        # Foreign user cannot access self.company
        self.client.force_authenticate(user=self.foreign_user)
        foreign_list = self.client.get(f"{self.products_url}?company_id={self.company.pk}")
        self.assertIn(foreign_list.status_code, (403, 404))
        foreign_detail = self.client.get(
            f"{self.products_url}{west_prod.pk}/?company_id={self.company.pk}"
        )
        self.assertIn(foreign_detail.status_code, (403, 404))
        self.assertEqual(foreign_prod.stock_qty, Decimal("5.00"))

    def test_patch_purchase_price_keeps_oldest_fifo_batch_and_inactive_branch_read_filter(self):
        created = self.client.post(
            self.products_url,
            {
                "company_id": str(self.company.pk),
                "branch_id": str(self.branch.pk),
                "name": "Clutch Cable",
                "purchase_price": "100.00",
                "retail_price": "180.00",
                "opening_stock": "2.00",
            },
            format="json",
        )
        self.assertEqual(created.status_code, 201, created.content)
        prod_id = created.data["id"]

        stock_in = self.client.post(
            f"{self.products_url}{prod_id}/stock-in/",
            {
                "company_id": str(self.company.pk),
                "quantity": "3.00",
                "purchase_price": "120.00",
                "reference": "PO-FIFO-1",
            },
            format="json",
        )
        self.assertEqual(stock_in.status_code, 201, stock_in.content)

        # Updating product while active StockBatch exists must preserve oldest active FIFO batch cost
        patched = self.client.patch(
            f"{self.products_url}{prod_id}/?company_id={self.company.pk}",
            {"purchase_price": "550.00", "retail_price": "220.00"},
            format="json",
        )
        self.assertEqual(patched.status_code, 200, patched.content)
        self.assertEqual(patched.data["purchase_price"], "100.00")
        self.assertEqual(patched.data["retail_price"], "220.00")

        # Historical product and movement lists remain filterable by an inactive branch on READs
        hist_prod = self.client.post(
            self.products_url,
            {
                "company_id": str(self.company.pk),
                "branch_id": str(self.other_branch.pk),
                "name": "Legacy Gasket",
                "purchase_price": "50.00",
                "retail_price": "90.00",
                "opening_stock": "1.00",
            },
            format="json",
        )
        self.assertEqual(hist_prod.status_code, 201, hist_prod.content)
        self.other_branch.is_active = False
        self.other_branch.save(update_fields=["is_active"])

        prod_list = self.client.get(
            f"{self.products_url}?company_id={self.company.pk}&branch_id={self.other_branch.pk}"
        )
        self.assertEqual(prod_list.status_code, 200, prod_list.content)
        self.assertEqual(prod_list.data["count"], 1)
        self.assertEqual(prod_list.data["results"][0]["id"], hist_prod.data["id"])

        mv_list = self.client.get(
            f"{self.movements_url}?company_id={self.company.pk}&branch_id={self.other_branch.pk}"
        )
        self.assertEqual(mv_list.status_code, 200, mv_list.content)
        self.assertEqual(mv_list.data["count"], 1)

        # Write endpoints still block inactive branches with 404
        write_blocked = self.client.post(
            self.products_url,
            {
                "company_id": str(self.company.pk),
                "branch_id": str(self.other_branch.pk),
                "name": "Blocked Part",
                "purchase_price": "10.00",
                "retail_price": "20.00",
            },
            format="json",
        )
        self.assertEqual(write_blocked.status_code, 404)
