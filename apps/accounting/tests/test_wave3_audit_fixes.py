"""Regression tests for VIRMS Wave 3 Audit fixes (W3-F01 through W3-F06)."""

from datetime import datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import CompanyRoleGrant
from apps.accounts.tests.test_users import make_user
from apps.accounting.models import AccountingAccount, AccountingCategory, AccountingEvent
from apps.tenants.models import Branch, BranchAssignment, CompanyModuleState, Tenant, TenantMembership


class Wave3AuditFixesTests(TestCase):
    def setUp(self):
        self.company = Tenant.objects.create(name="Wave 3 Co", slug="wave3-audit-co")
        self.branch_a = Branch.objects.create(tenant=self.company, name="Main Branch")
        self.branch_b = Branch.objects.create(tenant=self.company, name="Second Branch")
        self.company_accountant = make_user("w3-comp-acct", role="accountant", tenant=self.company)

        self.branch_accountant = make_user("w3-branch-acct", tenant=self.company)
        ba_mem = self.branch_accountant.tenant_memberships.get(tenant=self.company)
        CompanyRoleGrant.objects.create(
            membership=ba_mem,
            role=CompanyRoleGrant.Role.ACCOUNTANT,
            branch=self.branch_a,
            assigned_by=self.company_accountant,
        )
        BranchAssignment.objects.create(
            membership=ba_mem,
            branch=self.branch_a,
            assigned_by=self.company_accountant,
        )

        self.company_owner = make_user("w3-comp-owner")
        co_mem = TenantMembership.objects.create(
            user=self.company_owner,
            tenant=self.company,
            assigned_by=self.company_accountant,
            effective_from=datetime(2024, 1, 1, tzinfo=ZoneInfo("Asia/Kolkata")),
        )
        CompanyRoleGrant.objects.create(
            membership=co_mem,
            role=CompanyRoleGrant.Role.OWNER,
            assigned_by=self.company_accountant,
            effective_from=co_mem.effective_from,
        )

        self.branch_owner = make_user("w3-branch-owner", tenant=self.company)
        bo_mem = self.branch_owner.tenant_memberships.get(tenant=self.company)
        CompanyRoleGrant.objects.create(
            membership=bo_mem,
            role=CompanyRoleGrant.Role.OWNER,
            branch=self.branch_a,
            assigned_by=self.company_accountant,
        )
        BranchAssignment.objects.create(
            membership=bo_mem,
            branch=self.branch_a,
            assigned_by=self.company_accountant,
        )

        self.operator = make_user("w3-back-office", role="back_office", account_kind="platform")

        effective_from = datetime(2024, 1, 1, tzinfo=ZoneInfo("Asia/Kolkata"))
        for code in ("accounting", "vehicle_management", "investment"):
            CompanyModuleState.objects.create(
                tenant=self.company,
                module_code=code,
                state=CompanyModuleState.State.ENABLED,
                version=1,
                effective_from=effective_from,
                changed_by=self.company_accountant,
            )

        self.cash = AccountingAccount.objects.create(
            tenant=self.company,
            account_type=AccountingAccount.AccountType.CASH,
            label="Wave 3 Cash",
            created_by=self.company_accountant,
        )
        self.expense_category = AccountingCategory.objects.create(
            tenant=self.company,
            kind=AccountingCategory.Kind.EXPENSE,
            label="Ops Expense",
            created_by=self.company_accountant,
        )
        self.client = APIClient()

    def _acct_url(self, suffix):
        return f"/api/v1/tenants/{self.company.pk}/accounting/{suffix}"

    def _veh_url(self, suffix):
        return f"/api/v1/tenants/{self.company.pk}/vehicle-management/{suffix}"

    def test_w3_f01_company_share_and_loss_use_corrected_sold_at(self):
        self.client.force_authenticate(user=self.company_accountant)
        now = timezone.now()
        cases = [
            ("KL11W3P1", "10000.00", "15000.00", AccountingEvent.EventType.VEHICLE_COMPANY_SHARE, "profit"),
            ("KL11W3L1", "10000.00", "7000.00", AccountingEvent.EventType.VEHICLE_COMPANY_LOSS, "loss"),
        ]
        for reg, cost, sale_price, expected_event_type, tag in cases:
            veh = self.client.post(
                self._veh_url("vehicles/"),
                {"registration": reg, "model": "Swift", "branch_id": str(self.branch_a.pk)},
                format="json",
                HTTP_IDEMPOTENCY_KEY=f"w3f01-v-{tag}",
            )
            self.assertEqual(veh.status_code, 201, veh.content)
            purch = self.client.post(
                self._veh_url("purchases/"),
                {
                    "vehicle_id": veh.data["id"],
                    "branch_id": str(self.branch_a.pk),
                    "purchase_cost": cost,
                    "seller_name": "Seller W3",
                    "running_capital_amount": cost,
                    "purchased_at": (now - timedelta(days=10)).isoformat(),
                },
                format="json",
                HTTP_IDEMPOTENCY_KEY=f"w3f01-p-{tag}",
            )
            self.assertEqual(purch.status_code, 201, purch.content)
            initial_sold_at = now - timedelta(days=5)
            corrected_sold_at = now - timedelta(days=3)
            sale = self.client.post(
                self._veh_url("sales/"),
                {
                    "vehicle_id": veh.data["id"],
                    "branch_id": str(self.branch_a.pk),
                    "sale_price": sale_price,
                    "buyer_name": "Buyer W3",
                    "buyer_phone": "+919876543210",
                    "initial_receipt_amount": sale_price,
                    "initial_receipt_account_id": str(self.cash.pk),
                    "initial_receipt_reference": f"W3-RCPT-{tag}",
                    "sold_at": initial_sold_at.isoformat(),
                    "handover_at": (now - timedelta(days=2)).isoformat(),
                },
                format="json",
                HTTP_IDEMPOTENCY_KEY=f"w3f01-s-{tag}",
            )
            self.assertEqual(sale.status_code, 201, sale.content)

            corr = self.client.post(
                self._veh_url(f"sales/{sale.data['id']}/corrections/"),
                {
                    "sold_at": corrected_sold_at.isoformat(),
                    "reason": "Fix actual sale date",
                },
                format="json",
                HTTP_IDEMPOTENCY_KEY=f"w3f01-sc-{tag}",
            )
            self.assertEqual(corr.status_code, 201, corr.content)

            pos = self.client.get(self._veh_url(f"vehicles/{veh.data['id']}/financial-position/"))
            self.assertEqual(pos.status_code, 200, pos.content)
            conf_body = {"expected_source_version": pos.data["source_version"], "reason": "Confirm after sale-date fix"}
            if tag == "loss":
                conf_body.update({"investor_loss_amount": "0.00", "company_loss_amount": "3000.00"})
            conf = self.client.post(
                self._veh_url(f"vehicles/{veh.data['id']}/financial-position/confirm/"),
                conf_body,
                format="json",
                HTTP_IDEMPOTENCY_KEY=f"w3f01-conf-{tag}",
            )
            self.assertEqual(conf.status_code, 201, conf.content)

            event = AccountingEvent.objects.get(
                tenant=self.company,
                event_type=expected_event_type,
                source_link__vehicle_result_confirmation_id=conf.data["id"],
            )
            self.assertEqual(event.effective_at, corrected_sold_at)

    def test_w3_f02_correct_receipt_omitting_branch_id_retains_original_branch(self):
        now = timezone.now()
        self.client.force_authenticate(user=self.branch_accountant)
        exp = self.client.post(
            self._acct_url("expenses/"),
            {
                "amount": "500.00",
                "branch_id": str(self.branch_a.pk),
                "category_id": str(self.expense_category.pk),
                "description": "Branch Fuel",
                "source_reference": "W3-EXP-1",
                "effective_at": (now - timedelta(days=2)).isoformat(),
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="w3f02-exp",
        )
        self.assertEqual(exp.status_code, 201, exp.content)

        pay = self.client.post(
            self._acct_url("payments/"),
            {
                "amount": "400.00",
                "branch_id": str(self.branch_a.pk),
                "account_id": str(self.cash.pk),
                "target_event_id": exp.data["id"],
                "effective_at": (now - timedelta(days=1)).isoformat(),
                "description": "Initial payment",
                "source_reference": "W3-PAY-1",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="w3f02-pay",
        )
        self.assertEqual(pay.status_code, 201, pay.content)

        # Branch Accountant omits branch_id -> must retain branch_a, NOT silently become None
        corr = self.client.post(
            self._acct_url(f"payments/{pay.data['id']}/corrections/"),
            {
                "outcome": "REVERSE_AND_REPLACE",
                "event_occurred": True,
                "reason": "Correct payment amount",
                "replacement": {
                    "amount": "450.00",
                    "account_id": str(self.cash.pk),
                    "effective_at": (now - timedelta(days=1)).isoformat(),
                    "description": "Corrected payment",
                    "source_reference": "W3-PAY-2",
                },
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="w3f02-corr-keep",
        )
        self.assertEqual(corr.status_code, 201, corr.content)
        rep_id = corr.data["replacement_event_id"]
        self.assertEqual(AccountingEvent.objects.get(pk=rep_id).branch_id, self.branch_a.pk)

        # Branch Accountant cannot move to branch_b
        denied = self.client.post(
            self._acct_url(f"payments/{rep_id}/corrections/"),
            {
                "outcome": "REVERSE_AND_REPLACE",
                "event_occurred": True,
                "reason": "Unauthorized branch switch",
                "replacement": {
                    "amount": "450.00",
                    "branch_id": str(self.branch_b.pk),
                    "account_id": str(self.cash.pk),
                    "effective_at": (now - timedelta(days=1)).isoformat(),
                    "description": "Moved branch",
                    "source_reference": "W3-PAY-3",
                },
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="w3f02-corr-denied",
        )
        self.assertEqual(denied.status_code, 403, denied.content)

        # Company Accountant can explicitly set branch_id=None
        self.client.force_authenticate(user=self.company_accountant)
        comp_corr = self.client.post(
            self._acct_url(f"payments/{rep_id}/corrections/"),
            {
                "outcome": "REVERSE_AND_REPLACE",
                "event_occurred": True,
                "reason": "Reclassify as company-wide",
                "replacement": {
                    "amount": "450.00",
                    "branch_id": None,
                    "account_id": str(self.cash.pk),
                    "effective_at": (now - timedelta(days=1)).isoformat(),
                    "description": "Company-wide payment",
                    "source_reference": "W3-PAY-4",
                },
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="w3f02-corr-co",
        )
        self.assertEqual(comp_corr.status_code, 201, comp_corr.content)
        comp_rep_id = comp_corr.data["replacement_event_id"]
        self.assertIsNone(AccountingEvent.objects.get(pk=comp_rep_id).branch_id)

    def test_w3_f03_owner_distribution_config_get_authorization_and_cache_headers(self):
        self.client.force_authenticate(user=self.operator)
        created = self.client.post(
            self._acct_url("owner-distribution-configurations/"),
            {
                "effective_from": "2025-01-01",
                "recipients": [{"id": str(self.company_owner.pk), "percentage": "100.00"}],
                "reason": "Initial owner split",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="w3f03-split",
        )
        self.assertEqual(created.status_code, 201, created.content)

        for actor in (self.operator, self.company_owner, self.company_accountant):
            self.client.force_authenticate(user=actor)
            resp = self.client.get(self._acct_url("owner-distribution-configurations/"))
            self.assertEqual(resp.status_code, 200, (actor.login_id, resp.content))
            self.assertEqual(len(resp.data), 1)
            self.assertEqual(resp["Cache-Control"], "private, no-store, max-age=0")

        for actor in (self.branch_accountant, self.branch_owner):
            self.client.force_authenticate(user=actor)
            resp = self.client.get(self._acct_url("owner-distribution-configurations/"))
            self.assertEqual(resp.status_code, 403, (actor.login_id, resp.content))
            self.assertEqual(resp["Cache-Control"], "private, no-store, max-age=0")

    def test_w3_f05_create_opening_balance_rejects_future_date(self):
        self.client.force_authenticate(user=self.company_accountant)
        future_dt = (timezone.now() + timedelta(days=1)).isoformat()
        resp = self.client.post(
            self._acct_url("opening-balances/"),
            {
                "account_id": str(self.cash.pk),
                "branch_id": None,
                "amount": "1000.00",
                "effective_at": future_dt,
                "reason": "Future opening balance",
                "source_reference": "OB-FUTURE-1",
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="w3f05-ob-future",
        )
        self.assertEqual(resp.status_code, 400, resp.content)
        self.assertIn("effective_at", resp.json())

    def test_w3_f06_accounting_result_expense_event_count_includes_post_settlement_vehicle_payment(self):
        self.client.force_authenticate(user=self.company_accountant)
        post_dt = datetime(2025, 3, 15, 12, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
        veh = self.client.post(
            self._veh_url("vehicles/"),
            {"registration": "KL11W3F6", "model": "Baleno", "branch_id": str(self.branch_a.pk)},
            format="json",
            HTTP_IDEMPOTENCY_KEY="w3f06-v",
        )
        self.assertEqual(veh.status_code, 201, veh.content)
        purch = self.client.post(
            self._veh_url("purchases/"),
            {
                "vehicle_id": veh.data["id"],
                "branch_id": str(self.branch_a.pk),
                "purchase_cost": "10000.00",
                "seller_name": "Seller F6",
                "running_capital_amount": "10000.00",
                "purchased_at": datetime(2025, 2, 1, 10, 0, tzinfo=ZoneInfo("Asia/Kolkata")).isoformat(),
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="w3f06-p",
        )
        self.assertEqual(purch.status_code, 201, purch.content)
        sale = self.client.post(
            self._veh_url("sales/"),
            {
                "vehicle_id": veh.data["id"],
                "branch_id": str(self.branch_a.pk),
                "sale_price": "10000.00",
                "buyer_name": "Buyer F6",
                "buyer_phone": "+919876543211",
                "initial_receipt_amount": "10000.00",
                "initial_receipt_account_id": str(self.cash.pk),
                "initial_receipt_reference": "W3F6-RCPT",
                "sold_at": datetime(2025, 2, 10, 10, 0, tzinfo=ZoneInfo("Asia/Kolkata")).isoformat(),
                "handover_at": datetime(2025, 2, 11, 10, 0, tzinfo=ZoneInfo("Asia/Kolkata")).isoformat(),
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="w3f06-s",
        )
        self.assertEqual(sale.status_code, 201, sale.content)
        pos = self.client.get(self._veh_url(f"vehicles/{veh.data['id']}/financial-position/"))
        conf = self.client.post(
            self._veh_url(f"vehicles/{veh.data['id']}/financial-position/confirm/"),
            {"expected_source_version": pos.data["source_version"], "reason": "Zero profit settle"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="w3f06-conf",
        )
        self.assertEqual(conf.status_code, 201, conf.content)

        exp = self.client.post(
            self._veh_url(f"vehicles/{veh.data['id']}/expenses/"),
            {
                "amount": "1200.00",
                "description": "Post-settlement RTO fine",
                "company_only": True,
                "post_settlement": True,
                "effective_at": post_dt.isoformat(),
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="w3f06-exp",
        )
        self.assertEqual(exp.status_code, 201, exp.content)
        pay = self.client.post(
            self._veh_url(f"expenses/{exp.data['id']}/installments/"),
            {
                "account_id": str(self.cash.pk),
                "amount": "1200.00",
                "reference": "W3F6-POST-PAY",
                "effective_at": post_dt.isoformat(),
            },
            format="json",
            HTTP_IDEMPOTENCY_KEY="w3f06-pay",
        )
        self.assertEqual(pay.status_code, 201, pay.content)

        res = self.client.get(self._acct_url("reports/accounting-result/?period=monthly&year=2025&month=3"))
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data["expense_amount"], "1200.00")
        self.assertEqual(res.data["expense_event_count"], 1)
