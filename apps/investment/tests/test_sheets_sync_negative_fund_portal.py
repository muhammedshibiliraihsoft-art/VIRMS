"""Tests for negative Investor Available Fund, Portal category visibility, and Mullas Sheets sync."""

from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import CompanyRoleGrant, RoleAssignment, User
from apps.accounting.models import AccountingAccount, AccountingCategory
from apps.accounting.services import create_category
from apps.common.domain_mutations import DomainConflict
from apps.garage.models import GarageJob
from apps.garage.services import company_pool_summary, create_job as create_garage_job
from apps.investment.models import Investor, InvestorAccountBinding
from apps.investment.portal import bind_account
from apps.investment.services import (
    confirm_vehicle_result,
    create_fund_credit,
    create_interim_configuration,
    create_interim_payment,
    create_investor,
    create_profit_share_agreement,
    create_vehicle_capital_recovery,
    create_vehicle_profit_payment,
    fund_summary,
    create_principal_return,
)
from apps.tenants.models import Branch, CompanyModuleCode, CompanyModuleState, Tenant, TenantMembership
from apps.vehicles.models import Vehicle
from apps.vehicles.services import (
    correct_sale,
    correct_vehicle_expense,
    create_sale,
    create_sale_receipt,
    create_stock_vehicle_with_purchase,
    create_vehicle,
    create_vehicle_expense,
    get_vehicle_financial_position,
)

SHEETS_DIR = Path(
    r"C:\Users\Admin\.gemini\antigravity\brain\ff3b1935-ae42-4966-b09a-7b7cce156b18\scratch"
)


def _setup_company_fixture():
    past = timezone.now() - timezone.timedelta(days=60)
    admin = User.objects.create_user(
        login_id="admin_nf", email="admin_nf@example.com", password="Password123!",
        account_kind="platform", is_active=True, must_change_password=False,
    )
    accountant = User.objects.create_user(
        login_id="acc_nf", email="acc_nf@example.com", password="Password123!",
        account_kind="company", is_active=True, must_change_password=False,
    )
    marwan_user = User.objects.create_user(
        login_id="marwan", email="marwan@example.com", password="Password123!",
        account_kind="company", is_active=True, must_change_password=False,
    )
    testac2_user = User.objects.create_user(
        login_id="testac2", email="testac2@example.com", password="Password123!",
        account_kind="company", is_active=True, must_change_password=False,
    )

    company = Tenant.objects.create(name="Mullas Cars", slug="mullas-cars", is_active=True)
    branch = Branch.objects.create(tenant=company, name="testbr", is_active=True)

    for u in (admin, accountant, marwan_user, testac2_user):
        TenantMembership.objects.create(tenant=company, user=u, assigned_by=admin, effective_from=past)

    RoleAssignment.objects.create(
        user=admin, role=RoleAssignment.Role.BACK_OFFICE, assigned_by=admin, effective_from=past,
    )
    acc_membership = TenantMembership.objects.get(tenant=company, user=accountant)
    CompanyRoleGrant.objects.create(
        membership=acc_membership, role=CompanyRoleGrant.Role.ACCOUNTANT, assigned_by=admin, effective_from=past,
    )
    for inv_user in (marwan_user, testac2_user):
        inv_membership = TenantMembership.objects.get(tenant=company, user=inv_user)
        CompanyRoleGrant.objects.create(
            membership=inv_membership, role=CompanyRoleGrant.Role.INVESTOR, assigned_by=admin, effective_from=past,
        )
    for mod in (
        CompanyModuleCode.ACCOUNTING,
        CompanyModuleCode.AUDIT_CORRECTIONS,
        CompanyModuleCode.INVESTMENT,
        CompanyModuleCode.VEHICLE_MANAGEMENT,
        CompanyModuleCode.VEHICLE_EXPENSE_MANAGEMENT,
        CompanyModuleCode.INVESTOR_PORTAL,
        CompanyModuleCode.GARAGE,
    ):
        CompanyModuleState.objects.create(
            tenant=company, module_code=mod, state=CompanyModuleState.State.ENABLED, version=1,
            effective_from=past, changed_by=admin,
        )

    account = AccountingAccount.objects.create(
        tenant=company, label="SBI", account_type=AccountingAccount.AccountType.BANK,
        created_by=accountant, is_active=True,
    )
    return company, branch, account, admin, accountant, marwan_user, testac2_user


