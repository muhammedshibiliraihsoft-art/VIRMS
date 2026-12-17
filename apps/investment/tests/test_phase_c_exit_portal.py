from datetime import datetime, timedelta, timezone as dt_timezone
from decimal import Decimal
from uuid import uuid4

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.audit import record_event
from apps.accounts.models import CompanyRoleGrant
from apps.accounts.tests.test_users import make_user
from apps.accounting.models import AccountMovement, AccountingAccount, AccountingEvent
from apps.investment.models import (
    Investor,
    InvestorExitOverpaymentDisposition,
    InvestorExitRequest,
    InvestorFundCredit,
    InvestorProfitPeriodPosition,
    InvestorProfitShareAgreement,
)
from apps.tenants.models import Branch, BranchAssignment, CompanyModuleState, Tenant
class PhaseCExitAndPortalTests(TestCase):
    def setUp(self):
        from apps.vehicles.tests.test_sale_api import VehicleSaleApiTests as _SaleBase

        self._sale_base = _SaleBase
        _SaleBase.setUp(self)
        self.add_revision("investor_portal", 1)

    def add_revision(self, *args, **kwargs):
        return self._sale_base.add_revision(self, *args, **kwargs)

    def post(self, *args, **kwargs):
        return self._sale_base.post(self, *args, **kwargs)

    def create_vehicle(self, *args, **kwargs):
        return self._sale_base.create_vehicle(self, *args, **kwargs)

    def create_investor(self, *args, **kwargs):
        return self._sale_base.create_investor(self, *args, **kwargs)

    def create_purchase(self, *args, **kwargs):
        return self._sale_base.create_purchase(self, *args, **kwargs)

    def create_sale(self, *args, **kwargs):
        return self._sale_base.create_sale(self, *args, **kwargs)

    def financial_position(self, *args, **kwargs):
        return self._sale_base.financial_position(self, *args, **kwargs)

    def inv_path(self, suffix):
        return f"/api/v1/tenants/{self.company.pk}/investment/{suffix}"

    def inv_post(self, suffix, body, actor=None):
        self.client.force_authenticate(user=actor or self.company_accountant)
        return self.client.post(
            self.inv_path(suffix),
            body,
            format="json",
            HTTP_IDEMPOTENCY_KEY=str(uuid4()),
        )

    def _bind_portal(self, investor, login_name):
        user = make_user(login_name, role="investor", tenant=self.company)
        resp = self.inv_post(
            f"investors/{investor.pk}/portal-binding/",
            {"account_id": str(user.pk)},
        )
        self.assertEqual(resp.status_code, 201, resp.content)
        return user

    def test_portal_history_snapshot_and_expense_only_vehicle_visibility(self):
        inv_a = self.create_investor("portal-a")
        inv_b = self.create_investor("portal-b")
        user_a = self._bind_portal(inv_a, "portal-user-a")
        user_b = self._bind_portal(inv_b, "portal-user-b")

        t0 = timezone.now() - timedelta(days=40)
        credit_resp = self.inv_post(
            "fund/credits/",
            {
                "investor_id": str(inv_a.pk),
                "branch_id": str(self.branch.pk),
                "account_id": str(self.cash.pk),
                "amount": "15000.00",
                "reference": "SECRET-REF-A",
                "effective_at": t0.isoformat(),
            },
        )
        self.assertEqual(credit_resp.status_code, 201, credit_resp.content)
        credit_id = credit_resp.data["id"]

        # Direct vehicle funded purely via expense (no purchase investor)
        vehicle = self.create_vehicle("KL 11 C 1001")
        self.create_purchase(vehicle, investor=inv_a, funded_by_expense=True)

        # Attribution correction splitting 3000 to Investor B
        corr = self.inv_post(
            f"fund/credits/{credit_id}/corrections/",
            {
                "from_investor_id": str(inv_a.pk),
                "to_investor_id": str(inv_b.pk),
                "amount": "3000.00",
                "effective_at": (t0 + timedelta(days=3)).isoformat(),
                "reason": "SECRET-CORR-REASON",
            },
        )
        self.assertEqual(corr.status_code, 201, corr.content)

        # Configure Interim to generate IST due items
        cfg_date = (timezone.now().date().replace(day=1) - timedelta(days=32)).replace(day=1)
        cfg = self.inv_post(
            f"investors/{inv_a.pk}/interim-configurations/",
            {"amount": "500.00", "effective_date": cfg_date.isoformat()},
        )
        self.assertEqual(cfg.status_code, 201, cfg.content)

        self.client.force_authenticate(user=user_a)
        portal_a = self.client.get(self.inv_path("portal/self/"))
        self.assertEqual(portal_a.status_code, 200, portal_a.content)
        self.assertEqual(len(portal_a.data["vehicles"]), 1)
        self.assertEqual(portal_a.data["vehicles"][0]["registration"], "KL 11 C 1001")
        self.assertIn(portal_a.data["interim"]["payout_status"], ("DUE", "PARTIALLY_PAID"))
        self.assertGreaterEqual(portal_a.data["interim"]["due_count"], 1)
        self.assertNotIn("SECRET-CORR-REASON", str(portal_a.data))
        self.assertNotIn("SECRET-REF-A", str(portal_a.data))

        hist_a = self.client.get(self.inv_path("portal/self/fund-history/"))
        self.assertEqual(hist_a.status_code, 200, hist_a.content)
        types_a = {row["activity_type"]: row["amount"] for row in hist_a.data["results"]}
        self.assertEqual(types_a["CREDIT_ATTRIBUTION_OUT"], "-15000.00")
        self.assertNotIn("SECRET-CORR-REASON", str(hist_a.data))
        self.assertNotIn(str(inv_b.pk), str(hist_a.data))

        self.client.force_authenticate(user=user_b)
        hist_b = self.client.get(self.inv_path("portal/self/fund-history/"))
        self.assertEqual(hist_b.status_code, 200, hist_b.content)
        types_b = {row["activity_type"]: row["amount"] for row in hist_b.data["results"]}
        self.assertEqual(types_b["CREDIT_ATTRIBUTION_IN"], "15000.00")
        self.assertNotIn(str(inv_a.pk), str(hist_b.data))

    def test_company_exit_queue_history_and_early_closure(self):
        inv1 = self.create_investor("exit-q-1")
        inv2 = self.create_investor("exit-q-2")
        u1 = self._bind_portal(inv1, "exit-q-user-1")
        u2 = self._bind_portal(inv2, "exit-q-user-2")

        # Investor 1: 0 fund/vehicles, requests Exit -> 3-month notice not expired yet
        req1 = self.inv_post(
            f"portal/self/exit-requests/",
            {"terms_accepted": True},
            actor=u1,
        )
        self.assertEqual(req1.status_code, 201, req1.content)
        req2 = self.inv_post(
            f"portal/self/exit-requests/",
            {"terms_accepted": True},
            actor=u2,
        )
        self.assertEqual(req2.status_code, 201, req2.content)

        # Company-wide queue lists both active exits; investor cannot read queue
        self.client.force_authenticate(user=u1)
        self.assertEqual(self.client.get(self.inv_path("exit-requests/")).status_code, 403)

        self.client.force_authenticate(user=self.company_accountant)
        queue = self.client.get(self.inv_path("exit-requests/?status=REQUESTED"))
        self.assertEqual(queue.status_code, 200, queue.content)
        self.assertEqual(queue.data["count"], 2)

        pos = self.client.get(
            self.inv_path(f"investors/{inv1.pk}/exit-requests/{req1.data['id']}/settlement/"),
        )
        self.assertEqual(pos.status_code, 200, pos.content)
        self.assertEqual(pos.data["blockers"], ["EXIT_NOTICE_NOT_EXPIRED"])

        # Return available 10000 principal via Exit principal payment so ONLY EXIT_NOTICE_NOT_EXPIRED blocks
        pr1 = self.inv_post(
            f"investors/{inv1.pk}/exit-requests/{req1.data['id']}/principal-payments/",
            {
                "branch_id": str(self.branch.pk),
                "account_id": str(self.cash.pk),
                "amount": pos.data["principal_available"],
                "reference": "EARLY-EXIT-PRIN",
                "effective_at": timezone.now().isoformat(),
                "expected_source_version": pos.data["source_version"],
                "reason": "Return principal before early close",
            },
        )
        self.assertEqual(pr1.status_code, 201, pr1.content)
        pos = self.client.get(
            self.inv_path(f"investors/{inv1.pk}/exit-requests/{req1.data['id']}/settlement/"),
        )
        self.assertEqual(pos.status_code, 200)
        self.assertEqual(pos.data["principal_available"], "0.00")

        # Normal close blocked when notice hasn't expired
        blocked = self.inv_post(
            f"investors/{inv1.pk}/exit-requests/{req1.data['id']}/settlement/close/",
            {"expected_source_version": pos.data["source_version"], "reason": "Try normal close"},
        )
        self.assertEqual(blocked.status_code, 409)

        # Exceptional early closure succeeds cleanly with is_early_closure=True
        early = self.inv_post(
            f"investors/{inv1.pk}/exit-requests/{req1.data['id']}/settlement/close/",
            {
                "expected_source_version": pos.data["source_version"],
                "reason": "Investor requested early settlement release",
                "early_closure": True,
            },
        )
        self.assertEqual(early.status_code, 201, early.content)
        self.assertEqual(early.data["status"], "SETTLED")
        self.assertTrue(early.data["is_early_closure"])

        hist = self.client.get(
            self.inv_path(f"investors/{inv1.pk}/exit-requests/{req1.data['id']}/settlement/history/"),
        )
        self.assertEqual(hist.status_code, 200, hist.content)
        self.assertTrue(hist.data["closure"]["is_early_closure"])

        # Portal reflects SETTLED + closure info + EXIT_SETTLED fund status
        self.client.force_authenticate(user=u1)
        portal = self.client.get(self.inv_path("portal/self/"))
        self.assertEqual(portal.status_code, 200)
        self.assertEqual(portal.data["fund_position"]["status"], "EXIT_SETTLED")
        self.assertTrue(portal.data["exit_requests"][0]["closure"]["is_early_closure"])

    def test_q73_q81_overpayment_disposition_post_exit_repayment_edit_and_excess_refund(self):
        # Backdate credit to 2026-01-01 so default 6-month period (2026-01-01..2026-06-30) is complete
        credit_at = datetime(2026, 1, 1, 10, 0, tzinfo=dt_timezone.utc)
        inv_a = self.create_investor("q73-a", credit_effective_at=credit_at)
        inv_b = self.create_investor("q73-b", credit_effective_at=credit_at)
        InvestorProfitShareAgreement.objects.create(
            tenant=self.company, investor=inv_a, share_percentage=Decimal("50.0000"),
            effective_at=credit_at, actor=self.company_accountant,
        )
        u_a = self._bind_portal(inv_a, "q73-user-a")

        other_branch = Branch.objects.create(tenant=self.company, name="West")
        other_branch_acc = make_user("west-acc", tenant=self.company)
        m_other = other_branch_acc.tenant_memberships.get(tenant=self.company)
        CompanyRoleGrant.objects.create(membership=m_other, role="accountant", branch=other_branch, assigned_by=self.company_accountant)
        BranchAssignment.objects.create(membership=m_other, branch=other_branch, assigned_by=self.company_accountant)

        src_branch_acc = make_user("east-acc", tenant=self.company)
        m_src = src_branch_acc.tenant_memberships.get(tenant=self.company)
        CompanyRoleGrant.objects.create(membership=m_src, role="accountant", branch=self.branch, assigned_by=self.company_accountant)
        BranchAssignment.objects.create(membership=m_src, branch=self.branch, assigned_by=self.company_accountant)

        credit_id = str(InvestorFundCredit.objects.filter(tenant=self.company, investor=inv_a).first().pk)

        vehicle = self.create_vehicle("KL 11 Q 7373")
        # Create purchase (10,000: 10,000 funded by inv_a -> 0 available until recovery) and sale (14,000 -> 4,000 profit -> 2,000 inv_a share)
        purchase_resp = self.post(
            "purchases/",
            {
                "vehicle_id": str(vehicle.pk),
                "branch_id": str(self.branch.pk),
                "purchase_cost": "10000.00",
                "seller_name": "Seller Q73",
                "investor_id": str(inv_a.pk),
                "investor_fund_amount": "10000.00",
                "running_capital_amount": "0.00",
                "initial_payment_amount": "0.00",
                "purchased_at": (credit_at + timedelta(days=5)).isoformat(),
            },
            "q73-purchase",
        )
        self.assertEqual(purchase_resp.status_code, 201, purchase_resp.content)

        sale_resp = self.post(
            "sales/",
            {
                "vehicle_id": str(vehicle.pk),
                "branch_id": str(self.branch.pk),
                "sale_price": "14000.00",
                "buyer_name": "Buyer Q73",
                "buyer_phone": "9876543210",
                "sold_at": (credit_at + timedelta(days=30)).isoformat(),
            },
            "q73-sale",
        )
        self.assertEqual(sale_resp.status_code, 201, sale_resp.content)
        collect_resp = self.post(
            f"sales/{sale_resp.data['id']}/receipts/",
            {"account_id": str(self.bank.pk), "amount": "14000.00", "reference": "Q73-COLLECT", "effective_at": (credit_at + timedelta(days=31)).isoformat()},
            "q73-collect",
        )
        self.assertEqual(collect_resp.status_code, 201, collect_resp.content)
        from apps.investment.services import create_vehicle_capital_recovery
        pos_v = self.financial_position(vehicle).data
        create_vehicle_capital_recovery(
            actor=self.company_accountant, company_id=self.company.pk,
            sale_id=sale_resp.data["id"], expected_source_version=pos_v["source_version"],
            reason="Q73 recovery", key="q73-cap-rec", path="/internal/q73-cap-rec/",
        )
        pos_v = self.financial_position(vehicle).data
        conf = self.post(
            f"vehicles/{vehicle.pk}/financial-position/confirm/",
            {"expected_source_version": pos_v["source_version"], "reason": "Q73 profit confirm"},
            "q73-conf",
        )
        self.assertEqual(conf.status_code, 201, conf.content)

        # Pay 2000 profit during deal via vehicle result payment
        pp = self.inv_post(
            f"vehicle-results/{conf.data['id']}/profit-payments/",
            {"account_id": str(self.bank.pk), "amount": "2000.00", "effective_at": (credit_at + timedelta(days=32)).isoformat()},
        )
        self.assertEqual(pp.status_code, 201, pp.content)

        # Reconcile period & confirm balanced position first
        self.client.force_authenticate(user=self.company_accountant)
        proj = self.client.get(self.inv_path(f"investors/{inv_a.pk}/profit-periods/")).data
        p0 = proj["periods"][0]
        rec1 = self.inv_post(
            f"investors/{inv_a.pk}/profit-period-reconciliations/",
            {"period_start": p0["period_start"], "expected_source_version": p0["source_version"], "reason": "Initial reconcile"},
        )
        self.assertEqual(rec1.status_code, 201, rec1.content)
        pos1 = self.inv_post(
            f"investors/{inv_a.pk}/profit-positions/",
            {"reconciliation_id": rec1.data["id"], "expected_source_version": rec1.data["source_version"], "reason": "Confirm initial"},
        )
        self.assertEqual(pos1.status_code, 201, pos1.content)

        # Also pay Interim 500 -> net becomes -500 recoverable after restatement (and trigger FundCredit correction so restatement overpayment is eligible)
        interim_cfg = self.inv_post(
            f"investors/{inv_a.pk}/interim-configurations/",
            {"amount": "500.00", "effective_date": "2026-02-01"},
        )
        self.assertEqual(interim_cfg.status_code, 201, interim_cfg.content)
        interim_pay = self.inv_post(
            f"investors/{inv_a.pk}/interim-payments/",
            {
                "branch_id": str(self.branch.pk),
                "account_id": str(self.cash.pk),
                "amount": "500.00",
                "effective_at": datetime(2026, 2, 15, 10, 0, tzinfo=dt_timezone.utc).isoformat(),
            },
        )
        self.assertEqual(interim_pay.status_code, 201, interim_pay.content)

        # Reconcile restatement to establish previous_reconciliation (v2: -500.00 RECOVERABLE)
        proj2 = self.client.get(self.inv_path(f"investors/{inv_a.pk}/profit-periods/")).data
        p2 = proj2["periods"][0]
        rec2 = self.inv_post(
            f"investors/{inv_a.pk}/profit-period-reconciliations/",
            {"period_start": p2["period_start"], "expected_source_version": p2["source_version"], "reason": "Restatement after correction"},
        )
        self.assertEqual(rec2.status_code, 201, rec2.content)
        pos2 = self.inv_post(
            f"investors/{inv_a.pk}/profit-positions/",
            {"reconciliation_id": rec2.data["id"], "expected_source_version": rec2.data["source_version"], "reason": "Confirm recoverable 500"},
        )
        self.assertEqual(pos2.status_code, 201, pos2.content)
        self.assertEqual(pos2.data["kind"], "RECOVERABLE")
        self.assertEqual(pos2.data["amount"], "500.00")

        # Return remaining available principal (5000.00) or attribute a separate 5000 credit to inv_b so principal_available is 0 at Exit!
        # Wait: credit started at 10,000, purchase used 10,000, recovery returned 10,000 -> available is 10,000!
        # Add another 5000 credit to inv_a and return 5000 + correct 10,000 -> wait: credit with use_allocations cannot be reduced below used!
        # So record a second unallocated 5000 credit on inv_a, return 10,000 principal (first credit), and correct second credit (5000 -> inv_b)!
        second_credit = self.inv_post(
            "fund/credits/",
            {
                "investor_id": str(inv_a.pk),
                "branch_id": str(self.branch.pk),
                "account_id": str(self.cash.pk),
                "amount": "5000.00",
                "reference": "Q73-WRONG-CREDIT",
                "effective_at": (credit_at + timedelta(days=40)).isoformat(),
            },
        )
        self.assertEqual(second_credit.status_code, 201, second_credit.content)
        corr = self.inv_post(
            f"fund/credits/{second_credit.data['id']}/corrections/",
            {
                "from_investor_id": str(inv_a.pk),
                "to_investor_id": str(inv_b.pk),
                "amount": "5000.00",
                "effective_at": (credit_at + timedelta(days=40)).isoformat(),
                "reason": "Wrong investor recorded originally on deposit",
            },
        )
        self.assertEqual(corr.status_code, 201, corr.content)

        # Investor requests Exit, principal_available = 10000 -> settle principal via Exit principal payment first (partial=10000)
        ex = self.inv_post("portal/self/exit-requests/", {"terms_accepted": True}, actor=u_a)
        self.assertEqual(ex.status_code, 201, ex.content)
        exit_id = ex.data["id"]

        self.client.force_authenticate(user=self.company_accountant)
        settle0 = self.client.get(self.inv_path(f"investors/{inv_a.pk}/exit-requests/{exit_id}/settlement/")).data
        pr_pay = self.inv_post(
            f"investors/{inv_a.pk}/exit-requests/{exit_id}/principal-payments/",
            {
                "branch_id": str(self.branch.pk),
                "account_id": str(self.cash.pk),
                "amount": settle0["principal_available"],
                "reference": "Q73-PRIN-EXIT",
                "effective_at": timezone.now().isoformat(),
                "expected_source_version": settle0["source_version"],
                "reason": "Return full principal before Exit close",
            },
        )
        self.assertEqual(pr_pay.status_code, 201, pr_pay.content)

        # Settlement blocked without disposing 500.00 overpayment
        self.client.force_authenticate(user=self.company_accountant)
        settle = self.client.get(self.inv_path(f"investors/{inv_a.pk}/exit-requests/{exit_id}/settlement/"))
        self.assertEqual(settle.status_code, 200, settle.content)
        self.assertEqual(settle.data["principal_available"], "0.00")
        self.assertTrue(settle.data["confirmed_positions"][0]["eligible_for_overpayment_disposition"])

        fail_close = self.inv_post(
            f"investors/{inv_a.pk}/exit-requests/{exit_id}/settlement/close/",
            {"expected_source_version": settle.data["source_version"], "reason": "Attempt close without disposition", "early_closure": True},
        )
        self.assertEqual(fail_close.status_code, 409)

        # Wrong branch accountant rejected on overpayment disposition (Q74)
        wrong_branch_disp = self.inv_post(
            f"investors/{inv_a.pk}/exit-requests/{exit_id}/overpayment-dispositions/",
            {"position_id": pos2.data["id"], "branch_id": str(other_branch.pk), "disposition": "KEEP_OPEN", "reason": "Other branch attempt"},
            actor=other_branch_acc,
        )
        self.assertEqual(wrong_branch_disp.status_code, 409)

        # Source branch accountant can record KEEP_OPEN disposition!
        disp_resp = self.inv_post(
            f"investors/{inv_a.pk}/exit-requests/{exit_id}/overpayment-dispositions/",
            {"position_id": pos2.data["id"], "branch_id": str(self.branch.pk), "disposition": "KEEP_OPEN", "reason": "Keep 500 open for post-Exit collection"},
            actor=src_branch_acc,
        )
        self.assertEqual(disp_resp.status_code, 201, disp_resp.content)
        disp_id = disp_resp.data["id"]

        # Reload settlement position (as Company Accountant) & close Exit with early closure
        self.client.force_authenticate(user=self.company_accountant)
        settle2_resp = self.client.get(self.inv_path(f"investors/{inv_a.pk}/exit-requests/{exit_id}/settlement/"))
        self.assertEqual(settle2_resp.status_code, 200, settle2_resp.content)
        settle2 = settle2_resp.data
        closed = self.inv_post(
            f"investors/{inv_a.pk}/exit-requests/{exit_id}/settlement/close/",
            {"expected_source_version": settle2["source_version"], "reason": "Close keeping 500 overpayment open", "early_closure": True},
        )
        self.assertEqual(closed.status_code, 201, closed.content)

        # Q76-Q78: Record two post-Exit repayments (300 then 400 -> total 700, 200 excess) as Cash/Bank Receipts (NO INCOME)
        income_before = AccountingEvent.objects.filter(tenant=self.company, event_type=AccountingEvent.EventType.INCOME).count()
        rep1 = self.inv_post(
            f"investors/{inv_a.pk}/exit-requests/{exit_id}/overpayment-dispositions/{disp_id}/repayments/",
            {"branch_id": str(self.branch.pk), "account_id": str(self.cash.pk), "amount": "300.00", "effective_at": timezone.now().isoformat(), "note": "First post-Exit installment"},
            actor=src_branch_acc,
        )
        self.assertEqual(rep1.status_code, 201, rep1.content)
        self.assertEqual(rep1.data["remaining_open_amount"], "200.00")

        # Q79: Edit saved repayment entry from 300 to 250 -> normal view shows 250, original receipt remains 300.00!
        rep1_id = rep1.data["repayments"][0]["id"]
        rep1_event_id = rep1.data["repayments"][0]["accounting_event_id"]
        edited = self.inv_post(
            f"investors/{inv_a.pk}/exit-requests/{exit_id}/overpayment-repayments/{rep1_id}/edit/",
            {"applied_amount": "250.00", "note": "Adjusted entry split", "reason": "Clerical allocation fix"},
            actor=src_branch_acc,
        )
        self.assertEqual(edited.status_code, 201, edited.content)
        self.assertEqual(edited.data["repayments"][0]["applied_amount"], "250.00")
        self.assertEqual(edited.data["repayments"][0]["receipt_amount"], "300.00")
        self.assertEqual(AccountingEvent.objects.get(pk=rep1_event_id).amount, Decimal("300.00"))
        self.assertEqual(edited.data["remaining_open_amount"], "250.00")

        # Second repayment of 450 -> total applied = 700 -> excess = 200.00
        rep2 = self.inv_post(
            f"investors/{inv_a.pk}/exit-requests/{exit_id}/overpayment-dispositions/{disp_id}/repayments/",
            {"branch_id": str(self.branch.pk), "account_id": str(self.bank.pk), "amount": "450.00", "effective_at": timezone.now().isoformat(), "note": "Second installment"},
        )
        self.assertEqual(rep2.status_code, 201, rep2.content)
        self.assertEqual(rep2.data["remaining_open_amount"], "0.00")
        self.assertEqual(rep2.data["excess_amount"], "200.00")
        self.assertEqual(AccountingEvent.objects.filter(tenant=self.company, event_type=AccountingEvent.EventType.INCOME).count(), income_before)

        # Q80-Q81: Refund before choosing REFUND fails; choose REFUND -> allow partial refunds (120 then 80) -> reject 1 more
        no_choice_ref = self.inv_post(
            f"investors/{inv_a.pk}/exit-requests/{exit_id}/overpayment-dispositions/{disp_id}/refunds/",
            {"branch_id": str(self.branch.pk), "account_id": str(self.cash.pk), "amount": "100.00", "effective_at": timezone.now().isoformat(), "reason": "Before choice"},
        )
        self.assertEqual(no_choice_ref.status_code, 409)

        ch = self.inv_post(
            f"investors/{inv_a.pk}/exit-requests/{exit_id}/overpayment-dispositions/{disp_id}/excess-choice/",
            {"choice": "REFUND", "reason": "Investor asked to return excess payment"},
        )
        self.assertEqual(ch.status_code, 201, ch.content)

        expense_before = AccountingEvent.objects.filter(tenant=self.company, event_type=AccountingEvent.EventType.EXPENSE).count()
        rf1 = self.inv_post(
            f"investors/{inv_a.pk}/exit-requests/{exit_id}/overpayment-dispositions/{disp_id}/refunds/",
            {"branch_id": str(self.branch.pk), "account_id": str(self.cash.pk), "amount": "120.00", "effective_at": timezone.now().isoformat(), "reason": "Partial excess refund 1"},
        )
        self.assertEqual(rf1.status_code, 201, rf1.content)
        self.assertEqual(rf1.data["excess_due_back_remaining"], "80.00")

        over_rf = self.inv_post(
            f"investors/{inv_a.pk}/exit-requests/{exit_id}/overpayment-dispositions/{disp_id}/refunds/",
            {"branch_id": str(self.branch.pk), "account_id": str(self.cash.pk), "amount": "90.00", "effective_at": timezone.now().isoformat(), "reason": "Over-refund attempt"},
        )
        self.assertEqual(over_rf.status_code, 409)

        rf2 = self.inv_post(
            f"investors/{inv_a.pk}/exit-requests/{exit_id}/overpayment-dispositions/{disp_id}/refunds/",
            {"branch_id": str(self.branch.pk), "account_id": str(self.cash.pk), "amount": "80.00", "effective_at": timezone.now().isoformat(), "reason": "Final excess refund 2"},
        )
        self.assertEqual(rf2.status_code, 201, rf2.content)
        self.assertEqual(rf2.data["excess_due_back_remaining"], "0.00")
        self.assertEqual(AccountingEvent.objects.filter(tenant=self.company, event_type=AccountingEvent.EventType.EXPENSE).count(), expense_before)
