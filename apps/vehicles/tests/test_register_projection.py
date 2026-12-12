from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import CompanyRoleGrant
from apps.accounts.tests.test_users import make_user
from apps.garage.models import (
    GarageCustomerCharge,
    GarageCustomerCost,
    GarageCustomerCostCorrection,
    GarageJob,
)
from apps.tenants.models import Branch, BranchAssignment, CompanyModuleState, Tenant
from apps.vehicles.models import Vehicle


class VehicleRegisterProjectionApiTests(TestCase):
    def setUp(self):
        self.company = Tenant.objects.create(name="Register Co", slug="p9-register-co")
        self.other_company = Tenant.objects.create(name="Other Register Co", slug="p9-register-other")
        self.branch_a = Branch.objects.create(tenant=self.company, name="Central")
        self.branch_b = Branch.objects.create(tenant=self.company, name="West")
        self.other_branch = Branch.objects.create(tenant=self.other_company, name="Foreign")
        self.company_accountant = make_user("p9-register-accountant", role="accountant", tenant=self.company)
        self.branch_accountant = make_user("p9-register-branch-accountant", tenant=self.company)
        self.media_user = make_user("p9-register-media", role="media", tenant=self.company)
        membership = self.branch_accountant.tenant_memberships.get(tenant=self.company)
        CompanyRoleGrant.objects.create(
            membership=membership,
            role=CompanyRoleGrant.Role.ACCOUNTANT,
            branch=self.branch_b,
            assigned_by=self.company_accountant,
        )
        BranchAssignment.objects.create(
            membership=membership,
            branch=self.branch_b,
            assigned_by=self.company_accountant,
        )
        self.revisions = {
            code: CompanyModuleState.objects.create(
                tenant=self.company,
                module_code=code,
                state=CompanyModuleState.State.ENABLED,
                version=1,
                effective_from=timezone.now(),
                changed_by=self.company_accountant,
            )
            for code in ("vehicle_management", "accounting", "investment", "garage")
        }
        self.client = APIClient()

    def path(self, suffix, company=None):
        return f"/api/v1/tenants/{(company or self.company).pk}/vehicle-management/{suffix}"

    def post(self, suffix, data, key, user=None):
        self.client.force_authenticate(user=user or self.company_accountant)
        return self.client.post(self.path(suffix), data, format="json", HTTP_IDEMPOTENCY_KEY=key)

    def create_vehicle(self, registration, branch=None):
        branch = branch or self.branch_a
        response = self.post(
            "vehicles/",
            {"registration": registration, "model": "Jeep Wrangler", "branch_id": str(branch.pk)},
            f"register-vehicle-{registration}",
        )
        self.assertEqual(response.status_code, 201, response.content)
        return Vehicle.objects.get(pk=response.data["id"])

    def test_projection_uses_purchase_correction_and_external_jobs_without_double_counting(self):
        vehicle = self.create_vehicle("KL11REG9001")
        purchase = self.post("purchases/", {
            "vehicle_id": str(vehicle.pk), "branch_id": str(self.branch_a.pk),
            "purchase_cost": "10000.00", "seller_name": "North Motors",
            "investor_id": None, "investor_fund_amount": "0.00", "running_capital_amount": "10000.00",
        }, "register-purchase")
        self.assertEqual(purchase.status_code, 201, purchase.content)
        corrected = self.post(
            f"purchases/{purchase.data['id']}/corrections/",
            {"purchase_cost": "9000.00", "reason": "Corrected seller price"},
            "register-purchase-correction",
        )
        self.assertEqual(corrected.status_code, 201, corrected.content)
        expense = self.post(
            f"vehicles/{vehicle.pk}/expenses/",
            {"amount": "500.00", "description": "Workshop parts", "investor_id": None,
             "investor_fund_amount": "0.00", "running_capital_amount": "500.00"},
            "register-expense",
        )
        self.assertEqual(expense.status_code, 201, expense.content)
        for index, status in enumerate((GarageJob.Status.OPEN, GarageJob.Status.OPEN), start=1):
            GarageJob.objects.create(
                tenant=self.company,
                branch=self.branch_a,
                vehicle=vehicle,
                context=GarageJob.Context.EXTERNAL_CUSTOMER,
                contact_name=f"Customer {index}",
                status=status,
                created_by=self.company_accountant,
                module_revision=self.revisions["garage"],
            )

        self.client.force_authenticate(user=self.company_accountant)
        response = self.client.get(self.path("register-summary/"))

        self.assertEqual(response.status_code, 200, response.content)
        row = response.data["results"][0]
        self.assertEqual(row["id"], str(vehicle.pk))
        self.assertEqual(row["contexts"], ["STOCK", "EXTERNAL_CUSTOMER"])
        self.assertEqual(row["status"], "IN_SERVICE")
        self.assertEqual(row["customer_job_count"], 2)
        self.assertEqual(row["customer_contact"], "Multiple jobs")
        self.assertEqual(row["total_cost"], "9500.00")
        self.assertTrue(row["financial_available"])
        self.assertEqual(response.data["summary"]["stock_count"], 1)
        self.assertEqual(response.data["summary"]["customer_count"], 1)
        self.assertEqual(response.data["summary"]["customer_jobs"], 2)
        self.assertEqual(response.data["summary"]["open_customer_jobs"], 2)
        self.assertEqual(response.data["summary"]["completed_customer_jobs"], 0)
        self.assertEqual(response.data["summary"]["stock_total_cost"], "9500.00")

        in_work = self.client.get(self.path("register-summary/?status=in_work"))
        self.assertEqual(in_work.status_code, 200, in_work.content)
        self.assertEqual(in_work.data["count"], 1)
        customer_in_work = self.client.get(self.path("register-summary/?context=customer&status=in_work"))
        self.assertEqual(customer_in_work.status_code, 200, customer_in_work.content)
        self.assertEqual(customer_in_work.data["count"], 1)
        stock_in_work = self.client.get(self.path("register-summary/?context=stock&status=in_work"))
        self.assertEqual(stock_in_work.status_code, 200, stock_in_work.content)
        self.assertEqual(stock_in_work.data["count"], 0)

    def test_customer_vehicle_total_cost_uses_approved_job_costs_and_projects_contact(self):
        vehicle = self.create_vehicle("KL11REG9010")
        job = GarageJob.objects.create(
            tenant=self.company,
            branch=self.branch_a,
            vehicle=vehicle,
            context=GarageJob.Context.EXTERNAL_CUSTOMER,
            contact_name="Ravi",
            contact_phone="9847012345",
            created_by=self.company_accountant,
            module_revision=self.revisions["garage"],
        )
        cost = GarageCustomerCost.objects.create(
            job=job, description="Brake parts", amount="250.00",
            actor=self.company_accountant, module_revision=self.revisions["garage"],
        )
        GarageCustomerCostCorrection.objects.create(
            cost=cost, version=1, amount="300.00", reason="Supplier bill corrected",
            actor=self.company_accountant, module_revision=self.revisions["garage"],
        )
        GarageCustomerCharge.objects.create(
            job=job, version=1, amount="500.00", reason="",
            actor=self.company_accountant, module_revision=self.revisions["garage"],
        )

        self.client.force_authenticate(user=self.company_accountant)
        response = self.client.get(self.path("register-summary/?context=customer"))

        self.assertEqual(response.status_code, 200, response.content)
        row = response.data["results"][0]
        self.assertEqual(row["total_cost"], "300.00")
        self.assertIsNone(row["purchase_cost"])
        self.assertEqual(row["customer_phone"], "9847012345")
        self.assertEqual(row["customer_cost_total"], "300.00")
        self.assertEqual(row["customer_charge_total"], "500.00")
        self.assertEqual(row["customer_received_total"], "0.00")
        self.assertEqual(row["customer_outstanding_total"], "500.00")

        stock_context = self.client.get(self.path("register-summary/?context=stock"))
        self.assertEqual(stock_context.data["count"], 0)

    def test_branch_and_role_scope_hide_other_branch_finance_and_source_context(self):
        vehicle = self.create_vehicle("KL11REG9002", self.branch_a)
        purchase = self.post("purchases/", {
            "vehicle_id": str(vehicle.pk), "branch_id": str(self.branch_a.pk),
            "purchase_cost": "10000.00", "seller_name": "Private Seller",
            "investor_id": None, "investor_fund_amount": "0.00", "running_capital_amount": "10000.00",
        }, "register-scope-purchase")
        self.assertEqual(purchase.status_code, 201, purchase.content)
        moved = self.post(
            f"vehicles/{vehicle.pk}/branch-movements/",
            {"to_branch_id": str(self.branch_b.pk), "reason": "Operational move"},
            "register-scope-move",
        )
        self.assertEqual(moved.status_code, 201, moved.content)
        self.client.force_authenticate(user=self.branch_accountant)
        response = self.client.get(self.path(f"register-summary/?branch_id={self.branch_b.pk}"))

        self.assertEqual(response.status_code, 200, response.content)
        row = response.data["results"][0]
        self.assertEqual(row["id"], str(vehicle.pk))
        self.assertFalse(row["financial_available"])
        self.assertIsNone(row["total_cost"])
        self.assertEqual(row["contexts"], [])
        self.assertIsNone(row["customer_contact"])
        self.assertIsNone(response.data["summary"]["stock_total_cost"])

        self.client.force_authenticate(user=self.media_user)
        denied = self.client.get(self.path("register-summary/"))
        self.assertIn(denied.status_code, (403, 404), denied.content)

        self.client.force_authenticate(user=self.company_accountant)
        cross_company = self.client.get(self.path("register-summary/", self.other_company))
        self.assertIn(cross_company.status_code, (403, 404), cross_company.content)

    def test_projection_paginates_and_filters_only_authorized_company_vehicles(self):
        for index in range(21):
            self.create_vehicle(f"KL11PAGE{index:03d}", self.branch_a)

        self.client.force_authenticate(user=self.company_accountant)
        first = self.client.get(self.path("register-summary/?page=1"))
        second = self.client.get(self.path("register-summary/?page=2"))

        self.assertEqual(first.status_code, 200, first.content)
        self.assertEqual(second.status_code, 200, second.content)
        self.assertEqual(first.data["count"], 21)
        self.assertEqual(len(first.data["results"]), 20)
        self.assertIsNotNone(first.data["next"])
        self.assertEqual(len(second.data["results"]), 1)
        self.assertIsNotNone(second.data["previous"])

    def test_cancelled_customer_cost_excluded_from_register_projection(self):
        from apps.garage.models import GarageCustomerCostCancellation

        vehicle = self.create_vehicle("KL11CANC01")
        job = GarageJob.objects.create(
            tenant=self.company,
            branch=self.branch_a,
            vehicle=vehicle,
            context=GarageJob.Context.EXTERNAL_CUSTOMER,
            contact_name="Meera",
            contact_phone="9847099999",
            created_by=self.company_accountant,
            module_revision=self.revisions["garage"],
        )
        kept = GarageCustomerCost.objects.create(
            job=job, description="Kept filter", amount="400.00",
            actor=self.company_accountant, module_revision=self.revisions["garage"],
        )
        cancelled = GarageCustomerCost.objects.create(
            job=job, description="Cancelled oil", amount="600.00",
            actor=self.company_accountant, module_revision=self.revisions["garage"],
        )
        GarageCustomerCostCancellation.objects.create(
            cost=cancelled, reason="Entered in error",
            actor=self.company_accountant, module_revision=self.revisions["garage"],
        )
        self.client.force_authenticate(user=self.company_accountant)
        response = self.client.get(self.path("register-summary/?context=customer"))
        self.assertEqual(response.status_code, 200, response.content)
        row = response.data["results"][0]
        self.assertEqual(row["customer_cost_total"], "400.00")
        self.assertEqual(row["total_cost"], "400.00")
        self.assertEqual(kept.amount, "400.00")

    def test_loss_vehicle_is_settlement_eligible_and_can_end_investor_responsibility(self):
        from datetime import timedelta
        from apps.accounting.models import AccountingAccount

        cash = AccountingAccount.objects.create(
            tenant=self.company, label="Cash Main", account_type=AccountingAccount.AccountType.CASH,
            is_active=True, created_by=self.company_accountant,
        )
        inv_base = f"/api/v1/tenants/{self.company.pk}/investment/"
        self.client.force_authenticate(user=self.company_accountant)
        inv_resp = self.client.post(
            f"{inv_base}investors/",
            {"name": "Loss Resp Investor"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="loss-resp-inv",
        )
        self.assertEqual(inv_resp.status_code, 201, inv_resp.content)
        investor_id = inv_resp.data["id"]
        ag_resp = self.client.post(
            f"{inv_base}investors/{investor_id}/profit-share-agreements/",
            {
                "share_percentage": "50.0000",
                "effective_at": (timezone.now() - timedelta(days=30)).isoformat(),
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="loss-resp-ag",
        )
        self.assertEqual(ag_resp.status_code, 201, ag_resp.content)
        cred_resp = self.client.post(
            f"{inv_base}fund/credits/",
            {
                "investor_id": investor_id,
                "branch_id": str(self.branch_a.pk),
                "account_id": str(cash.pk),
                "amount": "10000.00",
                "reference": "LOSS-CRED-1",
                "effective_at": (timezone.now() - timedelta(days=20)).isoformat(),
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="loss-resp-cred",
        )
        self.assertEqual(cred_resp.status_code, 201, cred_resp.content)
        vehicle = self.create_vehicle("KL11LOSS01")
        purchase = self.post("purchases/", {
            "vehicle_id": str(vehicle.pk), "branch_id": str(self.branch_a.pk),
            "purchase_cost": "10000.00", "seller_name": "Seller Loss",
            "investor_id": investor_id, "investor_fund_amount": "10000.00",
            "running_capital_amount": "0.00",
        }, "loss-resp-purchase")
        self.assertEqual(purchase.status_code, 201, purchase.content)

        sale = self.post("sales/", {
            "vehicle_id": str(vehicle.pk), "branch_id": str(self.branch_a.pk),
            "sale_price": "7000.00", "buyer_name": "Buyer Loss", "buyer_phone": "9000000099",
        }, "loss-resp-sale")
        self.assertEqual(sale.status_code, 201, sale.content)
        rec = self.post(f"sales/{sale.data['id']}/receipts/", {
            "account_id": str(cash.pk), "amount": "7000.00", "reference": "LOSS-REC-1",
        }, "loss-resp-rec")
        self.assertEqual(rec.status_code, 201, rec.content)

        pos = self.client.get(self.path(f"vehicles/{vehicle.pk}/financial-position/"))
        self.assertEqual(pos.status_code, 200, pos.content)
        conf = self.post(f"vehicles/{vehicle.pk}/financial-position/confirm/", {
            "expected_source_version": pos.data["source_version"],
            "investor_loss_amount": "3000.00",
            "company_loss_amount": "0.00",
            "reason": "Confirmed total vehicle loss",
        }, "loss-resp-conf")
        self.assertEqual(conf.status_code, 201, conf.content)

        pos_after = self.client.get(self.path(f"vehicles/{vehicle.pk}/financial-position/"))
        self.assertEqual(pos_after.status_code, 200, pos_after.content)
        self.assertFalse(pos_after.data["capital_recovery"]["is_complete"])
        self.assertTrue(pos_after.data["settlement_eligible"])

        end_resp = self.post(
            f"vehicles/{vehicle.pk}/investor-responsibility/end/",
            {"reason": "Settled loss vehicle ready to close"},
            "loss-resp-end",
        )
        self.assertEqual(end_resp.status_code, 200, end_resp.content)
        self.assertEqual(end_resp.data["status"], "ENDED")

    def test_vehicle_list_and_register_filter_by_investor_id(self):
        from datetime import timedelta
        from apps.accounting.models import AccountingAccount

        cash = AccountingAccount.objects.create(
            tenant=self.company, label="Cash Filter", account_type=AccountingAccount.AccountType.CASH,
            is_active=True, created_by=self.company_accountant,
        )
        inv_base = f"/api/v1/tenants/{self.company.pk}/investment/"
        self.client.force_authenticate(user=self.company_accountant)
        inv_a_resp = self.client.post(
            f"{inv_base}investors/",
            {"name": "inv-filter-a"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="filter-inv-a",
        )
        self.assertEqual(inv_a_resp.status_code, 201, inv_a_resp.content)
        inv_b_resp = self.client.post(
            f"{inv_base}investors/",
            {"name": "inv-filter-b"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="filter-inv-b",
        )
        self.assertEqual(inv_b_resp.status_code, 201, inv_b_resp.content)
        investor_a_id = inv_a_resp.data["id"]
        investor_b_id = inv_b_resp.data["id"]
        for suffix, inv_id in (("a", investor_a_id), ("b", investor_b_id)):
            self.client.post(
                f"{inv_base}investors/{inv_id}/profit-share-agreements/",
                {"share_percentage": "50.0000", "effective_at": (timezone.now() - timedelta(days=30)).isoformat()},
                format="json",
                HTTP_IDEMPOTENCY_KEY=f"filter-ag-{suffix}",
            )
            self.client.post(
                f"{inv_base}fund/credits/",
                {
                    "investor_id": inv_id, "branch_id": str(self.branch_a.pk),
                    "account_id": str(cash.pk), "amount": "10000.00",
                    "reference": f"FILT-{suffix}",
                    "effective_at": (timezone.now() - timedelta(days=10)).isoformat(),
                },
                format="json",
                HTTP_IDEMPOTENCY_KEY=f"filter-cred-{suffix}",
            )
        v_a = self.create_vehicle("KL01FA0001")
        v_b = self.create_vehicle("KL01FB0002")
        p_a = self.post("purchases/", {
            "vehicle_id": str(v_a.pk), "branch_id": str(self.branch_a.pk),
            "purchase_cost": "3000.00", "seller_name": "Seller A",
            "investor_id": investor_a_id, "investor_fund_amount": "3000.00", "running_capital_amount": "0.00",
        }, "filter-veh-a")
        self.assertEqual(p_a.status_code, 201, p_a.content)
        p_b = self.post("purchases/", {
            "vehicle_id": str(v_b.pk), "branch_id": str(self.branch_a.pk),
            "purchase_cost": "3000.00", "seller_name": "Seller B",
            "investor_id": investor_b_id, "investor_fund_amount": "3000.00", "running_capital_amount": "0.00",
        }, "filter-veh-b")
        self.assertEqual(p_b.status_code, 201, p_b.content)

        self.client.force_authenticate(self.company_accountant)
        list_resp = self.client.get(self.path(f"vehicles/?investor_id={investor_a_id}"))
        self.assertEqual(list_resp.status_code, 200, list_resp.content)
        list_ids = {row["id"] for row in list_resp.data["results"]}
        self.assertIn(str(v_a.pk), list_ids)
        self.assertNotIn(str(v_b.pk), list_ids)

        reg_resp = self.client.get(self.path(f"register-summary/?investor_id={investor_a_id}"))
        self.assertEqual(reg_resp.status_code, 200, reg_resp.content)
        reg_ids = {row["id"] for row in reg_resp.data["results"]}
        self.assertIn(str(v_a.pk), reg_ids)
        self.assertNotIn(str(v_b.pk), reg_ids)

        # Unsold stock filter returns unsold stock (including in-work) while excluding sold & customer vehicles
        GarageJob.objects.create(
            tenant=self.company, branch=self.branch_a, vehicle=v_b,
            context=GarageJob.Context.STOCK, contact_name="", status=GarageJob.Status.OPEN,
            created_by=self.company_accountant, module_revision=self.revisions["garage"],
        )
        cust_only = self.create_vehicle("KL01CU0003")
        GarageJob.objects.create(
            tenant=self.company, branch=self.branch_a, vehicle=cust_only,
            context=GarageJob.Context.EXTERNAL_CUSTOMER, contact_name="Cust",
            status=GarageJob.Status.OPEN, created_by=self.company_accountant,
            module_revision=self.revisions["garage"],
        )
        sale_a = self.post("sales/", {
            "vehicle_id": str(v_a.pk), "branch_id": str(self.branch_a.pk),
            "sale_price": "4000.00", "buyer_name": "Buyer A", "buyer_phone": "+919999999999",
        }, "filter-sale-a")
        self.assertEqual(sale_a.status_code, 201, sale_a.content)

        unsold_resp = self.client.get(self.path("register-summary/?context=stock&status=unsold"))
        self.assertEqual(unsold_resp.status_code, 200, unsold_resp.content)
        unsold_ids = {row["id"] for row in unsold_resp.data["results"]}
        self.assertEqual(unsold_ids, {str(v_b.pk)})

        # Unpaid/partial sale moves to ADVANCED until fully paid
        adv_resp = self.client.get(self.path("register-summary/?context=stock&status=advanced"))
        self.assertEqual(adv_resp.status_code, 200, adv_resp.content)
        self.assertEqual([row["id"] for row in adv_resp.data["results"]], [str(v_a.pk)])
        self.assertEqual(adv_resp.data["results"][0]["status"], "ADVANCED")

        pre_paid_sold = self.client.get(self.path("register-summary/?context=stock&status=sold"))
        self.assertEqual(pre_paid_sold.status_code, 200, pre_paid_sold.content)
        self.assertEqual(pre_paid_sold.data["results"], [])

        # Collect full payment -> transitions from ADVANCED to SOLD
        receipt_a = self.post(f"sales/{sale_a.data['id']}/receipts/", {
            "account_id": str(self.cash.pk), "amount": "4000.00", "reference": "FULL-A",
        }, "filter-receipt-a")
        self.assertEqual(receipt_a.status_code, 201, receipt_a.content)

        sold_resp = self.client.get(self.path("register-summary/?context=stock&status=sold"))
        self.assertEqual(sold_resp.status_code, 200, sold_resp.content)
        sold_ids = {row["id"] for row in sold_resp.data["results"]}
        self.assertEqual(sold_ids, {str(v_a.pk)})
        self.assertEqual(sold_resp.data["results"][0]["status"], "SOLD")

    def test_handover_tracking_and_financial_projection_metrics(self):
        self.client.force_authenticate(user=self.company_accountant)
        v = self.create_vehicle("KL01HV1001")
        purchased_at = (timezone.now() - timezone.timedelta(days=5)).isoformat()
        purchase = self.post("purchases/", {
            "vehicle_id": str(v.pk), "branch_id": str(self.branch_a.pk),
            "purchase_cost": "10000.00", "seller_name": "Seller HV",
            "investor_fund_amount": "0.00", "running_capital_amount": "10000.00",
            "initial_payment_amount": "3000.00", "account_id": str(self.cash.pk),
            "purchased_at": purchased_at,
        }, "hv-purchase")
        self.assertEqual(purchase.status_code, 201, purchase.content)
        self.assertEqual(purchase.data["payments"][0]["payment_kind"], "ADVANCE")

        exp = self.post("expenses/", {
            "vehicle_id": str(v.pk), "branch_id": str(self.branch_a.pk),
            "amount": "2000.00", "description": "Maintenance costs",
            "investor_fund_amount": "0.00", "running_capital_amount": "2000.00",
        }, "hv-exp")
        self.assertEqual(exp.status_code, 201, exp.content)

        # Confirm sale with is_handed_over=False & partial initial payment -> ADVANCED, Not Handed Over
        sale = self.post("sales/", {
            "vehicle_id": str(v.pk), "branch_id": str(self.branch_a.pk),
            "sale_price": "15000.00", "buyer_name": "Buyer HV", "buyer_phone": "+919900000000",
            "initial_receipt_amount": "5000.00", "initial_receipt_account_id": str(self.cash.pk),
            "is_handed_over": False,
        }, "hv-sale")
        self.assertEqual(sale.status_code, 201, sale.content)
        self.assertFalse(sale.data["is_handed_over"])
        self.assertIsNone(sale.data["handover_at"])

        adv_reg = self.client.get(self.path("register-summary/?context=stock&status=advanced")).data["results"][0]
        self.assertEqual(adv_reg["status"], "ADVANCED")
        self.assertEqual(adv_reg["acquisition_cost"], "10000.00")
        self.assertEqual(adv_reg["expenses_total"], "2000.00")
        self.assertEqual(adv_reg["collected_amount"], "5000.00")
        self.assertEqual(adv_reg["pending_receivable"], "10000.00")
        self.assertFalse(adv_reg["is_handed_over"])
        self.assertIsNone(adv_reg["days_to_handover"])

        # Collect remaining 10,000 -> SOLD (Not Handed Over)
        self.assertEqual(
            self.post(f"sales/{sale.data['id']}/receipts/", {
                "account_id": str(self.cash.pk), "amount": "10000.00", "reference": "BAL-HV",
            }, "hv-bal").status_code,
            201,
        )
        # Mark handed over 3 days after purchase -> append-only VehicleSaleHandover
        handover_dt = (timezone.now() - timezone.timedelta(days=2)).isoformat()
        hv = self.post(f"sales/{sale.data['id']}/handover/", {
            "handover_at": handover_dt, "note": "Delivered keys",
        }, "hv-complete")
        self.assertEqual(hv.status_code, 201, hv.content)
        self.assertTrue(hv.data["is_handed_over"])

        sold_reg = self.client.get(self.path("register-summary/?context=stock&status=sold")).data["results"][0]
        self.assertEqual(sold_reg["status"], "SOLD")
        self.assertEqual(sold_reg["gross_profit"], "5000.00")
        self.assertEqual(sold_reg["net_profit"], "3000.00")
        self.assertEqual(sold_reg["days_to_handover"], 3)

    def test_add_expense_on_sold_vehicle_reconciles_recovery_and_profit(self):
        from decimal import Decimal
        from apps.accounting.models import AccountingAccount
        from apps.investment.services import (
            confirm_vehicle_result,
            create_fund_credit,
            create_investor,
            create_profit_share_agreement,
            create_vehicle_capital_recovery,
            fund_summary,
        )
        from apps.vehicles.services import create_stock_vehicle_with_purchase, get_vehicle_financial_position

        cash = AccountingAccount.objects.create(
            tenant=self.company, label="Cash Box", account_type=AccountingAccount.AccountType.CASH,
            created_by=self.company_accountant, is_active=True,
        )
        inv_res = create_investor(
            actor=self.company_accountant, company_id=self.company.pk,
            key="sold-exp-inv", path="/inv/", name="SoldExpInv",
        )
        investor_id = inv_res.body["id"]
        create_profit_share_agreement(
            actor=self.company_accountant, company_id=self.company.pk, investor_id=investor_id,
            share_percentage=Decimal("50.0000"),
            effective_at=timezone.now() - timezone.timedelta(days=10),
            key="sold-exp-agr", path="/agr/",
        )
        create_fund_credit(
            actor=self.company_accountant, company_id=self.company.pk,
            key="sold-exp-cred", path="/cred/", investor_id=investor_id,
            branch_id=self.branch_a.pk, account_id=cash.pk,
            amount=Decimal("10000.00"), reference="CRED-SOLD",
            effective_at=timezone.now() - timezone.timedelta(days=9),
        )
        veh_res = create_stock_vehicle_with_purchase(
            actor=self.company_accountant, company_id=self.company.pk,
            key="sold-exp-sv", path="/sv/", branch_id=self.branch_a.pk,
            registration="KL01SE1001", model="Swift",
            purchase_cost="10000.00", seller_name="Seller SE", seller_phone="+919900000000",
            investor_id=investor_id, investor_fund_amount="10000.00", running_capital_amount="0.00",
            purchased_at=timezone.now() - timezone.timedelta(days=5),
            initial_payment_amount="10000.00", initial_payment_account_id=cash.pk,
        )
        vehicle_id = veh_res.body["vehicle"]["id"]
        sale = self.post("sales/", {
            "vehicle_id": vehicle_id, "branch_id": str(self.branch_a.pk),
            "sale_price": "15000.00", "buyer_name": "Buyer SE", "buyer_phone": "+919900000001",
            "initial_receipt_amount": "15000.00", "initial_receipt_account_id": str(cash.pk),
            "initial_receipt_reference": "REC-SOLD-1",
        }, "sold-exp-sale")
        self.assertEqual(sale.status_code, 201, sale.content)

        pos1 = get_vehicle_financial_position(
            actor=self.company_accountant, company_id=self.company.pk, vehicle_id=vehicle_id,
        )
        create_vehicle_capital_recovery(
            actor=self.company_accountant, company_id=self.company.pk,
            sale_id=sale.data["id"], expected_source_version=pos1["source_version"],
            reason="Initial recovery", key="sold-exp-rec", path="/rec/",
        )
        pos2 = get_vehicle_financial_position(
            actor=self.company_accountant, company_id=self.company.pk, vehicle_id=vehicle_id,
        )
        confirm_vehicle_result(
            actor=self.company_accountant, company_id=self.company.pk,
            vehicle_id=vehicle_id, expected_source_version=pos2["source_version"],
            reason="Initial confirm", key="sold-exp-conf", path="/conf/",
        )

        # Register summary endpoint works across status filters (verifying OuterRef fix)
        for st in ("all", "sold", "advanced", "unsold"):
            reg = self.client.get(self.path(f"register-summary/?status={st}"))
            self.assertEqual(reg.status_code, 200, reg.content)

        # Adding a single investor-funded expense after sale, recovery & confirmation succeeds and recalculates
        exp1 = self.post(f"vehicles/{vehicle_id}/expenses/", {
            "amount": "1000.00", "description": "Post-sale polish",
            "investor_id": investor_id,
        }, "sold-exp-add-1")
        self.assertEqual(exp1.status_code, 201, exp1.content)

        pos3 = get_vehicle_financial_position(
            actor=self.company_accountant, company_id=self.company.pk, vehicle_id=vehicle_id,
        )
        self.assertEqual(pos3["capital_recovery"]["investor_principal"], "11000.00")
        self.assertEqual(pos3["confirmed_result"]["result_amount"], "4000.00")
        self.assertEqual(pos3["confirmed_result"]["investor_share_amount"], "2000.00")

        # Batch add on the same sold vehicle also reconciles cleanly
        batch = self.post(f"vehicles/{vehicle_id}/expenses/batch/", {
            "items": [
                {"amount": "500.00", "description": "Late toll", "company_only": True},
                {"amount": "500.00", "description": "Late wash", "investor_id": investor_id},
            ],
        }, "sold-exp-batch")
        self.assertEqual(batch.status_code, 201, batch.content)

        pos4 = get_vehicle_financial_position(
            actor=self.company_accountant, company_id=self.company.pk, vehicle_id=vehicle_id,
        )
        self.assertEqual(pos4["capital_recovery"]["investor_principal"], "11500.00")
        self.assertEqual(pos4["capital_recovery"]["running_capital"], "500.00")
        self.assertEqual(pos4["confirmed_result"]["result_amount"], "3000.00")
        self.assertEqual(pos4["confirmed_result"]["investor_share_amount"], "1500.00")
        summary = fund_summary(actor=self.company_accountant, company_id=self.company.pk, investor_id=investor_id)
        self.assertEqual(summary["available_amount"], "10000.00")