class NegativeFundAndPortalVisibilityTests(TestCase):
    def test_negative_fund_overdraft_recovery_and_blocked_withdrawal(self):
        company, branch, account, admin, accountant, marwan_user, _ = _setup_company_fixture()
        inv_res = create_investor(
            actor=accountant, company_id=company.pk, key="inv-muhsin", path="/inv/", name="MUHSIN",
        )
        inv = Investor.objects.get(pk=inv_res.body["id"])
        create_profit_share_agreement(
            actor=admin, company_id=company.pk, investor_id=inv.pk,
            share_percentage=Decimal("33.0000"),
            effective_at=timezone.now() - timezone.timedelta(days=30),
            key="agr-muhsin", path="/agr/",
        )
        bind_account(
            actor=accountant, company_id=company.pk, investor_id=inv.pk,
            key="bind-muhsin", path="/bind/", account_id=marwan_user.pk,
        )

        # Credit 100,000
        create_fund_credit(
            actor=accountant, company_id=company.pk, key="cred-1", path="/cred/",
            investor_id=inv.pk, branch_id=branch.pk, account_id=account.pk,
            amount=Decimal("100000.00"), reference="FUND-1",
            effective_at=timezone.now() - timezone.timedelta(days=10),
        )

        # Purchase 125,000 -> goes -25,000.00!
        v1 = create_stock_vehicle_with_purchase(
            actor=accountant, company_id=company.pk, key="veh-1", path="/veh/",
            branch_id=branch.pk, registration="KL02K8779", model="Test Car",
            purchase_cost="125000.00", seller_name="Seller", seller_phone="9999999999",
            investor_id=inv.pk, investor_fund_amount="125000.00", running_capital_amount="0.00",
            purchased_at=timezone.now() - timezone.timedelta(days=5),
            initial_payment_amount="125000.00", initial_payment_account_id=account.pk,
            initial_payment_effective_at=timezone.now() - timezone.timedelta(days=5),
        )
        vid = v1.body["vehicle"]["id"]

        # Expense 13,300 -> goes -38,300.00!
        cat = create_category(
            actor=accountant, company_id=company.pk, key="cat-tire", path="/cat/",
            kind=AccountingCategory.Kind.VEHICLE_EXPENSE, label="Tire purchase",
        )
        exp = create_vehicle_expense(
            actor=accountant, company_id=company.pk, vehicle_id=vid, key="exp-1", path="/exp/",
            amount="13300.00", description="Tire purchase", category_id=cat.body["id"],
            investor_id=inv.pk, effective_at=timezone.now() - timezone.timedelta(days=4),
        )

        summary = fund_summary(actor=accountant, company_id=company.pk, investor_id=inv.pk)
        self.assertEqual(Decimal(summary["available_amount"]), Decimal("-38300.00"))

        # Upward expense correction (+1,700 -> -40,000.00)
        correct_vehicle_expense(
            actor=accountant, company_id=company.pk, expense_id=exp.body["id"],
            key="exp-corr-1", path="/exp-corr/",
            amount="15000.00", reason="Extra tire cost",
        )
        summary2 = fund_summary(actor=accountant, company_id=company.pk, investor_id=inv.pk)
        self.assertEqual(Decimal(summary2["available_amount"]), Decimal("-40000.00"))

        # Cash principal return MUST still be blocked when negative!
        with self.assertRaises(DomainConflict) as ctx:
            create_principal_return(
                actor=accountant, company_id=company.pk, key="ret-1", path="/ret/",
                investor_id=inv.pk, branch_id=branch.pk, account_id=account.pk,
                amount=Decimal("1000.00"), reference="RET-1",
                effective_at=timezone.now(),
            )
        self.assertEqual(ctx.exception.get_codes()["code"], "FUND_AVAILABLE_INSUFFICIENT")

        # Portal & Report reflect -40,000.00
        client = APIClient()
        client.force_authenticate(user=marwan_user)
        portal_res = client.get(f"/api/v1/tenants/{company.pk}/investment/portal/self/")
        self.assertEqual(portal_res.status_code, 200)
        self.assertEqual(portal_res.data["fund_position"]["status"], "ACTIVE")
        self.assertEqual(portal_res.data["fund_position"]["ledger_available_amount"], "-40000.00")

        # Check portal vehicle fund_entries & fund-history category_label
        veh_card = portal_res.data["vehicles"][0]
        self.assertEqual(veh_card["fund_entry_count"], 3)
        self.assertEqual(Decimal(veh_card["net_committed_amount"]), Decimal("140000.00"))
        labels = [e["category_label"] for e in veh_card["fund_entries"]]
        self.assertIn("Full amount paid for acquisition", labels)
        self.assertIn("Tire purchase", labels)

        hist_res = client.get(f"/api/v1/tenants/{company.pk}/investment/portal/self/fund-history/?page=1")
        self.assertEqual(hist_res.status_code, 200)
        for row in hist_res.data["results"]:
            if row["activity_type"] in ("VEHICLE_COMMITMENT", "COMMITMENT_ADJUSTMENT"):
                self.assertIn(row["source_kind"], ("PURCHASE", "EXPENSE"))
                self.assertIsNotNone(row["category_label"])

        acc_client = APIClient()
        acc_client.force_authenticate(user=accountant)
        rep_res = acc_client.get(f"/api/v1/tenants/{company.pk}/reports/investor-fund-report/")
        self.assertEqual(rep_res.status_code, 200)
        self.assertEqual(rep_res.data["rows"][0]["available"], "-40000.00")

        # Sale & recovery reduces negative balance (-40,000 + 25,000 = -15,000)
        sale = create_sale(
            actor=accountant, company_id=company.pk, key="sale-1", path="/sale/",
            vehicle_id=vid, branch_id=branch.pk, sale_price="200000.00",
            buyer_name="Buyer", buyer_phone="8888888888",
            sold_at=timezone.now() - timezone.timedelta(days=1),
            initial_receipt_amount="25000.00", initial_receipt_account_id=account.pk,
            initial_receipt_reference="REC-1",
        )
        pos = get_vehicle_financial_position(
            actor=accountant, company_id=company.pk, vehicle_id=vid,
        )
        create_vehicle_capital_recovery(
            actor=accountant, company_id=company.pk, sale_id=sale.body["id"],
            expected_source_version=pos["source_version"], reason="Partial recovery",
            key="rec-1", path="/rec/",
        )
        summary3 = fund_summary(actor=accountant, company_id=company.pk, investor_id=inv.pk)
        self.assertEqual(Decimal(summary3["available_amount"]), Decimal("-15000.00"))

        # Check portal company_capital_overdraft and company_pool_summary while negative
        portal_res2 = client.get(f"/api/v1/tenants/{company.pk}/investment/portal/self/")
        self.assertEqual(portal_res2.status_code, 200)
        self.assertEqual(portal_res2.data["fund_position"]["company_capital_overdraft"], "15000.00")
        pool = company_pool_summary(actor=accountant, company_id=company.pk)
        self.assertEqual(pool["investor_overdraft_outstanding"], "15000.00")

        # Mixed-funded vehicle: Company Running Capital must recover FIRST before Investor Principal
        # (receipt 1 = 70k recovers 60k Company Running Capital FIRST + 10k Investor Principal SECOND),
        # and Profit payout must be blocked with COMPANY_CAPITAL_OVERDRAFT_UNSETTLED while available < 0!
        v2 = create_stock_vehicle_with_purchase(
            actor=accountant, company_id=company.pk, key="veh-2", path="/veh2/",
            branch_id=branch.pk, registration="KL09MIX001", model="Mixed Car",
            purchase_cost="100000.00", seller_name="Seller2", seller_phone="9999999998",
            investor_id=inv.pk, investor_fund_amount="40000.00", running_capital_amount="60000.00",
            purchased_at=timezone.now() - timezone.timedelta(days=2),
            initial_payment_amount="100000.00", initial_payment_account_id=account.pk,
            initial_payment_effective_at=timezone.now() - timezone.timedelta(days=2),
        )
        v2_id = v2.body["vehicle"]["id"]
        # Available is now -15,000 - 40,000 = -55,000
        sale2 = create_sale(
            actor=accountant, company_id=company.pk, key="sale-2", path="/sale2/",
            vehicle_id=v2_id, branch_id=branch.pk, sale_price="120000.00",
            buyer_name="Buyer2", buyer_phone="8888888887",
            sold_at=timezone.now() - timezone.timedelta(days=1),
            initial_receipt_amount="70000.00", initial_receipt_account_id=account.pk,
            initial_receipt_reference="REC-2",
        )
        from apps.vehicles.services import create_sale_receipt
        from apps.investment.models import VehicleCapitalRecoveryReceiptAllocation
        create_sale_receipt(
            actor=accountant, company_id=company.pk, sale_id=sale2.body["id"],
            key="rec-2b", path="/rec2b/", account_id=account.pk,
            amount="50000.00", reference="REC-2B", effective_at=timezone.now(),
        )
        pos2 = get_vehicle_financial_position(actor=accountant, company_id=company.pk, vehicle_id=v2_id)
        rec2 = create_vehicle_capital_recovery(
            actor=accountant, company_id=company.pk, sale_id=sale2.body["id"],
            expected_source_version=pos2["source_version"], reason="Mixed full recovery",
            key="rec-2", path="/rec2/",
        ).body
        self.assertEqual(Decimal(rec2["running_capital"]), Decimal("60000.00"))
        self.assertEqual(Decimal(rec2["investor_principal"]), Decimal("40000.00"))
        # Receipt 1 (70k) must have recovered 60k Company Running Capital FIRST, then 10k Investor Principal
        r_allocs = list(
            VehicleCapitalRecoveryReceiptAllocation.objects.filter(recovery_id=rec2["id"])
            .order_by("receipt__effective_at", "receipt__id")
        )
        self.assertEqual(r_allocs[0].running_capital, Decimal("60000.00"))
        self.assertEqual(r_allocs[0].investor_principal, Decimal("10000.00"))
        self.assertEqual(r_allocs[1].running_capital, Decimal("0.00"))
        self.assertEqual(r_allocs[1].investor_principal, Decimal("30000.00"))

        pos2c = get_vehicle_financial_position(actor=accountant, company_id=company.pk, vehicle_id=v2_id)
        conf2 = confirm_vehicle_result(
            actor=accountant, company_id=company.pk, vehicle_id=v2_id,
            expected_source_version=pos2c["source_version"], reason="Confirm profit",
            key="conf-2", path="/conf2/",
        ).body
        # Available is now -55,000 + 40,000 = -15,000 -> Profit payout MUST be blocked!
        with self.assertRaises(DomainConflict) as p_ctx:
            create_vehicle_profit_payment(
                actor=accountant, company_id=company.pk,
                result_confirmation_id=conf2["id"],
                account_id=account.pk, amount="1000.00",
                key="ppay-1", path="/ppay1/",
            )
        self.assertEqual(p_ctx.exception.get_codes()["code"], "COMPANY_CAPITAL_OVERDRAFT_UNSETTLED")

        # Refill overdraft (+20,000 credit -> available becomes +5,000 >= 0) -> Profit payout succeeds!
        create_fund_credit(
            actor=accountant, company_id=company.pk, key="cred-refill", path="/cred-refill/",
            investor_id=inv.pk, branch_id=branch.pk, account_id=account.pk,
            amount=Decimal("20000.00"), reference="REFILL-1", effective_at=timezone.now(),
        )
        ppay = create_vehicle_profit_payment(
            actor=accountant, company_id=company.pk,
            result_confirmation_id=conf2["id"],
            account_id=account.pk, amount="1000.00",
            key="ppay-2", path="/ppay2/",
        ).body
        self.assertEqual(Decimal(ppay["amount"]), Decimal("1000.00"))

    def test_monthly_interim_allowed_during_overdraft_while_profit_blocked(self):
        company, branch, account, admin, accountant, _, _ = _setup_company_fixture()
        inv_res = create_investor(
            actor=accountant, company_id=company.pk, key="inv-od-opt-a", path="/inv-od-a/", name="MUHSIN OPT A",
        )
        inv = Investor.objects.get(pk=inv_res.body["id"])
        create_profit_share_agreement(
            actor=admin, company_id=company.pk, investor_id=inv.pk,
            share_percentage=Decimal("40.0000"),
            effective_at=timezone.now() - timezone.timedelta(days=30),
            key="agr-od-opt-a", path="/agr-od-a/",
        )
        create_fund_credit(
            actor=accountant, company_id=company.pk, key="cred-od-a", path="/cred-od-a/",
            investor_id=inv.pk, branch_id=branch.pk, account_id=account.pk,
            amount=Decimal("100000.00"), reference="FUND-OD-A",
            effective_at=timezone.now() - timezone.timedelta(days=10),
        )
        # Vehicle 1 pushes Investor Available Fund to -15,000.00
        create_stock_vehicle_with_purchase(
            actor=accountant, company_id=company.pk, key="veh-od-1", path="/veh-od-1/",
            branch_id=branch.pk, registration="KL09ODA001", model="Overdraft Car 1",
            purchase_cost="115000.00", seller_name="Seller1", seller_phone="9999999901",
            investor_id=inv.pk, investor_fund_amount="115000.00", running_capital_amount="0.00",
            purchased_at=timezone.now() - timezone.timedelta(days=5),
            initial_payment_amount="115000.00", initial_payment_account_id=account.pk,
            initial_payment_effective_at=timezone.now() - timezone.timedelta(days=5),
        )
        # Vehicle 2 bought for 40,000 and sold fully paid for 60,000 (auto-recovers & confirms profit)
        v2 = create_stock_vehicle_with_purchase(
            actor=accountant, company_id=company.pk, key="veh-od-2", path="/veh-od-2/",
            branch_id=branch.pk, registration="KL09ODA002", model="Overdraft Car 2",
            purchase_cost="40000.00", seller_name="Seller2", seller_phone="9999999902",
            investor_id=inv.pk, investor_fund_amount="40000.00", running_capital_amount="0.00",
            purchased_at=timezone.now() - timezone.timedelta(days=4),
            initial_payment_amount="40000.00", initial_payment_account_id=account.pk,
            initial_payment_effective_at=timezone.now() - timezone.timedelta(days=4),
        )
        v2_id = v2.body["vehicle"]["id"]
        sale2 = create_sale(
            actor=accountant, company_id=company.pk, key="sale-od-2", path="/sale-od-2/",
            vehicle_id=v2_id, branch_id=branch.pk, sale_price="60000.00",
            buyer_name="Buyer2", buyer_phone="8888888802",
            sold_at=timezone.now() - timezone.timedelta(days=2),
            initial_receipt_amount="60000.00", initial_receipt_account_id=account.pk,
            initial_receipt_reference="REC-OD-2",
        )
        pos2 = get_vehicle_financial_position(actor=accountant, company_id=company.pk, vehicle_id=v2_id)
        if not (pos2.get("capital_recovery") or {}).get("is_complete"):
            create_vehicle_capital_recovery(
                actor=accountant, company_id=company.pk, sale_id=sale2.body["id"],
                expected_source_version=pos2["source_version"], reason="Full recovery",
                key="rec-od-2", path="/rec-od-2/",
            )
            pos2 = get_vehicle_financial_position(actor=accountant, company_id=company.pk, vehicle_id=v2_id)
        confirmed = pos2.get("confirmed_result") or {}
        if confirmed.get("is_current") and confirmed.get("id"):
            conf_id = confirmed["id"]
        else:
            conf_id = confirm_vehicle_result(
                actor=accountant, company_id=company.pk, vehicle_id=v2_id,
                expected_source_version=pos2["source_version"], reason="Confirm profit",
                key="conf-od-2", path="/conf-od-2/",
            ).body["id"]

        summary = fund_summary(actor=accountant, company_id=company.pk, investor_id=inv.pk)
        self.assertEqual(Decimal(summary["available_amount"]), Decimal("-15000.00"))

        # Vehicle Profit payout MUST remain blocked while Available Fund < 0
        with self.assertRaises(DomainConflict) as p_ctx:
            create_vehicle_profit_payment(
                actor=accountant, company_id=company.pk,
                result_confirmation_id=conf_id,
                account_id=account.pk, amount="1000.00",
                key="ppay-od-a-1", path="/ppay-od-a-1/",
            )
        self.assertEqual(p_ctx.exception.get_codes()["code"], "COMPANY_CAPITAL_OVERDRAFT_UNSETTLED")

        # Option A: Monthly Interim payout MUST succeed even while Available Fund is negative (-15,000)
        cur_month = timezone.localdate(timezone.now()).replace(day=1)
        icfg = create_interim_configuration(
            actor=accountant, company_id=company.pk, investor_id=inv.pk,
            amount=Decimal("5000.00"), effective_date=cur_month, cycle_day=1,
            key="icfg-od-a-1", path="/icfg-od-a-1/",
        )
        self.assertEqual(icfg.status, 201, icfg.body)
        ipay = create_interim_payment(
            actor=accountant, company_id=company.pk, investor_id=inv.pk,
            branch_id=branch.pk, account_id=account.pk,
            amount=Decimal("1000.00"), effective_at=timezone.now(),
            key="ipay-od-a-1", path="/ipay-od-a-1/",
        )
        self.assertEqual(ipay.status, 201, ipay.body)
        self.assertEqual(Decimal(ipay.body["amount"]), Decimal("1000.00"))

    def test_mixed_funded_partial_sale_correction_without_refund_keeps_fund_available(self):
        from apps.investment.fund_position import FundPositionReviewRequired, investor_fund_position

        company, branch, account, admin, accountant, _, _ = _setup_company_fixture()
        inv_res = create_investor(
            actor=accountant, company_id=company.pk, key="inv-mix-corr", path="/inv-mix-corr/", name="MUHSIN MIX",
        )
        inv = Investor.objects.get(pk=inv_res.body["id"])
        create_profit_share_agreement(
            actor=admin, company_id=company.pk, investor_id=inv.pk,
            share_percentage=Decimal("33.0000"),
            effective_at=timezone.now() - timezone.timedelta(days=30),
            key="agr-mix-corr", path="/agr-mix-corr/",
        )
        create_fund_credit(
            actor=accountant, company_id=company.pk, key="cred-mix-corr", path="/cred-mix-corr/",
            investor_id=inv.pk, branch_id=branch.pk, account_id=account.pk,
            amount=Decimal("200000.00"), reference="FUND-MIX-CORR",
            effective_at=timezone.now() - timezone.timedelta(days=10),
        )
        # Mixed-funded vehicle mirroring KL11F3708 (50k investor + 160k running capital)
        v = create_stock_vehicle_with_purchase(
            actor=accountant, company_id=company.pk, key="veh-mix-corr", path="/veh-mix-corr/",
            branch_id=branch.pk, registration="KL11F3708T", model="Mixed Partial Corr",
            purchase_cost="210000.00", seller_name="Seller", seller_phone="9999999911",
            investor_id=inv.pk, investor_fund_amount="50000.00", running_capital_amount="160000.00",
            purchased_at=timezone.now() - timezone.timedelta(days=5),
            initial_payment_amount="210000.00", initial_payment_account_id=account.pk,
            initial_payment_effective_at=timezone.now() - timezone.timedelta(days=5),
        )
        vid = v.body["vehicle"]["id"]
        sale = create_sale(
            actor=accountant, company_id=company.pk, key="sale-mix-corr", path="/sale-mix-corr/",
            vehicle_id=vid, branch_id=branch.pk, sale_price="375000.00",
            buyer_name="Buyer", buyer_phone="8888888811",
            sold_at=timezone.now() - timezone.timedelta(days=2),
            initial_receipt_amount="25000.00", initial_receipt_account_id=account.pk,
            initial_receipt_reference="REC-MIX-CORR",
        )
        pos = get_vehicle_financial_position(actor=accountant, company_id=company.pk, vehicle_id=vid)
        if Decimal(pos["capital_recovery"]["investor_principal"] or "0") == 0:
            create_vehicle_capital_recovery(
                actor=accountant, company_id=company.pk, sale_id=sale.body["id"],
                expected_source_version=pos["source_version"], reason="Partial advance recovery",
                key="rec-mix-corr", path="/rec-mix-corr/",
            )

        # Sale correction with NO refund due (sale_price 370,000 >= received 25,000) MUST NOT lock fund
        corr_ok = correct_sale(
            actor=accountant, company_id=company.pk, sale_id=sale.body["id"],
            key="corr-mix-ok", path="/corr-mix-ok/",
            reason="Updated price without refund due",
            sale_price="370000.00",
        )
        self.assertEqual(corr_ok.status, 201, corr_ok.body)
        summary = fund_summary(actor=accountant, company_id=company.pk, investor_id=inv.pk)
        self.assertEqual(Decimal(summary["available_amount"]), Decimal("175000.00"))
        pos_data = investor_fund_position(company=company, investor=inv)
        self.assertEqual(pos_data.available, Decimal("175000.00"))

        # Sale correction LOWER than received (sale_price 20,000 < received 25,000 -> refund_due 5,000)
        # MUST STILL fail closed with FUND_RECOVERY_REVIEW_REQUIRED / FundPositionReviewRequired
        corr_refund = correct_sale(
            actor=accountant, company_id=company.pk, sale_id=sale.body["id"],
            key="corr-mix-refund", path="/corr-mix-refund/",
            reason="Price lowered below collected advance",
            sale_price="20000.00",
        )
        self.assertEqual(corr_refund.status, 201, corr_refund.body)
        with self.assertRaises(DomainConflict) as f_ctx:
            fund_summary(actor=accountant, company_id=company.pk, investor_id=inv.pk)
        self.assertEqual(f_ctx.exception.get_codes()["code"], "FUND_RECOVERY_REVIEW_REQUIRED")
        with self.assertRaises(FundPositionReviewRequired):
            investor_fund_position(company=company, investor=inv)

    def test_kl11f3708_full_collection_auto_recovers_and_confirms_after_handover_sale_correction(self):
        company, branch, account, admin, accountant, _, _ = _setup_company_fixture()
        inv_res = create_investor(
            actor=accountant, company_id=company.pk, key="inv-kl11-sim", path="/inv-kl11-sim/", name="MUHSIN SIM",
        )
        inv = Investor.objects.get(pk=inv_res.body["id"])
        create_profit_share_agreement(
            actor=admin, company_id=company.pk, investor_id=inv.pk,
            share_percentage=Decimal("33.0000"),
            effective_at=timezone.now() - timezone.timedelta(days=30),
            key="agr-kl11-sim", path="/agr-kl11-sim/",
        )
        create_fund_credit(
            actor=accountant, company_id=company.pk, key="cred-kl11-sim", path="/cred-kl11-sim/",
            investor_id=inv.pk, branch_id=branch.pk, account_id=account.pk,
            amount=Decimal("100000.00"), reference="FUND-KL11-SIM",
            effective_at=timezone.now() - timezone.timedelta(days=15),
        )
        v = create_stock_vehicle_with_purchase(
            actor=accountant, company_id=company.pk, key="veh-kl11-sim", path="/veh-kl11-sim/",
            branch_id=branch.pk, registration="KL11F3708S", model="KL11 Simulation",
            purchase_cost="210000.00", seller_name="Seller", seller_phone="9999999922",
            investor_id=inv.pk, investor_fund_amount="50000.00", running_capital_amount="160000.00",
            purchased_at=timezone.now() - timezone.timedelta(days=10),
            initial_payment_amount="210000.00", initial_payment_account_id=account.pk,
            initial_payment_effective_at=timezone.now() - timezone.timedelta(days=10),
        )
        vid = v.body["vehicle"]["id"]
        cat = create_category(
            actor=accountant, company_id=company.pk, key="cat-kl11-sim", path="/cat-kl11-sim/",
            kind=AccountingCategory.Kind.VEHICLE_EXPENSE, label="Workshop Sim",
        )
        create_vehicle_expense(
            actor=accountant, company_id=company.pk, vehicle_id=vid,
            key="exp-kl11-sim", path="/exp-kl11-sim/",
            amount="113287.00", description="Full workshop expenses",
            category_id=cat.body["id"], investor_id=inv.pk,
            effective_at=timezone.now() - timezone.timedelta(days=8),
        )
        # Available is now 100,000 - 50,000 - 113,287 = -63,287.00
        sale = create_sale(
            actor=accountant, company_id=company.pk, key="sale-kl11-sim", path="/sale-kl11-sim/",
            vehicle_id=vid, branch_id=branch.pk, sale_price="375000.00",
            buyer_name="Sheet Buyer", buyer_phone="8888888822",
            sold_at=timezone.now() - timezone.timedelta(days=5),
            initial_receipt_amount="25000.00", initial_receipt_account_id=account.pk,
            initial_receipt_reference="REC-KL11-ADV",
        )
        # Handover-only SaleCorrection (price unchanged at 375,000, refund_due = 0)
        corr = correct_sale(
            actor=accountant, company_id=company.pk, sale_id=sale.body["id"],
            key="corr-kl11-ho", path="/corr-kl11-ho/",
            reason="Unticked handed over",
            is_handed_over=False,
        )
        self.assertEqual(corr.status, 201, corr.body)

        # Record remaining 350,000 receipt -> MUST auto-recover all capital and auto-confirm profit
        rec2 = create_sale_receipt(
            actor=accountant, company_id=company.pk, sale_id=sale.body["id"],
            key="rec-kl11-bal", path="/rec-kl11-bal/",
            account_id=account.pk, amount="350000.00",
            reference="REC-KL11-BAL", effective_at=timezone.now(),
        )
        self.assertEqual(rec2.status, 201, rec2.body)

        pos = get_vehicle_financial_position(actor=accountant, company_id=company.pk, vehicle_id=vid)
        self.assertTrue(pos["capital_recovery"]["is_complete"])
        self.assertEqual(Decimal(pos["capital_recovery"]["investor_principal"]), Decimal("163287.00"))
        self.assertEqual(Decimal(pos["capital_recovery"]["running_capital"]), Decimal("160000.00"))
        self.assertTrue(pos["confirmed_result"]["is_current"])
        self.assertEqual(pos["confirmed_result"]["result_kind"], "PROFIT")
        self.assertEqual(Decimal(pos["confirmed_result"]["result_amount"]), Decimal("51713.00"))
        summary = fund_summary(actor=accountant, company_id=company.pk, investor_id=inv.pk)
        self.assertEqual(Decimal(summary["available_amount"]), Decimal("100000.00"))


