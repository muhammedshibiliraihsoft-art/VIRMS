from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import CompanyRoleGrant
from apps.accounts.tests.test_users import make_user
from apps.accounting.models import AccountingAccount, AccountingCategory
from apps.tenants.models import Branch, CompanyModuleState, Tenant, TenantMembership


class CompanyPeriodPriorUnconfirmedLossTests(TestCase):
    def setUp(self):
        self.company = Tenant.objects.create(name="Period Co", slug="period-co")
        self.branch = Branch.objects.create(tenant=self.company, name="Main")
        self.accountant = make_user("cp-acc", role="accountant", tenant=self.company)
        self.owner = make_user("cp-owner")
        owner_membership = TenantMembership.objects.create(
            user=self.owner,
            tenant=self.company,
            assigned_by=self.accountant,
            effective_from=datetime(2024, 1, 1, tzinfo=ZoneInfo("Asia/Kolkata")),
        )
        CompanyRoleGrant.objects.create(
            membership=owner_membership,
            role=CompanyRoleGrant.Role.OWNER,
            assigned_by=self.accountant,
            effective_from=owner_membership.effective_from,
        )
        self.operator = make_user("cp-op", role="back_office", account_kind="platform")
        CompanyModuleState.objects.create(
            tenant=self.company,
            module_code="accounting",
            state=CompanyModuleState.State.ENABLED,
            version=1,
            effective_from=datetime(2024, 1, 1, tzinfo=ZoneInfo("Asia/Kolkata")),
            changed_by=self.accountant,
        )
        self.income_category = AccountingCategory.objects.create(
            tenant=self.company,
            kind=AccountingCategory.Kind.INCOME,
            label="Sales Income",
            created_by=self.accountant,
        )
        self.expense_category = AccountingCategory.objects.create(
            tenant=self.company,
            kind=AccountingCategory.Kind.EXPENSE,
            label="Ops Expense",
            created_by=self.accountant,
        )
        self.cash = AccountingAccount.objects.create(
            tenant=self.company,
            account_type=AccountingAccount.AccountType.CASH,
            label="Main Cash",
            created_by=self.accountant,
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.operator)
        split = self.client.post(
            self._path("owner-distribution-configurations/"),
            {
                "effective_from": "2025-01-01",
                "recipients": [{"id": str(self.owner.pk), "percentage": "100.00"}],
                "reason": "Approved owner split",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="cp-split-1",
        )
        self.assertEqual(split.status_code, 201, split.content)
        self.client.force_authenticate(user=self.accountant)

    def _path(self, suffix):
        return f"/api/v1/tenants/{self.company.pk}/accounting/{suffix}"

    def _post(self, suffix, payload, key):
        self.client.force_authenticate(user=self.accountant)
        return self.client.post(
            self._path(suffix),
            payload,
            format="json",
            HTTP_IDEMPOTENCY_KEY=key,
        )

    def test_unconfirmed_prior_year_expense_invalidates_confirmed_2026_and_blocks_owner_payout(self):
        inc = self._post(
            "incomes/",
            {
                "amount": "10000.00",
                "branch_id": str(self.branch.pk),
                "category_id": str(self.income_category.pk),
                "description": "2026 service",
                "source_reference": "CP-2026-INC",
                "effective_at": "2026-06-15T10:00:00+05:30",
            },
            "cp-2026-inc",
        )
        self.assertEqual(inc.status_code, 201, inc.content)

        res_2026 = self.client.get(self._path("reports/accounting-result/?period=annual&year=2026"))
        self.assertEqual(res_2026.status_code, 200, res_2026.content)

        conf = self._post(
            "company-period-confirmations/",
            {
                "period_type": "annual",
                "year": 2026,
                "expected_source_version": res_2026.data["source_version"],
                "distributable_amount": "9000.00",
                "liabilities_reviewed": True,
                "liability_review_reason": "Reviewed liabilities",
                "reason": "Confirm annual 2026",
            },
            "cp-confirm-2026-v1",
        )
        self.assertEqual(conf.status_code, 201, conf.content)

        listed_before = self.client.get(self._path("company-period-confirmations/"))
        self.assertTrue(listed_before.data["confirmations"][0]["source_current"])

        # Post 8000.00 expense into UNCONFIRMED 2025 -> reduces 2026 available pool from 10000 to 2000
        exp_2025 = self._post(
            "expenses/",
            {
                "amount": "8000.00",
                "branch_id": str(self.branch.pk),
                "category_id": str(self.expense_category.pk),
                "description": "Backdated 2025 cost",
                "source_reference": "CP-2025-EXP",
                "effective_at": "2025-05-10T10:00:00+05:30",
            },
            "cp-2025-exp",
        )
        self.assertEqual(exp_2025.status_code, 201, exp_2025.content)

        listed_after = self.client.get(self._path("company-period-confirmations/"))
        self.assertFalse(listed_after.data["confirmations"][0]["source_current"])

        payout_blocked = self._post(
            f"company-period-confirmations/{conf.data['id']}/owner-payments/",
            {
                "recipient_id": str(self.owner.pk),
                "branch_id": str(self.branch.pk),
                "account_id": str(self.cash.pk),
                "amount": "5000.00",
                "effective_at": timezone.now().isoformat(),
                "expected_source_version": conf.data["source_version"],
                "reason": "Should fail after unconfirmed prior loss",
            },
            "cp-pay-blocked",
        )
        self.assertEqual(payout_blocked.status_code, 409, payout_blocked.content)
        self.assertEqual(payout_blocked.json()["code"], "OWNER_DISTRIBUTION_SOURCE_STALE")

        # Reconfirming 2026 directly before confirming the 2025 loss must be rejected cleanly with 409
        blocked_reconfirm = self._post(
            "company-period-confirmations/",
            {
                "period_type": "annual",
                "year": 2026,
                "expected_source_version": res_2026.data["source_version"],
                "distributable_amount": "9000.00",
                "liabilities_reviewed": True,
                "liability_review_reason": "Reviewed liabilities",
                "reason": "Confirm annual 2026",
            },
            "cp-reconfirm-over",
        )
        self.assertEqual(blocked_reconfirm.status_code, 409, blocked_reconfirm.content)
        self.assertEqual(blocked_reconfirm.json()["code"], "COMPANY_PERIOD_PRIOR_REVIEW_REQUIRED")

        # Confirm 2025 loss first, then reconfirm 2026 carrying 8000.00 prior loss forward
        res_2025 = self.client.get(self._path("reports/accounting-result/?period=annual&year=2025"))
        self.assertEqual(res_2025.status_code, 200, res_2025.content)
        confirm_2025 = self._post(
            "company-period-confirmations/",
            {
                "period_type": "annual",
                "year": 2025,
                "expected_source_version": res_2025.data["source_version"],
                "distributable_amount": "0.00",
                "liabilities_reviewed": True,
                "liability_review_reason": "Reviewed 2025 liabilities",
                "reason": "Confirm 2025 loss",
            },
            "cp-confirm-2025",
        )
        self.assertEqual(confirm_2025.status_code, 201, confirm_2025.content)

        reconfirm_ok = self._post(
            "company-period-confirmations/",
            {
                "period_type": "annual",
                "year": 2026,
                "expected_source_version": res_2026.data["source_version"],
                "distributable_amount": "2000.00",
                "liabilities_reviewed": True,
                "liability_review_reason": "Re-reviewed with 2025 loss",
                "reason": "Reconfirm 2026 after 2025 expense",
            },
            "cp-reconfirm-ok",
        )
        self.assertEqual(reconfirm_ok.status_code, 201, reconfirm_ok.content)
        self.assertEqual(reconfirm_ok.data["prior_loss_carried_forward"], "8000.00")
        self.assertEqual(Decimal(reconfirm_ok.data["positive_after_loss"]), Decimal("2000.00"))

        listed_reconfirmed = self.client.get(self._path("company-period-confirmations/"))
        self.assertTrue(listed_reconfirmed.data["confirmations"][0]["source_current"])

        payout_ok = self._post(
            f"company-period-confirmations/{reconfirm_ok.data['id']}/owner-payments/",
            {
                "recipient_id": str(self.owner.pk),
                "branch_id": str(self.branch.pk),
                "account_id": str(self.cash.pk),
                "amount": "2000.00",
                "effective_at": timezone.now().isoformat(),
                "expected_source_version": reconfirm_ok.data["source_version"],
                "reason": "Payout after reconfirmation",
            },
            "cp-pay-ok",
        )
        self.assertEqual(payout_ok.status_code, 201, payout_ok.content)
