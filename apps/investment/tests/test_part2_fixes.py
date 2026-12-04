from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.tests.test_users import make_user
from apps.accounting.models import AccountingAccount
from apps.investment.models import Investor, InvestorProfitShareAgreement
from apps.investment.services import INVESTOR_PROFIT_TIME_ZONE
from apps.tenants.models import Branch, CompanyModuleState, Tenant
from apps.vehicles.models import Vehicle


class Part2Partition3FixTests(TestCase):
    def setUp(self):
        self.company = Tenant.objects.create(name="P3 Fix Motors", slug="p3-fix-motors")
        self.branch_a = Branch.objects.create(tenant=self.company, name="Central")
        self.branch_b = Branch.objects.create(tenant=self.company, name="West")
        self.company_accountant = make_user("p3f-acc", role="accountant", tenant=self.company)
        self.investor_user = make_user("p3f-inv", role="investor", tenant=self.company)
        for code in ("vehicle_management", "accounting", "investment", "investor_portal"):
            CompanyModuleState.objects.create(
                tenant=self.company,
                module_code=code,
                state=CompanyModuleState.State.ENABLED,
                version=1,
                effective_from=timezone.now() - timedelta(days=90),
                changed_by=self.company_accountant,
            )
        self.bank = AccountingAccount.objects.create(
            tenant=self.company,
            account_type=AccountingAccount.AccountType.BANK,
            label="Main Bank",
            created_by=self.company_accountant,
        )
        self.client = APIClient()

    def _inv_post(self, suffix, body, key, user=None):
        self.client.force_authenticate(user=user or self.company_accountant)
        return self.client.post(
            f"/api/v1/tenants/{self.company.pk}/investment/{suffix}",
            body,
            format="json",
            HTTP_IDEMPOTENCY_KEY=key,
        )

    def _inv_get(self, suffix, user=None):
        self.client.force_authenticate(user=user or self.company_accountant)
        return self.client.get(f"/api/v1/tenants/{self.company.pk}/investment/{suffix}")

    def _veh_post(self, suffix, body, key):
        self.client.force_authenticate(user=self.company_accountant)
        return self.client.post(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/{suffix}",
            body,
            format="json",
            HTTP_IDEMPOTENCY_KEY=key,
        )

    def _veh_pos(self, vehicle_id):
        self.client.force_authenticate(user=self.company_accountant)
        return self.client.get(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/vehicles/{vehicle_id}/financial-position/"
        )

    def _setup_investor(self, name="Partner", amount="20000.00", share="50.0000", tag="1", eff=None, bind=False):
        inv_resp = self._inv_post("investors/", {"name": name}, f"inv-{tag}")
        self.assertEqual(inv_resp.status_code, 201, inv_resp.content)
        inv = Investor.objects.get(pk=inv_resp.data["id"])
        eff = eff or (timezone.now() - timedelta(days=20))
        self.assertEqual(
            self._inv_post(
                "fund/credits/",
                {
                    "investor_id": str(inv.pk),
                    "branch_id": str(self.branch_a.pk),
                    "account_id": str(self.bank.pk),
                    "amount": amount,
                    "reference": f"CR-{tag}",
                    "effective_at": eff.isoformat(),
                },
                f"cr-{tag}",
            ).status_code,
            201,
        )
        self.assertEqual(
            self._inv_post(
                f"investors/{inv.pk}/profit-share-agreements/",
                {"share_percentage": share, "effective_at": (eff - timedelta(hours=1)).isoformat()},
                f"agr-{tag}",
            ).status_code,
            201,
        )
        if bind:
            self.assertEqual(
                self._inv_post(
                    f"investors/{inv.pk}/portal-binding/",
                    {"account_id": str(self.investor_user.pk)},
                    f"bind-{tag}",
                ).status_code,
                201,
            )
        return inv

    def _buy_sell_confirm(self, *, reg, cost, inv_fund, investor, sale_price, collect, tag, branch=None, loss_split=None, recover_capital=True):
        branch = branch or self.branch_a
        v = Vehicle.objects.get(
            pk=self._veh_post(
                "vehicles/",
                {"registration": reg, "model": "City", "branch_id": str(branch.pk)},
                f"veh-{tag}",
            ).data["id"]
        )
        run_amt = Decimal(cost) - Decimal(inv_fund)
        p = self._veh_post(
            "purchases/",
            {
                "vehicle_id": str(v.pk),
                "branch_id": str(branch.pk),
                "purchase_cost": cost,
                "seller_name": "Seller",
                "investor_id": str(investor.pk) if Decimal(inv_fund) > 0 else None,
                "investor_fund_amount": inv_fund,
                "running_capital_amount": format(run_amt, ".2f"),
                "purchased_at": (timezone.now() - timedelta(days=5)).isoformat(),
            },
            f"purch-{tag}",
        )
        self.assertEqual(p.status_code, 201, p.content)
        sale = self._veh_post(
            "sales/",
            {
                "vehicle_id": str(v.pk),
                "branch_id": str(branch.pk),
                "sale_price": sale_price,
                "buyer_name": "Buyer",
                "buyer_phone": "9000000009",
                "initial_receipt_amount": collect,
                "initial_receipt_account_id": str(self.bank.pk),
                "initial_receipt_reference": f"RCP-{tag}",
                "sold_at": (timezone.now() - timedelta(days=1)).isoformat(),
            },
            f"sale-{tag}",
        )
        self.assertEqual(sale.status_code, 201, sale.content)
        pos = self._veh_pos(v.pk).data
        if recover_capital and Decimal(collect) == Decimal(sale_price):
            rec = self._inv_post(
                f"sales/{sale.data['id']}/capital-recoveries/",
                {"expected_source_version": pos["source_version"], "reason": "Recover"},
                f"caprec-{tag}",
            )
            self.assertEqual(rec.status_code, 201, rec.content)
            pos = self._veh_pos(v.pk).data
        confirm_body = {"expected_source_version": pos["source_version"], "reason": "Confirm result"}
        if loss_split:
            confirm_body.update(loss_split)
        conf = self._veh_post(f"vehicles/{v.pk}/financial-position/confirm/", confirm_body, f"conf-{tag}")
        self.assertEqual(conf.status_code, 201, conf.content)
        return v, p.data, sale.data, conf.data

    def test_bug_1_4_inactive_branch_rejected_for_period_repayment_and_exit_settlement(self):
        # Part A: Period repayment (RECOVERABLE position via interim > profit) rejects inactive Branch
        month_start = timezone.localdate(timezone.now(), INVESTOR_PROFIT_TIME_ZONE).replace(day=1)
        eff = timezone.now() - timedelta(days=40)
        inv1 = self._setup_investor(name="Repay Investor", amount="20000.00", tag="b14-rep", eff=eff)
        self.assertEqual(
            self._inv_post(
                f"investors/{inv1.pk}/interim-configurations/",
                {"amount": "3000.00", "effective_date": (month_start - timedelta(days=20)).replace(day=1).isoformat(), "cycle_day": 1},
                "b14-icfg",
            ).status_code,
            201,
        )
        self.assertEqual(
            self._inv_post(
                f"investors/{inv1.pk}/interim-payments/",
                {
                    "branch_id": str(self.branch_a.pk),
                    "account_id": str(self.bank.pk),
                    "amount": "3000.00",
                    "period_month": month_start.isoformat(),
                    "effective_at": timezone.now().isoformat(),
                    "note": "Interim advance",
                },
                "b14-ipay",
            ).status_code,
            201,
        )
        self._buy_sell_confirm(
            reg="KL14REP1", cost="10000.00", inv_fund="10000.00", investor=inv1,
            sale_price="12000.00", collect="12000.00", tag="b14-v1",
        )
        proj = self._inv_get(f"investors/{inv1.pk}/profit-periods/").data
        rec_p = self._inv_post(
            f"investors/{inv1.pk}/profit-period-reconciliations/",
            {"period_start": proj["periods"][0]["period_start"], "expected_source_version": proj["periods"][0]["source_version"], "reason": "Reconcile"},
            "b14-prec",
        )
        self.assertEqual(rec_p.status_code, 201, rec_p.content)
        pos_rec = self._inv_post(
            f"investors/{inv1.pk}/profit-positions/",
            {"reconciliation_id": rec_p.data["id"], "expected_source_version": proj["periods"][0]["source_version"], "reason": "Confirm recoverable"},
            "b14-ppos",
        )
        self.assertEqual(pos_rec.status_code, 201, pos_rec.content)
        self.assertEqual(pos_rec.data["kind"], "RECOVERABLE")

        self.branch_b.is_active = False
        self.branch_b.save(update_fields=["is_active"])
        rep_inactive = self._inv_post(
            f"investors/{inv1.pk}/profit-positions/{pos_rec.data['id']}/repayments/",
            {
                "branch_id": str(self.branch_b.pk),
                "account_id": str(self.bank.pk),
                "amount": "500.00",
                "effective_at": timezone.now().isoformat(),
                "expected_source_version": pos_rec.data["source_version"],
                "reason": "Inactive branch repayment",
            },
            "b14-repay-inactive",
        )
        self.assertEqual(rep_inactive.status_code, 409, rep_inactive.content)
        self.assertEqual(rep_inactive.json()["code"], "BRANCH_INACTIVE")

        # Part B: Exit principal, loss application, and profit payment all reject inactive Branch
        inv2 = self._setup_investor(name="Exit Investor", amount="30000.00", tag="b14-ex", eff=eff, bind=True)
        self._buy_sell_confirm(
            reg="KL14EX1", cost="10000.00", inv_fund="10000.00", investor=inv2,
            sale_price="14000.00", collect="14000.00", tag="b14-ex-p",
        )
        _, _, _, loss_conf = self._buy_sell_confirm(
            reg="KL14EX2", cost="10000.00", inv_fund="10000.00", investor=inv2,
            sale_price="8000.00", collect="8000.00", tag="b14-ex-l",
            loss_split={"investor_loss_amount": "1000.00", "company_loss_amount": "1000.00"},
            recover_capital=False,
        )
        proj2 = self._inv_get(f"investors/{inv2.pk}/profit-periods/").data
        rec_p2 = self._inv_post(
            f"investors/{inv2.pk}/profit-period-reconciliations/",
            {"period_start": proj2["periods"][0]["period_start"], "expected_source_version": proj2["periods"][0]["source_version"], "reason": "Reconcile exit"},
            "b14-ex-prec",
        )
        self.assertEqual(rec_p2.status_code, 201, rec_p2.content)
        pos_pay = self._inv_post(
            f"investors/{inv2.pk}/profit-positions/",
            {"reconciliation_id": rec_p2.data["id"], "expected_source_version": proj2["periods"][0]["source_version"], "reason": "Confirm payable"},
            "b14-ex-ppos",
        )
        self.assertEqual(pos_pay.status_code, 201, pos_pay.content)
        ex_resp = self._inv_post(
            "portal/self/exit-requests/",
            {"terms_accepted": True, "terms_version": "investor-exit-request-v1"},
            "b14-ex-req",
            user=self.investor_user,
        )
        self.assertEqual(ex_resp.status_code, 201, ex_resp.content)
        exit_id = ex_resp.data["id"]
        pos_ex = self._inv_get(f"investors/{inv2.pk}/exit-requests/{exit_id}/settlement/").data

        # Deactivate branch_a -> principal payment & loss application must reject 409 BRANCH_INACTIVE
        self.branch_a.is_active = False
        self.branch_a.save(update_fields=["is_active"])
        ex_pr_inactive = self._inv_post(
            f"investors/{inv2.pk}/exit-requests/{exit_id}/principal-payments/",
            {
                "branch_id": str(self.branch_a.pk),
                "account_id": str(self.bank.pk),
                "amount": pos_ex["principal_available"],
                "reference": "EX-PR-INACTIVE",
                "effective_at": timezone.now().isoformat(),
                "expected_source_version": pos_ex["source_version"],
                "reason": "Inactive principal payout",
            },
            "b14-ex-pr-inact",
        )
        self.assertEqual(ex_pr_inactive.status_code, 409, ex_pr_inactive.content)
        self.assertEqual(ex_pr_inactive.json()["code"], "BRANCH_INACTIVE")

        ex_loss_inactive = self._inv_post(
            f"investors/{inv2.pk}/exit-requests/{exit_id}/loss-applications/",
            {
                "loss_result_id": loss_conf["id"],
                "branch_id": str(self.branch_a.pk),
                "source": "AVAILABLE_FUND",
                "amount": "1000.00",
                "effective_at": timezone.now().isoformat(),
                "expected_source_version": pos_ex["source_version"],
                "reason": "Inactive loss apply",
            },
            "b14-ex-loss-inact",
        )
        self.assertEqual(ex_loss_inactive.status_code, 409, ex_loss_inactive.content)
        self.assertEqual(ex_loss_inactive.json()["code"], "BRANCH_INACTIVE")

        # Reactivate branch_a briefly to clear principal & loss, then deactivate branch_b for profit payment check
        self.branch_a.is_active = True
        self.branch_a.save(update_fields=["is_active"])
        self.assertEqual(
            self._inv_post(
                f"investors/{inv2.pk}/exit-requests/{exit_id}/loss-applications/",
                {
                    "loss_result_id": loss_conf["id"],
                    "branch_id": str(self.branch_a.pk),
                    "source": "AVAILABLE_FUND",
                    "amount": "1000.00",
                    "effective_at": timezone.now().isoformat(),
                    "expected_source_version": pos_ex["source_version"],
                    "reason": "Apply loss from available",
                },
                "b14-ex-loss-ok",
            ).status_code,
            201,
        )
        pos_ex2 = self._inv_get(f"investors/{inv2.pk}/exit-requests/{exit_id}/settlement/").data
        self.assertEqual(
            self._inv_post(
                f"investors/{inv2.pk}/exit-requests/{exit_id}/principal-payments/",
                {
                    "branch_id": str(self.branch_a.pk),
                    "account_id": str(self.bank.pk),
                    "amount": pos_ex2["principal_available"],
                    "reference": "EX-PR-OK",
                    "effective_at": timezone.now().isoformat(),
                    "expected_source_version": pos_ex2["source_version"],
                    "reason": "Drain principal",
                },
                "b14-ex-pr-ok",
            ).status_code,
            201,
        )
        pos_ex3 = self._inv_get(f"investors/{inv2.pk}/exit-requests/{exit_id}/settlement/").data
        ex_prof_inactive = self._inv_post(
            f"investors/{inv2.pk}/exit-requests/{exit_id}/profit-payments/",
            {
                "position_id": pos_pay.data["id"],
                "branch_id": str(self.branch_b.pk),
                "account_id": str(self.bank.pk),
                "amount": pos_pay.data["amount"],
                "effective_at": timezone.now().isoformat(),
                "expected_source_version": pos_ex3["source_version"],
                "reason": "Inactive profit payout",
            },
            "b14-ex-prof-inact",
        )
        self.assertEqual(ex_prof_inactive.status_code, 409, ex_prof_inactive.content)
        self.assertEqual(ex_prof_inactive.json()["code"], "BRANCH_INACTIVE")

    def test_bug_1_5_zero_fund_override_still_surfaces_stale_vehicle_result_in_profit_periods_and_portal(self):
        inv = self._setup_investor(name="Override Investor", amount="20000.00", tag="b15", bind=True)
        veh, purch, _, _ = self._buy_sell_confirm(
            reg="KL15OVR1", cost="10000.00", inv_fund="10000.00", investor=inv,
            sale_price="12000.00", collect="12000.00", tag="b15", recover_capital=False,
        )
        # Override purchase investor_fund_amount -> 0.00 (100% running capital, investor cleared)
        from apps.accounts.audit import record_event
        from apps.investment.models import InvestorFundUseAdjustment
        from apps.vehicles.models import VehiclePurchase, VehiclePurchaseCorrection
        p_obj = VehiclePurchase.objects.get(pk=purch["id"])
        corr_obj = VehiclePurchaseCorrection.objects.create(
            tenant=self.company,
            purchase=p_obj,
            branch=p_obj.branch,
            version=1,
            previous_purchase_cost=Decimal("10000.00"),
            purchase_cost=Decimal("10000.00"),
            previous_investor_fund_amount=Decimal("10000.00"),
            investor_fund_amount=Decimal("0.00"),
            previous_running_capital_amount=Decimal("0.00"),
            running_capital_amount=Decimal("10000.00"),
            investor=None,
            has_investor_override=True,
            reason="Legacy override clearing investor fund to zero",
            effective_at=timezone.now(),
            actor=self.company_accountant,
            vehicle_module_revision=p_obj.vehicle_module_revision,
            investment_module_revision=p_obj.investment_module_revision,
            accounting_module_revision=CompanyModuleState.objects.get(tenant=self.company, module_code="accounting"),
        )
        alloc = p_obj.fund_uses.get().allocations.get()
        InvestorFundUseAdjustment.objects.create(
            tenant=self.company,
            credit=alloc.credit,
            purchase_correction=corr_obj,
            amount_delta=Decimal("-10000.00"),
            actor=self.company_accountant,
            module_revision=p_obj.investment_module_revision,
            effective_at=timezone.now(),
            reason="Release fund allocation on zero-fund override",
        )
        record_event(
            action="vehicle.purchase.correct",
            actor=self.company_accountant,
            subject=self.company_accountant,
            company=self.company,
            branch=p_obj.branch,
            resource=p_obj,
            reason="Legacy override clearing investor fund to zero",
        )

        proj = self._inv_get(f"investors/{inv.pk}/profit-periods/").data
        self.assertEqual(proj["unassigned_result_count"], 1)
        self.assertEqual(proj["status"], "REVIEW_REQUIRED")

        portal = self._inv_get("portal/self/", user=self.investor_user).data
        portal_veh = [row for row in portal["vehicles"] if row["vehicle_id"] == str(veh.pk)]
        self.assertEqual(len(portal_veh), 1)
        self.assertEqual(portal_veh[0]["confirmed_result_status"], "STALE_REVIEW_REQUIRED")

    def test_bug_1_6_retroactive_interim_configuration_in_past_month_of_active_cycle_rejected(self):
        eff = timezone.now() - timedelta(days=95)
        inv = self._setup_investor(name="Interim Cycle Investor", amount="20000.00", tag="b16", eff=eff)
        current_month_start = timezone.localdate(timezone.now(), INVESTOR_PROFIT_TIME_ZONE).replace(day=1)
        three_months_ago = (current_month_start - timedelta(days=70)).replace(day=1)
        last_month = (current_month_start - timedelta(days=1)).replace(day=1)

        first = self._inv_post(
            f"investors/{inv.pk}/interim-configurations/",
            {"amount": "1000.00", "effective_date": three_months_ago.isoformat(), "cycle_day": 1},
            "b16-cfg-1",
        )
        self.assertEqual(first.status_code, 201, first.content)

        retro = self._inv_post(
            f"investors/{inv.pk}/interim-configurations/",
            {"amount": "1500.00", "effective_date": last_month.isoformat(), "cycle_day": 1},
            "b16-cfg-retro",
        )
        self.assertEqual(retro.status_code, 409, retro.content)
        self.assertEqual(retro.json()["code"], "INTERIM_NEXT_CYCLE_REQUIRED")


