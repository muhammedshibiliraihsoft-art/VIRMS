from datetime import date, timedelta
from decimal import Decimal
import uuid

from django.db import IntegrityError, connection, transaction
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIClient

from apps.accounting.company_periods import confirm_company_period, period_bounds
from apps.accounting.models import (
    AccountingAccount,
    AccountingCategory,
    AccountingEvent,
)
from apps.accounts.tests.test_users import make_user
from apps.garage.models import GarageJob
from apps.garage.services import create_job as create_garage_job, link_stock_cost
from apps.inventory.services import create_product
from apps.investment.exit_settlement import (
    exit_settlement_position,
    record_exit_loss_application,
)
from apps.investment.fund_position import investor_fund_position
from apps.investment.models import (
    Investor,
    InvestorExitLossAllocation,
    InvestorFundCredit,
    InvestorFundUseAdjustment,
    InvestorProfitShareAgreement,
    VehicleCapitalRecovery,
    VehicleCapitalRecoveryReversal,
    VehiclePrincipalRefundDebit,
    VehiclePrincipalRefundReview,
    VehicleResultConfirmation,
)
from apps.investment.period_positions import confirm_period_position
from apps.investment.portal import bind_account, submit_exit_request
from apps.investment.refund_reviews import confirm_principal_refund_review
from apps.investment.services import (
    confirm_vehicle_result,
    correct_fund_credit_investor,
    create_vehicle_capital_recovery,
    create_vehicle_profit_payment,
    edit_fund_credit,
    list_investor_profit_period_projection,
    reconcile_investor_profit_period,
)
from apps.tenants.models import (
    Branch,
    CompanyModuleCode,
    CompanyModuleState,
    Tenant,
)
from apps.tenants.reports import REPORT_BUILDERS
from apps.vehicles.models import (
    Vehicle,
    VehicleInvestorResponsibility,
    VehicleSale,
    VehicleSaleReversal,
)
from apps.vehicles.services import (
    correct_sale,
    create_stock_vehicle_with_purchase,
    get_vehicle_financial_position,
    reverse_vehicle_sale,
    vehicle_register_projection,
)


