from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import CompanyRoleGrant
from apps.accounts.audit import record_event
from apps.accounts.tests.test_users import make_user
from apps.tenants.models import Branch, BranchAssignment, CompanyModuleState, Tenant
from apps.vehicles.models import Vehicle, VehicleBranchMovement


class VehicleApiTests(TestCase):
    def setUp(self):
        self.company = Tenant.objects.create(name="North", slug="p5-vehicle-north")
        self.other_company = Tenant.objects.create(name="South", slug="p5-vehicle-south")
        self.branch_a = Branch.objects.create(tenant=self.company, name="Central")
        self.branch_b = Branch.objects.create(tenant=self.company, name="West")
        self.other_branch = Branch.objects.create(tenant=self.other_company, name="Other")
        self.company_accountant = make_user(
            "p5-vehicle-company-accountant", role="accountant", tenant=self.company
        )
        self.branch_accountant = make_user("p5-vehicle-branch-accountant", tenant=self.company)
        self.owner = make_user("p5-vehicle-owner", role="owner", tenant=self.company)
        membership = self.branch_accountant.tenant_memberships.get(tenant=self.company)
        CompanyRoleGrant.objects.create(
            membership=membership,
            role=CompanyRoleGrant.Role.ACCOUNTANT,
            branch=self.branch_a,
            assigned_by=self.branch_accountant,
        )
        BranchAssignment.objects.create(
            membership=membership,
            branch=self.branch_a,
            assigned_by=self.branch_accountant,
        )
        CompanyModuleState.objects.create(
            tenant=self.company,
            module_code="vehicle_management",
            state=CompanyModuleState.State.ENABLED,
            version=1,
            effective_from=timezone.now(),
            changed_by=self.company_accountant,
        )
        self.client = APIClient()

    def path(self, suffix):
        return f"/api/v1/tenants/{self.company.pk}/vehicle-management/{suffix}"

    def post(self, suffix, data, key, user=None):
        self.client.force_authenticate(user=user or self.company_accountant)
        return self.client.post(
            self.path(suffix), data, format="json", HTTP_IDEMPOTENCY_KEY=key
        )

    def create_vehicle_record(self, company, branch, registration, model, actor):
        vehicle = Vehicle.objects.create(
            tenant=company,
            current_branch=branch,
            registration=registration,
            model=model,
            created_by=actor,
            updated_by=actor,
        )
        record_event(
            action="vehicle.create",
            actor=actor,
            subject=actor,
            company=company,
            branch=branch,
            resource=vehicle,
            metadata={
                "vehicle_id": str(vehicle.pk),
                "new_registration": vehicle.registration,
                "new_model": vehicle.model,
                "branch_id": str(branch.pk),
            },
        )
        return vehicle

    def test_vehicle_identity_normalizes_registration_and_is_idempotent(self):
        body = {
            "registration": " kl 11 ab 4821 ",
            "model": "Jeep Wrangler",
            "branch_id": str(self.branch_a.pk),
        }
        first = self.post("vehicles/", body, "vehicle-create", self.branch_accountant)
        retry = self.post("vehicles/", body, "vehicle-create", self.branch_accountant)
        self.assertEqual(first.status_code, 201, first.content)
        self.assertEqual(retry.status_code, 201, retry.content)
        self.assertEqual(first.data["id"], retry.data["id"])
        vehicle = Vehicle.objects.get(pk=first.data["id"])
        self.assertEqual(vehicle.registration, "kl 11 ab 4821")
        self.assertEqual(vehicle.normalized_registration, "KL11AB4821")

    def test_active_registration_is_unique_per_company_only(self):
        self.create_vehicle_record(
            self.company,
            self.branch_a,
            "KL 11 AB 4821",
            "Jeep Wrangler",
            self.company_accountant,
        )
        duplicate = self.post(
            "vehicles/",
            {
                "registration": "kl11ab4821",
                "model": "Other model",
                "branch_id": str(self.branch_a.pk),
            },
            "vehicle-duplicate",
            self.company_accountant,
        )
        self.assertEqual(duplicate.status_code, 409, duplicate.content)
        other = self.create_vehicle_record(
            self.other_company,
            self.other_branch,
            "KL11AB4821",
            "Other company vehicle",
            self.company_accountant,
        )
        self.assertIsNotNone(other.pk)

    def test_branch_accountant_cannot_create_for_other_branch_or_move_vehicle(self):
        wrong_branch = self.post(
            "vehicles/",
            {
                "registration": "KL11AB9999",
                "model": "Jeep",
                "branch_id": str(self.branch_b.pk),
            },
            "vehicle-cross-branch",
            self.branch_accountant,
        )
        self.assertIn(wrong_branch.status_code, (403, 404), wrong_branch.content)
        vehicle = self.create_vehicle_record(
            self.company,
            self.branch_a,
            "KL11AB9000",
            "Jeep",
            self.company_accountant,
        )
        move = self.post(
            f"vehicles/{vehicle.pk}/branch-movements/",
            {"to_branch_id": str(self.branch_b.pk), "reason": "Transfer"},
            "vehicle-move-denied",
            self.branch_accountant,
        )
        self.assertEqual(move.status_code, 403, move.content)
        self.assertEqual(vehicle.branch_movements.count(), 0)

    def test_company_accountant_move_appends_history_and_keeps_vehicle_uuid(self):
        vehicle = self.create_vehicle_record(
            self.company,
            self.branch_a,
            "KL11AB9001",
            "Jeep",
            self.company_accountant,
        )
        response = self.post(
            f"vehicles/{vehicle.pk}/branch-movements/",
            {"to_branch_id": str(self.branch_b.pk), "reason": "Operational move"},
            "vehicle-move",
        )
        self.assertEqual(response.status_code, 201, response.content)
        vehicle.refresh_from_db()
        self.assertEqual(str(vehicle.pk), response.data["vehicle_id"])
        self.assertEqual(vehicle.current_branch_id, self.branch_b.pk)
        movement = VehicleBranchMovement.objects.get(vehicle=vehicle)
        self.assertEqual(movement.from_branch_id, self.branch_a.pk)
        self.assertEqual(movement.to_branch_id, self.branch_b.pk)

    def test_owner_cannot_mutate_and_wrong_company_id_is_hidden(self):
        denied = self.post(
            "vehicles/",
            {
                "registration": "KL11AB9002",
                "model": "Jeep",
                "branch_id": str(self.branch_a.pk),
            },
            "vehicle-owner-denied",
            self.owner,
        )
        self.assertEqual(denied.status_code, 403, denied.content)
        self.client.force_authenticate(user=self.company_accountant)
        wrong_company = self.client.get(
            f"/api/v1/tenants/{self.other_company.pk}/vehicle-management/vehicles/"
        )
        self.assertIn(wrong_company.status_code, (403, 404), wrong_company.content)

    def test_database_rejects_deactivation_and_registration_normalization_drift(self):
        vehicle = self.create_vehicle_record(
            self.company,
            self.branch_a,
            "KL 11 AB 9100",
            "Jeep",
            self.company_accountant,
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Vehicle.objects.filter(pk=vehicle.pk).update(is_active=False)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Vehicle.objects.filter(pk=vehicle.pk).update(registration="KL 11 AB 9101")
        vehicle.refresh_from_db()
        self.assertTrue(vehicle.is_active)
        self.assertEqual(vehicle.registration, "KL 11 AB 9100")
        self.assertEqual(vehicle.normalized_registration, "KL11AB9100")

    def test_is_sold_filter_separates_sold_and_unsold_vehicles(self):
        CompanyModuleState.objects.create(
            tenant=self.company,
            module_code="accounting",
            state=CompanyModuleState.State.ENABLED,
            version=1,
            effective_from=timezone.now(),
            changed_by=self.company_accountant,
        )
        unsold = self.create_vehicle_record(
            self.company, self.branch_a, "KL 11 UN 1001", "Swift", self.company_accountant,
        )
        sold = self.create_vehicle_record(
            self.company, self.branch_a, "KL 11 SD 1002", "Creta", self.company_accountant,
        )
        purchase_resp = self.post(
            "purchases/",
            {
                "vehicle_id": str(sold.pk),
                "branch_id": str(self.branch_a.pk),
                "purchase_cost": "100000.00",
                "seller_name": "Seller",
                "initial_payment_amount": "0.00",
            },
            "is-sold-purchase",
        )
        self.assertEqual(purchase_resp.status_code, 201, purchase_resp.content)
        sale_resp = self.post(
            "sales/",
            {
                "vehicle_id": str(sold.pk),
                "branch_id": str(self.branch_a.pk),
                "sale_price": "120000.00",
                "buyer_name": "Buyer",
                "buyer_phone": "9999999999",
            },
            "is-sold-sale",
        )
        self.assertEqual(sale_resp.status_code, 201, sale_resp.content)

        self.client.force_authenticate(user=self.company_accountant)
        unsold_resp = self.client.get(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/vehicles/?is_sold=false"
        )
        self.assertEqual(unsold_resp.status_code, 200, unsold_resp.content)
        unsold_ids = {row["id"] for row in unsold_resp.data["results"]}
        self.assertIn(str(unsold.pk), unsold_ids)
        self.assertNotIn(str(sold.pk), unsold_ids)

        sold_resp = self.client.get(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/vehicles/?is_sold=true"
        )
        self.assertEqual(sold_resp.status_code, 200, sold_resp.content)
        sold_ids = {row["id"] for row in sold_resp.data["results"]}
        self.assertIn(str(sold.pk), sold_ids)
        self.assertNotIn(str(unsold.pk), sold_ids)

        invalid_resp = self.client.get(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/vehicles/?is_sold=maybe"
        )
        self.assertEqual(invalid_resp.status_code, 400)

    def test_vehicle_expense_batch_creates_mixed_manual_and_inventory_atomically(self):
        from decimal import Decimal
        from apps.inventory.models import InventoryProduct, StockBatch
        from apps.vehicles.models import VehicleExpense

        CompanyModuleState.objects.create(
            tenant=self.company,
            module_code="accounting",
            state=CompanyModuleState.State.ENABLED,
            version=1,
            effective_from=timezone.now(),
            changed_by=self.company_accountant,
        )
        vehicle = self.create_vehicle_record(
            self.company, self.branch_a, "KL 11 BATCH 1", "Swift", self.branch_accountant
        )
        purchase = self.post(
            "purchases/",
            {
                "vehicle_id": str(vehicle.pk),
                "branch_id": str(self.branch_a.pk),
                "purchase_cost": "100000.00",
                "seller_name": "Batch Seller",
                "running_capital_amount": "100000.00",
            },
            "batch-purchase-1",
            self.branch_accountant,
        )
        self.assertEqual(purchase.status_code, 201, purchase.content)
        product = InventoryProduct.objects.create(
            company=self.company,
            branch=self.branch_a,
            name="Engine Oil 4L",
            unit="ltr",
            purchase_price=Decimal("800.00"),
            retail_price=Decimal("1000.00"),
            stock_qty=Decimal("2.00"),
        )
        batch = StockBatch.objects.create(
            company=self.company,
            branch=self.branch_a,
            product=product,
            initial_qty=Decimal("2.00"),
            remaining_qty=Decimal("2.00"),
            unit_purchase_price=Decimal("800.00"),
            unit_retail_price=Decimal("1000.00"),
            received_at=timezone.now(),
        )

        # Insufficient stock on second item rolls back the entire batch (0 expenses created).
        failed = self.post(
            f"vehicles/{vehicle.pk}/expenses/batch/",
            {
                "items": [
                    {"amount": "500.00", "description": "Denting"},
                    {
                        "inventory_product_id": str(product.pk),
                        "inventory_quantity": "5.00",
                        "inventory_price_type": "PURCHASE",
                        "fitting_charge": "0.00",
                        "description": "Oil change",
                    },
                ]
            },
            "batch-exp-fail",
            self.branch_accountant,
        )
        self.assertEqual(failed.status_code, 400, failed.content)
        self.assertEqual(VehicleExpense.objects.filter(vehicle=vehicle).count(), 0)
        batch.refresh_from_db()
        self.assertEqual(batch.remaining_qty, Decimal("2.00"))

        # Valid mixed batch (manual expense + inventory product) succeeds atomically.
        ok = self.post(
            f"vehicles/{vehicle.pk}/expenses/batch/",
            {
                "items": [
                    {"amount": "500.00", "description": "Denting"},
                    {
                        "inventory_product_id": str(product.pk),
                        "inventory_quantity": "1.00",
                        "inventory_price_type": "PURCHASE",
                        "fitting_charge": "150.00",
                        "description": "Oil change",
                    },
                ]
            },
            "batch-exp-ok",
            self.branch_accountant,
        )
        self.assertEqual(ok.status_code, 201, ok.content)
        self.assertEqual(ok.data["count"], 2)
        self.assertEqual(len(ok.data["results"]), 2)
        self.assertEqual(ok.data["results"][0]["amount"], "500.00")
        self.assertEqual(ok.data["results"][1]["amount"], "950.00")
        batch.refresh_from_db()
        self.assertEqual(batch.remaining_qty, Decimal("1.00"))

    def test_customer_vehicle_rejects_investor_expense(self):
        from apps.garage.models import GarageJob
        from apps.investment.models import Investor

        garage_rev = CompanyModuleState.objects.create(
            tenant=self.company,
            module_code="garage",
            state=CompanyModuleState.State.ENABLED,
            version=1,
            effective_from=timezone.now(),
            changed_by=self.company_accountant,
        )
        investor_rev = CompanyModuleState.objects.create(
            tenant=self.company,
            module_code="investment",
            state=CompanyModuleState.State.ENABLED,
            version=1,
            effective_from=timezone.now(),
            changed_by=self.company_accountant,
        )
        vehicle = self.create_vehicle_record(
            self.company, self.branch_a, "KL07CUST01", "Swift", self.branch_accountant
        )
        GarageJob.objects.create(
            tenant=self.company,
            branch=self.branch_a,
            vehicle=vehicle,
            context=GarageJob.Context.EXTERNAL_CUSTOMER,
            contact_name="Customer One",
            contact_phone="9876543210",
            created_by=self.branch_accountant,
            module_revision=garage_rev,
        )
        self.client.force_authenticate(user=self.company_accountant)
        inv_resp = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/investment/investors/",
            {"name": "Investor A"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="cust-veh-inv-create",
        )
        self.assertEqual(inv_resp.status_code, 201, inv_resp.content)
        investor_id = inv_resp.data["id"]
        rejected = self.post(
            f"vehicles/{vehicle.pk}/expenses/",
            {
                "amount": "250.00",
                "description": "Should fail",
                "investor_id": str(investor_id),
            },
            "cust-veh-inv-reject",
            self.branch_accountant,
        )
        self.assertEqual(rejected.status_code, 409, rejected.content)
        self.assertIn("CUSTOMER_VEHICLE_NO_INVESTOR", str(rejected.content))

    def test_vehicle_expense_retail_and_purchase_unit_price_serialization(self):
        from decimal import Decimal
        from apps.inventory.models import InventoryProduct, StockBatch

        CompanyModuleState.objects.create(
            tenant=self.company,
            module_code="accounting",
            state=CompanyModuleState.State.ENABLED,
            version=1,
            effective_from=timezone.now(),
            changed_by=self.company_accountant,
        )
        vehicle = self.create_vehicle_record(
            self.company, self.branch_a, "KL07INV001", "Innova", self.branch_accountant
        )
        purchase = self.post(
            "purchases/",
            {
                "vehicle_id": str(vehicle.pk),
                "branch_id": str(self.branch_a.pk),
                "purchase_cost": "100000.00",
                "seller_name": "Alloy Seller",
                "running_capital_amount": "100000.00",
            },
            "veh-inv-exp-purch-1",
            self.branch_accountant,
        )
        self.assertEqual(purchase.status_code, 201, purchase.content)
        product = InventoryProduct.objects.create(
            company=self.company,
            branch=self.branch_a,
            name="Alloy Wheel",
            sku="AW-SER-1",
            purchase_price=Decimal("1200.00"),
            retail_price=Decimal("1800.00"),
            default_fitting_charge=Decimal("300.00"),
            stock_qty=Decimal("5.00"),
        )

        created = self.post(
            f"vehicles/{vehicle.pk}/expenses/",
            {
                "inventory_product_id": str(product.pk),
                "inventory_quantity": "2.00",
                "inventory_price_type": "PURCHASE",
                "fitting_charge": "300.00",
                "description": "Alloy Wheel Set",
            },
            "veh-inv-exp-1",
            self.branch_accountant,
        )
        self.assertEqual(created.status_code, 201, created.content)
        self.assertEqual(created.data["amount"], "2700.00")
        self.assertEqual(created.data["inventory_price_type"], "PURCHASE")
        self.assertEqual(created.data["inventory_unit_price"], "1200.00")
        self.assertEqual(created.data["inventory_purchase_unit_price"], "1200.00")
        self.assertEqual(created.data["inventory_retail_unit_price"], "1800.00")
        self.assertEqual(created.data["inventory_purchase_total"], "2700.00")
        self.assertEqual(created.data["inventory_retail_total"], "3900.00")
        self.assertEqual(created.data["fitting_charge"], "300.00")

        self.client.force_authenticate(user=self.branch_accountant)
        listed = self.client.get(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/vehicles/{vehicle.pk}/expenses/"
        )
        self.assertEqual(listed.status_code, 200, listed.content)
        row = listed.data["results"][0]
        self.assertEqual(row["inventory_retail_unit_price"], "1800.00")
        self.assertEqual(row["inventory_purchase_unit_price"], "1200.00")
        self.assertEqual(row["inventory_retail_total"], "3900.00")
        self.assertEqual(row["inventory_purchase_total"], "2700.00")
        self.assertEqual(row["fitting_charge"], "300.00")