class Part2Partition4FixTests(TestCase):
    def setUp(self):
        self.company = Tenant.objects.create(name="P4 Inv Motors", slug="p4-inv-motors")
        self.branch_a = Branch.objects.create(tenant=self.company, name="Central")
        self.branch_b = Branch.objects.create(tenant=self.company, name="West")
        self.company_accountant = make_user("p4f-acc", role="accountant", tenant=self.company)
        self.investor_a_user = make_user("p4f-inv-a", role="investor", tenant=self.company)
        self.investor_b_user = make_user("p4f-inv-b", role="investor", tenant=self.company)
        for code in ("vehicle_management", "accounting", "investment", "investor_portal"):
            CompanyModuleState.objects.create(
                tenant=self.company,
                module_code=code,
                state=CompanyModuleState.State.ENABLED,
                version=1,
                effective_from=timezone.now() - timedelta(days=90),
                changed_by=self.company_accountant,
            )
        self.bank = AccountingAccount.objects.create(
            tenant=self.company,
            account_type=AccountingAccount.AccountType.BANK,
            label="Main Bank",
            created_by=self.company_accountant,
        )
        self.client = APIClient()

    def _inv_post(self, suffix, body, key, user=None):
        self.client.force_authenticate(user=user or self.company_accountant)
        return self.client.post(
            f"/api/v1/tenants/{self.company.pk}/investment/{suffix}",
            body,
            format="json",
            HTTP_IDEMPOTENCY_KEY=key,
        )

    def _inv_get(self, suffix, user=None):
        self.client.force_authenticate(user=user or self.company_accountant)
        return self.client.get(f"/api/v1/tenants/{self.company.pk}/investment/{suffix}")

    def _veh_post(self, suffix, body, key):
        self.client.force_authenticate(user=self.company_accountant)
        return self.client.post(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/{suffix}",
            body,
            format="json",
            HTTP_IDEMPOTENCY_KEY=key,
        )

    def _veh_pos(self, vehicle_id):
        self.client.force_authenticate(user=self.company_accountant)
        return self.client.get(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/vehicles/{vehicle_id}/financial-position/"
        )

    def _setup_investor(self, name, amount, tag, eff=None, bind_user=None):
        inv = Investor.objects.get(
            pk=self._inv_post("investors/", {"name": name}, f"p4-inv-{tag}").data["id"]
        )
        eff = eff or (timezone.now() - timedelta(days=20))
        cr = self._inv_post(
            "fund/credits/",
            {
                "investor_id": str(inv.pk),
                "branch_id": str(self.branch_a.pk),
                "account_id": str(self.bank.pk),
                "amount": amount,
                "reference": f"CR-{tag}",
                "effective_at": eff.isoformat(),
            },
            f"p4-cr-{tag}",
        )
        self.assertEqual(cr.status_code, 201, cr.content)
        self.assertEqual(
            self._inv_post(
                f"investors/{inv.pk}/profit-share-agreements/",
                {"share_percentage": "50.0000", "effective_at": (eff - timedelta(hours=1)).isoformat()},
                f"p4-agr-{tag}",
            ).status_code,
            201,
        )
        if bind_user:
            self.assertEqual(
                self._inv_post(
                    f"investors/{inv.pk}/portal-binding/",
                    {"account_id": str(bind_user.pk)},
                    f"p4-bind-{tag}",
                ).status_code,
                201,
            )
        return inv, cr.data["id"]

    def _buy_sell_confirm(self, *, reg, cost, inv_fund, investor, sale_price, tag, recover=True, loss_split=None):
        v = Vehicle.objects.get(
            pk=self._veh_post(
                "vehicles/",
                {"registration": reg, "model": "Civic", "branch_id": str(self.branch_a.pk)},
                f"p4-v-{tag}",
            ).data["id"]
        )
        p = self._veh_post(
            "purchases/",
            {
                "vehicle_id": str(v.pk),
                "branch_id": str(self.branch_a.pk),
                "purchase_cost": cost,
                "seller_name": "Seller",
                "investor_id": str(investor.pk),
                "investor_fund_amount": inv_fund,
                "running_capital_amount": format(Decimal(cost) - Decimal(inv_fund), ".2f"),
                "purchased_at": (timezone.now() - timedelta(days=5)).isoformat(),
            },
            f"p4-p-{tag}",
        )
        self.assertEqual(p.status_code, 201, p.content)
        sale = self._veh_post(
            "sales/",
            {
                "vehicle_id": str(v.pk),
                "branch_id": str(self.branch_a.pk),
                "sale_price": sale_price,
                "buyer_name": "Buyer",
                "buyer_phone": "9000099999",
                "initial_receipt_amount": sale_price,
                "initial_receipt_account_id": str(self.bank.pk),
                "initial_receipt_reference": f"RCP-{tag}",
                "sold_at": (timezone.now() - timedelta(days=1)).isoformat(),
            },
            f"p4-s-{tag}",
        )
        self.assertEqual(sale.status_code, 201, sale.content)
        pos = self._veh_pos(v.pk).data
        if recover:
            rec = self._inv_post(
                f"sales/{sale.data['id']}/capital-recoveries/",
                {"expected_source_version": pos["source_version"], "reason": "Recover"},
                f"p4-rec-{tag}",
            )
            self.assertEqual(rec.status_code, 201, rec.content)
            pos = self._veh_pos(v.pk).data
        body = {"expected_source_version": pos["source_version"], "reason": "Confirm result"}
        if loss_split:
            body.update(loss_split)
        conf = self._veh_post(f"vehicles/{v.pk}/financial-position/confirm/", body, f"p4-conf-{tag}")
        self.assertEqual(conf.status_code, 201, conf.content)
        return v, conf.data

    def test_bug_1_1_interim_advance_caps_deal_profit_payment_loss_offset_and_sql_trigger(self):
        from django.db import IntegrityError, transaction
        from apps.investment.models import InvestorVehicleProfitPayment, VehicleResultConfirmation
        from apps.tenants.models import CompanyModuleState

        eff = timezone.now() - timedelta(days=30)
        inv, _ = self._setup_investor("Cap Investor", "40000.00", "b11", eff=eff)
        month_start = timezone.localdate(timezone.now(), INVESTOR_PROFIT_TIME_ZONE).replace(day=1)
        self.assertEqual(
            self._inv_post(
                f"investors/{inv.pk}/interim-configurations/",
                {"amount": "8000.00", "effective_date": (month_start - timedelta(days=15)).replace(day=1).isoformat(), "cycle_day": 1},
                "b11-icfg",
            ).status_code,
            201,
        )
        self.assertEqual(
            self._inv_post(
                f"investors/{inv.pk}/interim-payments/",
                {
                    "branch_id": str(self.branch_a.pk),
                    "account_id": str(self.bank.pk),
                    "amount": "8000.00",
                    "period_month": month_start.isoformat(),
                    "effective_at": timezone.now().isoformat(),
                    "note": "8000 interim advance",
                },
                "b11-ipay",
            ).status_code,
            201,
        )

        # Profit vehicle: 20k -> 40k => 10k investor profit share; Loss vehicle: 10k -> 4k => -3k investor loss share
        v_p, conf_p = self._buy_sell_confirm(
            reg="KL11PROF1", cost="20000.00", inv_fund="20000.00",
            investor=inv, sale_price="40000.00", tag="b11p", recover=True,
        )
        _, conf_l = self._buy_sell_confirm(
            reg="KL11LOSS1", cost="10000.00", inv_fund="10000.00",
            investor=inv, sale_price="4000.00", tag="b11l", recover=False,
            loss_split={"investor_loss_amount": "3000.00", "company_loss_amount": "3000.00"},
        )

        # Financial position must report only 2000.00 remaining (10000 - 8000 interim)
        pos_p = self._veh_pos(v_p.pk).data
        self.assertEqual(pos_p["confirmed_result"]["investor_profit_remaining"], "2000.00")

        # 10000.00 or 2001.00 deal payout and 2500.00 loss offset MUST be rejected
        over_pay = self._inv_post(
            f"vehicle-results/{conf_p['id']}/profit-payments/",
            {"account_id": str(self.bank.pk), "amount": "10000.00"},
            "b11-over-10k",
        )
        self.assertEqual(over_pay.status_code, 409, over_pay.content)
        self.assertEqual(over_pay.json()["code"], "INVESTOR_PROFIT_PAYMENT_EXCEEDS_BALANCE")

        over_offset = self._inv_post(
            f"vehicle-results/{conf_l['id']}/profit-loss-offsets/",
            {"profit_result_id": conf_p["id"], "amount": "2500.00", "reason": "Exceeds remaining after interim"},
            "b11-over-off",
        )
        self.assertEqual(over_offset.status_code, 409, over_offset.content)
        self.assertEqual(over_offset.json()["code"], "INVESTOR_LOSS_OFFSET_EXCEEDS_PROFIT")

        # Apply 1000 offset + pay 1000 deal profit = 2000 total remaining -> succeeds, then 1.00 fails
        self.assertEqual(
            self._inv_post(
                f"vehicle-results/{conf_l['id']}/profit-loss-offsets/",
                {"profit_result_id": conf_p["id"], "amount": "1000.00", "reason": "Within 2000 remaining"},
                "b11-off-ok",
            ).status_code,
            201,
        )
        self.assertEqual(
            self._inv_post(
                f"vehicle-results/{conf_p['id']}/profit-payments/",
                {"account_id": str(self.bank.pk), "amount": "1000.00"},
                "b11-pay-ok",
            ).status_code,
            201,
        )
        self.assertEqual(
            self._inv_post(
                f"vehicle-results/{conf_p['id']}/profit-payments/",
                {"account_id": str(self.bank.pk), "amount": "1.00"},
                "b11-pay-1",
            ).status_code,
            409,
        )

        # Direct ORM / DB trigger check bypassing service must ALSO fail on constraint trigger
        from django.db import connection

        conf_obj = VehicleResultConfirmation.objects.get(pk=conf_p["id"])
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                InvestorVehicleProfitPayment.objects.create(
                    tenant=self.company,
                    result_confirmation=conf_obj,
                    investor=inv,
                    branch=self.branch_a,
                    account=self.bank,
                    amount=Decimal("100.00"),
                    effective_at=timezone.now(),
                    actor=self.company_accountant,
                    vehicle_module_revision=CompanyModuleState.objects.get(tenant=self.company, module_code="vehicle_management"),
                    investment_module_revision=CompanyModuleState.objects.get(tenant=self.company, module_code="investment"),
                    description="Direct SQL trigger test",
                    source_reference="TRIGGER-TEST-1",
                )
                with connection.cursor() as cursor:
                    cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")

    def test_bug_1_2_reassigned_allocated_credit_fails_closed_and_isolates_fund_history(self):
        from apps.investment.fund_position import FundPositionReviewRequired, investor_fund_position

        eff = timezone.now() - timedelta(days=20)
        inv_a, c1_id = self._setup_investor("Inv A", "10000.00", "b12a", eff=eff, bind_user=self.investor_a_user)
        # C2 for Inv A
        c2_res = self._inv_post(
            "fund/credits/",
            {
                "investor_id": str(inv_a.pk),
                "branch_id": str(self.branch_a.pk),
                "account_id": str(self.bank.pk),
                "amount": "10000.00",
                "reference": "CR-C2",
                "effective_at": (eff + timedelta(hours=1)).isoformat(),
            },
            "b12-c2",
        )
        self.assertEqual(c2_res.status_code, 201, c2_res.content)
        inv_b, _ = self._setup_investor("Inv B", "5000.00", "b12b", eff=eff, bind_user=self.investor_b_user)

        # Use C1 on Inv A's private vehicle KL01PRIV1
        v_a = self._veh_post(
            "vehicles/",
            {"registration": "KL01PRIV1", "model": "Alto", "branch_id": str(self.branch_a.pk)},
            "b12-veh-a",
        ).data
        self.assertEqual(
            self._veh_post(
                "purchases/",
                {
                    "vehicle_id": v_a["id"],
                    "branch_id": str(self.branch_a.pk),
                    "purchase_cost": "10000.00",
                    "seller_name": "Seller A",
                    "investor_id": str(inv_a.pk),
                    "investor_fund_amount": "10000.00",
                    "running_capital_amount": "0.00",
                },
                "b12-purch-a",
            ).status_code,
            201,
        )

        # Reassign allocated C1 from Inv A -> Inv B
        corr = self._inv_post(
            f"fund/credits/{c1_id}/corrections/",
            {"to_investor_id": str(inv_b.pk), "reason": "Mistaken investor on C1"},
            "b12-reassign",
        )
        self.assertEqual(corr.status_code, 201, corr.content)

        # Inv A CANNOT withdraw C2 after C1 reassignment -> fail closed 409
        ret_blocked = self._inv_post(
            "fund/principal-returns/",
            {
                "investor_id": str(inv_a.pk),
                "branch_id": str(self.branch_a.pk),
                "account_id": str(self.bank.pk),
                "amount": "5000.00",
                "reference": "RET-C2-BLOCK",
                "effective_at": timezone.now().isoformat(),
            },
            "b12-ret-c2",
        )
        self.assertEqual(ret_blocked.status_code, 409, ret_blocked.content)
        self.assertEqual(ret_blocked.json()["code"], "FUND_RECOVERY_REVIEW_REQUIRED")

        # fund/summary aligns with investor_fund_position (both Inv A & Inv B require manual review)
        with self.assertRaises(FundPositionReviewRequired):
            investor_fund_position(company=self.company, investor=inv_a)
        with self.assertRaises(FundPositionReviewRequired):
            investor_fund_position(company=self.company, investor=inv_b)
        self.assertEqual(
            self._inv_get(f"fund/summary/?investor_id={inv_a.pk}").status_code,
            409,
        )
        self.assertEqual(
            self._inv_get(f"fund/summary/?investor_id={inv_b.pk}").status_code,
            409,
        )

        # Inv B's portal/self/fund-history/ NEVER exposes Inv A's vehicle registration KL01PRIV1
        # while still showing CREDIT_ATTRIBUTION_IN for Inv B (preserving Phase C portal compatibility)
        hist_b = self._inv_get("portal/self/fund-history/", user=self.investor_b_user)
        self.assertEqual(hist_b.status_code, 200, hist_b.content)
        self.assertNotIn("KL01PRIV1", hist_b.content.decode("utf-8"))
        self.assertIn("CREDIT_ATTRIBUTION_IN", [row["activity_type"] for row in hist_b.data["results"]])

    def test_sql_parity_0051_inactive_branch_triggers(self):
        from django.db import IntegrityError, transaction
        from apps.investment.models import (
            InvestorExitLossApplication,
            InvestorExitRequest,
            InvestorExitProfitPayment,
            InvestorProfitPeriodPosition,
        )
        from apps.tenants.models import CompanyModuleState

        eff = timezone.now() - timedelta(days=30)
        inv, _ = self._setup_investor("SQL Guard Inv", "20000.00", "sqlg", eff=eff, bind_user=self.investor_a_user)
        self._buy_sell_confirm(
            reg="KL99SQL1", cost="10000.00", inv_fund="10000.00",
            investor=inv, sale_price="14000.00", tag="sqlp", recover=True,
        )
        _, loss_conf = self._buy_sell_confirm(
            reg="KL99SQL2", cost="10000.00", inv_fund="10000.00",
            investor=inv, sale_price="8000.00", tag="sqll", recover=False,
            loss_split={"investor_loss_amount": "1000.00", "company_loss_amount": "1000.00"},
        )
        proj = self._inv_get(f"investors/{inv.pk}/profit-periods/").data
        rec_p = self._inv_post(
            f"investors/{inv.pk}/profit-period-reconciliations/",
            {"period_start": proj["periods"][0]["period_start"], "expected_source_version": proj["periods"][0]["source_version"], "reason": "Reconcile"},
            "sql-prec",
        ).data
        pos = self._inv_post(
            f"investors/{inv.pk}/profit-positions/",
            {"reconciliation_id": rec_p["id"], "expected_source_version": proj["periods"][0]["source_version"], "reason": "Confirm"},
            "sql-ppos",
        ).data
        exit_req = InvestorExitRequest.objects.get(
            pk=self._inv_post(
                "portal/self/exit-requests/",
                {"terms_accepted": True, "terms_version": "investor-exit-request-v1"},
                "sql-exreq",
                user=self.investor_a_user,
            ).data["id"]
        )

        # Direct SQL trigger check: inactive branch must fail even if ORM bypasses Python service
        self.branch_b.is_active = False
        self.branch_b.save(update_fields=["is_active"])
        acct_rev = CompanyModuleState.objects.get(tenant=self.company, module_code="accounting")
        inv_rev = exit_req.investment_module_revision
        pos_obj = InvestorProfitPeriodPosition.objects.get(pk=pos["id"])
        with self.assertRaisesMessage(IntegrityError, "Exit Profit payment requires current same-Company sources"):
            with transaction.atomic():
                InvestorExitProfitPayment.objects.create(
                    tenant=self.company,
                    exit_request=exit_req,
                    position=pos_obj,
                    branch=self.branch_b,
                    account=self.bank,
                    amount=Decimal("100.00"),
                    effective_at=timezone.now(),
                    reason="SQL inactive branch check",
                    actor=self.company_accountant,
                    investment_revision=inv_rev,
                    accounting_revision=acct_rev,
                )
        with self.assertRaisesMessage(IntegrityError, "Exit Loss application requires current same-Company sources"):
            with transaction.atomic():
                InvestorExitLossApplication.objects.create(
                    tenant=self.company,
                    exit_request=exit_req,
                    loss_result_id=loss_conf["id"],
                    branch=self.branch_b,
                    account=self.bank,
                    source=InvestorExitLossApplication.Source.DIRECT_RECEIPT,
                    amount=Decimal("100.00"),
                    effective_at=timezone.now(),
                    reason="SQL inactive branch loss check",
                    actor=self.company_accountant,
                    investment_revision=inv_rev,
                    accounting_revision=acct_rev,
                )

        # Reactivate branch, settle loss & principal, then confirm SQL trigger enforces period net parity
        self.branch_b.is_active = True
        self.branch_b.save(update_fields=["is_active"])
        pos_ex = self._inv_get(f"investors/{inv.pk}/exit-requests/{exit_req.pk}/settlement/").data
        loss_res = self._inv_post(
            f"investors/{inv.pk}/exit-requests/{exit_req.pk}/loss-applications/",
            {
                "loss_result_id": loss_conf["id"],
                "branch_id": str(self.branch_a.pk),
                "source": "AVAILABLE_FUND",
                "amount": "1000.00",
                "effective_at": timezone.now().isoformat(),
                "expected_source_version": pos_ex["source_version"],
                "reason": "Clear loss",
            },
            "sql-clear-loss",
        )
        self.assertEqual(loss_res.status_code, 201, loss_res.content)
        pos_ex2 = self._inv_get(f"investors/{inv.pk}/exit-requests/{exit_req.pk}/settlement/").data
        prin_res = self._inv_post(
            f"investors/{inv.pk}/exit-requests/{exit_req.pk}/principal-payments/",
            {
                "branch_id": str(self.branch_a.pk),
                "account_id": str(self.bank.pk),
                "amount": pos_ex2["principal_available"],
                "reference": "RET-SQL-9K",
                "effective_at": timezone.now().isoformat(),
                "expected_source_version": pos_ex2["source_version"],
                "reason": "Clear principal",
            },
            "sql-clear-prin",
        )
        self.assertEqual(prin_res.status_code, 201, prin_res.content)
        # KL99SQL1 profit share is 2000.00 -> >2000.00 must fail in SQL trigger; 2000.00 succeeds
        with self.assertRaisesMessage(IntegrityError, "Exit Profit payment exceeds current confirmed payable"):
            with transaction.atomic():
                InvestorExitProfitPayment.objects.create(
                    tenant=self.company,
                    exit_request=exit_req,
                    position=pos_obj,
                    branch=self.branch_b,
                    account=self.bank,
                    amount=Decimal("2001.00"),
                    effective_at=timezone.now(),
                    reason="SQL over net check",
                    actor=self.company_accountant,
                    investment_revision=inv_rev,
                    accounting_revision=acct_rev,
                )