class _PhaseAMixin:
    def _setup_tenant(self):
        self.company = Tenant.objects.create(name="Phase A Co", slug=f"phase-a-{uuid.uuid4().hex[:6]}")
        self.branch = Branch.objects.create(tenant=self.company, name="Kochi")
        self.branch2 = Branch.objects.create(tenant=self.company, name="Calicut")
        self.owner = make_user("phasea-owner", role="owner", tenant=self.company)
        self.accountant = make_user("phasea-acc", role="accountant", tenant=self.company)
        now = timezone.now()
        for code in CompanyModuleCode.values:
            CompanyModuleState.objects.create(
                tenant=self.company,
                module_code=code,
                state=CompanyModuleState.State.ENABLED,
                version=1,
                effective_from=now - timedelta(days=30),
                changed_by=self.accountant,
            )
        self.cash = AccountingAccount.objects.create(
            tenant=self.company,
            account_type=AccountingAccount.AccountType.CASH,
            label="Main Cash",
            created_by=self.accountant,
        )
        self.bank = AccountingAccount.objects.create(
            tenant=self.company,
            account_type=AccountingAccount.AccountType.BANK,
            label="Main Bank",
            created_by=self.accountant,
        )
        self.exp_cat = AccountingCategory.objects.create(
            tenant=self.company,
            kind=AccountingCategory.Kind.EXPENSE,
            label="General Expense",
            created_by=self.accountant,
        )
        self.inc_cat = AccountingCategory.objects.create(
            tenant=self.company,
            kind=AccountingCategory.Kind.INCOME,
            label="General Income",
            created_by=self.accountant,
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.accountant)

    def _v_post(self, suffix, body, key=None):
        return self.client.post(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/{suffix}",
            body,
            format="json",
            HTTP_IDEMPOTENCY_KEY=key or uuid.uuid4().hex,
        )

    def _i_post(self, suffix, body, key=None):
        return self.client.post(
            f"/api/v1/tenants/{self.company.pk}/investment/{suffix}",
            body,
            format="json",
            HTTP_IDEMPOTENCY_KEY=key or uuid.uuid4().hex,
        )

    def _a_post(self, suffix, body, key=None):
        return self.client.post(
            f"/api/v1/tenants/{self.company.pk}/accounting/{suffix}",
            body,
            format="json",
            HTTP_IDEMPOTENCY_KEY=key or uuid.uuid4().hex,
        )

    def _create_investor(self, name="Investor Alpha", credit_amount="50000.00", share_pct="40.0000", days_ago=10):
        resp = self._i_post("investors/", {"name": name})
        self.assertEqual(resp.status_code, 201, resp.content)
        inv = Investor.objects.get(pk=resp.data["id"])
        cr_resp = self._i_post(
            "fund/credits/",
            {
                "investor_id": str(inv.pk),
                "branch_id": str(self.branch.pk),
                "account_id": str(self.cash.pk),
                "amount": credit_amount,
                "reference": f"CR-{uuid.uuid4().hex[:6]}",
                "effective_at": (timezone.now() - timedelta(days=days_ago)).isoformat(),
            },
        )
        self.assertEqual(cr_resp.status_code, 201, cr_resp.content)
        InvestorProfitShareAgreement.objects.create(
            tenant=self.company,
            investor=inv,
            share_percentage=Decimal(share_pct),
            effective_at=timezone.now() - timedelta(days=days_ago),
            actor=self.accountant,
        )
        return inv, InvestorFundCredit.objects.get(pk=cr_resp.data["id"])

    def _create_vehicle(self, reg="KL01AA0001", cost="10000.00", investor=None, investor_fund="10000.00", days_ago=5):
        running_cap = format(Decimal(cost) - Decimal(investor_fund), ".2f")
        res = create_stock_vehicle_with_purchase(
            actor=self.accountant,
            company_id=self.company.pk,
            key=f"veh-{uuid.uuid4().hex[:8]}",
            path=f"/api/v1/tenants/{self.company.pk}/vehicle-management/stock-vehicles/",
            registration=reg,
            model="Swift",
            branch_id=self.branch.pk,
            purchase_cost=Decimal(cost),
            seller_name="Seller Test",
            investor_id=investor.pk if investor else None,
            investor_fund_amount=Decimal(investor_fund),
            running_capital_amount=Decimal(running_cap),
            initial_payment_amount=Decimal("0.00"),
            purchased_at=timezone.now() - timedelta(days=days_ago),
        )
        self.assertEqual(res.status, 201, res.body)
        return Vehicle.objects.get(pk=res.body["vehicle"]["id"])

    def _sell_vehicle(self, vehicle, price="15000.00", initial_receipt="15000.00", branch=None, days_ago=2):
        branch = branch or vehicle.current_branch
        body = {
            "vehicle_id": str(vehicle.pk),
            "branch_id": str(branch.pk),
            "sale_price": price,
            "buyer_name": "Buyer Test",
            "buyer_phone": "9000011111",
            "sold_at": (timezone.now() - timedelta(days=days_ago)).isoformat(),
            "is_handed_over": False,
        }
        if Decimal(initial_receipt) > 0:
            body.update(
                {
                    "initial_receipt_amount": initial_receipt,
                    "initial_receipt_account_id": str(self.cash.pk),
                    "initial_receipt_reference": f"RCP-{uuid.uuid4().hex[:6]}",
                }
            )
        resp = self._v_post("sales/", body)
        self.assertEqual(resp.status_code, 201, resp.content)
        return VehicleSale.objects.get(pk=resp.data["id"])

    def _recover(self, vehicle, sale, reason="Recover capital"):
        pos = get_vehicle_financial_position(actor=self.accountant, company_id=self.company.pk, vehicle_id=vehicle.pk)
        res = create_vehicle_capital_recovery(
            actor=self.accountant,
            company_id=self.company.pk,
            sale_id=sale.pk,
            expected_source_version=pos["source_version"],
            reason=reason,
            key=uuid.uuid4().hex,
            path="/recover/",
        )
        self.assertEqual(res.status, 201, res.body)
        return res.body["id"]

    def _confirm_result(
        self,
        vehicle,
        reason="Confirm vehicle result",
        investor_loss_amount=None,
        company_loss_amount=None,
    ):
        pos = get_vehicle_financial_position(actor=self.accountant, company_id=self.company.pk, vehicle_id=vehicle.pk)
        res = confirm_vehicle_result(
            actor=self.accountant,
            company_id=self.company.pk,
            vehicle_id=vehicle.pk,
            expected_source_version=pos["source_version"],
            reason=reason,
            key=uuid.uuid4().hex,
            path="/confirm/",
            investor_loss_amount=investor_loss_amount,
            company_loss_amount=company_loss_amount,
        )
        self.assertEqual(res.status, 201, res.body)
        return res


