from datetime import date, timedelta
from decimal import Decimal
from unittest import mock
from uuid import uuid4

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import AccountSecurityEvent, CompanyRoleGrant
from apps.accounts.tests.test_users import make_user
from apps.accounting.models import (
    AccountMovement,
    AccountingAccount,
    AccountingEvent,
    AccountingSourceLink,
    FundCreditReferenceKey,
)
from apps.investment.models import (
    Investor,
    InvestorExitRequest,
    InvestorFundCredit,
    InvestorFundCreditAmendment,
    InvestorFundCreditCorrection,
    InvestorFundCreditReversal,
    InvestorFundUse,
    InvestorFundUseAllocation,
    InvestorPrincipalReturn,
    InvestorPrincipalReturnAllocation,
)
from apps.tenants.models import Branch, BranchAssignment, CompanyModuleState, Tenant


class InvestmentApiTests(TestCase):
    def setUp(self):
        self.company = Tenant.objects.create(name="North", slug="p5-north")
        self.other_company = Tenant.objects.create(name="South", slug="p5-south")
        self.branch_a = Branch.objects.create(tenant=self.company, name="Central")
        self.branch_b = Branch.objects.create(tenant=self.company, name="West")
        self.other_branch = Branch.objects.create(tenant=self.other_company, name="Other")
        self.company_accountant = make_user(
            "p5-company-accountant", role="accountant", tenant=self.company
        )
        self.branch_accountant = make_user("p5-branch-accountant", tenant=self.company)
        self.owner = make_user("p5-owner", role="owner", tenant=self.company)
        self.membership = self.branch_accountant.tenant_memberships.get(
            tenant=self.company
        )
        CompanyRoleGrant.objects.create(
            membership=self.membership,
            role=CompanyRoleGrant.Role.ACCOUNTANT,
            branch=self.branch_a,
            assigned_by=self.branch_accountant,
        )
        BranchAssignment.objects.create(
            membership=self.membership,
            branch=self.branch_a,
            assigned_by=self.branch_accountant,
        )
        self.cash = AccountingAccount.objects.create(
            tenant=self.company,
            account_type=AccountingAccount.AccountType.CASH,
            label="Till",
            created_by=self.company_accountant,
        )
        self.add_revision("investment", 1)
        self.add_revision("accounting", 1)
        self.add_revision("vehicle_management", 1)
        self.client = APIClient()

    def add_revision(self, module_code, version, state=CompanyModuleState.State.ENABLED):
        return CompanyModuleState.objects.create(
            tenant=self.company,
            module_code=module_code,
            state=state,
            version=version,
            effective_from=timezone.now(),
            changed_by=self.company_accountant,
        )

    def path(self, suffix):
        return f"/api/v1/tenants/{self.company.pk}/investment/{suffix}"

    def post(self, suffix, data, key, user=None):
        self.client.force_authenticate(user=user or self.company_accountant)
        return self.client.post(
            self.path(suffix),
            data,
            format="json",
            HTTP_IDEMPOTENCY_KEY=key,
        )

    def create_interim_investor(self, *, amount="1000.00", effective_date="2026-10-01"):
        investor = self.post(
            "investors/", {"name": "Interim Investor"}, "interim-investor"
        )
        self.assertEqual(investor.status_code, 201, investor.content)
        configuration = self.post(
            f"investors/{investor.data['id']}/interim-configurations/",
            {"amount": amount, "effective_date": effective_date},
            "interim-configuration",
        )
        self.assertEqual(configuration.status_code, 201, configuration.content)
        return investor.data["id"]

    def interim_payment(self, investor_id, *, amount, period_month="2026-10-01",
                        effective_at="2026-10-15T12:00:00+00:00", branch_id=None,
                        account_id=None, key="interim-payment", user=None):
        return self.post(
            f"investors/{investor_id}/interim-payments/",
            {
                "branch_id": str(branch_id or self.branch_a.pk),
                "account_id": str(account_id or self.cash.pk),
                "amount": amount,
                "period_month": period_month,
                "effective_at": effective_at,
            },
            key,
            user=user,
        )

    def test_phase5_branch_list_respects_company_and_branch_scope(self):
        self.client.force_authenticate(user=self.company_accountant)
        company_rows = self.client.get(self.path("branches/"))
        self.assertEqual(company_rows.status_code, 200)
        self.assertEqual({row["id"] for row in company_rows.data["results"]}, {str(self.branch_a.pk), str(self.branch_b.pk)})
        self.client.force_authenticate(user=self.branch_accountant)
        branch_rows = self.client.get(self.path("branches/"))
        self.assertEqual(branch_rows.status_code, 200)
        self.assertEqual([row["id"] for row in branch_rows.data["results"]], [str(self.branch_a.pk)])
        foreign = self.client.get(f"/api/v1/tenants/{self.other_company.pk}/investment/branches/")
        self.assertIn(foreign.status_code, (403, 404))
        self.client.force_authenticate(user=None)
        self.assertIn(self.client.get(self.path("branches/")).status_code, (401, 403))

    def test_branch_accountant_can_create_company_profile_but_not_interim_config(self):
        created = self.post(
            "investors/", {"name": "Ayaan Rahman"}, "investor-create",
            user=self.branch_accountant,
        )
        self.assertEqual(created.status_code, 201, created.content)
        self.client.force_authenticate(user=self.branch_accountant)
        denied = self.client.post(
            self.path(f"investors/{created.data['id']}/interim-configurations/"),
            {"amount": "1000.00", "effective_date": "2026-12-01"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="interim-denied",
        )
        self.assertEqual(denied.status_code, 403, denied.content)

    def test_company_accountant_can_append_interim_configuration(self):
        investor = self.post("investors/", {"name": "Ayaan"}, "investor-interim")
        self.assertEqual(investor.status_code, 201, investor.content)
        self.client.force_authenticate(user=self.company_accountant)
        response = self.client.post(
            self.path(f"investors/{investor.data['id']}/interim-configurations/"),
            {"amount": "1000.00", "effective_date": "2026-12-01"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="interim-add",
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.data["amount"], "1000.00")
        self.assertEqual(response.data["effective_date"], "2026-12-01")

    def test_interim_payment_is_partial_repeatable_capped_and_has_one_cash_link(self):
        investor_id = self.create_interim_investor()
        body = {
            "branch_id": str(self.branch_a.pk),
            "account_id": str(self.cash.pk),
            "amount": "400.00",
            "period_month": "2026-10-01",
            "effective_at": "2026-10-10T12:00:00+00:00",
        }
        first = self.post(
            f"investors/{investor_id}/interim-payments/", body, "interim-partial-1",
            self.branch_accountant,
        )
        retry = self.post(
            f"investors/{investor_id}/interim-payments/", body, "interim-partial-1",
            self.branch_accountant,
        )
        self.assertEqual(first.status_code, 201, first.content)
        self.assertEqual(retry.status_code, 201, retry.content)
        self.assertEqual(first.data["payment_id"], retry.data["payment_id"])

        second = self.interim_payment(
            investor_id, amount="600.00", key="interim-partial-2",
            user=self.branch_accountant,
        )
        self.assertEqual(second.status_code, 201, second.content)
        over_limit = self.interim_payment(
            investor_id, amount="0.01", key="interim-over-limit",
            user=self.branch_accountant,
        )
        self.assertEqual(over_limit.status_code, 409, over_limit.content)

        self.assertEqual(AccountingEvent.objects.filter(tenant=self.company).count(), 2)
        self.assertEqual(AccountMovement.objects.filter(tenant=self.company).count(), 2)
        self.assertEqual(
            sum(AccountMovement.objects.filter(tenant=self.company).values_list("delta", flat=True)),
            Decimal("-1000.00"),
        )
        first_event = AccountingEvent.objects.get(pk=first.data["accounting_event_id"])
        self.assertEqual(first_event.event_type, "INVESTOR_INTERIM_PAYMENT")
        self.assertIsNone(first_event.category_id)
        self.assertEqual(AccountMovement.objects.get(event=first_event).delta, Decimal("-400.00"))
        source_link = AccountingSourceLink.objects.get(event=first_event)
        self.assertEqual(str(source_link.investor_interim_payment_id), first.data["payment_id"])
        self.assertEqual(
            AccountingEvent.objects.filter(tenant=self.company, event_type__in=("INCOME", "EXPENSE")).count(),
            0,
        )

    def test_interim_payment_uses_cycle_configuration_and_midmonth_change_starts_next_month(self):
        with mock.patch(
            "django.utils.timezone.localdate",
            return_value=date(2026, 10, 10),
        ):
            investor_id = self.create_interim_investor()
            midmonth_rejected = self.post(
                f"investors/{investor_id}/interim-configurations/",
                {"amount": "500.00", "effective_date": "2026-10-15"},
                "interim-midmonth-rejected",
            )
            self.assertEqual(midmonth_rejected.status_code, 400, midmonth_rejected.content)
            changed = self.post(
                f"investors/{investor_id}/interim-configurations/",
                {"amount": "500.00", "effective_date": "2026-11-01"},
                "interim-midmonth-change",
            )
            self.assertEqual(changed.status_code, 201, changed.content)

        october = self.interim_payment(
            investor_id, amount="1000.00", period_month="2026-10-01",
            effective_at="2026-10-20T12:00:00+00:00", key="interim-october",
        )
        self.assertEqual(october.status_code, 201, october.content)
        november = self.interim_payment(
            investor_id, amount="500.00", period_month="2026-11-01",
            effective_at="2026-11-10T12:00:00+00:00", key="interim-november",
        )
        self.assertEqual(november.status_code, 201, november.content)
        november_over = self.interim_payment(
            investor_id, amount="0.01", period_month="2026-11-01",
            effective_at="2026-11-10T12:00:00+00:00", key="interim-november-over",
        )
        self.assertEqual(november_over.status_code, 409, november_over.content)

    def test_interim_payment_branch_scope_module_gates_and_future_date(self):
        investor_id = self.create_interim_investor()
        unauthorized_branch = self.interim_payment(
            investor_id, amount="100.00", branch_id=self.branch_b.pk,
            key="interim-branch-denied", user=self.branch_accountant,
        )
        self.assertEqual(unauthorized_branch.status_code, 403, unauthorized_branch.content)

        company_scope = self.interim_payment(
            investor_id, amount="100.00", branch_id=self.branch_b.pk,
            key="interim-company-branch", user=self.company_accountant,
        )
        self.assertEqual(company_scope.status_code, 201, company_scope.content)
        self.client.force_authenticate(user=self.branch_accountant)
        branch_history = self.client.get(
            self.path(f"investors/{investor_id}/interim-payments/?period_month=2026-10-01")
        )
        self.assertEqual(branch_history.status_code, 200, branch_history.content)
        self.assertEqual(branch_history.data["count"], 0)

        future = self.interim_payment(
            investor_id, amount="100.00", period_month="2026-12-01",
            effective_at="2026-12-20T12:00:00+00:00", key="interim-future",
        )
        self.assertIn(future.status_code, (400, 409), future.content)

        self.add_revision("investment", 2, CompanyModuleState.State.DISABLED)
        investment_off = self.interim_payment(
            investor_id, amount="100.00", key="interim-investment-off",
        )
        self.assertEqual(investment_off.status_code, 403, investment_off.content)
        self.add_revision("investment", 3)

        self.add_revision("accounting", 2, CompanyModuleState.State.DISABLED)
        accounting_off = self.interim_payment(
            investor_id, amount="100.00", key="interim-accounting-off",
        )
        self.assertEqual(accounting_off.status_code, 403, accounting_off.content)
        self.assertEqual(AccountingEvent.objects.filter(event_type="INVESTOR_INTERIM_PAYMENT").count(), 1)

    def test_fund_credit_creates_exactly_one_capital_movement_and_is_idempotent(self):
        investor = self.post("investors/", {"name": "Ayaan"}, "investor-credit")
        self.assertEqual(investor.status_code, 201, investor.content)
        body = {
            "investor_id": investor.data["id"],
            "branch_id": str(self.branch_a.pk),
            "account_id": str(self.cash.pk),
            "amount": "50000.00",
            "reference": "INVESTOR-CASH-001",
            "effective_at": timezone.now().isoformat(),
        }
        first = self.post("fund/credits/", body, "fund-credit-1", self.branch_accountant)
        retry = self.post("fund/credits/", body, "fund-credit-1", self.branch_accountant)
        self.assertEqual(first.status_code, 201, first.content)
        self.assertEqual(retry.status_code, 201, retry.content)
        self.assertEqual(first.data["id"], retry.data["id"])
        self.assertEqual(
            AccountingEvent.objects.filter(tenant=self.company).count(), 1
        )
        event = AccountingEvent.objects.get(tenant=self.company)
        self.assertEqual(event.event_type, "CAPITAL_INFLOW")
        self.assertEqual(event.amount, Decimal("50000.00"))
        self.assertEqual(event.category_id, None)
        self.assertEqual(AccountMovement.objects.filter(event=event).count(), 1)
        self.assertEqual(
            AccountMovement.objects.get(event=event).delta, Decimal("50000.00")
        )
        self.assertFalse(
            AccountingEvent.objects.filter(
                tenant=self.company, event_type__in=("INCOME", "EXPENSE")
            ).exists()
        )

    def test_fund_credit_reference_is_unique_per_company_and_account(self):
        investor = self.post("investors/", {"name": "Reference Investor"}, "ref-investor")
        body = {
            "investor_id": investor.data["id"], "branch_id": str(self.branch_a.pk),
            "account_id": str(self.cash.pk), "amount": "100.00",
            "reference": "  Transfer ABC  ", "effective_at": timezone.now().isoformat(),
        }
        first = self.post("fund/credits/", body, "ref-first")
        self.assertEqual(first.status_code, 201, first.content)
        key_row = FundCreditReferenceKey.objects.get(credit_id=first.data["id"])
        with self.assertRaises(IntegrityError), transaction.atomic():
            FundCreditReferenceKey.objects.filter(pk=key_row.pk).update(normalized_reference="forged")
        body.update(reference="transfer abc", branch_id=str(self.branch_b.pk))
        duplicate = self.post("fund/credits/", body, "ref-duplicate")
        self.assertEqual(duplicate.status_code, 409, duplicate.content)
        self.assertEqual(InvestorFundCredit.objects.count(), 1)
        self.assertEqual(AccountMovement.objects.count(), 1)
        bank = AccountingAccount.objects.create(
            tenant=self.company, account_type=AccountingAccount.AccountType.BANK,
            label="Reference bank", created_by=self.company_accountant,
        )
        body["account_id"] = str(bank.pk)
        different_account = self.post("fund/credits/", body, "ref-other-account")
        self.assertEqual(different_account.status_code, 201, different_account.content)
        self.assertEqual(AccountMovement.objects.count(), 2)

    def test_fund_credit_rejects_cross_branch_and_cross_company_objects(self):
        investor = self.post("investors/", {"name": "Ayaan"}, "investor-scope")
        body = {
            "investor_id": investor.data["id"],
            "branch_id": str(self.branch_b.pk),
            "account_id": str(self.cash.pk),
            "amount": "50000.00",
            "reference": "CROSS-BRANCH",
            "effective_at": timezone.now().isoformat(),
        }
        denied = self.post("fund/credits/", body, "fund-cross-branch", self.branch_accountant)
        self.assertIn(denied.status_code, (403, 404), denied.content)
        body["branch_id"] = str(self.other_branch.pk)
        denied_other = self.post("fund/credits/", body, "fund-other-company", self.company_accountant)
        self.assertIn(denied_other.status_code, (403, 404), denied_other.content)
        self.assertFalse(AccountingEvent.objects.exists())

    def test_fund_credit_rejects_owner_and_disabled_accounting_module(self):
        investor = self.post("investors/", {"name": "Ayaan"}, "investor-disabled")
        body = {
            "investor_id": investor.data["id"],
            "branch_id": str(self.branch_a.pk),
            "account_id": str(self.cash.pk),
            "amount": "50000.00",
            "reference": "ACCOUNTING-OFF",
            "effective_at": timezone.now().isoformat(),
        }
        owner_result = self.post("fund/credits/", body, "owner-credit", self.owner)
        self.assertEqual(owner_result.status_code, 403, owner_result.content)
        self.add_revision("accounting", 2, CompanyModuleState.State.DISABLED)
        disabled = self.post("fund/credits/", body, "accounting-off", self.company_accountant)
        self.assertEqual(disabled.status_code, 403, disabled.content)
        self.assertFalse(AccountingEvent.objects.exists())

    def test_principal_return_is_fifo_capped_idempotent_and_cash_linked(self):
        investor = self.post("investors/", {"name": "Ayaan"}, "investor-return")
        self.assertEqual(investor.status_code, 201, investor.content)
        first_time = timezone.now() - timedelta(minutes=2)
        first_credit = self.post(
            "fund/credits/",
            {
                "investor_id": investor.data["id"],
                "branch_id": str(self.branch_a.pk),
                "account_id": str(self.cash.pk),
                "amount": "30000.00",
                "reference": "CREDIT-OLD",
                "effective_at": first_time.isoformat(),
            },
            "return-credit-old",
            self.branch_accountant,
        )
        second_credit = self.post(
            "fund/credits/",
            {
                "investor_id": investor.data["id"],
                "branch_id": str(self.branch_a.pk),
                "account_id": str(self.cash.pk),
                "amount": "25000.00",
                "reference": "CREDIT-NEW",
                "effective_at": (first_time + timedelta(minutes=1)).isoformat(),
            },
            "return-credit-new",
            self.branch_accountant,
        )
        self.assertEqual(first_credit.status_code, 201, first_credit.content)
        self.assertEqual(second_credit.status_code, 201, second_credit.content)
        body = {
            "investor_id": investor.data["id"],
            "branch_id": str(self.branch_a.pk),
            "account_id": str(self.cash.pk),
            "amount": "40000.00",
            "reference": "RETURN-001",
            "effective_at": timezone.now().isoformat(),
        }
        first = self.post(
            "fund/principal-returns/", body, "return-one", self.branch_accountant
        )
        retry = self.post(
            "fund/principal-returns/", body, "return-one", self.branch_accountant
        )
        self.assertEqual(first.status_code, 201, first.content)
        self.assertEqual(retry.status_code, 201, retry.content)
        self.assertEqual(first.data["id"], retry.data["id"])
        self.assertEqual(
            first.data["allocations"],
            [
                {"credit_id": first_credit.data["id"], "amount": "30000.00"},
                {"credit_id": second_credit.data["id"], "amount": "10000.00"},
            ],
        )
        event = AccountingEvent.objects.get(pk=first.data["accounting_event_id"])
        self.assertEqual(event.event_type, "CAPITAL_OUTFLOW")
        self.assertEqual(
            AccountMovement.objects.get(event=event).delta, Decimal("-40000.00")
        )
        from apps.accounting.models import AccountingSourceLink

        link = AccountingSourceLink.objects.get(event=event)
        self.assertEqual(str(link.investor_principal_return_id), first.data["id"])
        self.assertIsNone(link.investor_fund_credit_id)
        self.assertEqual(AccountingEvent.objects.filter(tenant=self.company).count(), 3)

        self.client.force_authenticate(user=self.branch_accountant)
        summary = self.client.get(
            self.path("fund/summary/"), {"branch_id": str(self.branch_a.pk)}
        )
        self.assertEqual(summary.status_code, 200, summary.content)
        self.assertEqual(summary.data["available_amount"], "15000.00")

        body["amount"] = "15000.01"
        over_return = self.post(
            "fund/principal-returns/", body, "return-over", self.branch_accountant
        )
        self.assertEqual(over_return.status_code, 409, over_return.content)
        self.assertEqual(AccountingEvent.objects.filter(tenant=self.company).count(), 3)

    def test_company_accountant_can_partially_return_exit_principal_while_investment_is_off(self):
        investor = self.post("investors/", {"name": "Exit Principal"}, "exit-principal-investor")
        self.assertEqual(investor.status_code, 201, investor.content)
        investor_user = make_user("p5-exit-principal-investor", role="investor", tenant=self.company)
        self.add_revision("investor_portal", 1)
        binding = self.post(
            f"investors/{investor.data['id']}/portal-binding/",
            {"account_id": str(investor_user.pk)}, "exit-principal-binding",
        )
        self.assertEqual(binding.status_code, 201, binding.content)
        credit = self.post("fund/credits/", {
            "investor_id": investor.data["id"], "branch_id": str(self.branch_a.pk),
            "account_id": str(self.cash.pk), "amount": "5000.00", "reference": "EXIT-PRINCIPAL-CREDIT",
            "effective_at": (timezone.now() - timedelta(minutes=1)).isoformat(),
        }, "exit-principal-credit")
        self.assertEqual(credit.status_code, 201, credit.content)
        self.client.force_authenticate(user=investor_user)
        requested = self.client.post(self.path("portal/self/exit-requests/"),
            {"terms_accepted": True}, format="json", HTTP_IDEMPOTENCY_KEY="exit-principal-request")
        self.assertEqual(requested.status_code, 201, requested.content)
        exit_request = InvestorExitRequest.objects.get(pk=requested.data["id"])

        self.add_revision("investment", 2, CompanyModuleState.State.DISABLED)
        review_path = f"investors/{investor.data['id']}/exit-requests/{exit_request.pk}/settlement/"
        self.client.force_authenticate(user=self.company_accountant)
        review = self.client.get(self.path(review_path))
        self.assertEqual(review.status_code, 200, review.content)
        self.assertEqual(review.data["principal_available"], "5000.00")
        self.assertEqual(review.data["blockers"], ["EXIT_NOTICE_NOT_EXPIRED"])

        payment_path = f"investors/{investor.data['id']}/exit-requests/{exit_request.pk}/principal-payments/"
        body = {
            "branch_id": str(self.branch_a.pk), "account_id": str(self.cash.pk),
            "amount": "3000.00", "reference": "EXIT-PRINCIPAL-PART-1",
            "effective_at": timezone.now().isoformat(), "expected_source_version": review.data["source_version"],
            "reason": "Partial principal return approved",
        }
        before = AccountMovement.objects.count()
        paid = self.post(payment_path, body, "exit-principal-payment")
        replay = self.post(payment_path, body, "exit-principal-payment")
        self.assertEqual(paid.status_code, 201, paid.content)
        self.assertEqual(replay.status_code, 201, replay.content)
        self.assertEqual(paid.data["id"], replay.data["id"])
        returned = InvestorPrincipalReturn.objects.get(pk=paid.data["id"])
        self.assertEqual(returned.exit_request_id, exit_request.pk)
        self.assertEqual(returned.allocations.get().amount, Decimal("3000.00"))
        movement = AccountMovement.objects.get(event_id=paid.data["accounting_event_id"])
        self.assertEqual(movement.delta, Decimal("-3000.00"))
        self.assertEqual(AccountMovement.objects.count(), before + 1)

        stale = {**body, "amount": "1.00"}
        self.assertEqual(self.post(payment_path, stale, "exit-principal-stale").status_code, 409)
        denied_branch = self.post(payment_path, body, "exit-principal-branch-denied", self.branch_accountant)
        self.assertEqual(denied_branch.status_code, 403)

        self.client.force_authenticate(user=self.branch_accountant)
        self.client.force_authenticate(user=self.branch_accountant)
        summary = self.client.get(
            self.path("fund/summary/"), {"branch_id": str(self.branch_a.pk)}
        )
        self.assertEqual(summary.status_code, 200, summary.content)
        self.assertEqual(summary.data["available_amount"], "2000.00")

    def test_fund_credit_failure_rolls_back_source_and_cash_records(self):
        investor = self.post("investors/", {"name": "Ayaan"}, "investor-rollback")
        body = {
            "investor_id": investor.data["id"],
            "branch_id": str(self.branch_a.pk),
            "account_id": str(uuid4()),
            "amount": "50000.00",
            "reference": "ROLLBACK-CREDIT",
            "effective_at": timezone.now().isoformat(),
        }
        response = self.post(
            "fund/credits/", body, "fund-credit-invalid-account", self.branch_accountant
        )
        self.assertEqual(response.status_code, 404, response.content)
        from apps.investment.models import InvestorFundCredit

        self.assertFalse(InvestorFundCredit.objects.exists())
        self.assertFalse(AccountingEvent.objects.exists())
        self.assertFalse(AccountMovement.objects.exists())

    def test_future_dated_fund_credit_is_rejected(self):
        investor = self.post("investors/", {"name": "Ayaan"}, "investor-future")
        response = self.post(
            "fund/credits/",
            {
                "investor_id": investor.data["id"],
                "branch_id": str(self.branch_a.pk),
                "account_id": str(self.cash.pk),
                "amount": "100.00",
                "reference": "FUTURE-CREDIT",
                "effective_at": (timezone.now() + timedelta(days=1)).isoformat(),
            },
            "fund-credit-future",
            self.branch_accountant,
        )
        self.assertEqual(response.status_code, 400, response.content)

    def test_credit_attribution_correction_preserves_prior_use_returns_and_cash(self):
        original = self.post("investors/", {"name": "Original Investor"}, "corr-original")
        target = self.post("investors/", {"name": "Correct Investor"}, "corr-target")
        self.assertEqual(original.status_code, 201, original.content)
        self.assertEqual(target.status_code, 201, target.content)

        credit = self.post(
            "fund/credits/",
            {
                "investor_id": original.data["id"],
                "branch_id": str(self.branch_a.pk),
                "account_id": str(self.cash.pk),
                "amount": "50000.00",
                "reference": "CORRECTION-CREDIT-001",
                "effective_at": (timezone.now() - timedelta(minutes=5)).isoformat(),
            },
            "corr-credit-create",
            self.branch_accountant,
        )
        self.assertEqual(credit.status_code, 201, credit.content)

        self.client.force_authenticate(user=self.company_accountant)
        vehicle = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/vehicles/",
            {
                "registration": "KL 11 P 7001",
                "model": "Correction test vehicle",
                "branch_id": str(self.branch_a.pk),
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="corr-vehicle-create",
        )
        self.assertEqual(vehicle.status_code, 201, vehicle.content)
        purchase = self.client.post(
            f"/api/v1/tenants/{self.company.pk}/vehicle-management/purchases/",
            {
                "vehicle_id": vehicle.data["id"],
                "branch_id": str(self.branch_a.pk),
                "purchase_cost": "10000.00",
                "seller_name": "Seller",
                "seller_phone": "",
                "investor_id": original.data["id"],
                "investor_fund_amount": "5000.00",
                "running_capital_amount": "5000.00",
                "initial_payment_amount": "0.00",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="corr-purchase-create",
        )
        self.assertEqual(purchase.status_code, 201, purchase.content)

        principal_return = self.post(
            "fund/principal-returns/",
            {
                "investor_id": original.data["id"],
                "branch_id": str(self.branch_a.pk),
                "account_id": str(self.cash.pk),
                "amount": "5000.00",
                "reference": "CORRECTION-RETURN-001",
                "effective_at": timezone.now().isoformat(),
            },
            "corr-principal-return",
            self.branch_accountant,
        )
        self.assertEqual(principal_return.status_code, 201, principal_return.content)

        summary = self.client.get(
            self.path("fund/summary/"),
            {"branch_id": str(self.branch_a.pk), "investor_id": original.data["id"]},
        )
        self.assertEqual(summary.status_code, 200, summary.content)
        self.assertEqual(summary.data["used_total"], "5000.00")

        credit_row = InvestorFundCredit.objects.get(pk=credit.data["id"])
        use_row = InvestorFundUse.objects.get(purchase_id=purchase.data["id"])
        use_allocation = InvestorFundUseAllocation.objects.get(fund_use=use_row)
        return_row = InvestorPrincipalReturn.objects.get(pk=principal_return.data["id"])
        return_allocation = InvestorPrincipalReturnAllocation.objects.get(
            principal_return=return_row
        )
        original_use_snapshot = (use_row.investor_id, use_allocation.credit_id, use_allocation.amount)
        original_return_snapshot = (
            return_row.investor_id,
            return_allocation.credit_id,
            return_allocation.amount,
        )
        cash_event_ids = list(
            AccountingEvent.objects.filter(tenant=self.company)
            .order_by("created_at", "id")
            .values_list("id", flat=True)
        )
        cash_movement_ids = list(
            AccountMovement.objects.filter(tenant=self.company)
            .order_by("created_at", "id")
            .values_list("id", flat=True)
        )

        correction_body = {
            "to_investor_id": target.data["id"],
            "reason": "The received transfer was attributed to the wrong Investor.",
        }
        corrected = self.post(
            f"fund/credits/{credit.data['id']}/corrections/",
            correction_body,
            "corr-credit-attribution",
            self.branch_accountant,
        )
        replay = self.post(
            f"fund/credits/{credit.data['id']}/corrections/",
            correction_body,
            "corr-credit-attribution",
            self.branch_accountant,
        )
        changed_payload_replay = self.post(
            f"fund/credits/{credit.data['id']}/corrections/",
            {**correction_body, "reason": "Different payload."},
            "corr-credit-attribution",
            self.branch_accountant,
        )

        self.assertEqual(corrected.status_code, 201, corrected.content)
        self.assertEqual(replay.status_code, 201, replay.content)
        self.assertEqual(changed_payload_replay.status_code, 409, changed_payload_replay.content)
        self.assertEqual(corrected.data["id"], credit.data["id"])
        self.assertEqual(corrected.data["investor_id"], target.data["id"])
        self.assertEqual(corrected.data["original_investor_id"], original.data["id"])
        self.assertEqual(corrected.data["correction_version"], 1)
        self.assertTrue(corrected.data["manual_review_required"])
        self.assertEqual(InvestorFundCreditCorrection.objects.count(), 1)
        correction_row = InvestorFundCreditCorrection.objects.get()
        self.assertTrue(
            AccountSecurityEvent.objects.filter(
                action="investment.fund.credit.correct",
                resource_id=correction_row.pk,
                reason=correction_body["reason"],
            ).exists()
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            InvestorFundCreditCorrection.objects.filter(pk=correction_row.pk).update(
                reason="Direct rewrite must fail."
            )
        self.assertEqual(str(credit_row.investor_id), original.data["id"])
        self.assertEqual(
            (use_row.investor_id, use_allocation.credit_id, use_allocation.amount),
            original_use_snapshot,
        )
        self.assertEqual(
            (return_row.investor_id, return_allocation.credit_id, return_allocation.amount),
            original_return_snapshot,
        )
        self.assertEqual(
            list(
                AccountingEvent.objects.filter(tenant=self.company)
                .order_by("created_at", "id")
                .values_list("id", flat=True)
            ),
            cash_event_ids,
        )
        self.assertEqual(
            list(
                AccountMovement.objects.filter(tenant=self.company)
                .order_by("created_at", "id")
                .values_list("id", flat=True)
            ),
            cash_movement_ids,
        )

        self.client.force_authenticate(user=self.company_accountant)
        new_owner_credits = self.client.get(
            self.path("fund/credits/"), {"investor_id": target.data["id"]}
        )
        old_owner_credits = self.client.get(
            self.path("fund/credits/"), {"investor_id": original.data["id"]}
        )
        self.assertEqual(new_owner_credits.status_code, 200, new_owner_credits.content)
        self.assertEqual(old_owner_credits.status_code, 200, old_owner_credits.content)
        self.assertEqual([row["id"] for row in new_owner_credits.data["results"]], [credit.data["id"]])
        self.assertEqual(old_owner_credits.data["results"], [])

    def test_fund_credit_attribution_correction_respects_source_branch_and_module(self):
        original = self.post("investors/", {"name": "Original"}, "corr-scope-original")
        target = self.post("investors/", {"name": "Target"}, "corr-scope-target")
        self.assertEqual(original.status_code, 201, original.content)
        self.assertEqual(target.status_code, 201, target.content)
        credit = self.post(
            "fund/credits/",
            {
                "investor_id": original.data["id"],
                "branch_id": str(self.branch_b.pk),
                "account_id": str(self.cash.pk),
                "amount": "500.00",
                "reference": "CORRECTION-WEST-CREDIT",
                "effective_at": timezone.now().isoformat(),
            },
            "corr-scope-credit",
        )
        self.assertEqual(credit.status_code, 201, credit.content)

        denied_branch = self.post(
            f"fund/credits/{credit.data['id']}/corrections/",
            {"to_investor_id": target.data["id"], "reason": "Wrong attribution."},
            "corr-scope-branch-denied",
            self.branch_accountant,
        )
        self.assertIn(denied_branch.status_code, (403, 404), denied_branch.content)
        self.assertFalse(InvestorFundCreditCorrection.objects.exists())

        company_correction = self.post(
            f"fund/credits/{credit.data['id']}/corrections/",
            {"to_investor_id": target.data["id"], "reason": "Company accountant correction."},
            "corr-scope-company-allowed",
        )
        self.assertEqual(company_correction.status_code, 201, company_correction.content)

        second_credit = self.post(
            "fund/credits/",
            {
                "investor_id": original.data["id"],
                "branch_id": str(self.branch_b.pk),
                "account_id": str(self.cash.pk),
                "amount": "300.00",
                "reference": "CORRECTION-WEST-CREDIT-2",
                "effective_at": timezone.now().isoformat(),
            },
            "corr-scope-credit-2",
        )
        self.assertEqual(second_credit.status_code, 201, second_credit.content)

        owner_denied = self.post(
            f"fund/credits/{second_credit.data['id']}/corrections/",
            {"to_investor_id": target.data["id"], "reason": "Owner must not correct."},
            "corr-scope-owner-denied",
            self.owner,
        )
        self.assertEqual(owner_denied.status_code, 403, owner_denied.content)

        self.add_revision("investment", 2, CompanyModuleState.State.DISABLED)
        disabled = self.post(
            f"fund/credits/{second_credit.data['id']}/corrections/",
            {"to_investor_id": target.data["id"], "reason": "Wrong attribution."},
            "corr-scope-module-off",
        )
        self.assertEqual(disabled.status_code, 403, disabled.content)
        self.assertEqual(InvestorFundCreditCorrection.objects.count(), 1)

    def test_create_profit_share_agreement_records_actor_on_security_event(self):
        investor = self.post("investors/", {"name": "Agreement Investor"}, "agreement-investor-create")
        self.assertEqual(investor.status_code, 201, investor.content)
        back_office = make_user(
            "p5-agreement-backoffice",
            role="back_office",
            tenant=self.company,
            account_kind="platform",
            scoped_grant=False,
        )
        effective_at = timezone.now().isoformat()
        created = self.post(
            f"investors/{investor.data['id']}/profit-share-agreements/",
            {"share_percentage": "40.0000", "effective_at": effective_at},
            "agreement-configure-1",
            user=back_office,
        )
        self.assertEqual(created.status_code, 201, created.content)
        self.assertEqual(created.data["share_percentage"], "40.0000")
        event = AccountSecurityEvent.objects.filter(
            company_id=self.company.pk, action="investor.agreement.configure"
        ).order_by("-created_at").first()
        self.assertIsNotNone(event)
        self.assertEqual(event.subject_id, back_office.pk)
        self.assertEqual(event.metadata.get("investor_share_agreement_id"), created.data["id"])
        self.assertEqual(event.metadata.get("investor_id"), investor.data["id"])

        self.client.force_authenticate(user=self.branch_accountant)
        listed = self.client.get(self.path(f"investors/{investor.data['id']}/profit-share-agreements/"))
        self.assertEqual(listed.status_code, 200, listed.content)
        self.assertEqual(len(listed.data), 1)
        self.assertEqual(listed.data[0]["id"], created.data["id"])

    def test_fund_summary_with_investor_id_filter_succeeds(self):
        investor = self.post("investors/", {"name": "Summary Filter Investor"}, "summary-filter-investor")
        self.assertEqual(investor.status_code, 201, investor.content)
        credit = self.post(
            "fund/credits/",
            {
                "investor_id": investor.data["id"],
                "branch_id": str(self.branch_a.pk),
                "account_id": str(self.cash.pk),
                "amount": "1500.00",
                "reference": "SUMMARY-FILTER-001",
                "effective_at": timezone.now().isoformat(),
            },
            "summary-filter-credit",
        )
        self.assertEqual(credit.status_code, 201, credit.content)
        self.client.force_authenticate(user=self.company_accountant)
        summary = self.client.get(
            self.path("fund/summary/"),
            {"investor_id": investor.data["id"]},
        )
        self.assertEqual(summary.status_code, 200, summary.content)
        self.assertEqual(summary.data["credit_total"], "1500.00")
        self.assertEqual(summary.data["investor_share_total"], "0.00")
        self.assertEqual(summary.data["investor_profit_payable"], "0.00")

    def test_edit_fund_credit_reverse_and_replace_unused_and_partially_used(self):
        from django.db.models import Sum

        bank = AccountingAccount.objects.create(
            tenant=self.company,
            account_type=AccountingAccount.AccountType.BANK,
            label="Main Bank",
            created_by=self.company_accountant,
        )
        investor = self.post("investors/", {"name": "Editable Investor"}, "edit-inv-1")
        self.assertEqual(investor.status_code, 201, investor.content)
        old_time = timezone.now() - timedelta(days=5)
        new_time = timezone.now() - timedelta(days=2)
        credit = self.post(
            "fund/credits/",
            {
                "investor_id": investor.data["id"],
                "branch_id": str(self.branch_a.pk),
                "account_id": str(self.cash.pk),
                "amount": "1000.00",
                "reference": "FC-ORIG-001",
                "effective_at": old_time.isoformat(),
            },
            "edit-fc-create-1",
            user=self.branch_accountant,
        )
        self.assertEqual(credit.status_code, 201, credit.content)
        credit_id = credit.data["id"]

        edited = self.post(
            f"fund/credits/{credit_id}/edit/",
            {
                "mode": "REVERSE_AND_REPLACE",
                "amount": "1500.00",
                "account_id": str(bank.pk),
                "reference": "FC-AMEND-001",
                "effective_at": new_time.isoformat(),
                "reason": "Deposited directly into Main Bank for 1500.",
            },
            "edit-fc-amend-1",
            user=self.branch_accountant,
        )
        self.assertEqual(edited.status_code, 200, edited.content)
        self.assertEqual(edited.data["amount"], "1500.00")
        self.assertEqual(edited.data["original_amount"], "1000.00")
        self.assertEqual(edited.data["account_id"], str(bank.pk))
        self.assertEqual(edited.data["reference"], "FC-AMEND-001")
        self.assertEqual(edited.data["amendment_version"], 1)
        self.assertEqual(len(edited.data["amendments"]), 1)

        cash_bal = AccountMovement.objects.filter(
            tenant=self.company, account=self.cash
        ).aggregate(total=Sum("delta"))["total"] or Decimal("0.00")
        bank_bal = AccountMovement.objects.filter(
            tenant=self.company, account=bank
        ).aggregate(total=Sum("delta"))["total"] or Decimal("0.00")
        self.assertEqual(cash_bal, Decimal("0.00"))
        self.assertEqual(bank_bal, Decimal("1500.00"))

        # Old reference FC-ORIG-001 on cash was released when amended to bank/FC-AMEND-001
        reused_old_ref = self.post(
            "fund/credits/",
            {
                "investor_id": investor.data["id"],
                "branch_id": str(self.branch_a.pk),
                "account_id": str(self.cash.pk),
                "amount": "200.00",
                "reference": "FC-ORIG-001",
                "effective_at": new_time.isoformat(),
            },
            "edit-fc-reuse-old-ref",
            user=self.branch_accountant,
        )
        self.assertEqual(reused_old_ref.status_code, 201, reused_old_ref.content)

        # Duplicate target reference on same account is still blocked
        dup_edit = self.post(
            f"fund/credits/{reused_old_ref.data['id']}/edit/",
            {
                "mode": "REVERSE_AND_REPLACE",
                "amount": "200.00",
                "account_id": str(bank.pk),
                "reference": "FC-AMEND-001",
                "effective_at": new_time.isoformat(),
                "reason": "Testing duplicate ref block.",
            },
            "edit-fc-dup-ref",
            user=self.branch_accountant,
        )
        self.assertEqual(dup_edit.status_code, 409, dup_edit.content)
        self.assertEqual(dup_edit.json()["code"], "FUND_CREDIT_REFERENCE_DUPLICATE")

        # Return 400.00 from amended credit -> now partially used (committed=400.00)
        # First cancel reused_old_ref so summary focuses on credit_id
        cancel_second = self.post(
            f"fund/credits/{reused_old_ref.data['id']}/edit/",
            {"mode": "REVERSE_ONLY", "reason": "Remove scratch credit."},
            "edit-fc-cancel-second",
            user=self.branch_accountant,
        )
        self.assertEqual(cancel_second.status_code, 200, cancel_second.content)

        ret = self.post(
            "fund/principal-returns/",
            {
                "investor_id": investor.data["id"],
                "branch_id": str(self.branch_a.pk),
                "account_id": str(bank.pk),
                "amount": "400.00",
                "reference": "RET-001",
                "effective_at": timezone.now().isoformat(),
            },
            "edit-fc-return-400",
            user=self.branch_accountant,
        )
        self.assertEqual(ret.status_code, 201, ret.content)

        # Cancel / Reverse Only must fail when credit has allocations
        blocked_cancel = self.post(
            f"fund/credits/{credit_id}/edit/",
            {"mode": "REVERSE_ONLY", "reason": "Try cancelling used credit."},
            "edit-fc-block-cancel",
            user=self.branch_accountant,
        )
        self.assertEqual(blocked_cancel.status_code, 409, blocked_cancel.content)
        self.assertEqual(blocked_cancel.json()["code"], "FUND_CREDIT_IN_USE")

        # Reducing below committed (400.00) must fail
        below_used = self.post(
            f"fund/credits/{credit_id}/edit/",
            {
                "mode": "REVERSE_AND_REPLACE",
                "amount": "300.00",
                "account_id": str(bank.pk),
                "reference": "FC-AMEND-001",
                "effective_at": new_time.isoformat(),
                "reason": "Too low.",
            },
            "edit-fc-below-used",
            user=self.branch_accountant,
        )
        self.assertEqual(below_used.status_code, 409, below_used.content)
        self.assertEqual(below_used.json()["code"], "FUND_CREDIT_BELOW_USED")

        # Reducing to 600.00 (>= 400.00 committed) succeeds
        reduced = self.post(
            f"fund/credits/{credit_id}/edit/",
            {
                "mode": "REVERSE_AND_REPLACE",
                "amount": "600.00",
                "account_id": str(bank.pk),
                "reference": "FC-AMEND-002",
                "effective_at": new_time.isoformat(),
                "reason": "Corrected deposit amount after partial return.",
            },
            "edit-fc-reduce-600",
            user=self.branch_accountant,
        )
        self.assertEqual(reduced.status_code, 200, reduced.content)
        self.assertEqual(reduced.data["amount"], "600.00")
        self.assertEqual(reduced.data["committed_amount"], "400.00")
        self.assertEqual(reduced.data["amendment_version"], 2)

        self.client.force_authenticate(user=self.branch_accountant)
        summary = self.client.get(
            self.path("fund/summary/"),
            {"investor_id": investor.data["id"]},
        )
        self.assertEqual(summary.status_code, 200, summary.content)
        self.assertEqual(summary.data["credit_total"], "600.00")
        self.assertEqual(summary.data["principal_return_total"], "400.00")
        self.assertEqual(summary.data["used_total"], "0.00")
        self.assertEqual(summary.data["available_amount"], "200.00")

        bank_bal_after = AccountMovement.objects.filter(
            tenant=self.company, account=bank
        ).aggregate(total=Sum("delta"))["total"] or Decimal("0.00")
        self.assertEqual(bank_bal_after, Decimal("200.00"))

    def test_edit_fund_credit_reverse_only_permissions_and_exit_guards(self):
        from django.db.models import Sum

        investor = self.post("investors/", {"name": "Reverse Investor"}, "rev-inv-1")
        self.assertEqual(investor.status_code, 201, investor.content)
        credit_a = self.post(
            "fund/credits/",
            {
                "investor_id": investor.data["id"],
                "branch_id": str(self.branch_a.pk),
                "account_id": str(self.cash.pk),
                "amount": "500.00",
                "reference": "REV-REF-1",
                "effective_at": timezone.now().isoformat(),
            },
            "rev-fc-a",
            user=self.branch_accountant,
        )
        self.assertEqual(credit_a.status_code, 201, credit_a.content)
        credit_b = self.post(
            "fund/credits/",
            {
                "investor_id": investor.data["id"],
                "branch_id": str(self.branch_b.pk),
                "account_id": str(self.cash.pk),
                "amount": "700.00",
                "reference": "REV-REF-B",
                "effective_at": timezone.now().isoformat(),
            },
            "rev-fc-b",
            user=self.company_accountant,
        )
        self.assertEqual(credit_b.status_code, 201, credit_b.content)

        # Owner denied
        owner_denied = self.post(
            f"fund/credits/{credit_a.data['id']}/edit/",
            {"mode": "REVERSE_ONLY", "reason": "Owner attempt."},
            "rev-owner-denied",
            user=self.owner,
        )
        self.assertEqual(owner_denied.status_code, 403, owner_denied.content)

        # Branch accountant denied on Branch B
        branch_denied = self.post(
            f"fund/credits/{credit_b.data['id']}/edit/",
            {"mode": "REVERSE_ONLY", "reason": "Wrong branch attempt."},
            "rev-branch-denied",
            user=self.branch_accountant,
        )
        self.assertEqual(branch_denied.status_code, 403, branch_denied.content)

        # Reverse Only on unused credit succeeds
        reversed_resp = self.post(
            f"fund/credits/{credit_a.data['id']}/edit/",
            {"mode": "REVERSE_ONLY", "reason": "Entered twice by mistake."},
            "rev-ok",
            user=self.branch_accountant,
        )
        self.assertEqual(reversed_resp.status_code, 200, reversed_resp.content)
        self.assertTrue(reversed_resp.data["is_reversed"])
        self.assertEqual(InvestorFundCreditReversal.objects.count(), 1)
        self.assertFalse(
            FundCreditReferenceKey.objects.filter(credit_id=credit_a.data["id"]).exists()
        )

        # Second reversal & attribution correction blocked on already-reversed credit
        again = self.post(
            f"fund/credits/{credit_a.data['id']}/edit/",
            {"mode": "REVERSE_ONLY", "reason": "Duplicate reversal."},
            "rev-again",
            user=self.branch_accountant,
        )
        self.assertEqual(again.status_code, 409, again.content)
        self.assertEqual(again.json()["code"], "FUND_CREDIT_ALREADY_REVERSED")

        other_inv = self.post("investors/", {"name": "Other Investor"}, "rev-inv-2")
        corr_blocked = self.post(
            f"fund/credits/{credit_a.data['id']}/corrections/",
            {"to_investor_id": other_inv.data["id"], "reason": "Should fail."},
            "rev-corr-blocked",
            user=self.branch_accountant,
        )
        self.assertEqual(corr_blocked.status_code, 409, corr_blocked.content)
        self.assertEqual(corr_blocked.json()["code"], "FUND_CREDIT_ALREADY_REVERSED")

        # Cash balance reflects only credit_b (700.00)
        cash_bal = AccountMovement.objects.filter(
            tenant=self.company, account=self.cash
        ).aggregate(total=Sum("delta"))["total"] or Decimal("0.00")
        self.assertEqual(cash_bal, Decimal("700.00"))

        # Disabled Accounting module blocks edit
        self.add_revision("accounting", 2, CompanyModuleState.State.DISABLED)
        acct_off = self.post(
            f"fund/credits/{credit_b.data['id']}/edit/",
            {"mode": "REVERSE_ONLY", "reason": "Accounting disabled."},
            "rev-acct-off",
            user=self.company_accountant,
        )
        self.assertEqual(acct_off.status_code, 403, acct_off.content)
        self.add_revision("accounting", 3, CompanyModuleState.State.ENABLED)

        # Settled Exit request blocks edit
        if not CompanyModuleState.objects.filter(
            tenant=self.company, module_code="investor_portal",
        ).exists():
            self.add_revision("investor_portal", 1)
        inv_user = make_user("rev-exit-inv-user", role="investor", tenant=self.company)
        self.assertEqual(
            self.post(
                f"investors/{investor.data['id']}/portal-binding/",
                {"account_id": str(inv_user.pk)},
                "rev-exit-bind",
                user=self.company_accountant,
            ).status_code,
            201,
        )
        exit_req = self.post(
            "portal/self/exit-requests/",
            {"terms_accepted": True},
            "rev-exit-req",
            user=inv_user,
        )
        self.assertEqual(exit_req.status_code, 201, exit_req.content)
        self.client.force_authenticate(user=self.company_accountant)
        settle = self.client.get(self.path(f"investors/{investor.data['id']}/exit-requests/{exit_req.data['id']}/settlement/"))
        self.assertEqual(settle.status_code, 200, settle.content)
        prin = self.post(
            f"investors/{investor.data['id']}/exit-requests/{exit_req.data['id']}/principal-payments/",
            {
                "branch_id": str(self.branch_b.pk),
                "account_id": str(self.cash.pk),
                "amount": settle.data["principal_available"],
                "reference": "REV-EXIT-PRIN",
                "effective_at": timezone.now().isoformat(),
                "expected_source_version": settle.data["source_version"],
                "reason": "Return remaining principal for exit settlement",
            },
            "rev-exit-prin",
            user=self.company_accountant,
        )
        self.assertEqual(prin.status_code, 201, prin.content)
        settle2 = self.client.get(self.path(f"investors/{investor.data['id']}/exit-requests/{exit_req.data['id']}/settlement/"))
        closed = self.post(
            f"investors/{investor.data['id']}/exit-requests/{exit_req.data['id']}/settlement/close/",
            {
                "expected_source_version": settle2.data["source_version"],
                "early_closure": True,
                "reason": "Close exit settlement",
            },
            "rev-exit-close",
            user=self.company_accountant,
        )
        self.assertEqual(closed.status_code, 201, closed.content)

        exit_blocked = self.post(
            f"fund/credits/{credit_b.data['id']}/edit/",
            {"mode": "REVERSE_ONLY", "reason": "Blocked by settled exit."},
            "rev-exit-blocked",
            user=self.company_accountant,
        )
        self.assertEqual(exit_blocked.status_code, 409, exit_blocked.content)
        self.assertEqual(exit_blocked.json()["code"], "INVESTOR_EXIT_SETTLED")
