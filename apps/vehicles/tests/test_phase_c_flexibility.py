from datetime import timedelta
from decimal import Decimal
import uuid

from django.db import connection
from django.test import TestCase
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.accounts.audit import AccountSecurityEvent
from apps.accounting.company_periods import confirm_company_period, period_bounds, source_result
from apps.accounting.models import AccountingEvent
from apps.common.domain_mutations import DomainConflict
from apps.garage.models import GarageJob
from apps.garage.services import change_status as change_garage_job_status, create_job as create_garage_job, link_stock_cost
from apps.investment.fund_position import investor_fund_position
from apps.investment.models import (
    InvestorExitLossApplication,
    InvestorFundUseAdjustment,
    InvestorProfitShareAgreement,
    VehicleCapitalRecovery,
    VehicleCompanyLossFundAllocation,
    VehiclePrincipalRefundDebit,
    VehicleResultConfirmation,
)
from apps.investment.refund_reviews import confirm_principal_refund_review
from apps.investment.services import (
    confirm_vehicle_result,
    create_profit_loss_offset,
    create_vehicle_capital_recovery,
    fund_summary,
)
from apps.tenants.models import CompanyModuleCode, CompanyModuleState
from apps.vehicles.models import (
    Vehicle,
    VehicleExpense,
    VehicleInvestorResponsibility,
    VehiclePurchase,
    VehiclePurchaseReversal,
    VehicleSale,
    VehicleSaleCorrection,
    VehicleSaleReversal,
)
from apps.vehicles.services import (
    attach_purchase_share_agreement,
    correct_sale,
    correct_vehicle_expense,
    create_expense_installment,
    create_expense_refund,
    create_sale_receipt,
    create_sale_refund,
    end_vehicle_investor_responsibility,
    get_vehicle_financial_position,
    move_vehicle,
    reassign_vehicle_investor,
    reverse_vehicle_expense,
    reverse_vehicle_purchase,
    reverse_vehicle_sale,
)
from apps.vehicles.tests.test_phase_a_parity import _PhaseAMixin