class SyncMullasSheetsTests(TestCase):
    def test_selective_reset_preserves_bindings_and_reconciles_both_sheets(self):
        if not SHEETS_DIR.exists():
            self.skipTest("Exported Google Sheets JSONs not present in scratch dir.")

        company, branch, account, admin, accountant, marwan_user, testac2_user = _setup_company_fixture()

        # Pre-populate existing investors + bindings + test data mirroring Neon DB
        mansoorka = Investor.objects.get(pk=create_investor(
            actor=accountant, company_id=company.pk, key="pre-man", path="/inv/", name="MANSOORKA",
        ).body["id"])
        marwan = Investor.objects.get(pk=create_investor(
            actor=accountant, company_id=company.pk, key="pre-mar", path="/inv/", name="MARWAN",
        ).body["id"])
        muhsin = Investor.objects.get(pk=create_investor(
            actor=accountant, company_id=company.pk, key="pre-muh", path="/inv/", name="MUHSIN MANU",
        ).body["id"])
        testac2_inv = Investor.objects.get(pk=create_investor(
            actor=accountant, company_id=company.pk, key="pre-t2", path="/inv/", name="testac2",
        ).body["id"])
        test3_inv = Investor.objects.get(pk=create_investor(
            actor=accountant, company_id=company.pk, key="pre-t3", path="/inv/", name="test3",
        ).body["id"])

        b_marwan = InvestorAccountBinding.objects.get(pk=bind_account(
            actor=accountant, company_id=company.pk, investor_id=marwan.pk,
            key="bind-mar", path="/bind/", account_id=marwan_user.pk,
        ).body["id"])
        b_testac2 = InvestorAccountBinding.objects.get(pk=bind_account(
            actor=accountant, company_id=company.pk, investor_id=testac2_inv.pk,
            key="bind-t2", path="/bind/", account_id=testac2_user.pk,
        ).body["id"])

        # Pre-existing test vehicle + garage job that MUST be wiped by --reset-transactions
        test_veh_res = create_vehicle(
            actor=accountant, company_id=company.pk, key="pre-veh", path="/veh/",
            branch_id=branch.pk, registration="KL78TY6560", model="Old Test",
        )
        create_garage_job(
            actor=accountant, company_id=company.pk, branch_id=branch.pk,
            vehicle_id=test_veh_res.body["id"],
            context=GarageJob.Context.EXTERNAL_CUSTOMER,
            contact_name="bc", contact_phone="9999999999",
            key="pre-job", path="/garage/",
        )

        call_command(
            "sync_mullas_sheets",
            "--company-name=Mullas Cars",
            "--account-label=SBI",
            f"--sheets-dir={SHEETS_DIR}",
            "--reset-transactions",
            "--apply",
            "--confirm-company=Mullas Cars",
        )

        # 1. Verify all pre-existing Investor UUIDs and bindings survived 100%
        self.assertTrue(Investor.objects.filter(pk=mansoorka.pk, name="MANSOORKA").exists())
        self.assertTrue(Investor.objects.filter(pk=marwan.pk, name="MARVAN").exists())
        self.assertTrue(Investor.objects.filter(pk=muhsin.pk, name="MUHSIN MANU").exists())
        self.assertTrue(Investor.objects.filter(pk=testac2_inv.pk, name="testac2").exists())
        self.assertTrue(Investor.objects.filter(pk=test3_inv.pk, name="test3").exists())
        self.assertTrue(InvestorAccountBinding.objects.filter(pk=b_marwan.pk, investor=marwan, account=marwan_user).exists())
        self.assertTrue(InvestorAccountBinding.objects.filter(pk=b_testac2.pk, investor=testac2_inv, account=testac2_user).exists())

        # 2. Verify test vehicle & garage job were wiped
        self.assertFalse(Vehicle.objects.filter(tenant=company, registration="KL78TY6560").exists())
        self.assertEqual(GarageJob.objects.filter(tenant=company).count(), 0)

        # 3. Verify BONE created, KLL10X4621 vehicle-only, KL10B7747 under BONE
        bone = Investor.objects.get(tenant=company, name="BONE")
        self.assertTrue(Vehicle.objects.filter(tenant=company, registration="KLL10X4621").exists())
        self.assertTrue(Vehicle.objects.filter(tenant=company, registration="KL10B7747").exists())

        # 4. Verify exact investor summaries
        expected = {
            muhsin.pk: (Decimal("500000.00"), Decimal("-30800.00"), Decimal("6930.00")),
            marwan.pk: (Decimal("1000000.00"), Decimal("220000.00"), Decimal("19899.00")),
            mansoorka.pk: (Decimal("1885000.00"), Decimal("1200.00"), Decimal("0.00")),
            bone.pk: (Decimal("500000.00"), Decimal("500000.00"), Decimal("31600.00")),
        }
        for inv_pk, (exp_cred, exp_avail, exp_prof) in expected.items():
            s = fund_summary(actor=accountant, company_id=company.pk, investor_id=inv_pk)
            self.assertEqual(Decimal(s["credit_total"]), exp_cred)
            self.assertEqual(Decimal(s["available_amount"]), exp_avail)
            self.assertEqual(Decimal(s["investor_share_total"]), exp_prof)

        # Verify company_pool_summary and portal/self/ overdraft fields after sync
        pool = company_pool_summary(actor=accountant, company_id=company.pk)
        self.assertEqual(pool["investor_overdraft_outstanding"], "30800.00")
        self.assertEqual(
            Decimal(pool["total_company_capital_deployed"]),
            Decimal(pool["running_capital_outstanding"]) + Decimal("30800.00"),
        )
        muhsin_user = User.objects.create_user(
            login_id="muhsin_u", email="muhsin_u@example.com", password="Password123!",
            account_kind="company", is_active=True, must_change_password=False,
        )
        muhsin_m = TenantMembership.objects.create(
            tenant=company, user=muhsin_user, assigned_by=admin, effective_from=timezone.now() - timezone.timedelta(days=1),
        )
        CompanyRoleGrant.objects.create(
            membership=muhsin_m, role=CompanyRoleGrant.Role.INVESTOR, assigned_by=admin, effective_from=timezone.now() - timezone.timedelta(days=1),
        )
        bind_account(
            actor=accountant, company_id=company.pk, investor_id=muhsin.pk,
            key="bind-muhsin-sync", path="/bind/", account_id=muhsin_user.pk,
        )
        muhsin_client = APIClient()
        muhsin_client.force_authenticate(user=muhsin_user)
        p_res = muhsin_client.get(f"/api/v1/tenants/{company.pk}/investment/portal/self/")
        self.assertEqual(p_res.status_code, 200)
        self.assertEqual(p_res.data["fund_position"]["ledger_available_amount"], "-30800.00")
        self.assertEqual(p_res.data["fund_position"]["company_capital_overdraft"], "30800.00")
