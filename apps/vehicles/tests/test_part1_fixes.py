from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import AccountSecurityEvent, CompanyRoleGrant
from apps.accounts.tests.test_users import make_user
from apps.accounting.models import AccountingAccount, AccountingCategory
from apps.garage.models import GarageJob, LabourPerson
from apps.garage.services import change_labour_status, create_labour_person
from apps.inventory.models import InventoryProduct, StockMovement
from apps.investment.fund_position import investor_fund_position
from apps.investment.models import Investor, InvestorProfitShareAgreement
from apps.tenants.commands import delete_branch
from apps.tenants.models import Branch, BranchAssignment, CompanyModuleState, Tenant
from apps.vehicles.models import (
    Vehicle,
    VehicleExpense,
    VehicleInvestorResponsibility,
    VehiclePurchase,
    VehicleSale,
)
from apps.vehicles.services import create_purchase, get_vehicle_financial_position


PNG_BYTES = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
JPEG_BYTES = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"


class Part1FixesProveItTests(TestCase):
    def setUp(self):
        self.company = Tenant.objects.create(name="P1 Fixes Co", slug="p1-fixes-co")
        self.branch_a = Branch.objects.create(tenant=self.company, name="Branch Alpha")
        self.branch_b = Branch.objects.create(tenant=self.company, name="Branch Beta")
        self.accountant = make_user("p1-main-acct", role="accountant", tenant=self.company)
        acct_membership = self.accountant.tenant_memberships.get(tenant=self.company)
        BranchAssignment.objects.create(
            membership=acct_membership,
            branch=self.branch_a,
            assigned_by=self.accountant,
            effective_from=timezone.now() - timedelta(days=30),
        )
        self.branch_b_acct = make_user("p1-branchb-acct", tenant=self.company)
        membership_b = self.branch_b_acct.tenant_memberships.get(tenant=self.company)
        CompanyRoleGrant.objects.create(
            membership=membership_b,
            role=CompanyRoleGrant.Role.ACCOUNTANT,
            branch=self.branch_b,
            assigned_by=self.accountant,
        )
        BranchAssignment.objects.create(
            membership=membership_b,
            branch=self.branch_b,
            assigned_by=self.accountant,
        )
        self.revisions = {}
        self._module_versions = {}
        for code in ("vehicle_management", "accounting", "investment", "garage", "labour", "investor_portal"):
            self._set_module_state(code, CompanyModuleState.State.ENABLED)
        self.cash = AccountingAccount.objects.create(
            tenant=self.company,
            account_type=AccountingAccount.AccountType.CASH,
            label="Cash Drawer",
            created_by=self.accountant,
        )
        self.income_cat = AccountingCategory.objects.create(
            tenant=self.company,
            kind=AccountingCategory.Kind.INCOME,
            label="Supplier Rebate Income",
            created_by=self.accountant,
        )
        self.client = APIClient()

    def _set_module_state(self, code, state):
        version = self._module_versions.get(code, 0) + 1
        self._module_versions[code] = version
        self.revisions[code] = CompanyModuleState.objects.create(
            tenant=self.company,
            module_code=code,
            state=state,
            version=version,
            effective_from=timezone.now() - timedelta(days=30),
            changed_by=self.accountant,
        )
        return self.revisions[code]

    def v_path(self, suffix):
        return f"/api/v1/tenants/{self.company.pk}/vehicle-management/{suffix}"

    def i_path(self, suffix):
        return f"/api/v1/tenants/{self.company.pk}/investment/{suffix}"

    def g_path(self, suffix):
        return f"/api/v1/tenants/{self.company.pk}/garage/{suffix}"

    def post_v(self, suffix, data, key, *, user=None, format="json"):
        self.client.force_authenticate(user=user or self.accountant)
        return self.client.post(self.v_path(suffix), data, format=format, HTTP_IDEMPOTENCY_KEY=key)

    def create_vehicle(self, registration="KL01P10001", model="Swift", *, branch=None, key="veh"):
        res = self.post_v(
            "vehicles/",
            {"branch_id": str((branch or self.branch_a).pk), "registration": registration, "model": model},
            key,
        )
        self.assertEqual(res.status_code, 201, res.content)
        return Vehicle.objects.get(pk=res.data["id"])

    def create_investor_with_fund(self, name, *, amount="25000.00", key_prefix="inv", user=None):
        self.client.force_authenticate(user=self.accountant)
        inv = self.client.post(
            self.i_path("investors/"),
            {"name": name},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"{key_prefix}-create",
        )
        self.assertEqual(inv.status_code, 201, inv.content)
        inv_id = inv.data["id"]
        if user is not None:
            bind = self.client.post(
                self.i_path(f"investors/{inv_id}/portal-binding/"),
                {"account_id": str(user.pk)},
                format="json",
                HTTP_IDEMPOTENCY_KEY=f"{key_prefix}-bind",
            )
            self.assertEqual(bind.status_code, 201, bind.content)
        ag = self.client.post(
            self.i_path(f"investors/{inv_id}/profit-share-agreements/"),
            {"share_percentage": "40.0000", "effective_at": (timezone.now() - timedelta(days=30)).isoformat()},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"{key_prefix}-ag",
        )
        self.assertEqual(ag.status_code, 201, ag.content)
        if Decimal(amount) > 0:
            cred = self.client.post(
                self.i_path("fund/credits/"),
                {
                    "investor_id": inv_id,
                    "branch_id": str(self.branch_a.pk),
                    "account_id": str(self.cash.pk),
                    "amount": amount,
                    "reference": f"CRED-{key_prefix}",
                    "effective_at": (timezone.now() - timedelta(days=15)).isoformat(),
                },
                format="json",
                HTTP_IDEMPOTENCY_KEY=f"{key_prefix}-cred",
            )
            self.assertEqual(cred.status_code, 201, cred.content)
        return inv_id

    def test_p1_02_vehicle_deactivate_and_registration_reuse(self):
        # Customer-only unused vehicle can be deactivated and registration reused immediately.
        v1 = self.create_vehicle("KL 01 P 2001", key="p102-v1")
        deact = self.post_v(f"vehicles/{v1.pk}/deactivate/", {"reason": "Wrong plate entry"}, "p102-d1")
        self.assertEqual(deact.status_code, 200, deact.content)
        self.assertFalse(deact.data["is_active"])
        self.client.force_authenticate(user=self.accountant)
        self.assertEqual(self.client.get(self.v_path(f"vehicles/{v1.pk}/")).status_code, 404)
        self.assertEqual(self.client.get(self.v_path("vehicles/")).data["count"], 0)

        reused = self.create_vehicle("kl01p2001", key="p102-v1-reuse")
        self.assertNotEqual(reused.pk, v1.pk)

        # Stock vehicle with active purchase / open job / active responsibility / open sale is blocked until settled.
        inv_id = self.create_investor_with_fund("Deact Inv", key_prefix="p102-inv")
        v2 = self.create_vehicle("KL01P2002", key="p102-v2")
        purch = self.post_v(
            "purchases/",
            {
                "vehicle_id": str(v2.pk),
                "branch_id": str(self.branch_a.pk),
                "purchase_cost": "5000.00",
                "seller_name": "Seller",
                "investor_id": inv_id,
                "investor_fund_amount": "5000.00",
                "running_capital_amount": "0.00",
                "initial_payment_amount": "2000.00",
                "initial_payment_account_id": str(self.cash.pk),
            },
            "p102-p2",
        )
        self.assertEqual(purch.status_code, 201, purch.content)
        blocked_unsold = self.post_v(f"vehicles/{v2.pk}/deactivate/", {"reason": "Try early"}, "p102-b-unsold")
        self.assertEqual(blocked_unsold.status_code, 409)
        self.assertEqual(blocked_unsold.json()["code"], "VEHICLE_INVESTOR_RESPONSIBILITY_ACTIVE")

        # Pay remaining purchase payable & sell with full collection, then confirm + recover + end responsibility.
        self.assertEqual(
            self.post_v(
                f"purchases/{purch.data['id']}/installments/",
                {"account_id": str(self.cash.pk), "amount": "3000.00", "reference": "PAY-REM"},
                "p102-pay-rem",
            ).status_code,
            201,
        )
        sale = self.post_v(
            "sales/",
            {
                "vehicle_id": str(v2.pk),
                "branch_id": str(self.branch_a.pk),
                "sale_price": "7000.00",
                "buyer_name": "Buyer",
                "buyer_phone": "9999999999",
                "initial_receipt_amount": "7000.00",
                "initial_receipt_account_id": str(self.cash.pk),
                "initial_receipt_reference": "REC-ALL",
            },
            "p102-sale",
        )
        self.assertEqual(sale.status_code, 201, sale.content)
        pos = get_vehicle_financial_position(actor=self.accountant, company_id=self.company.pk, vehicle_id=v2.pk)
        conf = self.post_v(
            f"vehicles/{v2.pk}/financial-position/confirm/",
            {
                "expected_source_version": pos["source_version"],
                "expected_investor_share_percentage": pos["investor_share_percentage_snapshot"],
                "reason": "Ready to confirm",
            },
            "p102-conf",
        )
        self.assertEqual(conf.status_code, 201, conf.content)
        self.client.force_authenticate(user=self.accountant)
        rec = self.client.post(
            self.i_path(f"sales/{sale.data['id']}/capital-recoveries/"),
            {"expected_source_version": pos["source_version"], "reason": "Recover principal"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="p102-rec",
        )
        self.assertEqual(rec.status_code, 201, rec.content)
        end_resp = self.post_v(
            f"vehicles/{v2.pk}/investor-responsibility/end/",
            {"reason": "Settled completely"},
            "p102-end",
        )
        self.assertEqual(end_resp.status_code, 200, end_resp.content)

        # Open garage job still blocks deactivation.
        self.client.force_authenticate(user=self.accountant)
        job = self.client.post(
            self.g_path("jobs/"),
            {
                "branch_id": str(self.branch_a.pk),
                "vehicle_id": str(v2.pk),
                "context": "EXTERNAL_CUSTOMER",
                "contact_name": "Cust",
                "contact_phone": "8888888888",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="p102-job",
        )
        self.assertEqual(job.status_code, 201, job.content)
        blocked_job = self.post_v(f"vehicles/{v2.pk}/deactivate/", {"reason": "With open job"}, "p102-b-job")
        self.assertEqual(blocked_job.status_code, 409)
        self.assertEqual(blocked_job.json()["code"], "VEHICLE_OPEN_GARAGE_JOBS")
        self.assertEqual(
            self.client.post(
                self.g_path(f"jobs/{job.data['id']}/status/"),
                {"status": "COMPLETED", "expected_version": job.data["status_version"]},
                format="json",
                HTTP_IDEMPOTENCY_KEY="p102-job-cancel",
            ).status_code,
            200,
        )

        # Now deactivation succeeds and plate KL01P2002 can be reused.
        self.assertEqual(
            self.post_v(f"vehicles/{v2.pk}/deactivate/", {"reason": "All settled"}, "p102-ok").status_code,
            200,
        )
        v2_new = self.create_vehicle("KL 01 P 2002", key="p102-v2-reuse")
        self.assertNotEqual(v2_new.pk, v2.pk)

    def test_p1_03_branch_delete_and_inactive_branch_mutation_and_move_vehicle_locks(self):
        branch_c = Branch.objects.create(tenant=self.company, name="Branch Gamma")
        staff = make_user("p103-staff", tenant=self.company)
        assign = BranchAssignment.objects.create(
            membership=staff.tenant_memberships.get(tenant=self.company),
            branch=branch_c,
            assigned_by=self.accountant,
            effective_from=timezone.now() - timedelta(days=2),
        )
        with self.assertRaisesMessage(Exception, "active Staff assignments"):
            delete_branch(actor=self.accountant, company=self.company, branch_id=branch_c.pk)
        assign.effective_until = timezone.now() - timedelta(seconds=1)
        assign.save(update_fields=["effective_until"])

        assign_c = BranchAssignment.objects.create(
            membership=self.accountant.tenant_memberships.get(tenant=self.company),
            branch=branch_c,
            assigned_by=self.accountant,
            effective_from=timezone.now() - timedelta(days=2),
        )
        labour_res = create_labour_person(
            actor=self.accountant,
            company_id=self.company.pk,
            branch_id=branch_c.pk,
            name="Tech",
            phone="1111111111",
            key="p103-labour",
            path=self.g_path("labour/"),
        )
        assign_c.effective_until = timezone.now() - timedelta(seconds=1)
        assign_c.save(update_fields=["effective_until"])
        with self.assertRaisesMessage(Exception, "active Labour"):
            delete_branch(actor=self.accountant, company=self.company, branch_id=branch_c.pk)
        assign_c2 = BranchAssignment.objects.create(
            membership=self.accountant.tenant_memberships.get(tenant=self.company),
            branch=branch_c,
            assigned_by=self.accountant,
            effective_from=timezone.now() - timedelta(days=1),
        )
        change_labour_status(
            actor=self.accountant,
            company_id=self.company.pk,
            person_id=labour_res.body["id"],
            is_active=False,
            expected_version=labour_res.body["status_version"],
            key="p103-labour-off",
            path=self.g_path(f"labour/{labour_res.body['id']}/status/"),
        )
        assign_c2.effective_until = timezone.now() - timedelta(seconds=1)
        assign_c2.save(update_fields=["effective_until"])

        prod = InventoryProduct.objects.create(
            company=self.company,
            branch=branch_c,
            name="Filter",
            sku="FLT-1",
            purchase_price=Decimal("100.00"),
            retail_price=Decimal("150.00"),
            stock_qty=Decimal("2.00"),
        )
        with self.assertRaisesMessage(Exception, "positive Inventory stock"):
            delete_branch(actor=self.accountant, company=self.company, branch_id=branch_c.pk)
        prod.stock_qty = Decimal("0.00")
        prod.save(update_fields=["stock_qty"])

        delete_branch(actor=self.accountant, company=self.company, branch_id=branch_c.pk)
        branch_c.refresh_from_db()
        self.assertFalse(branch_c.is_active)

        # Creating vehicle in inactive branch is blocked cleanly with 409 BRANCH_INACTIVE.
        bad_create = self.post_v(
            "vehicles/",
            {"branch_id": str(branch_c.pk), "registration": "KL01P3001", "model": "Alto"},
            "p103-bad-create",
        )
        self.assertEqual(bad_create.status_code, 409)
        self.assertEqual(bad_create.json()["code"], "BRANCH_INACTIVE")

        # Moving vehicle to inactive branch OR moving vehicle with an open GarageJob is blocked.
        veh = self.create_vehicle("KL01P3002", key="p103-v")
        bad_move = self.post_v(
            f"vehicles/{veh.pk}/branch-movements/",
            {"to_branch_id": str(branch_c.pk), "reason": "Move to closed"},
            "p103-bad-move",
        )
        self.assertEqual(bad_move.status_code, 409)
        self.assertEqual(bad_move.json()["code"], "BRANCH_INACTIVE")

        # External customer job stays open while vehicle moves between branches.
        self.client.force_authenticate(user=self.accountant)
        job = self.client.post(
            self.g_path("jobs/"),
            {
                "branch_id": str(self.branch_a.pk),
                "vehicle_id": str(veh.pk),
                "context": "EXTERNAL_CUSTOMER",
                "contact_name": "Cust",
                "contact_phone": "7777777777",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="p103-job",
        )
        self.assertEqual(job.status_code, 201, job.content)
        moved_open_job = self.post_v(
            f"vehicles/{veh.pk}/branch-movements/",
            {"to_branch_id": str(self.branch_b.pk), "reason": "Move with open customer job"},
            "p103-move-job",
        )
        self.assertEqual(moved_open_job.status_code, 201, moved_open_job.content)
        veh.refresh_from_db()
        self.assertEqual(veh.current_branch_id, self.branch_b.pk)

        # Open customer job is visible under Branch B filter with current branch metadata.
        listed_b = self.client.get(self.g_path(f"jobs/?branch_id={self.branch_b.pk}"))
        self.assertEqual(listed_b.status_code, 200, listed_b.content)
        rows_b = listed_b.json()["results"] if "results" in listed_b.json() else listed_b.json()
        matching = [row for row in rows_b if row["id"] == job.data["id"]]
        self.assertEqual(len(matching), 1, rows_b)
        self.assertEqual(matching[0]["branch_id"], str(self.branch_a.pk))
        self.assertEqual(matching[0]["vehicle_current_branch_id"], str(self.branch_b.pk))

        # Branch B-scoped accountant can access the moved open job, add Branch B stock cost,
        # and cannot see an unmoved Branch A job.
        other_veh = self.create_vehicle("KL01P4002", key="p103-v2")
        other_job = self.client.post(
            self.g_path("jobs/"),
            {
                "branch_id": str(self.branch_a.pk),
                "vehicle_id": str(other_veh.pk),
                "context": "EXTERNAL_CUSTOMER",
                "contact_name": "Other",
                "contact_phone": "6666666666",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="p103-job-other",
        )
        self.assertEqual(other_job.status_code, 201, other_job.content)

        from apps.inventory.models import StockBatch

        prod_b = InventoryProduct.objects.create(
            company=self.company,
            branch=self.branch_b,
            name="Cross-Branch Oil Filter",
            sku="XBR-FLT-1",
            purchase_price=Decimal("200.00"),
            retail_price=Decimal("350.00"),
            stock_qty=Decimal("5.00"),
        )
        StockBatch.objects.create(
            company=self.company,
            branch=self.branch_b,
            product=prod_b,
            initial_qty=Decimal("5.00"),
            remaining_qty=Decimal("5.00"),
            unit_purchase_price=Decimal("200.00"),
            unit_retail_price=Decimal("350.00"),
        )
        self.client.force_authenticate(user=self.branch_b_acct)
        # Can read moved job, cannot read Branch A-only job
        self.assertEqual(self.client.get(self.g_path(f"jobs/{job.data['id']}/")).status_code, 200)
        self.assertEqual(self.client.get(self.g_path(f"jobs/{other_job.data['id']}/")).status_code, 404)
        inv_cost = self.client.post(
            self.g_path(f"jobs/{job.data['id']}/customer-costs/"),
            {
                "inventory_product_id": str(prod_b.pk),
                "inventory_quantity": "1.00",
                "inventory_price_type": "PURCHASE",
                "reference": "XBR-COST-1",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="p103-xbr-cost",
        )
        self.assertEqual(inv_cost.status_code, 201, inv_cost.content)
        prod_b.refresh_from_db()
        self.assertEqual(prod_b.stock_qty, Decimal("4.00"))

        # Company-wide accountant can bill, collect receipt, and complete the single job cleanly.
        self.client.force_authenticate(user=self.accountant)
        charge_res = self.client.post(
            self.g_path(f"jobs/{job.data['id']}/charges/"),
            {
                "amount": "500.00",
                "expected_version": 0,
                "reason": "Combined cross-branch bill",
                "reference": "XBR-BILL-1",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="p103-xbr-charge",
        )
        self.assertIn(charge_res.status_code, (200, 201), charge_res.content)
        receipt_res = self.client.post(
            self.g_path(f"jobs/{job.data['id']}/receipts/"),
            {
                "account_id": str(self.cash.pk),
                "amount": "500.00",
                "reference": "XBR-RCPT-1",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="p103-xbr-rcpt",
        )
        self.assertEqual(receipt_res.status_code, 201, receipt_res.content)
        complete_res = self.client.post(
            self.g_path(f"jobs/{job.data['id']}/status/"),
            {"status": "COMPLETED", "expected_version": job.data["status_version"]},
            format="json",
            HTTP_IDEMPOTENCY_KEY="p103-xbr-complete",
        )
        self.assertEqual(complete_res.status_code, 200, complete_res.content)

        # Open STOCK garage job MUST still block moving a vehicle between branches.
        stock_veh = self.create_vehicle("KL01P4003", key="p103-v3")
        self.post_v(
            "purchases/",
            {
                "vehicle_id": str(stock_veh.pk),
                "branch_id": str(self.branch_a.pk),
                "purchase_cost": "10000.00",
                "seller_name": "Seller",
                "investor_fund_amount": "0.00",
                "running_capital_amount": "10000.00",
            },
            "p103-stock-purch",
        )
        stock_job = self.client.post(
            self.g_path("jobs/"),
            {
                "branch_id": str(self.branch_a.pk),
                "vehicle_id": str(stock_veh.pk),
                "context": "STOCK",
                "contact_name": "",
                "contact_phone": "",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="p103-stock-job",
        )
        self.assertEqual(stock_job.status_code, 201, stock_job.content)
        blocked_stock_move = self.post_v(
            f"vehicles/{stock_veh.pk}/branch-movements/",
            {"to_branch_id": str(self.branch_b.pk), "reason": "Move stock with open job"},
            "p103-move-stock-job",
        )
        self.assertEqual(blocked_stock_move.status_code, 409)
        self.assertEqual(blocked_stock_move.json()["code"], "VEHICLE_OPEN_GARAGE_JOBS")

    def test_p1_05_fund_first_expense_and_correction_with_investor_in_exit(self):
        inv_user = make_user("p105-inv-user", role="investor", tenant=self.company)
        inv_id = self.create_investor_with_fund("Exit Inv", amount="10000.00", key_prefix="p105", user=inv_user)
        veh = self.create_vehicle("KL01P5001", key="p105-v")
        purch = self.post_v(
            "purchases/",
            {
                "vehicle_id": str(veh.pk),
                "branch_id": str(self.branch_a.pk),
                "purchase_cost": "4000.00",
                "seller_name": "Seller",
                "investor_id": inv_id,
                "investor_fund_amount": "4000.00",
                "running_capital_amount": "0.00",
            },
            "p105-p",
        )
        self.assertEqual(purch.status_code, 201, purch.content)
        exp1 = self.post_v(
            f"vehicles/{veh.pk}/expenses/",
            {"description": "Pre-exit tyre", "amount": "500.00", "investor_id": inv_id},
            "p105-exp1",
        )
        self.assertEqual(exp1.status_code, 201, exp1.content)
        self.assertEqual(exp1.data["investor_fund_amount"], "500.00")

        self.client.force_authenticate(user=inv_user)
        exit_req = self.client.post(
            self.i_path("portal/self/exit-requests/"),
            {"reason": "Exiting company", "terms_accepted": True},
            format="json",
            HTTP_IDEMPOTENCY_KEY="p105-exit",
        )
        self.assertEqual(exit_req.status_code, 201, exit_req.content)

        # New expense while investor is in exit falls back to Running Capital cleanly.
        exp2 = self.post_v(
            f"vehicles/{veh.pk}/expenses/",
            {"description": "Urgent brake", "amount": "700.00", "investor_id": inv_id},
            "p105-exp2",
        )
        self.assertEqual(exp2.status_code, 201, exp2.content)
        self.assertEqual(exp2.data["investor_fund_amount"], "0.00")
        self.assertEqual(exp2.data["running_capital_amount"], "700.00")

        # Upward correction of existing funded expense also shifts delta to Running Capital instead of 409.
        corr = self.post_v(
            f"expenses/{exp1.data['id']}/corrections/",
            {"amount": "800.00", "reason": "Tyre aligned"},
            "p105-corr",
        )
        self.assertEqual(corr.status_code, 201, corr.content)
        self.assertEqual(corr.data["investor_fund_amount"], "500.00")
        self.assertEqual(corr.data["running_capital_amount"], "300.00")

    def test_p1_06_single_investor_enforced_when_purchase_fund_zero(self):
        inv_a = self.create_investor_with_fund("Inv A", key_prefix="p106-a")
        inv_b = self.create_investor_with_fund("Inv B", key_prefix="p106-b")
        veh = self.create_vehicle("KL01P6001", key="p106-v")
        p0 = create_purchase(
            actor=self.accountant,
            company_id=self.company.pk,
            key="p106-p0",
            path=self.v_path("purchases/"),
            vehicle_id=veh.pk,
            branch_id=self.branch_a.pk,
            purchase_cost="5000.00",
            seller_name="Seller",
            investor_id=None,
            investor_fund_amount="0.00",
            running_capital_amount="5000.00",
        )
        self.assertEqual(p0.status, 201)
        exp = self.post_v(
            f"vehicles/{veh.pk}/expenses/",
            {"description": "Inspection", "amount": "300.00", "investor_id": inv_a},
            "p106-exp",
        )
        self.assertEqual(exp.status_code, 201, exp.content)
        exp_b = self.post_v(
            f"vehicles/{veh.pk}/expenses/",
            {"description": "Second investor", "amount": "200.00", "investor_id": inv_b},
            "p106-exp-b",
        )
        self.assertEqual(exp_b.status_code, 409, exp_b.content)
        self.assertEqual(exp_b.json()["code"], "VEHICLE_INVESTOR_MISMATCH")
        corr_b = self.post_v(
            f"purchases/{p0.body['id']}/corrections/",
            {"purchase_cost": "5000.00", "investor_id": inv_b, "investor_fund_amount": "1000.00", "reason": "Switch inv"},
            "p106-corr-b",
        )
        self.assertEqual(corr_b.status_code, 409, corr_b.content)
        self.assertEqual(corr_b.json()["code"], "VEHICLE_INVESTOR_MISMATCH")

    def test_p1_07_purchase_correction_open_job_date_agreement_and_superseded_history(self):
        inv_a = self.create_investor_with_fund("Inv A", key_prefix="p107-a")
        inv_b = self.create_investor_with_fund("Inv B", key_prefix="p107-b")
        inv_a_obj = Investor.objects.get(pk=inv_a)
        now = timezone.now()
        # Agreement 1 (30d ago): 40%; Agreement 2 (5d ago): 25%
        InvestorProfitShareAgreement.objects.create(
            tenant=self.company,
            investor=inv_a_obj,
            share_percentage=Decimal("25.0000"),
            effective_at=now - timedelta(days=5),
            actor=self.accountant,
        )

        # (a) Open external job blocks assigning investor to a company-only purchase
        veh1 = self.create_vehicle("KL01P7001", key="p107-v1")
        p1 = self.post_v(
            "purchases/",
            {
                "vehicle_id": str(veh1.pk),
                "branch_id": str(self.branch_a.pk),
                "purchase_cost": "3000.00",
                "seller_name": "Seller",
                "running_capital_amount": "3000.00",
            },
            "p107-p1",
        )
        self.assertEqual(p1.status_code, 201, p1.content)
        # Under W4-F04, an external-customer job on a Stock Vehicle requires it to be sold & handed over first
        sale1 = self.post_v(
            "sales/",
            {
                "vehicle_id": str(veh1.pk),
                "branch_id": str(self.branch_a.pk),
                "sale_price": "3500.00",
                "buyer_name": "P107 Buyer",
                "buyer_phone": "+919999999907",
            },
            "p107-sale1",
        )
        self.assertEqual(sale1.status_code, 201, sale1.content)
        self.client.force_authenticate(user=self.accountant)
        job = self.client.post(
            self.g_path("jobs/"),
            {
                "branch_id": str(self.branch_a.pk),
                "vehicle_id": str(veh1.pk),
                "context": "EXTERNAL_CUSTOMER",
                "contact_name": "Cust",
                "contact_phone": "6666666666",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="p107-job",
        )
        self.assertEqual(job.status_code, 201, job.content)
        blocked_assign = self.post_v(
            f"purchases/{p1.data['id']}/corrections/",
            {
                "purchase_cost": "3000.00",
                "investor_id": inv_a,
                "investor_fund_amount": "3000.00",
                "reason": "Assign investor during open job",
            },
            "p107-assign-blocked",
        )
        self.assertEqual(blocked_assign.status_code, 409)
        self.assertEqual(blocked_assign.json()["code"], "GARAGE_EXTERNAL_JOB_OPEN")

        # (b) Changing purchased_at recomputes agreement snapshot without switching investor
        veh2 = self.create_vehicle("KL01P7002", key="p107-v2")
        p2 = self.post_v(
            "purchases/",
            {
                "vehicle_id": str(veh2.pk),
                "branch_id": str(self.branch_a.pk),
                "purchase_cost": "4000.00",
                "seller_name": "Seller2",
                "investor_id": inv_a,
                "investor_fund_amount": "4000.00",
                "running_capital_amount": "0.00",
                "purchased_at": (now - timedelta(days=10)).isoformat(),
            },
            "p107-p2",
        )
        self.assertEqual(p2.status_code, 201, p2.content)
        self.assertEqual(p2.data["investor_share_percentage_snapshot"], "40.0000")
        date_corr = self.post_v(
            f"purchases/{p2.data['id']}/corrections/",
            {
                "purchase_cost": "4000.00",
                "purchased_at": (now - timedelta(days=2)).isoformat(),
                "reason": "Corrected purchase date",
            },
            "p107-date-corr",
        )
        self.assertEqual(date_corr.status_code, 201, date_corr.content)
        self.assertEqual(date_corr.data["investor_share_percentage_snapshot"], "25.0000")

        # (c) Switching A -> B preserves SUPERSEDED history row with audit fields
        sw = self.post_v(
            f"purchases/{p2.data['id']}/corrections/",
            {
                "purchase_cost": "4000.00",
                "investor_id": inv_b,
                "investor_fund_amount": "4000.00",
                "reason": "Switch to Beta",
            },
            "p107-switch",
        )
        self.assertEqual(sw.status_code, 201, sw.content)
        rows = VehicleInvestorResponsibility.objects.filter(tenant=self.company, vehicle=veh2).order_by("created_at")
        self.assertEqual(rows.count(), 2)
        self.assertEqual(rows[0].status, VehicleInvestorResponsibility.Status.SUPERSEDED)
        self.assertEqual(str(rows[0].investor_id), inv_a)
        self.assertEqual(rows[0].end_reason, "Switch to Beta")
        self.assertEqual(rows[1].status, VehicleInvestorResponsibility.Status.ACTIVE)
        self.assertEqual(str(rows[1].investor_id), inv_b)

    def test_p1_08_return_in_excluded_from_running_capital_fund_position_and_register(self):
        inv_id = self.create_investor_with_fund("Inv Return", amount="1500.00", key_prefix="p108-inv")
        product = InventoryProduct.objects.create(
            company=self.company,
            branch=self.branch_a,
            name="Mirror",
            sku="MR-1",
            purchase_price=Decimal("400.00"),
            retail_price=Decimal("500.00"),
            default_fitting_charge=Decimal("0.00"),
            stock_qty=Decimal("5.00"),
        )
        veh = self.create_vehicle("KL01P8001", key="p108-v")
        self.post_v(
            "purchases/",
            {
                "vehicle_id": str(veh.pk),
                "branch_id": str(self.branch_a.pk),
                "purchase_cost": "2000.00",
                "seller_name": "Seller",
                "investor_id": inv_id,
                "investor_fund_amount": "1500.00",
                "running_capital_amount": "500.00",
            },
            "p108-p",
        )
        # Create an inventory expense funded by running capital + return it
        exp = self.post_v(
            f"vehicles/{veh.pk}/expenses/",
            {
                "description": "Mirror fit",
                "investor_id": inv_id,
                "inventory_product_id": str(product.pk),
                "inventory_quantity": "1.00",
                "inventory_price_type": "PURCHASE",
                "fitting_charge": "0.00",
            },
            "p108-exp",
        )
        self.assertEqual(exp.status_code, 201, exp.content)
        exp_id = exp.data["id"]
        self.assertEqual(
            self.post_v(
                f"expenses/{exp_id}/installments/",
                {"account_id": str(self.cash.pk), "amount": "400.00", "reference": "PAY-EXP"},
                "p108-pay",
            ).status_code,
            201,
        )
        self.assertEqual(
            self.post_v(
                f"expenses/{exp_id}/refunds/",
                {"account_id": str(self.cash.pk), "amount": "400.00"},
                "p108-ref",
            ).status_code,
            201,
        )
        # running_capital_total on expense list must now be 0.00
        self.client.force_authenticate(user=self.accountant)
        exp_list = self.client.get(self.v_path(f"vehicles/{veh.pk}/expenses/"))
        self.assertEqual(exp_list.status_code, 200)
        self.assertEqual(exp_list.data["running_capital_total"], "0.00")

        # External job cost on a separate customer vehicle returned -> excluded from register projection
        cust_v = self.create_vehicle("KL01P8002", key="p108-cv")
        job = self.client.post(
            self.g_path("jobs/"),
            {
                "branch_id": str(self.branch_a.pk),
                "vehicle_id": str(cust_v.pk),
                "context": "EXTERNAL_CUSTOMER",
                "contact_name": "Cust",
                "contact_phone": "5555555555",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="p108-job",
        )
        self.assertEqual(job.status_code, 201, job.content)
        cost_res = self.client.post(
            self.g_path(f"jobs/{job.data['id']}/customer-costs/"),
            {
                "description": "Mirror ext",
                "reference": "VCH-P108",
                "inventory_product_id": str(product.pk),
                "inventory_quantity": "1.00",
                "inventory_price_type": "RETAIL",
                "fitting_charge": "0.00",
                "markup_amount": "0.00",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="p108-gcost",
        )
        self.assertEqual(cost_res.status_code, 201, cost_res.content)
        # Simulate RETURN_IN via StockMovement (non-cancelled cost with RETURN_IN linkage)
        StockMovement.objects.create(
            company=self.company,
            branch=self.branch_a,
            product=product,
            movement_type=StockMovement.MovementType.RETURN_IN,
            quantity=Decimal("1.00"),
            balance_after=Decimal("5.00"),
            unit_purchase_price=Decimal("400.00"),
            unit_retail_price=Decimal("500.00"),
            garage_cost_id=cost_res.data["id"],
            created_by=self.accountant,
        )
        reg = self.client.get(self.v_path(f"register-summary/?search={cust_v.registration}"))
        self.assertEqual(reg.status_code, 200, reg.content)
        self.assertEqual(reg.data["results"][0]["total_cost"], "0.00")
        pos = investor_fund_position(company=self.company, investor=Investor.objects.get(pk=inv_id))
        self.assertIsNotNone(pos)

    def test_p1_09_correct_vehicle_expense_cannot_reduce_below_inventory_cost(self):
        product = InventoryProduct.objects.create(
            company=self.company,
            branch=self.branch_a,
            name="Battery",
            sku="BAT-1",
            purchase_price=Decimal("100.00"),
            retail_price=Decimal("130.00"),
            default_fitting_charge=Decimal("50.00"),
            stock_qty=Decimal("4.00"),
        )
        veh = self.create_vehicle("KL01P9001", key="p109-v")
        self.post_v(
            "purchases/",
            {
                "vehicle_id": str(veh.pk),
                "branch_id": str(self.branch_a.pk),
                "purchase_cost": "2000.00",
                "seller_name": "Seller",
                "running_capital_amount": "2000.00",
            },
            "p109-p",
        )
        exp = self.post_v(
            f"vehicles/{veh.pk}/expenses/",
            {
                "description": "Battery swap",
                "inventory_product_id": str(product.pk),
                "inventory_quantity": "2.00",
                "inventory_price_type": "PURCHASE",
                "fitting_charge": "50.00",
            },
            "p109-exp",
        )
        self.assertEqual(exp.status_code, 201, exp.content)
        self.assertEqual(exp.data["amount"], "250.00")

        low_corr = self.post_v(
            f"expenses/{exp.data['id']}/corrections/",
            {"amount": "200.00", "reason": "Try below floor"},
            "p109-low",
        )
        self.assertEqual(low_corr.status_code, 409)
        self.assertEqual(low_corr.json()["code"], "VEHICLE_INVENTORY_EXPENSE_REDUCTION_FORBIDDEN")

        ok_corr = self.post_v(
            f"expenses/{exp.data['id']}/corrections/",
            {"amount": "300.00", "reason": "Extra wiring"},
            "p109-ok",
        )
        self.assertEqual(ok_corr.status_code, 201, ok_corr.content)

    def test_p1_10_zero_principal_sale_refund_for_branch_accountant(self):
        inv_id = self.create_investor_with_fund("Recovery Inv", key_prefix="p110-inv")
        veh = self.create_vehicle("KL01P1000", branch=self.branch_b, key="p110-v")
        self.post_v(
            "purchases/",
            {
                "vehicle_id": str(veh.pk),
                "branch_id": str(self.branch_b.pk),
                "purchase_cost": "4000.00",
                "seller_name": "Seller",
                "investor_id": inv_id,
                "investor_fund_amount": "4000.00",
                "running_capital_amount": "0.00",
            },
            "p110-p",
        )
        sale = self.post_v(
            "sales/",
            {
                "vehicle_id": str(veh.pk),
                "branch_id": str(self.branch_b.pk),
                "sale_price": "6000.00",
                "buyer_name": "Buyer",
                "buyer_phone": "4444444444",
                "initial_receipt_amount": "6000.00",
                "initial_receipt_account_id": str(self.cash.pk),
                "initial_receipt_reference": "REC-P110",
            },
            "p110-s",
        )
        self.assertEqual(sale.status_code, 201, sale.content)
        pos = get_vehicle_financial_position(actor=self.accountant, company_id=self.company.pk, vehicle_id=veh.pk)
        self.assertEqual(
            self.post_v(
                f"vehicles/{veh.pk}/financial-position/confirm/",
                {
                    "expected_source_version": pos["source_version"],
                    "expected_investor_share_percentage": pos["investor_share_percentage_snapshot"],
                    "reason": "Confirm profit",
                },
                "p110-conf",
            ).status_code,
            201,
        )
        self.client.force_authenticate(user=self.accountant)
        self.assertEqual(
            self.client.post(
                self.i_path(f"sales/{sale.data['id']}/capital-recoveries/"),
                {"expected_source_version": pos["source_version"], "reason": "Full recovery"},
                format="json",
                HTTP_IDEMPOTENCY_KEY="p110-rec",
            ).status_code,
            201,
        )
        self.assertEqual(
            self.post_v(
                f"sales/{sale.data['id']}/corrections/",
                {"sale_price": "5000.00", "reason": "Price discount after collection"},
                "p110-scorr",
            ).status_code,
            201,
        )
        # Branch accountant lacks investment.capital.recovery.confirm: >0 principal blocked (403), 0.00 allowed (201)
        deny_pos = self.post_v(
            f"sales/{sale.data['id']}/refunds/",
            {"account_id": str(self.cash.pk), "amount": "200.00", "investor_principal_amount": "100.00"},
            "p110-deny",
            user=self.branch_b_acct,
        )
        self.assertEqual(deny_pos.status_code, 403)
        allow_zero = self.post_v(
            f"sales/{sale.data['id']}/refunds/",
            {"account_id": str(self.cash.pk), "amount": "200.00", "investor_principal_amount": "0.00"},
            "p110-zero",
            user=self.branch_b_acct,
        )
        self.assertEqual(allow_zero.status_code, 201, allow_zero.content)

    def test_p1_11_old_vehicle_image_deleted_only_on_commit(self):
        veh = self.create_vehicle("KL01P1101", key="p111-v")
        self.client.force_authenticate(user=self.accountant)
        up1 = self.client.patch(
            self.v_path(f"vehicles/{veh.pk}/"),
            {"image": SimpleUploadedFile("first.png", PNG_BYTES, content_type="image/png")},
            format="multipart",
            HTTP_IDEMPOTENCY_KEY="p111-img1",
        )
        self.assertEqual(up1.status_code, 200, up1.content)
        veh.refresh_from_db()
        first_name = veh.image.name
        self.assertTrue(veh.image.storage.exists(first_name))

        # Simulated failure inside transaction after image replacement must keep old file intact.
        with patch("apps.vehicles.services.record_event", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                self.client.patch(
                    self.v_path(f"vehicles/{veh.pk}/"),
                    {"image": SimpleUploadedFile("second.jpg", JPEG_BYTES, content_type="image/jpeg")},
                    format="multipart",
                    HTTP_IDEMPOTENCY_KEY="p111-img2-fail",
                )
        self.assertTrue(veh.image.storage.exists(first_name))

        # Committed update deletes old image on commit.
        with self.captureOnCommitCallbacks(execute=True):
            up2 = self.client.patch(
                self.v_path(f"vehicles/{veh.pk}/"),
                {"image": SimpleUploadedFile("second.jpg", JPEG_BYTES, content_type="image/jpeg")},
                format="multipart",
                HTTP_IDEMPOTENCY_KEY="p111-img2-ok",
            )
            self.assertEqual(up2.status_code, 200, up2.content)
        self.assertFalse(veh.image.storage.exists(first_name))
        veh.refresh_from_db()
        self.assertTrue(veh.image.storage.exists(veh.image.name))

    def test_p1_12_sale_payment_status_refund_pending(self):
        veh = self.create_vehicle("KL01P1201", key="p112-v")
        self.post_v(
            "purchases/",
            {
                "vehicle_id": str(veh.pk),
                "branch_id": str(self.branch_a.pk),
                "purchase_cost": "1000.00",
                "seller_name": "Seller",
                "running_capital_amount": "1000.00",
            },
            "p112-p",
        )
        sale = self.post_v(
            "sales/",
            {
                "vehicle_id": str(veh.pk),
                "branch_id": str(self.branch_a.pk),
                "sale_price": "1500.00",
                "buyer_name": "Buyer",
                "buyer_phone": "3333333333",
                "initial_receipt_amount": "1500.00",
                "initial_receipt_account_id": str(self.cash.pk),
                "initial_receipt_reference": "REC-P112",
            },
            "p112-s",
        )
        self.assertEqual(sale.status_code, 201, sale.content)
        self.assertEqual(
            self.post_v(
                f"sales/{sale.data['id']}/corrections/",
                {"sale_price": "1200.00", "reason": "Discount after full collection"},
                "p112-corr",
            ).status_code,
            201,
        )
        self.client.force_authenticate(user=self.accountant)
        v_detail = self.client.get(self.v_path(f"vehicles/{veh.pk}/"))
        self.assertEqual(v_detail.status_code, 200)
        self.assertEqual(v_detail.data["sale_payment_status"], "REFUND_PENDING")
        self.assertEqual(
            self.post_v(
                f"sales/{sale.data['id']}/refunds/",
                {"account_id": str(self.cash.pk), "amount": "300.00"},
                "p112-ref",
            ).status_code,
            201,
        )
        self.assertEqual(
            self.client.get(self.v_path(f"vehicles/{veh.pk}/")).data["sale_payment_status"],
            "PAID",
        )

    def test_p1_13_expense_refund_after_full_refund_routes_excess_to_income(self):
        veh = self.create_vehicle("KL01P1301", key="p113-v")
        self.post_v(
            "purchases/",
            {
                "vehicle_id": str(veh.pk),
                "branch_id": str(self.branch_a.pk),
                "purchase_cost": "1000.00",
                "seller_name": "Seller",
                "running_capital_amount": "1000.00",
            },
            "p113-p",
        )
        exp = self.post_v(
            f"vehicles/{veh.pk}/expenses/",
            {"description": "Paint work", "amount": "100.00"},
            "p113-exp",
        )
        self.assertEqual(exp.status_code, 201, exp.content)
        self.assertEqual(
            self.post_v(
                f"expenses/{exp.data['id']}/installments/",
                {"account_id": str(self.cash.pk), "amount": "100.00", "reference": "PAY-P113"},
                "p113-pay",
            ).status_code,
            201,
        )
        self.assertEqual(
            self.post_v(
                f"expenses/{exp.data['id']}/refunds/",
                {"account_id": str(self.cash.pk), "amount": "100.00"},
                "p113-ref1",
            ).status_code,
            201,
        )
        # Second supplier rebate when net_paid == 0.00 routes 100% into excess income.
        ref2 = self.post_v(
            f"expenses/{exp.data['id']}/refunds/",
            {
                "account_id": str(self.cash.pk),
                "amount": "25.00",
                "excess_income_category_id": str(self.income_cat.pk),
                "excess_income_description": "Additional supplier rebate",
            },
            "p113-ref2",
        )
        self.assertEqual(ref2.status_code, 201, ref2.content)
        self.assertEqual(ref2.data["applied_amount"], "0.00")
        self.assertEqual(ref2.data["excess_income_amount"], "25.00")

    def test_p1_14_scoped_previews_prevent_cross_branch_leakage(self):
        veh_a = self.create_vehicle("KL01P1401", branch=self.branch_a, key="p114-va")
        purch_a = self.post_v(
            "purchases/",
            {
                "vehicle_id": str(veh_a.pk),
                "branch_id": str(self.branch_a.pk),
                "purchase_cost": "1000.00",
                "seller_name": "Seller",
                "running_capital_amount": "1000.00",
            },
            "p114-pa",
        ).data
        exp_a = self.post_v(
            f"vehicles/{veh_a.pk}/expenses/",
            {"description": "Wash", "amount": "100.00"},
            "p114-ea",
        ).data
        sale_res = self.post_v(
            "sales/",
            {
                "vehicle_id": str(veh_a.pk),
                "branch_id": str(self.branch_a.pk),
                "sale_price": "1500.00",
                "buyer_name": "Buyer",
                "buyer_phone": "2222222222",
            },
            "p114-sa",
        )
        self.assertEqual(sale_res.status_code, 201, sale_res.content)
        sale_a = sale_res.data

        # Branch B accountant probing Branch A resource UUIDs gets 404 across every endpoint.
        self.client.force_authenticate(user=self.branch_b_acct)
        self.assertEqual(
            self.client.patch(
                self.v_path(f"vehicles/{veh_a.pk}/"),
                {"model": "Hack"},
                format="json",
                HTTP_IDEMPOTENCY_KEY="p114-x1",
            ).status_code,
            404,
        )
        self.assertEqual(
            self.post_v(
                f"vehicles/{veh_a.pk}/branch-movements/",
                {"to_branch_id": str(self.branch_b.pk), "reason": "x"},
                "p114-x2",
                user=self.branch_b_acct,
            ).status_code,
            403,
        )
        self.assertEqual(
            self.post_v(
                f"purchases/{purch_a['id']}/corrections/",
                {"purchase_cost": "900.00", "reason": "x"},
                "p114-x6",
                user=self.branch_b_acct,
            ).status_code,
            403,
        )
        for path, body, key in (
            (f"vehicles/{veh_a.pk}/deactivate/", {"reason": "x"}, "x3"),
            (f"purchases/{purch_a['id']}/installments/", {"account_id": str(self.cash.pk), "amount": "10.00", "reference": "r"}, "x4"),
            (f"purchases/{purch_a['id']}/refunds/", {"account_id": str(self.cash.pk), "amount": "10.00"}, "x5"),
            (f"vehicles/{veh_a.pk}/expenses/", {"description": "x", "amount": "10.00"}, "x7"),
            (f"expenses/{exp_a['id']}/installments/", {"account_id": str(self.cash.pk), "amount": "10.00", "reference": "r"}, "x8"),
            (f"expenses/{exp_a['id']}/refunds/", {"account_id": str(self.cash.pk), "amount": "10.00"}, "x9"),
            (f"expenses/{exp_a['id']}/corrections/", {"amount": "120.00", "reason": "x"}, "x10"),
            (f"sales/{sale_a['id']}/receipts/", {"account_id": str(self.cash.pk), "amount": "10.00", "reference": "r"}, "x11"),
            (f"sales/{sale_a['id']}/refunds/", {"account_id": str(self.cash.pk), "amount": "10.00"}, "x12"),
            (f"sales/{sale_a['id']}/corrections/", {"sale_price": "1600.00", "reason": "x"}, "x13"),
        ):
            res = self.post_v(path, body, f"p114-{key}", user=self.branch_b_acct)
            self.assertEqual(res.status_code, 404, f"{path}: {res.status_code} {res.content}")

    def test_p1_15_update_job_contact_and_cross_branch_move(self):
        veh = self.create_vehicle("KL01P1501", branch=self.branch_a, key="p115-v")
        self.client.force_authenticate(user=self.accountant)
        job_res = self.client.post(
            self.g_path("jobs/"),
            {
                "branch_id": str(self.branch_a.pk),
                "vehicle_id": str(veh.pk),
                "context": "EXTERNAL_CUSTOMER",
                "contact_name": "Initial Name",
                "contact_phone": "9000000001",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="p115-job",
        )
        self.assertEqual(job_res.status_code, 201, job_res.content)
        job_id = job_res.data["id"]

        # Company accountant can update contact_name & contact_phone.
        patch_res = self.client.patch(
            self.g_path(f"jobs/{job_id}/"),
            {"contact_name": "Updated Customer", "contact_phone": "9888877777"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="p115-patch-1",
        )
        self.assertEqual(patch_res.status_code, 200, patch_res.content)
        self.assertEqual(patch_res.data["contact_name"], "Updated Customer")
        self.assertEqual(patch_res.data["contact_phone"], "9888877777")
        job = GarageJob.objects.get(pk=job_id)
        self.assertEqual(job.contact_name, "Updated Customer")
        self.assertEqual(job.contact_phone, "9888877777")
        self.assertTrue(
            AccountSecurityEvent.objects.filter(
                company_id=self.company.pk, action="garage.job.edit"
            ).exists()
        )

        # Blank contact_name on EXTERNAL_CUSTOMER job is rejected.
        blank_res = self.client.patch(
            self.g_path(f"jobs/{job_id}/"),
            {"contact_name": "   "},
            format="json",
            HTTP_IDEMPOTENCY_KEY="p115-patch-blank",
        )
        self.assertEqual(blank_res.status_code, 400, blank_res.content)

        # Branch B accountant gets 404 before vehicle moves to Branch B.
        self.client.force_authenticate(user=self.branch_b_acct)
        unmoved_res = self.client.patch(
            self.g_path(f"jobs/{job_id}/"),
            {"contact_name": "Blocked Name"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="p115-patch-unmoved",
        )
        self.assertEqual(unmoved_res.status_code, 404, unmoved_res.content)

        # Move vehicle to Branch B while customer job is OPEN; Branch B accountant can now edit contact.
        move_res = self.post_v(
            f"vehicles/{veh.pk}/branch-movements/",
            {"to_branch_id": str(self.branch_b.pk), "reason": "Customer moved"},
            "p115-move",
            user=self.accountant,
        )
        self.assertEqual(move_res.status_code, 201, move_res.content)

        self.client.force_authenticate(user=self.branch_b_acct)
        moved_res = self.client.patch(
            self.g_path(f"jobs/{job_id}/"),
            {"contact_name": "Branch B Updated", "contact_phone": "9777766666"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="p115-patch-moved",
        )
        self.assertEqual(moved_res.status_code, 200, moved_res.content)
        self.assertEqual(moved_res.data["contact_name"], "Branch B Updated")
        self.assertEqual(moved_res.data["contact_phone"], "9777766666")

    def test_p1_16_moved_open_job_charge_receipt_complete_and_reopen_guard(self):
        veh = self.create_vehicle("KL01P1601", branch=self.branch_a, key="p116-v")
        self.client.force_authenticate(user=self.accountant)
        job_res = self.client.post(
            self.g_path("jobs/"),
            {
                "branch_id": str(self.branch_a.pk),
                "vehicle_id": str(veh.pk),
                "context": "EXTERNAL_CUSTOMER",
                "contact_name": "Mover",
                "contact_phone": "9000000016",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="p116-job",
        )
        self.assertEqual(job_res.status_code, 201, job_res.content)
        job_id = job_res.data["id"]

        move_res = self.post_v(
            f"vehicles/{veh.pk}/branch-movements/",
            {"to_branch_id": str(self.branch_b.pk), "reason": "Moved for billing"},
            "p116-move",
            user=self.accountant,
        )
        self.assertEqual(move_res.status_code, 201, move_res.content)

        # Branch B accountant can set charge, record receipt, and complete the moved open job.
        self.client.force_authenticate(user=self.branch_b_acct)
        charge_res = self.client.post(
            self.g_path(f"jobs/{job_id}/charges/"),
            {
                "amount": "1500.00",
                "expected_version": 0,
                "reference": "P116-BILL-1",
                "reason": "",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="p116-charge",
        )
        self.assertEqual(charge_res.status_code, 201, charge_res.content)

        rcpt_res = self.client.post(
            self.g_path(f"jobs/{job_id}/receipts/"),
            {
                "account_id": str(self.cash.pk),
                "amount": "1500.00",
                "reference": "P116-RCPT-1",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="p116-rcpt",
        )
        self.assertEqual(rcpt_res.status_code, 201, rcpt_res.content)

        # Receipt accounting event must retain historical job.branch per garage_receipt_guard.
        from apps.accounting.models import AccountingEvent
        ev = AccountingEvent.objects.get(pk=rcpt_res.data["event_id"])
        self.assertEqual(ev.branch_id, self.branch_a.pk)

        complete_res = self.client.post(
            self.g_path(f"jobs/{job_id}/status/"),
            {"status": "COMPLETED", "expected_version": 0},
            format="json",
            HTTP_IDEMPOTENCY_KEY="p116-complete",
        )
        self.assertEqual(complete_res.status_code, 200, complete_res.content)
        self.assertEqual(complete_res.data["status"], "COMPLETED")

        # Reopening after move remains blocked even for company accountant.
        self.client.force_authenticate(user=self.accountant)
        reopen_res = self.client.post(
            self.g_path(f"jobs/{job_id}/status/"),
            {"status": "OPEN", "expected_version": complete_res.data["status_version"]},
            format="json",
            HTTP_IDEMPOTENCY_KEY="p116-reopen",
        )
        self.assertEqual(reopen_res.status_code, 409, reopen_res.content)
        self.assertEqual(reopen_res.json()["code"], "GARAGE_VEHICLE_BRANCH_CHANGED")
