from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from rest_framework.test import APIClient
from django.test import TransactionTestCase

from apps.accounts.audit import record_event
from apps.accounts.models import CompanyRoleGrant
from apps.accounts.tests.test_users import make_user
from apps.accounting.models import AccountMovement, AccountingAccount, AccountingCategory, AccountingEvent
from apps.investment.models import (
    Investor,
    InvestorExitRequest,
    InvestorExitRequestHistory,
    InvestorFundCredit,
    InvestorFundUseAdjustment,
    InvestorProfitShareAgreement,
    InvestorVehicleProfitPayment,
    VehicleCapitalRecovery,
    VehicleCapitalRecoveryReversal,
    VehicleResultConfirmation,
)
from apps.tenants.models import Branch, CompanyModuleState, Tenant
from apps.vehicles.models import Vehicle, VehicleExpense, VehicleExpenseCorrection, VehicleExpenseReversal, VehicleInvestorResponsibility
from apps.vehicles.services import create_stock_vehicle_with_purchase


class VehicleExpenseEditReversalTests(TransactionTestCase):
    def setUp(self):
        self.company = Tenant.objects.create(name="Edit Rev Co", slug="p5-edit-rev-co")
        self.branch = Branch.objects.create(tenant=self.company, name="Central")
        self.accountant = make_user("p5-edit-rev-accountant", role="accountant", tenant=self.company)
        membership = self.accountant.tenant_memberships.get(tenant=self.company)
        CompanyRoleGrant.objects.create(
            membership=membership,
            role=CompanyRoleGrant.Role.ACCOUNTANT,
            branch=self.branch,
            assigned_by=self.accountant,
        )
        for code in ("vehicle_management", "accounting", "investment"):
            CompanyModuleState.objects.create(
                tenant=self.company,
                module_code=code,
                state=CompanyModuleState.State.ENABLED,
                version=1,
                effective_from=timezone.now(),
                changed_by=self.accountant,
            )
        self.cash = AccountingAccount.objects.create(
            tenant=self.company,
            account_type=AccountingAccount.AccountType.CASH,
            label="Till",
            created_by=self.accountant,
        )
        self.cat_one = AccountingCategory.objects.create(
            tenant=self.company,
            kind=AccountingCategory.Kind.VEHICLE_EXPENSE,
            label="Mechanical",
            created_by=self.accountant,
        )
        self.cat_two = AccountingCategory.objects.create(
            tenant=self.company,
            kind=AccountingCategory.Kind.VEHICLE_EXPENSE,
            label="Electrical",
            created_by=self.accountant,
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.accountant)

    def _post(self, url, body, key):
        return self.client.post(f"/api/v1/tenants/{self.company.pk}/{url}", body, format="json", HTTP_IDEMPOTENCY_KEY=key)

    def _get(self, url):
        return self.client.get(f"/api/v1/tenants/{self.company.pk}/{url}")

    def _setup_investor_funded_vehicle(self, *, reg="KL 13 C 2705", purchase_cost="329000.00", credit_amount="400000.00"):
        inv = self._post("investment/investors/", {"name": "Marwan"}, f"inv-{reg}")
        self.assertEqual(inv.status_code, 201, inv.content)
        investor_id = inv.data["id"]
        agr = self._post(
            f"investment/investors/{investor_id}/profit-share-agreements/",
            {"effective_at": (timezone.now() - timedelta(days=30)).isoformat(), "share_percentage": "33.0000"},
            f"agr-{reg}",
        )
        self.assertEqual(agr.status_code, 201, agr.content)
        credit = self._post(
            "investment/fund/credits/",
            {
                "investor_id": investor_id,
                "branch_id": str(self.branch.pk),
                "account_id": str(self.cash.pk),
                "amount": credit_amount,
                "reference": f"CR-{reg}",
                "effective_at": (timezone.now() - timedelta(days=20)).isoformat(),
            },
            f"cr-{reg}",
        )
        self.assertEqual(credit.status_code, 201, credit.content)
        stock = create_stock_vehicle_with_purchase(
            actor=self.accountant,
            company_id=self.company.pk,
            key=f"veh-{reg}",
            path=f"/api/v1/tenants/{self.company.pk}/vehicle-management/stock-vehicles/",
            branch_id=self.branch.pk,
            registration=reg,
            model="Car",
            purchase_cost=purchase_cost,
            seller_name="Seller",
            seller_phone="9000000000",
            purchased_at=timezone.now() - timedelta(days=15),
            investor_id=investor_id,
            investor_fund_amount=purchase_cost,
            running_capital_amount="0.00",
            initial_payment_amount=purchase_cost,
            initial_payment_account_id=self.cash.pk,
        )
        return stock.body["vehicle"]["id"], investor_id

    def test_multi_field_expense_edit_updates_fields_and_releases_investor_fund(self):
        vehicle_id, investor_id = self._setup_investor_funded_vehicle(reg="KL 11 E 1001", purchase_cost="100000.00", credit_amount="150000.00")
        exp = self._post(
            f"vehicle-management/vehicles/{vehicle_id}/expenses/",
            {
                "amount": "10000.00",
                "category_id": str(self.cat_one.pk),
                "description": "investor share",
                "investor_id": investor_id,
                "effective_at": (timezone.now() - timedelta(days=5)).isoformat(),
            },
            "exp-create-1",
        )
        self.assertEqual(exp.status_code, 201, exp.content)
        exp_id = exp.data["id"]

        new_date = (timezone.now() - timedelta(days=3)).replace(microsecond=0).isoformat()
        edit = self._post(
            f"vehicle-management/expenses/{exp_id}/corrections/",
            {
                "amount": "8000.00",
                "category_id": str(self.cat_two.pk),
                "description": "Electrical work",
                "effective_at": new_date,
                "company_only": True,
                "reason": "Reassign category and company capital",
            },
            "exp-edit-1",
        )
        self.assertEqual(edit.status_code, 201, edit.content)
        self.assertEqual(edit.data["amount"], "8000.00")
        self.assertEqual(edit.data["category_id"], str(self.cat_two.pk))
        self.assertEqual(edit.data["category_name"], "Electrical")
        self.assertEqual(edit.data["description"], "Electrical work")
        self.assertIsNone(edit.data["investor_id"])
        self.assertEqual(edit.data["investor_fund_amount"], "0.00")
        self.assertEqual(edit.data["running_capital_amount"], "8000.00")

        corr = VehicleExpenseCorrection.objects.get(expense_id=exp_id)
        self.assertTrue(corr.has_category_override)
        self.assertTrue(corr.has_description_override)
        self.assertTrue(corr.has_investor_override)
        self.assertIsNotNone(corr.new_effective_at)
        released = InvestorFundUseAdjustment.objects.filter(expense_correction=corr).aggregate(total=Sum("amount_delta"))["total"]
        self.assertEqual(released, Decimal("-10000.00"))

    def test_paid_expense_reversal_restores_cash_and_reconciles_recovery_and_confirmed_profit(self):
        vehicle_id, investor_id = self._setup_investor_funded_vehicle(reg="KL 13 C 2705", purchase_cost="329000.00", credit_amount="400000.00")
        exp = self._post(
            f"vehicle-management/vehicles/{vehicle_id}/expenses/",
            {
                "amount": "10000.00",
                "description": "investor share",
                "investor_id": investor_id,
                "effective_at": (timezone.now() - timedelta(days=5)).isoformat(),
            },
            "exp-kl13",
        )
        self.assertEqual(exp.status_code, 201, exp.content)
        exp_id = exp.data["id"]

        pay = self._post(
            f"vehicle-management/expenses/{exp_id}/installments/",
            {"account_id": str(self.cash.pk), "amount": "10000.00", "reference": "PAY-KL13-1", "effective_at": (timezone.now() - timedelta(days=4)).isoformat()},
            "pay-kl13",
        )
        self.assertEqual(pay.status_code, 201, pay.content)

        sale = self._post(
            "vehicle-management/sales/",
            {
                "vehicle_id": vehicle_id,
                "branch_id": str(self.branch.pk),
                "sale_price": "352000.00",
                "buyer_name": "Buyer",
                "buyer_phone": "9999999999",
                "sold_at": (timezone.now() - timedelta(days=2)).isoformat(),
                "initial_receipt_amount": "352000.00",
                "initial_receipt_account_id": str(self.cash.pk),
                "initial_receipt_reference": "SALE-KL13",
            },
            "sale-kl13",
        )
        self.assertEqual(sale.status_code, 201, sale.content)
        sale_id = sale.data["id"]

        pos_before = self._get(f"vehicle-management/vehicles/{vehicle_id}/financial-position/").data
        rec = self._post(
            f"investment/sales/{sale_id}/capital-recoveries/",
            {"expected_source_version": pos_before["source_version"], "reason": "Recover 339k"},
            "rec-kl13",
        )
        self.assertEqual(rec.status_code, 201, rec.content)

        pos_mid = self._get(f"vehicle-management/vehicles/{vehicle_id}/financial-position/").data
        conf = self._post(
            f"vehicle-management/vehicles/{vehicle_id}/financial-position/confirm/",
            {"expected_source_version": pos_mid["source_version"], "reason": "Initial confirm 13k profit"},
            "conf-kl13",
        )
        self.assertEqual(conf.status_code, 201, conf.content)
        self.assertEqual(conf.data["result_amount"], "13000.00")

        cash_before = AccountMovement.objects.filter(tenant=self.company, account=self.cash).aggregate(total=Sum("delta"))["total"]

        # Reverse the mistaken 10,000 investor share expense!
        rev = self._post(
            f"vehicle-management/expenses/{exp_id}/reverse/",
            {"reason": "Mistaken monthly interim payout"},
            "rev-kl13",
        )
        self.assertEqual(rev.status_code, 201, rev.content)
        self.assertTrue(rev.data["is_reversed"])
        self.assertEqual(rev.data["amount"], "0.00")
        self.assertEqual(len(rev.data["payment_reversal_event_ids"]), 1)
        self.assertEqual(len(rev.data["reversed_recovery_ids"]), 1)
        self.assertIsNotNone(rev.data["recreated_recovery_id"])
        self.assertIsNotNone(rev.data["reconfirmed_result_id"])

        # Cash restored by +10,000 from expense payment reversal!
        cash_after = AccountMovement.objects.filter(tenant=self.company, account=self.cash).aggregate(total=Sum("delta"))["total"]
        self.assertEqual(cash_after - cash_before, Decimal("10000.00"))

        # Vehicle financial position & result updated: 329k cost, 23k profit, 7,590 Investor / 15,410 Company!
        pos_after = self._get(f"vehicle-management/vehicles/{vehicle_id}/financial-position/").data
        self.assertEqual(pos_after["vehicle_expense_cost"], "0.00")
        self.assertEqual(pos_after["total_vehicle_cost"], "329000.00")
        self.assertEqual(pos_after["calculated_result"], "23000.00")
        self.assertTrue(pos_after["capital_recovery"]["is_current"])
        self.assertEqual(pos_after["capital_recovery"]["investor_principal"], "329000.00")
        self.assertTrue(pos_after["confirmed_result"]["is_current"])
        self.assertEqual(pos_after["confirmed_result"]["investor_share_amount"], "7590.00")
        self.assertEqual(pos_after["confirmed_result"]["company_share_amount"], "15410.00")

        # Double-reversal blocked!
        rev_again = self._post(
            f"vehicle-management/expenses/{exp_id}/reverse/",
            {"reason": "Second attempt"},
            "rev-kl13-again",
        )
        self.assertEqual(rev_again.status_code, 409, rev_again.content)

    def test_post_confirmation_blocks_when_profit_paid_or_investor_in_exit(self):
        vehicle_id, investor_id = self._setup_investor_funded_vehicle(reg="KL 11 F 9001", purchase_cost="100000.00", credit_amount="150000.00")
        exp = self._post(
            f"vehicle-management/vehicles/{vehicle_id}/expenses/",
            {"amount": "5000.00", "description": "Repair", "investor_id": investor_id},
            "exp-blk",
        )
        exp_id = exp.data["id"]
        sale = self._post(
            "vehicle-management/sales/",
            {
                "vehicle_id": vehicle_id,
                "branch_id": str(self.branch.pk),
                "sale_price": "125000.00",
                "buyer_name": "Buyer",
                "buyer_phone": "9999999999",
                "sold_at": timezone.now().isoformat(),
                "initial_receipt_amount": "125000.00",
                "initial_receipt_account_id": str(self.cash.pk),
                "initial_receipt_reference": "SALE-BLK",
            },
            "sale-blk",
        )
        sale_id = sale.data["id"]
        pos = self._get(f"vehicle-management/vehicles/{vehicle_id}/financial-position/").data
        self._post(f"investment/sales/{sale_id}/capital-recoveries/", {"expected_source_version": pos["source_version"], "reason": "Rec"}, "rec-blk")
        pos = self._get(f"vehicle-management/vehicles/{vehicle_id}/financial-position/").data
        conf = self._post(
            f"vehicle-management/vehicles/{vehicle_id}/financial-position/confirm/",
            {"expected_source_version": pos["source_version"], "reason": "Conf"},
            "conf-blk",
        )
        self.assertEqual(conf.status_code, 201, conf.content)

        # Profit Paid blocks expense reversal
        pay_profit = self._post(
            f"investment/vehicle-results/{conf.data['id']}/profit-payments/",
            {"account_id": str(self.cash.pk), "amount": "1000.00", "effective_at": timezone.now().isoformat()},
            "pay-profit-blk",
        )
        self.assertEqual(pay_profit.status_code, 201, pay_profit.content)
        blocked_profit = self._post(f"vehicle-management/expenses/{exp_id}/reverse/", {"reason": "After profit paid"}, "rev-profit")
        self.assertEqual(blocked_profit.status_code, 409, blocked_profit.content)

        # Investor Exit active blocks expense reversal
        inv_rev = CompanyModuleState.objects.get(tenant=self.company, module_code="investment")
        portal_rev, _ = CompanyModuleState.objects.get_or_create(
            tenant=self.company, module_code="investor_portal",
            defaults={
                "state": CompanyModuleState.State.ENABLED,
                "version": 1,
                "effective_from": timezone.now(),
                "changed_by": self.accountant,
            },
        )
        with transaction.atomic():
            exit_req = InvestorExitRequest.objects.create(
                tenant=self.company,
                investor_id=investor_id,
                terms_version="v1",
                requested_by=self.accountant,
                investment_module_revision=inv_rev,
                portal_module_revision=portal_rev,
            )
            InvestorExitRequestHistory.objects.create(
                tenant=self.company,
                exit_request=exit_req,
                version=1,
                action=InvestorExitRequestHistory.Action.SUBMITTED,
                new_status=exit_req.status,
                actor=self.accountant,
            )
            record_event(
                action="investor.portal.exit.request",
                actor=self.accountant,
                subject=self.accountant,
                company=self.company,
                resource=exit_req,
                metadata={
                    "exit_request_id": str(exit_req.pk),
                    "investor_id": str(investor_id),
                    "terms_version": "v1",
                    "status": exit_req.status,
                },
            )
        blocked_exit = self._post(f"vehicle-management/expenses/{exp_id}/reverse/", {"reason": "During exit"}, "rev-exit")
        self.assertEqual(blocked_exit.status_code, 409, blocked_exit.content)

    def test_investor_switch_and_reversal_supersedes_responsibility_and_allows_v2_edit(self):
        # Setup Company-only purchased vehicle + two investors
        veh_res = create_stock_vehicle_with_purchase(
            actor=self.accountant,
            company_id=self.company.pk,
            key="veh-co-1",
            path=f"/api/v1/tenants/{self.company.pk}/vehicle-management/stock-vehicles/",
            branch_id=self.branch.pk,
            registration="KL 07 AB 1234",
            model="Swift",
            purchase_cost="100000.00",
            seller_name="Seller",
            seller_phone="9999999999",
            investor_fund_amount="0.00",
            running_capital_amount="100000.00",
            purchased_at=timezone.now() - timedelta(days=10),
            initial_payment_amount="100000.00",
            initial_payment_account_id=self.cash.pk,
        )
        vehicle_id = veh_res.body["vehicle"]["id"]

        inv_a = self._post("investment/investors/", {"name": "Investor A"}, "inv-a").data["id"]
        inv_b = self._post("investment/investors/", {"name": "Investor B"}, "inv-b").data["id"]
        for idx, inv_id in enumerate((inv_a, inv_b), start=1):
            self._post(
                f"investment/investors/{inv_id}/fund-credits/",
                {
                    "branch_id": str(self.branch.pk),
                    "account_id": str(self.cash.pk),
                    "amount": "50000.00",
                    "reference": f"CR-SW-{idx}",
                    "effective_at": (timezone.now() - timedelta(days=9)).isoformat(),
                },
                f"cred-sw-{idx}",
            )

        exp = self._post(
            f"vehicle-management/vehicles/{vehicle_id}/expenses/",
            {"amount": "5000.00", "description": "Paint", "investor_id": inv_a},
            "exp-sw-1",
        )
        self.assertEqual(exp.status_code, 201, exp.content)
        exp_id = exp.data["id"]
        self.assertEqual(
            VehicleInvestorResponsibility.objects.filter(
                tenant=self.company, vehicle_id=vehicle_id, investor_id=inv_a,
                status=VehicleInvestorResponsibility.Status.ACTIVE,
            ).count(),
            1,
        )

        # v1: Switch Investor A -> Company-only
        v1 = self._post(
            f"vehicle-management/expenses/{exp_id}/corrections/",
            {"company_only": True, "investor_id": None, "reason": "Move to company"},
            "corr-sw-v1",
        )
        self.assertEqual(v1.status_code, 201, v1.content)
        self.assertIsNone(v1.data["investor_id"])
        self.assertEqual(
            VehicleInvestorResponsibility.objects.filter(
                tenant=self.company, vehicle_id=vehicle_id,
                status=VehicleInvestorResponsibility.Status.ACTIVE,
            ).count(),
            0,
        )

        # v2: Subsequent edit on Company-only expense must succeed
        v2 = self._post(
            f"vehicle-management/expenses/{exp_id}/corrections/",
            {"amount": "6000.00", "description": "Paint updated", "reason": "Adjust cost"},
            "corr-sw-v2",
        )
        self.assertEqual(v2.status_code, 201, v2.content)
        self.assertEqual(v2.data["amount"], "6000.00")

        # v3: Switch Company-only -> Investor B
        v3 = self._post(
            f"vehicle-management/expenses/{exp_id}/corrections/",
            {"investor_id": inv_b, "company_only": False, "reason": "Assign Investor B"},
            "corr-sw-v3",
        )
        self.assertEqual(v3.status_code, 201, v3.content)
        self.assertEqual(v3.data["investor_id"], inv_b)
        resp_b = VehicleInvestorResponsibility.objects.get(
            tenant=self.company, vehicle_id=vehicle_id, investor_id=inv_b,
            status=VehicleInvestorResponsibility.Status.ACTIVE,
        )
        self.assertEqual(resp_b.vehicle_module_revision.module_code, "vehicle_management")

        # Reversing sole investor expense supersedes Investor B responsibility
        rev = self._post(
            f"vehicle-management/expenses/{exp_id}/reverse/",
            {"reason": "Reverse sole investor expense"},
            "rev-sw-1",
        )
        self.assertEqual(rev.status_code, 201, rev.content)
        self.assertEqual(
            VehicleInvestorResponsibility.objects.filter(
                tenant=self.company, vehicle_id=vehicle_id,
                status=VehicleInvestorResponsibility.Status.ACTIVE,
            ).count(),
            0,
        )

    def test_reports_exclude_reversed_expenses_and_reversed_recoveries(self):
        from apps.common.business_scope import business_scope
        from apps.tenants.reports import _build_investor_fund_report, _build_running_capital, _build_vehicle_cost

        vehicle_id, investor_id = self._setup_investor_funded_vehicle(
            reg="KL 11 R 7777", purchase_cost="100000.00", credit_amount="200000.00",
        )
        exp = self._post(
            f"vehicle-management/vehicles/{vehicle_id}/expenses/",
            {"amount": "10000.00", "description": "Mistaken", "investor_id": investor_id},
            "exp-rep-1",
        )
        exp_id = exp.data["id"]
        sale = self._post(
            "vehicle-management/sales/",
            {
                "vehicle_id": vehicle_id,
                "branch_id": str(self.branch.pk),
                "sale_price": "120000.00",
                "buyer_name": "Buyer",
                "buyer_phone": "9999999999",
                "sold_at": timezone.now().isoformat(),
                "initial_receipt_amount": "120000.00",
                "initial_receipt_account_id": str(self.cash.pk),
                "initial_receipt_reference": "SALE-REP",
            },
            "sale-rep-1",
        )
        sale_id = sale.data["id"]
        pos = self._get(f"vehicle-management/vehicles/{vehicle_id}/financial-position/").data
        self._post(f"investment/sales/{sale_id}/capital-recoveries/", {"expected_source_version": pos["source_version"], "reason": "Rec"}, "rec-rep-1")
        rev = self._post(f"vehicle-management/expenses/{exp_id}/reverse/", {"reason": "Reverse mistaken"}, "rev-rep-1")
        self.assertEqual(rev.status_code, 201, rev.content)

        scope = business_scope(actor=self.accountant, company=self.company)
        rc = _build_running_capital(company=self.company, scope=scope, branch=None, starts_at=None, ends_at=None)
        vc = _build_vehicle_cost(company=self.company, scope=scope, branch=None, starts_at=None, ends_at=None)
        ifr = _build_investor_fund_report(company=self.company, scope=scope, branch=None, starts_at=None, ends_at=None)
        self.assertEqual(vc["rows"][0]["net_expenses"], "0.00")
        self.assertEqual(rc["rows"][0]["deployed"], "0.00")
        self.assertEqual(ifr["rows"][0]["deployed"], "0.00")
        self.assertEqual(ifr["rows"][0]["available"], "200000.00")