class PhaseCFlexibilityTests(_PhaseAMixin, TestCase):
    def setUp(self):
        self._setup_tenant()

    def _sql_credit_available(self, credit_id):
        with connection.cursor() as cursor:
            cursor.execute("SELECT investment_credit_available(%s)", [str(credit_id)])
            return cursor.fetchone()[0]

    def test_c1_sale_reversal_allows_overdraft_when_recovered_funds_redeployed(self):
        inv, credit = self._create_investor("C1 OD Inv", "10000.00", "40.0000", days_ago=15)
        veh1 = self._create_vehicle("KL01C10001", "10000.00", investor=inv, investor_fund="10000.00", days_ago=10)
        sale1 = self._sell_vehicle(veh1, "12000.00", "12000.00", days_ago=8)
        self._recover(veh1, sale1, reason="Recover veh1")

        # Redeploy recovered funds onto Vehicle 2, consuming the full 10,000 credit.
        self._create_vehicle("KL01C10002", "10000.00", investor=inv, investor_fund="10000.00", days_ago=6)
        self.assertEqual(investor_fund_position(company=self.company, investor=inv).available, Decimal("0.00"))

        # Reversing Sale 1 succeeds and places Investor's Available Fund into overdraft (-10,000.00).
        rev = reverse_vehicle_sale(
            actor=self.accountant,
            company_id=self.company.pk,
            sale_id=sale1.pk,
            reason="Buyer backed out after funds redeployed",
            account_id=self.cash.pk,
            effective_at=timezone.now() - timedelta(days=1),
            key=f"rev-{uuid.uuid4().hex[:8]}",
            path="/api/reverse/",
        )
        self.assertEqual(rev.status, 201)
        pos = investor_fund_position(company=self.company, investor=inv)
        self.assertEqual(pos.available, Decimal("-10000.00"))
        self.assertEqual(self._sql_credit_available(credit.pk), Decimal("-10000.00"))

    def test_c1_confirmed_loss_capital_recovery_and_non_double_deduction(self):
        inv, credit = self._create_investor("C1 Loss Inv", "20000.00", "40.0000", days_ago=15)
        veh = self._create_vehicle("KL01C10003", "10000.00", investor=inv, investor_fund="10000.00", days_ago=10)
        # Add 2000.00 Company Running Capital expense -> total cost 12000.00.
        r_exp = self._v_post(
            f"vehicles/{veh.pk}/expenses/",
            {
                "amount": "2000.00",
                "description": "Company paint",
                "company_only": True,
                "effective_at": (timezone.now() - timedelta(days=9)).isoformat(),
            },
        )
        self.assertEqual(r_exp.status_code, 201, r_exp.content)
        # Sell for 9000.00 -> calculated Loss = -3000.00 (40% Investor = -1200.00, 60% Company = -1800.00).
        sale = self._sell_vehicle(veh, "9000.00", "9000.00", days_ago=5)
        res = confirm_vehicle_result(
            actor=self.accountant,
            company_id=self.company.pk,
            vehicle_id=veh.pk,
            expected_source_version=get_vehicle_financial_position(
                actor=self.accountant, company_id=self.company.pk, vehicle_id=veh.pk,
            )["source_version"],
            reason="Confirm Loss with suggested split",
            use_suggested_split=True,
            key=f"res-{uuid.uuid4().hex[:8]}",
            path="/api/confirm/",
        )
        self.assertEqual(res.status, 201, res.body)
        self.assertEqual(Decimal(res.body["investor_share_amount"]), Decimal("-1200.00"))
        self.assertEqual(Decimal(res.body["company_share_amount"]), Decimal("-1800.00"))

        # Confirm Capital Recovery on the confirmed Loss vehicle!
        pos_before = get_vehicle_financial_position(
            actor=self.accountant, company_id=self.company.pk, vehicle_id=veh.pk,
        )
        rec = create_vehicle_capital_recovery(
            actor=self.accountant,
            company_id=self.company.pk,
            sale_id=sale.pk,
            expected_source_version=pos_before["source_version"],
            reason="Recover net proceeds on confirmed loss deal",
            key=f"rec-{uuid.uuid4().hex[:8]}",
            path="/api/rec/",
        )
        self.assertEqual(rec.status, 201, rec.body)
        # Running Capital (2000.00) is recovered first, leaving 7000.00 for Investor Principal!
        self.assertEqual(Decimal(rec.body["running_capital"]), Decimal("2000.00"))
        self.assertEqual(Decimal(rec.body["investor_principal"]), Decimal("7000.00"))

        # Because Investor bore -1200.00 share and Company bore -1800.00 share, Company restores 1800.00
        # to Investor Fund via VehicleCompanyLossFundAllocation so net Fund balance is 18,800.00!
        alloc_total = VehicleCompanyLossFundAllocation.objects.filter(
            tenant=self.company, recovery_id=rec.body["id"],
        ).first()
        self.assertIsNotNone(alloc_total)
        self.assertEqual(alloc_total.amount, Decimal("1800.00"))
        self.assertEqual(investor_fund_position(company=self.company, investor=inv).available, Decimal("18800.00"))
        self.assertEqual(self._sql_credit_available(credit.pk), Decimal("18800.00"))

        # Profit deal for the same Investor: Investor cannot ALSO offset the -1200.00 Loss already absorbed in Fund!
        veh2 = self._create_vehicle("KL01C10004", "10000.00", investor=inv, investor_fund="10000.00", days_ago=4)
        sale2 = self._sell_vehicle(veh2, "15000.00", "15000.00", days_ago=1)
        self._recover(veh2, sale2, reason="Recover veh2")
        prof = self._confirm_result(veh2, reason="Profit veh2")
        with self.assertRaises(DomainConflict):
            create_profit_loss_offset(
                actor=self.accountant,
                company_id=self.company.pk,
                loss_result_id=res.body["id"],
                profit_result_id=prof.body["id"],
                amount=Decimal("100.00"),
                reason="Should fail because entire -1200 loss is already absorbed in Fund",
                key=f"off-{uuid.uuid4().hex[:8]}",
                path="/api/offset/",
            )

    def test_c1_vehicle_position_exposes_principal_refund_debit_breakdown(self):
        inv, _credit = self._create_investor("C1 Refund Inv", "30000.00", "40.0000", days_ago=15)
        veh = self._create_vehicle("KL01C10005", "10000.00", investor=inv, investor_fund="10000.00", days_ago=10)
        sale = self._sell_vehicle(veh, "15000.00", "15000.00", days_ago=5)
        self._recover(veh, sale, reason="Initial recovery")
        correct_sale(
            actor=self.accountant,
            company_id=self.company.pk,
            sale_id=sale.pk,
            sale_price=Decimal("8000.00"),
            reason="Discounted below cost",
            key=f"corr-{uuid.uuid4().hex[:8]}",
            path="/api/corr/",
        )
        create_sale_refund(
            actor=self.accountant,
            company_id=self.company.pk,
            sale_id=sale.pk,
            account_id=self.cash.pk,
            amount=Decimal("7000.00"),
            investor_principal_amount=Decimal("2000.00"),
            effective_at=timezone.now() - timedelta(days=2),
            key=f"ref-{uuid.uuid4().hex[:8]}",
            path="/api/ref/",
        )
        pos = get_vehicle_financial_position(
            actor=self.accountant, company_id=self.company.pk, vehicle_id=veh.pk,
        )
        self.assertEqual(pos["capital_recovery"]["gross_investor_principal"], "10000.00")
        self.assertEqual(pos["capital_recovery"]["principal_refund_debited"], "2000.00")
        self.assertEqual(pos["capital_recovery"]["net_investor_principal"], "8000.00")

    def test_c3_post_confirmation_sale_reversal_with_cancellation_fee_and_loss_reversal(self):
        inv, credit = self._create_investor("C3 PostConf Inv", "30000.00", "40.0000", days_ago=20)
        veh = self._create_vehicle("KL01C30001", "10000.00", investor=inv, investor_fund="10000.00", days_ago=15)
        sale1 = self._sell_vehicle(veh, "16000.00", "16000.00", days_ago=10)
        self._recover(veh, sale1, reason="Recovery before S1 reversal")
        res1 = self._confirm_result(veh, reason="Confirm profit S1")
        self.assertGreater(
            AccountingEvent.objects.filter(
                tenant=self.company, event_type=AccountingEvent.EventType.VEHICLE_COMPANY_SHARE, effect_sign=1,
            ).count(),
            0,
        )
        # End investor responsibility to verify Sale Reversal reopens ACTIVE responsibility!
        end_vehicle_investor_responsibility(
            actor=self.accountant, company_id=self.company.pk, vehicle_id=veh.pk,
            reason="Deal closed temporarily", key=f"end-{uuid.uuid4().hex[:8]}", path="/api/end/",
        )
        self.assertEqual(
            VehicleInvestorResponsibility.objects.filter(
                tenant=self.company, vehicle=veh, status=VehicleInvestorResponsibility.Status.ENDED,
            ).count(),
            1,
        )

        # Reverse S1 AFTER result confirmation with 1000.00 forfeiture fee -> 15000.00 refunded!
        rev = reverse_vehicle_sale(
            actor=self.accountant,
            company_id=self.company.pk,
            sale_id=sale1.pk,
            reason="Buyer defaulted on RTO after confirmation",
            account_id=self.cash.pk,
            effective_at=timezone.now() - timedelta(days=5),
            cancellation_fee=Decimal("1000.00"),
            cancellation_income_category_id=self.inc_cat.pk,
            key=f"rev-{uuid.uuid4().hex[:8]}",
            path="/api/rev/",
        )
        self.assertEqual(rev.status, 201, rev.body)
        self.assertEqual(rev.body["cancellation_fee"], "1000.00")
        self.assertEqual(rev.body["refund_amount"], "15000.00")
        # Company Share event automatically reversed; Forfeiture INCOME event created; Responsibility reopened ACTIVE.
        self.assertEqual(
            AccountingEvent.objects.filter(
                tenant=self.company, event_type=AccountingEvent.EventType.VEHICLE_COMPANY_SHARE, effect_sign=-1,
            ).count(),
            1,
        )
        self.assertEqual(
            AccountingEvent.objects.filter(
                tenant=self.company, event_type=AccountingEvent.EventType.INCOME, amount=Decimal("1000.00"),
            ).count(),
            1,
        )
        self.assertTrue(
            VehicleInvestorResponsibility.objects.filter(
                tenant=self.company, vehicle=veh, status=VehicleInvestorResponsibility.Status.ACTIVE,
            ).exists()
        )
        self.assertEqual(self._sql_credit_available(credit.pk), Decimal("20000.00"))

        # Vehicle can now be sold again (S2) at a higher price and confirmed cleanly!
        sale2 = self._sell_vehicle(veh, "18000.00", "18000.00", days_ago=2)
        self._recover(veh, sale2, reason="Recovery S2")
        res2 = self._confirm_result(veh, reason="Confirm profit S2")
        self.assertNotEqual(res2.body["id"], res1.body["id"])

    def test_c3_extended_sale_correction_advanced_move_garage_and_purchase_reversal(self):
        inv, credit = self._create_investor("C3 Ops Inv", "30000.00", "40.0000", days_ago=20)
        veh = self._create_vehicle("KL01C30002", "10000.00", investor=inv, investor_fund="10000.00", days_ago=15)

        # Create an Advanced (not handed over, partial payment) Sale -> move_vehicle AND Stock Garage Job allowed!
        sale_res = self._v_post(
            "sales/",
            {
                "vehicle_id": str(veh.pk),
                "branch_id": str(self.branch.pk),
                "sale_price": "15000.00",
                "buyer_name": "Initial Buyer",
                "buyer_phone": "9000000001",
                "sold_at": (timezone.now() - timedelta(days=6)).isoformat(),
                "is_handed_over": False,
                "initial_receipt_amount": "5000.00",
                "initial_receipt_account_id": str(self.cash.pk),
                "initial_receipt_reference": "ADV-1",
            },
        )
        self.assertEqual(sale_res.status_code, 201, sale_res.content)
        sale_id = uuid.UUID(sale_res.data["id"])

        mv = move_vehicle(
            actor=self.accountant, company_id=self.company.pk, vehicle_id=veh.pk,
            to_branch_id=self.branch2.pk, reason="Showroom transfer while Advanced",
            key=f"mv-{uuid.uuid4().hex[:8]}", path="/api/mv/",
        )
        self.assertEqual(mv.status, 201)

        # Stock Garage Job allowed on Advanced non-handed-over unconfirmed vehicle at current branch2!
        job = create_garage_job(
            actor=self.accountant, company_id=self.company.pk,
            branch_id=self.branch2.pk, context=GarageJob.Context.STOCK, vehicle_id=veh.pk,
            contact_name="Workshop Supervisor", contact_phone="9876543210",
            key=f"gj-{uuid.uuid4().hex[:8]}", path="/api/garage/jobs/",
        )
        self.assertEqual(job.status, 201, job.body)
        # Complete the job, add an expense linked, pay & 100% refund it WITHOUT reopening Garage Job!
        exp_res = self._v_post(
            f"vehicles/{veh.pk}/expenses/",
            {
                "amount": "1500.00",
                "description": "Detailing at branch2",
                "company_only": True,
                "garage_job_id": job.body["id"],
                "effective_at": (timezone.now() - timedelta(days=4)).isoformat(),
            },
        )
        self.assertEqual(exp_res.status_code, 201, exp_res.content)
        exp_id = uuid.UUID(exp_res.data["id"])
        linked = link_stock_cost(
            actor=self.accountant, company_id=self.company.pk,
            job_id=uuid.UUID(job.body["id"]), expense_id=exp_id,
            key=f"lnk-{uuid.uuid4().hex[:8]}", path="/api/garage/link/",
        )
        self.assertEqual(linked.status, 201, linked.body)
        change_garage_job_status(
            actor=self.accountant, company_id=self.company.pk, job_id=uuid.UUID(job.body["id"]),
            status=GarageJob.Status.COMPLETED, expected_version=job.body["status_version"],
            key=f"comp-{uuid.uuid4().hex[:8]}", path="/api/garage/complete/",
        )
        # Cash installment & refund succeed on COMPLETED Garage Job!
        pay_res = create_expense_installment(
            actor=self.accountant, company_id=self.company.pk, expense_id=exp_id,
            account_id=self.cash.pk, amount=Decimal("1500.00"), reference="PAY-GJ",
            effective_at=timezone.now() - timedelta(days=3),
            key=f"epay-{uuid.uuid4().hex[:8]}", path="/api/epay/",
        )
        self.assertEqual(pay_res.status, 201)
        ref_res = create_expense_refund(
            actor=self.accountant, company_id=self.company.pk, expense_id=exp_id,
            account_id=self.cash.pk, amount=Decimal("1500.00"),
            effective_at=timezone.now() - timedelta(days=2),
            key=f"eref-{uuid.uuid4().hex[:8]}", path="/api/eref/",
        )
        self.assertEqual(ref_res.status, 201)
        # Post-completion edit requires allow_completed_garage_override=True and emits audit event!
        corr_res = correct_vehicle_expense(
            actor=self.accountant, company_id=self.company.pk, expense_id=exp_id,
            description="Detailing updated post completion", allow_completed_garage_override=True,
            reason="Invoice corrected", key=f"ecorr-{uuid.uuid4().hex[:8]}", path="/api/ecorr/",
        )
        self.assertEqual(corr_res.status, 201)
        self.assertTrue(
            AccountSecurityEvent.objects.filter(
                company_id=self.company.pk, action="garage.job.post_completion_correction",
            ).exists()
        )
        # Reversing 100%-refunded completed-job expense with override works too!
        rev_exp = reverse_vehicle_expense(
            actor=self.accountant, company_id=self.company.pk, expense_id=exp_id,
            allow_completed_garage_override=True, reason="Vendor cancelled work",
            key=f"erev-{uuid.uuid4().hex[:8]}", path="/api/erev/",
        )
        self.assertEqual(rev_exp.status, 201)

        # Extended correct_sale updates buyer details, sold_at, and handover status!
        new_sold_at = timezone.now() - timedelta(days=1)
        sc = correct_sale(
            actor=self.accountant, company_id=self.company.pk, sale_id=sale_id,
            buyer_name="Fixed Buyer", buyer_phone="9888888888",
            sold_at=new_sold_at, is_handed_over=True, handover_at=new_sold_at,
            reason="Fix buyer phone & handover", key=f"sc-{uuid.uuid4().hex[:8]}", path="/api/sc/",
        )
        self.assertEqual(sc.status, 201)
        self.assertEqual(sc.body["buyer_name"], "Fixed Buyer")
        self.assertTrue(sc.body["is_handed_over"])

        # Mistaken unsold vehicle purchase reversal + atomic investor reassignment on another vehicle!
        veh_bad = self._create_vehicle("KL01C39999", "8000.00", investor=inv, investor_fund="8000.00", days_ago=5)
        pur_rev = reverse_vehicle_purchase(
            actor=self.accountant, company_id=self.company.pk,
            purchase_id=veh_bad.purchase.pk, reason="Duplicate registration typo",
            key=f"prev-{uuid.uuid4().hex[:8]}", path="/api/prev/",
        )
        self.assertEqual(pur_rev.status, 201)
        veh_bad.refresh_from_db()
        self.assertFalse(veh_bad.is_active)
        self.assertTrue(VehiclePurchaseReversal.objects.filter(purchase=veh_bad.purchase).exists())

        # Atomic investor reassignment A -> B on vehicle with Purchase + Expense!
        inv2, credit2 = self._create_investor("C3 Target Inv", "30000.00", "50.0000", days_ago=12)
        veh_sw = self._create_vehicle("KL01C30007", "5000.00", investor=inv, investor_fund="5000.00", days_ago=7)
        self._v_post(
            f"vehicles/{veh_sw.pk}/expenses/",
            {
                "amount": "1000.00",
                "description": "Tyre swap",
                "investor_id": str(inv.pk),
                "effective_at": (timezone.now() - timedelta(days=5)).isoformat(),
            },
        )
        reassigned = reassign_vehicle_investor(
            actor=self.accountant, company_id=self.company.pk, vehicle_id=veh_sw.pk,
            target_investor_id=inv2.pk, reason="Transfer vehicle portfolio to Investor B",
            key=f"reas-{uuid.uuid4().hex[:8]}", path="/api/reassign/",
        )
        self.assertEqual(reassigned.status, 200)
        self.assertEqual(self._sql_credit_available(credit2.pk), Decimal("24000.00"))
        self.assertEqual(
            VehicleInvestorResponsibility.objects.filter(
                tenant=self.company, vehicle=veh_sw, investor=inv2, status=VehicleInvestorResponsibility.Status.ACTIVE,
            ).count(),
            1,
        )

        # Q96: Investor-funded Buyer Receipt requires INVESTMENT module enabled;
        # Q98: Sale correction on an Investor-funded vehicle works even with INVESTMENT disabled.
        InvestorProfitShareAgreement.objects.create(
            tenant=self.company, investor=inv, share_percentage=Decimal("40.0000"),
            effective_at=timezone.now() - timedelta(days=30), actor=self.accountant,
        )
        CompanyModuleState.objects.create(
            tenant=self.company,
            module_code=CompanyModuleCode.INVESTMENT,
            state=CompanyModuleState.State.DISABLED,
            version=2,
            effective_from=timezone.now(),
            changed_by=self.accountant,
        )
        with self.assertRaises(Exception):
            create_sale_receipt(
                actor=self.accountant, company_id=self.company.pk, sale_id=sale_id,
                account_id=self.cash.pk, amount=Decimal("1000.00"), reference="NO-INV-MOD",
                effective_at=timezone.now(), key=f"rcpt-dis-{uuid.uuid4().hex[:8]}", path="/api/rcpt/",
            )
        sale_corr = correct_sale(
            actor=self.accountant, company_id=self.company.pk, sale_id=sale_id,
            buyer_name="Updated Buyer Q98",
            reason="Q98 correction with INVESTMENT OFF",
            key=f"corr-dis-{uuid.uuid4().hex[:8]}", path="/api/sale-correct/",
        )
        self.assertEqual(sale_corr.status, 201)