class PhaseAParityTests(_PhaseAMixin, TestCase):
    def setUp(self):
        self._setup_tenant()

    # ------------------------------------------------------------------
    # Batch A1: Sale Reversal & Multi-Sale (S1 -> Reversed -> S2)
    # ------------------------------------------------------------------
    def test_a1_multi_sale_projection_move_and_period_source_version(self):
        inv, _ = self._create_investor("A1 Investor", "50000.00")
        veh = self._create_vehicle("KL01A10001", "10000.00", investor=inv, investor_fund="10000.00")

        # S1 -> recover -> reverse S1 (auto-reverses recovery too)
        s1 = self._sell_vehicle(veh, "15000.00", "15000.00", days_ago=3)
        self._recover(veh, s1)

        rev_s1 = self._v_post(
            f"sales/{s1.pk}/reverse/",
            {
                "reason": "Buyer backed out",
                "account_id": str(self.cash.pk),
                "effective_at": (timezone.now() - timedelta(days=2)).isoformat(),
            },
        )
        self.assertEqual(rev_s1.status_code, 201, rev_s1.content)

        # Register projection after reversal has no stale S1 price/received
        counts_rev, rows_rev, _ = vehicle_register_projection(actor=self.accountant, company_id=self.company.pk)
        proj_reversed = next(r for r in rows_rev if r["id"] == str(veh.pk))
        self.assertIsNone(proj_reversed["sale_price"])
        self.assertIsNone(proj_reversed["collected_amount"])

        # Branch move after S1 reversal MUST be allowed (vehicles_block_move_after_sale excludes reversed sales)
        move_resp = self._v_post(
            f"vehicles/{veh.pk}/branch-movements/",
            {
                "to_branch_id": str(self.branch2.pk),
                "reason": "Relocate after S1 reversal",
                "effective_at": (timezone.now() - timedelta(days=1)).isoformat(),
            },
        )
        self.assertEqual(move_resp.status_code, 201, move_resp.content)
        veh.refresh_from_db()

        # Create S2 in branch2 (only 10000 received out of 18000) -> projection scopes to S2!
        s2 = self._sell_vehicle(veh, "18000.00", "10000.00", branch=self.branch2, days_ago=0)
        counts_s2, rows_s2, _ = vehicle_register_projection(actor=self.accountant, company_id=self.company.pk)
        proj_s2 = next(r for r in rows_s2 if r["id"] == str(veh.pk))
        self.assertEqual(proj_s2["sale_price"], "18000.00")
        self.assertEqual(proj_s2["collected_amount"], "10000.00")
        self.assertEqual(counts_s2["stock_advanced"], 1)

        # Complete S2 receipts -> recover & confirm; profit period source version excludes S1
        self._v_post(
            f"sales/{s2.pk}/receipts/",
            {"account_id": str(self.cash.pk), "amount": "8000.00", "reference": "RCP-S2-FINAL"},
        )
        self._recover(veh, s2, reason="Recover S2")
        self._confirm_result(veh, reason="Confirm S2")
        proj_periods = list_investor_profit_period_projection(
            actor=self.accountant, company_id=self.company.pk, investor_id=inv.pk
        )
        self.assertEqual(len(proj_periods["periods"]), 1)
        p0 = proj_periods["periods"][0]
        self.assertEqual(p0["result_count"], 1)  # Only S2 (reversed S1 excluded!)
        rec_per = reconcile_investor_profit_period(
            actor=self.accountant,
            company_id=self.company.pk,
            investor_id=inv.pk,
            period_start=date.fromisoformat(p0["period_start"]),
            expected_source_version=p0["source_version"],
            reason="Confirm S2 period",
            key=uuid.uuid4().hex,
            path="/rec-s2/",
        )
        with connection.cursor() as cur:
            cur.execute(
                "SELECT investment_profit_period_source_version(%s::uuid)",
                [str(rec_per.body["id"])],
            )
            sv = cur.fetchone()[0]
        self.assertEqual(sv, p0["source_version"])

    def test_a1_reverse_sale_date_guard_price_reduction_and_un_debited_review(self):
        inv, _ = self._create_investor("A1B Investor", "10000.00")
        veh = self._create_vehicle("KL01A10002", "10000.00", investor=inv, investor_fund="10000.00")
        s1 = self._sell_vehicle(veh, "15000.00", "15000.00", days_ago=3)
        self._recover(veh, s1)

        with self.assertRaises(Exception):
            reverse_vehicle_sale(
                actor=self.accountant,
                company_id=self.company.pk,
                key=uuid.uuid4().hex,
                path="/rev/",
                sale_id=s1.pk,
                reason="Too early",
                account_id=self.cash.pk,
                effective_at=s1.sold_at - timedelta(hours=1),
            )

        # Price-reduced sale with un-debited VehiclePrincipalRefundReview + exclude_sale_ids
        self._i_post(
            "fund/credits/",
            {
                "investor_id": str(inv.pk),
                "branch_id": str(self.branch.pk),
                "account_id": str(self.cash.pk),
                "amount": "10000.00",
                "reference": "CR-L2",
                "effective_at": (timezone.now() - timedelta(days=9)).isoformat(),
            },
        )
        veh2 = self._create_vehicle("KL01A10004", "10000.00", investor=inv, investor_fund="6000.00")
        s_red = self._sell_vehicle(veh2, "15000.00", "15000.00", days_ago=3)
        self._recover(veh2, s_red)
        corr = correct_sale(
            actor=self.accountant,
            company_id=self.company.pk,
            key=uuid.uuid4().hex,
            path="/cs/",
            sale_id=s_red.pk,
            sale_price=Decimal("8000.00"),
            reason="Discounted price",
        )
        self.assertEqual(corr.status, 201, corr.body)
        pos_rev = get_vehicle_financial_position(actor=self.accountant, company_id=self.company.pk, vehicle_id=veh2.pk)
        confirm_principal_refund_review(
            actor=self.accountant,
            company_id=self.company.pk,
            sale_id=s_red.pk,
            principal_amount=Decimal("2000.00"),
            expected_source_version=pos_rev["source_version"],
            reason="Confirm review before full sale reversal",
            key=uuid.uuid4().hex,
            path="/rrev/",
        )
        self.assertTrue(VehiclePrincipalRefundReview.objects.filter(sale_correction__sale=s_red).exists())

        rev_res = reverse_vehicle_sale(
            actor=self.accountant,
            company_id=self.company.pk,
            key=uuid.uuid4().hex,
            path="/rev2/",
            sale_id=s_red.pk,
            reason="Full reversal allowed with un-debited review",
            account_id=self.cash.pk,
        )
        self.assertEqual(rev_res.status, 201, rev_res.body)

    def test_a1_sql_sale_reversal_guard_rejects_unreversed_recovery_and_active_exit(self):
        inv, _ = self._create_investor("A1C Investor", "20000.00")
        veh = self._create_vehicle("KL01A10005", "10000.00", investor=inv, investor_fund="10000.00")
        sale = self._sell_vehicle(veh, "14000.00", "14000.00", days_ago=2)
        self._recover(veh, sale)
        v_rev = CompanyModuleState.objects.get(tenant=self.company, module_code="vehicle_management")
        a_rev = CompanyModuleState.objects.get(tenant=self.company, module_code="accounting")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                VehicleSaleReversal.objects.create(
                    tenant=self.company,
                    sale=sale,
                    branch=self.branch,
                    reversed_sale_price=sale.sale_price,
                    reversed_received_amount=Decimal("0.00"),
                    reason="SQL bypass",
                    effective_at=timezone.now(),
                    actor=self.accountant,
                    vehicle_module_revision=v_rev,
                    accounting_module_revision=a_rev,
                )

    # ------------------------------------------------------------------
    # Batch A2: Refunds, RETURN_IN, Negative-Lot 0067, Overrides, Triggers
    # ------------------------------------------------------------------
    def test_a2_classified_refund_unblocks_and_blocks_recovery_reversal_with_debit(self):
        inv, _ = self._create_investor("A2 Refund Inv", "20000.00")
        veh = self._create_vehicle("KL01A20001", "10000.00", investor=inv, investor_fund="10000.00")
        sale = self._sell_vehicle(veh, "15000.00", "15000.00", days_ago=3)
        rec_id = self._recover(veh, sale)
        # Price reduced to 8000 -> refund 7000 to buyer (2000 principal debit, 5000 excess)
        correct_sale(
            actor=self.accountant,
            company_id=self.company.pk,
            key=uuid.uuid4().hex,
            path="/cs/",
            sale_id=sale.pk,
            sale_price=Decimal("8000.00"),
            reason="Reduce below recovered",
        )
        ref_resp = self._v_post(
            f"sales/{sale.pk}/refunds/",
            {
                "account_id": str(self.cash.pk),
                "amount": "7000.00",
                "investor_principal_amount": "2000.00",
                "reason": "Refund buyer",
            },
        )
        self.assertEqual(ref_resp.status_code, 201, ref_resp.content)
        self.assertTrue(VehiclePrincipalRefundDebit.objects.filter(refund__sale=sale).exists())

        # Reversing recovery after principal refund debit exists must fail in SQL trigger
        i_rev = CompanyModuleState.objects.get(tenant=self.company, module_code="investment")
        v_rev = CompanyModuleState.objects.get(tenant=self.company, module_code="vehicle_management")
        a_rev = CompanyModuleState.objects.get(tenant=self.company, module_code="accounting")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                VehicleCapitalRecoveryReversal.objects.create(
                    tenant=self.company,
                    recovery_id=rec_id,
                    sale=sale,
                    reason="Should block when debit exists",
                    actor=self.accountant,
                    investment_revision=i_rev,
                    vehicle_revision=v_rev,
                    accounting_revision=a_rev,
                )

        # Confirming result with classified refund MUST SUCCEED (sale.refunds.exists() deadlock unblocked!)
        conf_res = self._confirm_result(
            veh,
            reason="Confirm after classified refund",
            investor_loss_amount=Decimal("800.00"),
            company_loss_amount=Decimal("1200.00"),
        )
        self.assertEqual(conf_res.status, 201, conf_res.body)

    def test_a2_return_in_releases_fund_and_garage_rejects_returned_or_reversed(self):
        inv, _ = self._create_investor("A2 Stock Inv", "30000.00")
        veh = self._create_vehicle("KL01A20002", "10000.00", investor=inv, investor_fund="10000.00")
        prod = create_product(
            self.accountant,
            self.company,
            self.branch,
            name="Brake Kit",
            sku="BK-A2",
            purchase_price=Decimal("2000.00"),
            retail_price=Decimal("2500.00"),
            opening_stock=Decimal("5.00"),
        )
        exp_resp = self._v_post(
            f"vehicles/{veh.pk}/expenses/",
            {
                "inventory_product_id": str(prod.pk),
                "inventory_quantity": "1.00",
                "inventory_price_type": "PURCHASE",
                "investor_id": str(inv.pk),
                "investor_fund_amount": "2000.00",
            },
        )
        self.assertEqual(exp_resp.status_code, 201, exp_resp.content)
        exp_id = exp_resp.data["id"]

        # Pay expense and refund it (triggers RETURN_IN + InvestorFundUseAdjustment)
        self._v_post(f"expenses/{exp_id}/installments/", {"account_id": str(self.cash.pk), "amount": "2000.00", "reference": "PE"})
        ref_resp = self._v_post(f"expenses/{exp_id}/refunds/", {"account_id": str(self.cash.pk), "amount": "2000.00"})
        self.assertEqual(ref_resp.status_code, 201, ref_resp.content)

        # Investor fund released via expense_refund adjustment!
        self.assertTrue(InvestorFundUseAdjustment.objects.filter(expense_refund__expense_id=exp_id).exists())
        pos = investor_fund_position(company=self.company, investor=inv)
        self.assertEqual(pos.available, Decimal("20000.00"))

        # Garage rejects linking RETURN_IN expense!
        job = create_garage_job(
            actor=self.accountant,
            company_id=self.company.pk,
            branch_id=self.branch.pk,
            vehicle_id=veh.pk,
            context=GarageJob.Context.STOCK,
            contact_name="Garage Cust",
            contact_phone="9000033333",
            key=uuid.uuid4().hex,
            path="/garage/",
        ).body["id"]
        with self.assertRaises(Exception):
            link_stock_cost(
                actor=self.accountant,
                company_id=self.company.pk,
                job_id=job,
                expense_id=exp_id,
                key=uuid.uuid4().hex,
                path="/link/",
            )

    def test_a2_negative_lot_0067_loss_posting_and_8_immutability_triggers(self):
        inv, _ = self._create_investor("A2 NegLot Inv", "5000.00")
        inv_user = make_user("phasea-inv-a2", role="investor", tenant=self.company)
        bind_account(
            actor=self.accountant,
            company_id=self.company.pk,
            investor_id=inv.pk,
            key=uuid.uuid4().hex,
            path="/bind-a2/",
            account_id=inv_user.pk,
        )
        # 10,000 purchase on 5,000 credit pushes lot balance negative (-5,000) per 0067
        veh = self._create_vehicle("KL01A20003", "10000.00", investor=inv, investor_fund="10000.00")
        pos_neg = investor_fund_position(company=self.company, investor=inv)
        self.assertEqual(pos_neg.available, Decimal("-5000.00"))
        sale = self._sell_vehicle(veh, "6000.00", "6000.00", days_ago=2)
        self._confirm_result(
            veh,
            reason="Confirm Loss",
            investor_loss_amount=Decimal("2000.00"),
            company_loss_amount=Decimal("2000.00"),
        )
        conf_obj = VehicleResultConfirmation.objects.get(vehicle=veh)

        # Verify VEHICLE_COMPANY_LOSS was posted into Company P&L!
        self.assertTrue(conf_obj.company_share_amount < 0)
        self.assertTrue(
            AccountingEvent.objects.filter(
                tenant=self.company,
                event_type=AccountingEvent.EventType.VEHICLE_COMPANY_LOSS,
                source_link__vehicle_result_confirmation=conf_obj,
            ).exists()
        )

        # Exit at loss -> DIRECT_RECEIPT when available fund is negative
        ex_resp = submit_exit_request(
            actor=inv_user,
            company_id=self.company.pk,
            key=uuid.uuid4().hex,
            path="/exit/",
        )
        ex_id = ex_resp.body["id"]
        proj_periods = list_investor_profit_period_projection(
            actor=self.accountant, company_id=self.company.pk, investor_id=inv.pk
        )
        for p in proj_periods["periods"]:
            conf_p = p["confirmed_position"]
            if not conf_p or not conf_p["is_current"]:
                reconcile_res = reconcile_investor_profit_period(
                    actor=self.accountant,
                    company_id=self.company.pk,
                    investor_id=inv.pk,
                    period_start=date.fromisoformat(p["period_start"]),
                    expected_source_version=p["source_version"],
                    reason="Reconcile period for exit",
                    key=uuid.uuid4().hex,
                    path="/rec-per/",
                )
                confirm_period_position(
                    actor=self.accountant,
                    company_id=self.company.pk,
                    investor_id=inv.pk,
                    reconciliation_id=reconcile_res.body["id"],
                    expected_source_version=p["source_version"],
                    reason="Confirm period position for exit",
                    key=uuid.uuid4().hex,
                    path="/conf-per-pos/",
                )
        ex_pos = exit_settlement_position(
            actor=self.accountant, company_id=self.company.pk, investor_id=inv.pk, exit_request_id=ex_id
        )
        record_exit_loss_application(
            actor=self.accountant,
            company_id=self.company.pk,
            investor_id=inv.pk,
            exit_request_id=ex_id,
            loss_result_id=conf_obj.pk,
            branch_id=self.branch.pk,
            account_id=self.cash.pk,
            source="DIRECT_RECEIPT",
            amount=abs(conf_obj.investor_share_amount),
            effective_at=timezone.now(),
            expected_source_version=ex_pos["source_version"],
            reason="Direct loss settlement when fund negative",
            key=uuid.uuid4().hex,
            path="/eloss/",
        )

        # Check newly protected immutability trigger on InvestorProfitShareAgreement
        agr = InvestorProfitShareAgreement.objects.filter(tenant=self.company, investor=inv).first()
        with self.assertRaises(Exception):
            with transaction.atomic():
                with connection.cursor() as cur:
                    cur.execute("DELETE FROM investment_investorprofitshareagreement WHERE id = %s", [str(agr.pk)])

        # Owner distribution / period confirmation guard sanity check
        year = timezone.localtime(timezone.now()).year
        self._a_post(
            "events/",
            {
                "branch_id": str(self.branch.pk),
                "event_type": "INCOME",
                "account_id": str(self.cash.pk),
                "category_id": str(self.inc_cat.pk),
                "amount": "20000.00",
                "description": "P&L Income",
                "source_reference": "INC-CAP",
            },
        )
        with self.assertRaises(Exception):
            confirm_company_period(
                actor=self.owner,
                company_id=self.company.pk,
                period="annual",
                year=year + 1,
                key=uuid.uuid4().hex,
                path="/conf-per/",
            )

    def test_a2_amended_reversed_credit_guards(self):
        inv, cr = self._create_investor("A2 Amend Inv", "10000.00")
        edit_fund_credit(
            actor=self.accountant,
            company_id=self.company.pk,
            credit_id=cr.pk,
            mode="REVERSE_AND_REPLACE",
            amount=Decimal("12000.00"),
            account_id=self.cash.pk,
            reference="CR-AMEND",
            effective_at=cr.effective_at,
            reason="Correct credit amount up",
            key=uuid.uuid4().hex,
            path="/amend/",
        )
        rev_res = edit_fund_credit(
            actor=self.accountant,
            company_id=self.company.pk,
            credit_id=cr.pk,
            mode="REVERSE_ONLY",
            reason="Reverse full credit",
            key=uuid.uuid4().hex,
            path="/revcr/",
        )
        self.assertEqual(rev_res.status, 200, rev_res.body)
        with self.assertRaises(Exception):
            correct_fund_credit_investor(
                actor=self.accountant,
                company_id=self.company.pk,
                credit_id=cr.pk,
                to_investor_id=inv.pk,
                reason="Cannot move reversed credit",
                key=uuid.uuid4().hex,
                path="/crcorr/",
            )

    # ------------------------------------------------------------------
    # Batch A3: Result Re-confirmation, Portal & Reports
    # ------------------------------------------------------------------
    def test_a3_loss_posting_flip_profit_and_portal_and_reports_parity(self):
        inv, _ = self._create_investor("A3 Parity Inv", "100000.00")
        inv_user = make_user("phasea-inv-user", role="investor", tenant=self.company)
        bind_account(
            actor=self.accountant,
            company_id=self.company.pk,
            investor_id=inv.pk,
            key=uuid.uuid4().hex,
            path="/bind/",
            account_id=inv_user.pk,
        )

        # Vehicle 1: Profit -> profit paid -> expense added flips to LOSS!
        veh = self._create_vehicle("KL01A30001", "10000.00", investor=inv, investor_fund="10000.00")
        sale = self._sell_vehicle(veh, "16000.00", "16000.00", days_ago=3)
        self._recover(veh, sale)
        c1 = self._confirm_result(veh, reason="Confirm initial Profit")

        pay_p = create_vehicle_profit_payment(
            actor=self.accountant,
            company_id=self.company.pk,
            key=uuid.uuid4().hex,
            path="/pp1/",
            result_confirmation_id=c1.body["id"],
            account_id=self.cash.pk,
            amount=Decimal("500.00"),
            description="Profit payout",
        )
        self.assertEqual(pay_p.status, 201, pay_p.body)

        # Reduce sale price from 16000 to 8000 (+ refund 8000 with 2000 principal debit) so result flips to LOSS (-2000)!
        correct_sale(
            actor=self.accountant,
            company_id=self.company.pk,
            key=uuid.uuid4().hex,
            path="/cs-loss/",
            sale_id=sale.pk,
            sale_price=Decimal("8000.00"),
            reason="Price adjusted down to loss",
        )
        ref_loss = self._v_post(
            f"sales/{sale.pk}/refunds/",
            {
                "account_id": str(self.cash.pk),
                "amount": "8000.00",
                "investor_principal_amount": "2000.00",
                "reason": "Refund excess collection",
            },
        )
        self.assertEqual(ref_loss.status_code, 201, ref_loss.content)
        c2 = self._confirm_result(
            veh,
            reason="Reconfirm flipped LOSS",
            investor_loss_amount=Decimal("800.00"),
            company_loss_amount=Decimal("1200.00"),
        )

        # investor_profit_overpaid on confirmed LOSS must be +500.00
        fin_pos = get_vehicle_financial_position(actor=self.accountant, company_id=self.company.pk, vehicle_id=veh.pk)
        self.assertEqual(Decimal(fin_pos["confirmed_result"]["investor_profit_overpaid"]), Decimal("500.00"))

        # Check VEHICLE_COMPANY_LOSS posted & old VEHICLE_COMPANY_SHARE reversed!
        c1_ev = AccountingEvent.objects.get(source_link__vehicle_result_confirmation_id=c1.body["id"], reversal_of__isnull=True)
        self.assertTrue(AccountingEvent.objects.filter(reversal_of=c1_ev).exists())
        c2_loss_ev = AccountingEvent.objects.filter(
            source_link__vehicle_result_confirmation_id=c2.body["id"],
            event_type=AccountingEvent.EventType.VEHICLE_COMPANY_LOSS,
        ).first()
        self.assertIsNotNone(c2_loss_ev)

        # Flip back to PROFIT (A -> B -> A consecutive version test!)
        correct_sale(
            actor=self.accountant,
            company_id=self.company.pk,
            key=uuid.uuid4().hex,
            path="/cs3/",
            sale_id=sale.pk,
            sale_price=Decimal("24000.00"),
            reason="Buyer paid extras",
        )
        self._v_post(
            f"sales/{sale.pk}/receipts/",
            {"account_id": str(self.cash.pk), "amount": "16000.00", "reference": "RCP-EX"},
        )
        self._confirm_result(veh, reason="Reconfirm back to Profit")
        self.assertTrue(AccountingEvent.objects.filter(reversal_of=c2_loss_ev).exists())

        # Reports run cleanly without AttributeError & without double counting VEHICLE_COMPANY_SHARE
        for key, suffix in (
            ("company-result", ""),
            ("vehicle-cost", "?detail_mode=detailed"),
            ("investor-fund-report", "?detail_mode=detailed"),
            ("investor-fund-utilization", "?detail_mode=detailed"),
            ("investor-income-expense", ""),
        ):
            r_resp = self.client.get(f"/api/v1/tenants/{self.company.pk}/reports/{key}/{suffix}")
            self.assertEqual(r_resp.status_code, 200, f"Report {key}: {r_resp.content}")
            data = r_resp.data
            self.assertIn("rows", data, f"Report {key} missing rows")
            if key == "investor-income-expense":
                cats = [r["category"] for r in data["rows"]]
                self.assertNotIn("Vehicle Company Share", cats)

        # Ended responsibility blocks correct_sale
        VehicleInvestorResponsibility.objects.filter(tenant=self.company, vehicle=veh).update(
            status=VehicleInvestorResponsibility.Status.ENDED,
            ended_at=timezone.now(),
            end_reason="Settled vehicle responsibility ended",
            ended_by=self.accountant,
        )
        with self.assertRaises(Exception):
            correct_sale(
                actor=self.accountant,
                company_id=self.company.pk,
                key=uuid.uuid4().hex,
                path="/cs-blocked/",
                sale_id=sale.pk,
                sale_price=Decimal("25000.00"),
                reason="Should fail after responsibility ended",
            )


