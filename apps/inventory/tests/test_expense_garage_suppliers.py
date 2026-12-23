from decimal import Decimal

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import CompanyRoleGrant
from apps.accounts.tests.test_users import make_user
from apps.garage.models import GarageJob
from apps.inventory.models import InventoryProduct, Supplier, SupplierLedgerEntry
from apps.tenants.models import Branch, CompanyModuleState, Tenant
from apps.vehicles.models import Vehicle


class ExpenseAndGarageSupplierCreditTests(TestCase):
    def setUp(self):
        self.company = Tenant.objects.create(name="Shop Link Co", slug="shop-link-co")
        self.branch = Branch.objects.create(tenant=self.company, name="Pandikkad")
        self.user = make_user("shoplink-acc", role="accountant", tenant=self.company)
        membership = self.user.tenant_memberships.get(tenant=self.company)
        CompanyRoleGrant.objects.create(
            membership=membership,
            role=CompanyRoleGrant.Role.OWNER,
            branch=None,
            assigned_by=self.user,
        )
        for mod in ("inventory", "vehicle_management", "garage", "accounting"):
            CompanyModuleState.objects.create(
                tenant=self.company,
                module_code=mod,
                state=CompanyModuleState.State.ENABLED,
                version=1,
                effective_from=timezone.now(),
                changed_by=self.user,
            )
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)
        self.vehicle = Vehicle.objects.create(
            tenant=self.company,
            current_branch=self.branch,
            registration="KL10AB1234",
            model="Swift",
            created_by=self.user,
        )
        self.job = GarageJob.objects.create(
            tenant=self.company,
            branch=self.branch,
            vehicle=self.vehicle,
            context=GarageJob.Context.EXTERNAL_CUSTOMER,
            status=GarageJob.Status.OPEN,
            customer_name="Customer",
            customer_phone="",
            created_by=self.user,
        )
        self.product = InventoryProduct.objects.create(
            company=self.company,
            branch=self.branch,
            name="Brake Pad",
            sku="BP-01",
            unit="set",
            purchase_price=Decimal("400.00"),
            retail_price=Decimal("600.00"),
            stock_qty=Decimal("5.00"),
        )

    def _create_shop(self, name="Excellent Auto", key="shop-1"):
        res = self.client.post(
            "/api/v1/inventory/suppliers/",
            {"company_id": str(self.company.pk), "name": name},
            format="json",
            HTTP_IDEMPOTENCY_KEY=key,
        )
        self.assertEqual(res.status_code, 201, res.content)
        return res.data

    def test_vehicle_expense_credit_return_reversal_and_double_count_guard(self):
        shop = self._create_shop("Excellent Auto", "ve-shop-1")
        listed = self.client.get(f"/api/v1/inventory/suppliers/?company_id={self.company.pk}")
        self.assertEqual(listed.status_code, 200)
        self.assertTrue(any(r["id"] == shop["id"] for r in listed.data["results"]))

        blocked = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/vehicles/{self.vehicle.pk}/expenses/",
            {
                "inventory_product_id": str(self.product.pk),
                "inventory_quantity": "1.00",
                "supplier_id": shop["id"],
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="ve-dbl-block",
        )
        self.assertEqual(blocked.status_code, 400, blocked.content)

        exp = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/vehicles/{self.vehicle.pk}/expenses/",
            {
                "amount": "1500.00",
                "description": "Alternator repair",
                "company_only": True,
                "supplier_id": shop["id"],
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="ve-credit-create",
        )
        self.assertEqual(exp.status_code, 201, exp.content)
        self.assertEqual(exp.data["supplier_id"], shop["id"])
        self.assertEqual(exp.data["supplier_net_credit"], "1500.00")

        sup_after = self.client.get(f"/api/v1/inventory/suppliers/{shop['id']}/?company_id={self.company.pk}")
        self.assertEqual(sup_after.data["balance_due"], "1500.00")

        over_ret = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/expenses/{exp.data['id']}/supplier-return/",
            {"amount": "1600.00", "reason": "Too much"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="ve-over-ret",
        )
        self.assertEqual(over_ret.status_code, 409, over_ret.content)

        ret = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/expenses/{exp.data['id']}/supplier-return/",
            {"amount": "500.00", "reason": "Returned defective relay"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="ve-ret-500",
        )
        self.assertEqual(ret.status_code, 201, ret.content)
        self.assertEqual(ret.data["amount"], "1000.00")
        self.assertEqual(ret.data["supplier_net_credit"], "1000.00")

        sup_ret = self.client.get(f"/api/v1/inventory/suppliers/{shop['id']}/?company_id={self.company.pk}")
        self.assertEqual(sup_ret.data["balance_due"], "1000.00")

        rev = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/expenses/{exp.data['id']}/reverse/",
            {"reason": "Wrong vehicle entry"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="ve-rev-all",
        )
        self.assertEqual(rev.status_code, 201, rev.content)
        sup_zero = self.client.get(f"/api/v1/inventory/suppliers/{shop['id']}/?company_id={self.company.pk}")
        self.assertEqual(sup_zero.data["balance_due"], "0.00")

    def test_garage_cost_credit_return_cancel_and_double_count_guard(self):
        shop = self._create_shop("Favourite Spares", "gc-shop-1")

        blocked = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/garage/jobs/{self.job.pk}/customer-costs/",
            {
                "reference": "GC-DBL-1",
                "inventory_product_id": str(self.product.pk),
                "inventory_quantity": "1.00",
                "supplier_id": shop["id"],
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="gc-dbl-block",
        )
        self.assertEqual(blocked.status_code, 400, blocked.content)

        cost = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/garage/jobs/{self.job.pk}/customer-costs/",
            {
                "amount": "2000.00",
                "description": "Bumper paint material",
                "reference": "GC-SUP-1",
                "supplier_id": shop["id"],
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="gc-credit-create",
        )
        self.assertEqual(cost.status_code, 201, cost.content)
        self.assertEqual(cost.data["supplier_id"], shop["id"])
        self.assertEqual(cost.data["supplier_net_credit"], "2000.00")

        ret = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/garage/jobs/{self.job.pk}/customer-costs/{cost.data['id']}/supplier-return/",
            {"amount": "600.00", "reason": "Returned unused paint"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="gc-ret-600",
        )
        self.assertEqual(ret.status_code, 201, ret.content)
        self.assertEqual(ret.data["amount"], "1400.00")
        self.assertEqual(ret.data["supplier_net_credit"], "1400.00")

        cancel = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/garage/jobs/{self.job.pk}/customer-costs/{cost.data['id']}/cancel/",
            {"reason": "Cancelled job item"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="gc-cancel-all",
        )
        self.assertEqual(cancel.status_code, 200, cancel.content)
        sup_zero = self.client.get(f"/api/v1/inventory/suppliers/{shop['id']}/?company_id={self.company.pk}")
        self.assertEqual(sup_zero.data["balance_due"], "0.00")
        self.assertEqual(
            SupplierLedgerEntry.objects.filter(
                company=self.company, garage_cost_id=cost.data["id"], reversal__isnull=True
            ).count(),
            0,
        )
