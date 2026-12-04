from datetime import timedelta
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import CompanyRoleGrant
from apps.accounts.tests.test_users import make_user
from apps.accounting.models import AccountingAccount, AccountingCategory
from apps.garage.models import GarageJob
from apps.garage.services import change_status as change_garage_job_status
from apps.inventory.models import InventoryProduct, StockMovement
from apps.investment.models import InvestorFundUse, InvestorProfitShareAgreement
from apps.tenants.models import Branch, BranchAssignment, CompanyModuleState, Tenant
from apps.vehicles.models import (
    Vehicle,
    VehicleExpenseCorrection,
    VehicleExpenseRefund,
    VehicleInvestorResponsibility,
    VehiclePurchase,
    VehiclePurchaseCorrection,
)
from apps.vehicles.services import create_purchase


PNG_BYTES = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
JPEG_BYTES = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"
WEBP_BYTES = b"RIFF\x10\x00\x00\x00WEBPVP8 \x04\x00\x00\x00\x00\x00\x00\x00"


class Part1VehiclesLifecycleRegressionTests(TestCase):
    def setUp(self):
        self.company = Tenant.objects.create(name="Lifecycle Co", slug="p1-lifecycle-co")
        self.branch_a = Branch.objects.create(tenant=self.company, name="Central")
        self.branch_b = Branch.objects.create(tenant=self.company, name="West")
        self.accountant = make_user("p1-life-accountant", role="accountant", tenant=self.company)
        self.branch_accountant = make_user("p1-life-branch-acct", tenant=self.company)
        membership = self.branch_accountant.tenant_memberships.get(tenant=self.company)
        CompanyRoleGrant.objects.create(
            membership=membership,
            role=CompanyRoleGrant.Role.ACCOUNTANT,
            branch=self.branch_b,
            assigned_by=self.accountant,
        )
        BranchAssignment.objects.create(
            membership=membership,
            branch=self.branch_b,
            assigned_by=self.accountant,
        )
        self.revisions = {}
        self._module_versions = {}
        for code in ("vehicle_management", "accounting", "investment", "garage"):
            self._set_module_state(code, CompanyModuleState.State.ENABLED)
        self.cash = AccountingAccount.objects.create(
            tenant=self.company,
            account_type=AccountingAccount.AccountType.CASH,
            label="Main Cash",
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

    def post_v(self, suffix, data, key, *, user=None, format="json"):
        self.client.force_authenticate(user=user or self.accountant)
        return self.client.post(self.v_path(suffix), data, format=format, HTTP_IDEMPOTENCY_KEY=key)

    def create_investor_with_fund(self, name, *, amount="25000.00", key_prefix=None):
        prefix = key_prefix or name.lower().replace(" ", "-")
        self.client.force_authenticate(user=self.accountant)
        inv = self.client.post(
            self.i_path("investors/"),
            {"name": name},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"{prefix}-inv",
        )
        self.assertEqual(inv.status_code, 201, inv.content)
        inv_id = inv.data["id"]
        ag = self.client.post(
            self.i_path(f"investors/{inv_id}/profit-share-agreements/"),
            {"share_percentage": "40.0000", "effective_at": (timezone.now() - timedelta(days=30)).isoformat()},
            format="json",
            HTTP_IDEMPOTENCY_KEY=f"{prefix}-ag",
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
                    "reference": f"CRED-{prefix}",
                    "effective_at": (timezone.now() - timedelta(days=15)).isoformat(),
                },
                format="json",
                HTTP_IDEMPOTENCY_KEY=f"{prefix}-cred",
            )
            self.assertEqual(cred.status_code, 201, cred.content)
        return inv_id

    def create_vehicle(self, registration="KL01AA0001", model="Swift", *, branch=None, key="veh"):
        res = self.post_v(
            "vehicles/",
            {"branch_id": str((branch or self.branch_a).pk), "registration": registration, "model": model},
            key,
        )
        self.assertEqual(res.status_code, 201, res.content)
        return Vehicle.objects.get(pk=res.data["id"])

    def test_bug1_correct_purchase_updates_and_clears_investor_responsibility_and_filter(self):
        inv_a = self.create_investor_with_fund("Investor Alpha", key_prefix="b1-a")
        inv_b = self.create_investor_with_fund("Investor Beta", key_prefix="b1-b")
        vehicle = self.create_vehicle("KL01B10001", key="b1-veh")
        purchase = self.post_v(
            "purchases/",
            {
                "vehicle_id": str(vehicle.pk),
                "branch_id": str(self.branch_a.pk),
                "purchase_cost": "10000.00",
                "seller_name": "Alpha Motors",
                "investor_id": inv_a,
                "investor_fund_amount": "10000.00",
                "running_capital_amount": "0.00",
            },
            "b1-purch",
        )
        self.assertEqual(purchase.status_code, 201, purchase.content)
        resp_row = VehicleInvestorResponsibility.objects.get(tenant=self.company, vehicle=vehicle)
        self.assertEqual(str(resp_row.investor_id), inv_a)

        # Switch investor from Alpha -> Beta via purchase correction
        switched = self.post_v(
            f"purchases/{purchase.data['id']}/corrections/",
            {
                "purchase_cost": "10000.00",
                "investor_id": inv_b,
                "investor_fund_amount": "10000.00",
                "reason": "Switched to Investor Beta",
            },
            "b1-switch",
        )
        self.assertEqual(switched.status_code, 201, switched.content)
        resp_row.refresh_from_db()
        self.assertEqual(resp_row.status, VehicleInvestorResponsibility.Status.SUPERSEDED)
        active_b = VehicleInvestorResponsibility.objects.get(
            tenant=self.company, vehicle=vehicle, status=VehicleInvestorResponsibility.Status.ACTIVE,
        )
        self.assertEqual(str(active_b.investor_id), inv_b)

        # Investor filter & financial position must follow Beta, not Alpha
        self.client.force_authenticate(user=self.accountant)
        list_a = self.client.get(self.v_path(f"vehicles/?investor_id={inv_a}"))
        list_b = self.client.get(self.v_path(f"vehicles/?investor_id={inv_b}"))
        self.assertEqual(list_a.data["count"], 0)
        self.assertEqual([row["id"] for row in list_b.data["results"]], [str(vehicle.pk)])
        pos = self.client.get(self.v_path(f"vehicles/{vehicle.pk}/financial-position/"))
        self.assertEqual(pos.data["investor_id"], inv_b)

        # Clear investor on purchase when no expense uses Beta -> responsibility deleted
        cleared = self.post_v(
            f"purchases/{purchase.data['id']}/corrections/",
            {
                "purchase_cost": "10000.00",
                "investor_id": None,
                "reason": "Convert to Company only",
            },
            "b1-clear",
        )
        self.assertEqual(cleared.status_code, 201, cleared.content)
        self.assertEqual(cleared.data["investor_fund_amount"], "0.00")
        self.assertFalse(
            VehicleInvestorResponsibility.objects.filter(
                tenant=self.company, vehicle=vehicle,
            ).exclude(status=VehicleInvestorResponsibility.Status.SUPERSEDED).exists()
        )
        self.assertEqual(
            VehicleInvestorResponsibility.objects.filter(
                tenant=self.company, vehicle=vehicle, status=VehicleInvestorResponsibility.Status.SUPERSEDED,
            ).count(),
            2,
        )

    def test_bug2_correct_purchase_funding_invariant_latest_split_and_db_constraint(self):
        inv_a = self.create_investor_with_fund("Investor Split", key_prefix="b2-a")
        # Company-only purchase cannot specify investor_fund_amount > 0 without investor_id
        v_co = self.create_vehicle("KL01B20001", key="b2-v1")
        p_co = self.post_v(
            "purchases/",
            {
                "vehicle_id": str(v_co.pk),
                "branch_id": str(self.branch_a.pk),
                "purchase_cost": "10000.00",
                "seller_name": "Co Motors",
                "running_capital_amount": "10000.00",
            },
            "b2-pco",
        )
        self.assertEqual(p_co.status_code, 201, p_co.content)
        bad_no_inv = self.post_v(
            f"purchases/{p_co.data['id']}/corrections/",
            {"purchase_cost": "10000.00", "investor_fund_amount": "4000.00", "reason": "Missing investor"},
            "b2-bad-no-inv",
        )
        self.assertEqual(bad_no_inv.status_code, 400, bad_no_inv.content)

        # Proportional split must use latest effective state (6000/8000 = 75%), NOT original (5000/10000 = 50%)
        v_split = self.create_vehicle("KL01B20002", key="b2-v2")
        p_split = self.post_v(
            "purchases/",
            {
                "vehicle_id": str(v_split.pk),
                "branch_id": str(self.branch_a.pk),
                "purchase_cost": "10000.00",
                "seller_name": "Split Motors",
                "investor_id": inv_a,
                "investor_fund_amount": "5000.00",
                "running_capital_amount": "5000.00",
            },
            "b2-psplit",
        )
        self.assertEqual(p_split.status_code, 201, p_split.content)
        c1 = self.post_v(
            f"purchases/{p_split.data['id']}/corrections/",
            {"purchase_cost": "8000.00", "investor_fund_amount": "6000.00", "reason": "Update to 75% fund"},
            "b2-c1",
        )
        self.assertEqual(c1.status_code, 201, c1.content)
        c2 = self.post_v(
            f"purchases/{p_split.data['id']}/corrections/",
            {"purchase_cost": "4000.00", "reason": "Halve cost"},
            "b2-c2",
        )
        self.assertEqual(c2.status_code, 201, c2.content)
        self.assertEqual(c2.data["investor_fund_amount"], "3000.00")
        self.assertEqual(c2.data["running_capital_amount"], "1000.00")

        # Clearing investor with positive explicit fund fails with 400
        bad_clear = self.post_v(
            f"purchases/{p_split.data['id']}/corrections/",
            {
                "purchase_cost": "4000.00",
                "investor_id": None,
                "investor_fund_amount": "500.00",
                "reason": "Invalid clear with positive fund",
            },
            "b2-bad-clear",
        )
        self.assertEqual(bad_clear.status_code, 400, bad_clear.content)

        # DB CheckConstraint rejects inconsistent investor override on VehiclePurchaseCorrection
        purchase_obj = VehiclePurchase.objects.get(pk=p_split.data["id"])
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                VehiclePurchaseCorrection.objects.create(
                    tenant=self.company,
                    purchase=purchase_obj,
                    branch=self.branch_a,
                    version=99,
                    previous_purchase_cost=Decimal("4000.00"),
                    purchase_cost=Decimal("4000.00"),
                    previous_investor_fund_amount=Decimal("3000.00"),
                    investor_fund_amount=Decimal("2000.00"),
                    previous_running_capital_amount=Decimal("1000.00"),
                    running_capital_amount=Decimal("2000.00"),
                    investor=None,
                    has_investor_override=True,
                    reason="DB constraint check",
                    effective_at=timezone.now(),
                    actor=self.accountant,
                    vehicle_module_revision=self.revisions["vehicle_management"],
                    investment_module_revision=self.revisions["investment"],
                    accounting_module_revision=self.revisions["accounting"],
                )

    def test_bug3_guards_move_after_sale_confirmed_investor_ended_and_exiting_investor(self):
        inv_a = self.create_investor_with_fund("Investor Guard A", key_prefix="b3-a")
        inv_b = self.create_investor_with_fund("Investor Guard B", key_prefix="b3-b")
        vehicle = self.create_vehicle("KL01B30001", key="b3-veh")
        purchase = self.post_v(
            "purchases/",
            {
                "vehicle_id": str(vehicle.pk),
                "branch_id": str(self.branch_a.pk),
                "purchase_cost": "5000.00",
                "seller_name": "Guard Seller",
                "investor_id": inv_a,
                "investor_fund_amount": "5000.00",
                "running_capital_amount": "0.00",
            },
            "b3-purch",
        )
        self.assertEqual(purchase.status_code, 201, purchase.content)
        sale = self.post_v(
            "sales/",
            {
                "vehicle_id": str(vehicle.pk),
                "branch_id": str(self.branch_a.pk),
                "sale_price": "4000.00",
                "buyer_name": "Guard Buyer",
                "buyer_phone": "9000000011",
            },
            "b3-sale",
        )
        self.assertEqual(sale.status_code, 201, sale.content)

        # Branch move after sale blocked with 409
        move = self.post_v(
            f"vehicles/{vehicle.pk}/branch-movements/",
            {"to_branch_id": str(self.branch_b.pk), "reason": "Transfer"},
            "b3-move",
        )
        self.assertEqual(move.status_code, 409, move.content)
        self.assertEqual(move.json()["code"], "VEHICLE_SOLD_MOVE_BLOCKED")

        # Collect sale & confirm reviewed Loss result
        rec = self.post_v(
            f"sales/{sale.data['id']}/receipts/",
            {"account_id": str(self.cash.pk), "amount": "4000.00", "reference": "B3-REC"},
            "b3-rec",
        )
        self.assertEqual(rec.status_code, 201, rec.content)
        self.client.force_authenticate(user=self.accountant)
        pos = self.client.get(self.v_path(f"vehicles/{vehicle.pk}/financial-position/"))
        conf = self.post_v(
            f"vehicles/{vehicle.pk}/financial-position/confirm/",
            {
                "expected_source_version": pos.data["source_version"],
                "investor_loss_amount": "1000.00",
                "company_loss_amount": "0.00",
                "reason": "Confirmed sale loss result",
            },
            "b3-conf",
        )
        self.assertEqual(conf.status_code, 201, conf.content)

        # Investor switch blocked after result confirmation
        switch_after_conf = self.post_v(
            f"purchases/{purchase.data['id']}/corrections/",
            {"purchase_cost": "5000.00", "investor_id": inv_b, "investor_fund_amount": "5000.00", "reason": "Switch"},
            "b3-switch-conf",
        )
        self.assertEqual(switch_after_conf.status_code, 409, switch_after_conf.content)

        # End responsibility & confirm funding changes are blocked thereafter
        end_resp = self.post_v(
            f"vehicles/{vehicle.pk}/investor-responsibility/end/",
            {"reason": "Close vehicle responsibility"},
            "b3-end",
        )
        self.assertEqual(end_resp.status_code, 200, end_resp.content)

        # Funding changes blocked after INVESTOR_RESPONSIBILITY_ENDED
        fund_after_end = self.post_v(
            f"purchases/{purchase.data['id']}/corrections/",
            {"purchase_cost": "5500.00", "investor_fund_amount": "5500.00", "reason": "After end"},
            "b3-after-end",
        )
        self.assertEqual(fund_after_end.status_code, 409, fund_after_end.content)
        self.assertEqual(fund_after_end.json()["code"], "INVESTOR_RESPONSIBILITY_ENDED")

        # Exiting investor cannot be assigned new funding via purchase correction
        v2 = self.create_vehicle("KL01B30002", key="b3-veh2")
        p2 = self.post_v(
            "purchases/",
            {
                "vehicle_id": str(v2.pk),
                "branch_id": str(self.branch_a.pk),
                "purchase_cost": "3000.00",
                "seller_name": "Co Seller",
                "running_capital_amount": "3000.00",
            },
            "b3-p2",
        )
        self.assertEqual(p2.status_code, 201, p2.content)
        self._set_module_state("investor_portal", CompanyModuleState.State.ENABLED)
        investor_user = make_user("b3-exit-investor", role="investor", tenant=self.company)
        self.client.force_authenticate(user=self.accountant)
        binding = self.client.post(
            self.i_path(f"investors/{inv_b}/portal-binding/"),
            {"account_id": str(investor_user.pk)},
            format="json",
            HTTP_IDEMPOTENCY_KEY="b3-inv-binding",
        )
        self.assertEqual(binding.status_code, 201, binding.content)
        self.client.force_authenticate(user=investor_user)
        exit_req = self.client.post(
            self.i_path("portal/self/exit-requests/"),
            {"terms_accepted": True},
            format="json",
            HTTP_IDEMPOTENCY_KEY="b3-inv-exit-req",
        )
        self.assertEqual(exit_req.status_code, 201, exit_req.content)
        assign_exiting = self.post_v(
            f"purchases/{p2.data['id']}/corrections/",
            {"purchase_cost": "3000.00", "investor_id": inv_b, "investor_fund_amount": "3000.00", "reason": "Exiting"},
            "b3-exiting",
        )
        self.assertEqual(assign_exiting.status_code, 409, assign_exiting.content)

    def test_bug4_create_purchase_accepts_optional_image(self):
        v = self.create_vehicle("KL01B40001", key="b4-veh")
        upload = SimpleUploadedFile("car.png", PNG_BYTES, content_type="image/png")
        result = create_purchase(
            actor=self.accountant,
            company_id=self.company.pk,
            vehicle_id=v.pk,
            branch_id=self.branch_a.pk,
            key="b4-create-purch-img",
            path=self.v_path("purchases/"),
            purchase_cost="4500.00",
            seller_name="Direct Img Seller",
            seller_phone="9876543210",
            investor_id=None,
            investor_fund_amount="0.00",
            running_capital_amount="4500.00",
            image=upload,
        )
        self.assertEqual(result.status, 201)
        v.refresh_from_db()
        self.assertTrue(bool(v.image))

    def test_bug8_and_bug15_expense_refund_guards_and_inventory_stock_return(self):
        product = InventoryProduct.objects.create(
            company=self.company,
            branch=self.branch_a,
            name="Brake Pad",
            sku="BP-1",
            purchase_price=Decimal("1000.00"),
            retail_price=Decimal("1200.00"),
            default_fitting_charge=Decimal("0.00"),
            stock_qty=Decimal("5.00"),
        )
        v = self.create_vehicle("KL01B80001", key="b8-veh")
        self.post_v(
            "purchases/",
            {
                "vehicle_id": str(v.pk),
                "branch_id": str(self.branch_a.pk),
                "purchase_cost": "10000.00",
                "seller_name": "Brake Seller",
                "running_capital_amount": "10000.00",
            },
            "b8-purch",
        )
        exp = self.post_v(
            f"vehicles/{v.pk}/expenses/",
            {
                "description": "Brake Pad fit",
                "inventory_product_id": str(product.pk),
                "inventory_quantity": "1.00",
                "inventory_price_type": "PURCHASE",
                "fitting_charge": "0.00",
            },
            "b8-exp",
        )
        self.assertEqual(exp.status_code, 201, exp.content)
        exp_id = exp.data["id"]

        # Bug #15: Refund before any payment rejected with VEHICLE_EXPENSE_NOT_PAID
        unpaid_ref = self.post_v(
            f"expenses/{exp_id}/refunds/",
            {"account_id": str(self.cash.pk), "amount": "500.00", "reference": "UNPAID-REF"},
            "b15-unpaid",
        )
        self.assertEqual(unpaid_ref.status_code, 409, unpaid_ref.content)
        self.assertEqual(unpaid_ref.json()["code"], "VEHICLE_EXPENSE_NOT_PAID")

        # Pay full 1000.00
        pay = self.post_v(
            f"expenses/{exp_id}/installments/",
            {"account_id": str(self.cash.pk), "amount": "1000.00", "reference": "PAY-1000"},
            "b8-pay",
        )
        self.assertEqual(pay.status_code, 201, pay.content)

        # Bug #8a: Partial refund (400.00 -> new_net_paid=600.00) must NOT restore stock
        ref1 = self.post_v(
            f"expenses/{exp_id}/refunds/",
            {"account_id": str(self.cash.pk), "amount": "400.00", "reference": "REF-400"},
            "b8-ref1",
        )
        self.assertEqual(ref1.status_code, 201, ref1.content)
        product.refresh_from_db()
        self.assertEqual(product.stock_qty, Decimal("4.00"))
        self.assertFalse(ref1.data["stock_returned"])

        # Bug #8b: Final refund (600.00 -> new_net_paid=0.00) restores stock and zeroes active cost/payable
        ref2 = self.post_v(
            f"expenses/{exp_id}/refunds/",
            {"account_id": str(self.cash.pk), "amount": "600.00", "reference": "REF-600"},
            "b8-ref2",
        )
        self.assertEqual(ref2.status_code, 201, ref2.content)
        product.refresh_from_db()
        self.assertEqual(product.stock_qty, Decimal("5.00"))
        self.assertTrue(
            StockMovement.objects.filter(
                vehicle_expense_id=exp_id,
                movement_type=StockMovement.MovementType.RETURN_IN,
            ).exists()
        )
        self.assertTrue(ref2.data["stock_returned"])
        self.assertEqual(ref2.data["amount"], "0.00")
        self.assertEqual(ref2.data["original_amount"], "1000.00")
        self.assertEqual(ref2.data["payable"], "0.00")

        self.client.force_authenticate(user=self.accountant)
        reg = self.client.get(self.v_path("register-summary/"))
        self.assertEqual(reg.data["results"][0]["total_cost"], "10000.00")

    def test_bug10_vehicle_image_rejects_empty_and_spoofed_magic_bytes(self):
        self.client.force_authenticate(user=self.accountant)
        bad_cases = [
            ("empty.png", b"", "image/png"),
            ("spoof.webp", b"<html>not webp</html>", "image/webp"),
            ("mismatch.jpg", PNG_BYTES, "image/jpeg"),
        ]
        for idx, (fname, raw, ctype) in enumerate(bad_cases):
            resp = self.client.post(
                self.v_path("vehicles/"),
                {
                    "branch_id": str(self.branch_a.pk),
                    "registration": f"KL01BAD0{idx}",
                    "model": "Spoof Test",
                    "image": SimpleUploadedFile(fname, raw, content_type=ctype),
                },
                HTTP_IDEMPOTENCY_KEY=f"b10-bad-{idx}",
            )
            self.assertEqual(resp.status_code, 400, f"{fname}: {resp.content}")

        for idx, (fname, raw, ctype) in enumerate([
            ("ok.png", PNG_BYTES, "image/png"),
            ("ok.jpg", JPEG_BYTES, "image/jpeg"),
            ("ok.webp", WEBP_BYTES, "image/webp"),
        ]):
            resp = self.client.post(
                self.v_path("vehicles/"),
                {
                    "branch_id": str(self.branch_a.pk),
                    "registration": f"KL01OK0{idx}",
                    "model": "Valid Image",
                    "image": SimpleUploadedFile(fname, raw, content_type=ctype),
                },
                HTTP_IDEMPOTENCY_KEY=f"b10-ok-{idx}",
            )
            self.assertEqual(resp.status_code, 201, f"{fname}: {resp.content}")

    def test_bug12_projection_search_and_sales_investor_filter_use_effective_corrections(self):
        inv_a = self.create_investor_with_fund("Old Investor", key_prefix="b12-a")
        inv_b = self.create_investor_with_fund("New Investor", key_prefix="b12-b")
        v = self.create_vehicle("KL01B1201", key="b12-veh")
        p = self.post_v(
            "purchases/",
            {
                "vehicle_id": str(v.pk),
                "branch_id": str(self.branch_a.pk),
                "purchase_cost": "6000.00",
                "seller_name": "Old Seller Corp",
                "investor_id": inv_a,
                "investor_fund_amount": "6000.00",
                "running_capital_amount": "0.00",
            },
            "b12-purch",
        )
        self.assertEqual(p.status_code, 201, p.content)
        c = self.post_v(
            f"purchases/{p.data['id']}/corrections/",
            {
                "purchase_cost": "6000.00",
                "seller_name": "Corrected Seller Motors",
                "investor_id": inv_b,
                "investor_fund_amount": "6000.00",
                "reason": "Corrected seller and investor",
            },
            "b12-corr",
        )
        self.assertEqual(c.status_code, 201, c.content)

        self.client.force_authenticate(user=self.accountant)
        by_new_seller = self.client.get(self.v_path("register-summary/?search=Corrected Seller Motors"))
        self.assertEqual(by_new_seller.data["count"], 1)
        self.assertEqual(by_new_seller.data["results"][0]["person"], "New Investor")

        by_old_seller = self.client.get(self.v_path("register-summary/?search=Old Seller Corp"))
        self.assertEqual(by_old_seller.data["count"], 0)

        sale = self.post_v(
            "sales/",
            {
                "vehicle_id": str(v.pk),
                "branch_id": str(self.branch_a.pk),
                "sale_price": "8000.00",
                "buyer_name": "Buyer Twelve",
                "buyer_phone": "9000000012",
            },
            "b12-sale",
        )
        self.assertEqual(sale.status_code, 201, sale.content)

        sales_new = self.client.get(self.v_path(f"sales/?investor_id={inv_b}"))
        sales_old = self.client.get(self.v_path(f"sales/?investor_id={inv_a}"))
        self.assertEqual(sales_new.data["count"], 1)
        self.assertEqual(sales_old.data["count"], 0)

    def test_bug14_company_only_corrections_and_refunds_work_when_investment_off(self):
        v = self.create_vehicle("KL01B1401", key="b14-veh")
        p = self.post_v(
            "purchases/",
            {
                "vehicle_id": str(v.pk),
                "branch_id": str(self.branch_a.pk),
                "purchase_cost": "8000.00",
                "seller_name": "Co Seller",
                "running_capital_amount": "8000.00",
            },
            "b14-purch",
        )
        self.assertEqual(p.status_code, 201, p.content)
        exp = self.post_v(
            f"vehicles/{v.pk}/expenses/",
            {"description": "Paint touchup", "amount": "1200.00"},
            "b14-exp",
        )
        self.assertEqual(exp.status_code, 201, exp.content)
        exp_pay = self.post_v(
            f"expenses/{exp.data['id']}/installments/",
            {"account_id": str(self.cash.pk), "amount": "1200.00", "reference": "B14-PAY"},
            "b14-exp-pay",
        )
        self.assertEqual(exp_pay.status_code, 201, exp_pay.content)

        # Turn INVESTMENT module OFF
        self._set_module_state("investment", CompanyModuleState.State.DISABLED)

        # Company-only purchase correction succeeds with investment_module_revision=None
        p_corr = self.post_v(
            f"purchases/{p.data['id']}/corrections/",
            {"purchase_cost": "7500.00", "reason": "Co purchase adjustment with Inv OFF"},
            "b14-pcorr",
        )
        self.assertEqual(p_corr.status_code, 201, p_corr.content)
        self.assertIsNone(
            VehiclePurchaseCorrection.objects.get(pk=p_corr.data["correction_id"]).investment_module_revision_id
        )

        # Company-only expense correction succeeds with investment_module_revision=None
        e_corr = self.post_v(
            f"expenses/{exp.data['id']}/corrections/",
            {"amount": "1500.00", "reason": "Co expense increase with Inv OFF"},
            "b14-ecorr",
        )
        self.assertEqual(e_corr.status_code, 201, e_corr.content)
        self.assertIsNone(
            VehicleExpenseCorrection.objects.get(pk=e_corr.data["correction_id"]).investment_module_revision_id
        )

        # Company-only expense refund succeeds with investment_module_revision=None
        e_ref = self.post_v(
            f"expenses/{exp.data['id']}/refunds/",
            {"account_id": str(self.cash.pk), "amount": "300.00", "reference": "B14-REF"},
            "b14-eref",
        )
        self.assertEqual(e_ref.status_code, 201, e_ref.content)
        self.assertIsNone(
            VehicleExpenseRefund.objects.get(pk=e_ref.data["refund_id"]).investment_module_revision_id
        )

    def test_bug16_and_bug18_stock_cost_visibility_and_completed_stock_job_kpis(self):
        # Stock vehicle in branch_b (accessible to self.branch_accountant)
        v_stock = self.create_vehicle("KL01B1601", branch=self.branch_b, key="b16-stock")
        p_stock = self.post_v(
            "purchases/",
            {
                "vehicle_id": str(v_stock.pk),
                "branch_id": str(self.branch_b.pk),
                "purchase_cost": "12000.00",
                "seller_name": "West Seller",
                "running_capital_amount": "12000.00",
            },
            "b16-purch",
        )
        self.assertEqual(p_stock.status_code, 201, p_stock.content)

        # Unrelated Customer Vehicle had a GarageJob in branch_a and moved to branch_b
        v_cust = self.create_vehicle("KL01B1602", branch=self.branch_a, key="b16-cust")
        GarageJob.objects.create(
            tenant=self.company,
            vehicle=v_cust,
            branch=self.branch_a,
            context=GarageJob.Context.EXTERNAL_CUSTOMER,
            contact_name="Customer",
            contact_phone="9847000016",
            created_by=self.accountant,
            module_revision=self.revisions["garage"],
        )
        self.post_v(
            f"vehicles/{v_cust.pk}/branch-movements/",
            {"to_branch_id": str(self.branch_b.pk), "reason": "Service branch move"},
            "b16-move-cust",
        )

        # Bug #16: Branch accountant on branch_b still sees stock_total_cost = 12000.00
        self.client.force_authenticate(user=self.branch_accountant)
        reg = self.client.get(self.v_path("register-summary/"))
        self.assertEqual(reg.status_code, 200, reg.content)
        self.assertEqual(reg.data["summary"]["stock_total_cost"], "12000.00")

        # Bug #18: Stock vehicle with COMPLETED stock garage job should not remain under status=purchased
        completed_job = GarageJob.objects.create(
            tenant=self.company,
            vehicle=v_stock,
            branch=self.branch_b,
            context=GarageJob.Context.STOCK,
            created_by=self.accountant,
            module_revision=self.revisions["garage"],
        )
        completed_res = change_garage_job_status(
            actor=self.branch_accountant,
            company_id=self.company.pk,
            job_id=completed_job.pk,
            status=GarageJob.Status.COMPLETED,
            expected_version=0,
            key="b18-complete-job",
            path=f"/api/v1/tenants/{self.company.pk}/garage/jobs/{completed_job.pk}/status/",
        )
        self.assertEqual(completed_res.status, 200)

        self.client.force_authenticate(user=self.accountant)
        reg_purchased = self.client.get(self.v_path("register-summary/?status=purchased"))
        self.assertEqual(reg_purchased.status_code, 200, reg_purchased.content)
        self.assertEqual(reg_purchased.data["count"], 0)
        self.assertEqual(reg_purchased.data["summary"]["purchased"], 0)
        self.assertEqual(reg_purchased.data["summary"]["stock_purchased"], 0)