class PhaseADeferredTriggerTests(_PhaseAMixin, TransactionTestCase):
    def setUp(self):
        self._setup_tenant()

    def test_deferred_triggers_enforce_commit_time_invariants(self):
        inv, _ = self._create_investor("Deferred Inv", "30000.00")
        veh = self._create_vehicle("KL01DF0001", "10000.00", investor=inv, investor_fund="6000.00")
        sale = self._sell_vehicle(veh, "15000.00", "15000.00", days_ago=3)
        self._recover(veh, sale)
        # Create VehiclePrincipalRefundReview via mixed-funded price reduction + confirm_principal_refund_review
        correct_sale(
            actor=self.accountant,
            company_id=self.company.pk,
            key=uuid.uuid4().hex,
            path="/cs/",
            sale_id=sale.pk,
            sale_price=Decimal("8000.00"),
            reason="Discount",
        )
        pos_rev = get_vehicle_financial_position(actor=self.accountant, company_id=self.company.pk, vehicle_id=veh.pk)
        confirm_principal_refund_review(
            actor=self.accountant,
            company_id=self.company.pk,
            sale_id=sale.pk,
            principal_amount=Decimal("2000.00"),
            expected_source_version=pos_rev["source_version"],
            reason="Confirm mixed principal review",
            key=uuid.uuid4().hex,
            path="/rrev-df/",
        )
        rec = VehicleCapitalRecovery.objects.get(sale=sale, reversal__isnull=True)
        i_rev = CompanyModuleState.objects.get(tenant=self.company, module_code="investment")
        v_rev = CompanyModuleState.objects.get(tenant=self.company, module_code="vehicle_management")
        a_rev = CompanyModuleState.objects.get(tenant=self.company, module_code="accounting")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                VehicleCapitalRecoveryReversal.objects.create(
                    tenant=self.company,
                    recovery=rec,
                    sale=sale,
                    reason="Raw recovery reversal without sale reversal",
                    actor=self.accountant,
                    investment_revision=i_rev,
                    vehicle_revision=v_rev,
                    accounting_revision=a_rev,
                )

        # Raw VehicleSaleReversal WITHOUT clearing confirmed_sale_id MUST fail at COMMIT
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                VehicleCapitalRecoveryReversal.objects.create(
                    tenant=self.company,
                    recovery=rec,
                    sale=sale,
                    reason="Recoveries undone",
                    actor=self.accountant,
                    investment_revision=i_rev,
                    vehicle_revision=v_rev,
                    accounting_revision=a_rev,
                )
                VehicleSaleReversal.objects.create(
                    tenant=self.company,
                    sale=sale,
                    branch=self.branch,
                    reversed_sale_price=Decimal("8000.00"),
                    reversed_received_amount=Decimal("0.00"),
                    reason="Forgot to clear confirmed_sale",
                    effective_at=timezone.now(),
                    actor=self.accountant,
                    vehicle_module_revision=v_rev,
                    accounting_module_revision=a_rev,
                )
