import json

from django.core.exceptions import PermissionDenied
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from apps.accounts.lifecycle import reset_account
from apps.accounts.models import (
    AccountSecurityEvent,
    CompanyRoleGrant,
    PasswordResetRequest,
    User,
)
from apps.accounts.provisioning import provision_company_account
from apps.accounts.tests.test_users import make_user
from apps.tenants.models import Branch, BranchAssignment, Tenant, TenantMembership


class PhaseP1AccountsTests(TestCase):
    def setUp(self):
        self.company = Tenant.objects.create(name="North Motors", slug="north-motors")
        self.other_company = Tenant.objects.create(
            name="South Motors", slug="south-motors"
        )
        self.branch = Branch.objects.create(tenant=self.company, name="Kochi")
        self.other_branch = Branch.objects.create(
            tenant=self.other_company, name="Trivandrum"
        )

        self.platform_admin = make_user(
            "p1-platform",
            role="back_office",
            tenant=self.company,
            account_kind=User.AccountKind.PLATFORM,
        )
        self.platform_admin.is_staff = True
        self.platform_admin.is_superuser = True
        self.platform_admin.save(update_fields=["is_staff", "is_superuser"])

        self.main_accountant = make_user(
            "p1-main-acc", role="accountant", tenant=self.company
        )
        self.other_main_accountant = make_user(
            "p1-other-main-acc", role="accountant", tenant=self.company
        )
        self.owner = make_user("p1-owner", role="owner", tenant=self.company)
        self.investor = make_user("p1-investor", role="investor", tenant=self.company)
        self.media = make_user("p1-media", role="media", tenant=self.company)

        self.branch_accountant = make_user("p1-branch-acc", tenant=self.company)
        b_mem = self.branch_accountant.tenant_memberships.get()
        BranchAssignment.objects.create(
            membership=b_mem, branch=self.branch, assigned_by=self.platform_admin
        )
        CompanyRoleGrant.objects.create(
            membership=b_mem,
            role="accountant",
            branch=self.branch,
            assigned_by=self.platform_admin,
        )

        self.foreign_user = make_user(
            "p1-foreign-inv", role="investor", tenant=self.other_company
        )

    def _csrf_post(self, client, url, payload):
        client.get(reverse("auth-csrf"))
        return client.post(
            url,
            data=json.dumps(payload),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value,
        )

    def test_forgot_password_endpoint_csrf_non_enumerating_and_deduplicating(self):
        strict = Client(enforce_csrf_checks=True)
        no_csrf = strict.post(
            reverse("auth-password-reset-request"),
            data=json.dumps({"login_id": self.investor.login_id}),
            content_type="application/json",
        )
        self.assertEqual(no_csrf.status_code, 403)

        expected_msg = (
            "If this login ID exists, your reset request has been sent to your Company Accountant or Support."
        )
        r1 = self._csrf_post(
            strict,
            reverse("auth-password-reset-request"),
            {"login_id": self.investor.login_id, "note": "First note"},
        )
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r1.json()["detail"], expected_msg)
        self.assertEqual(
            PasswordResetRequest.objects.filter(
                user=self.investor, status=PasswordResetRequest.Status.PENDING
            ).count(),
            1,
        )
        req = PasswordResetRequest.objects.get(user=self.investor)
        self.assertEqual(req.tenant_id, self.company.pk)
        self.assertEqual(req.note, "First note")

        # Repeated request deduplicates open PENDING row and updates note
        r2 = self._csrf_post(
            strict,
            reverse("auth-password-reset-request"),
            {"login_id": self.investor.login_id, "note": "Updated note"},
        )
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(
            PasswordResetRequest.objects.filter(
                user=self.investor, status=PasswordResetRequest.Status.PENDING
            ).count(),
            1,
        )
        req.refresh_from_db()
        self.assertEqual(req.note, "Updated note")

        # Unknown and inactive users return identical 200 response without creating requests
        inactive = make_user("p1-inactive", role="investor", tenant=self.company)
        inactive.is_active = False
        inactive.save(update_fields=["is_active"])

        for login_id in ("does-not-exist", inactive.login_id):
            resp = self._csrf_post(
                strict,
                reverse("auth-password-reset-request"),
                {"login_id": login_id, "note": "Test"},
            )
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.json()["detail"], expected_msg)
        self.assertFalse(PasswordResetRequest.objects.filter(user=inactive).exists())

        # Platform user reset request stores tenant=None (not routed to Company)
        r_plat = self._csrf_post(
            strict,
            reverse("auth-password-reset-request"),
            {"login_id": self.platform_admin.login_id},
        )
        self.assertEqual(r_plat.status_code, 200)
        self.assertIsNone(
            PasswordResetRequest.objects.get(user=self.platform_admin).tenant_id
        )

    @override_settings(
        VIRMS_LOGIN_GLOBAL_LIMIT=100,
        VIRMS_LOGIN_SOURCE_LIMIT=100,
        VIRMS_LOGIN_IDENTIFIER_LIMIT=2,
    )
    def test_forgot_password_endpoint_is_rate_limited(self):
        client = Client(enforce_csrf_checks=True)
        for _ in range(2):
            ok = self._csrf_post(
                client,
                reverse("auth-password-reset-request"),
                {"login_id": "rate-check"},
            )
            self.assertEqual(ok.status_code, 200)
        limited = self._csrf_post(
            client,
            reverse("auth-password-reset-request"),
            {"login_id": "rate-check"},
        )
        self.assertEqual(limited.status_code, 429)
        self.assertTrue(limited["Retry-After"].isdigit())

    def test_company_accountant_accounts_list_and_reset_queue_and_dismiss(self):
        PasswordResetRequest.objects.create(
            user=self.investor,
            tenant=self.company,
            requested_login_id=self.investor.login_id,
            note="Investor lost password",
        )
        PasswordResetRequest.objects.create(
            user=self.branch_accountant,
            tenant=self.company,
            requested_login_id=self.branch_accountant.login_id,
            note="Branch accountant lost password",
        )
        PasswordResetRequest.objects.create(
            user=self.other_main_accountant,
            tenant=self.company,
            requested_login_id=self.other_main_accountant.login_id,
            note="Main accountant needs admin",
        )
        PasswordResetRequest.objects.create(
            user=self.foreign_user,
            tenant=self.other_company,
            requested_login_id=self.foreign_user.login_id,
            note="Other tenant",
        )

        # Unauthorized roles get 403
        for denied_actor in (
            self.owner,
            self.branch_accountant,
            self.investor,
            self.media,
            self.platform_admin,
        ):
            self.client.force_login(denied_actor)
            self.assertEqual(
                self.client.get(reverse("account-list")).status_code, 403
            )
            self.assertEqual(
                self.client.get(reverse("password-reset-request-list")).status_code, 403
            )

        # Main Company Accountant sees same-company non-platform accounts without password hashes
        self.client.force_login(self.main_accountant)
        accounts_res = self.client.get(reverse("account-list"))
        self.assertEqual(accounts_res.status_code, 200)
        rows = accounts_res.json()["results"]
        returned_ids = {row["id"] for row in rows}
        self.assertIn(str(self.investor.pk), returned_ids)
        self.assertIn(str(self.branch_accountant.pk), returned_ids)
        self.assertIn(str(self.other_main_accountant.pk), returned_ids)
        self.assertNotIn(str(self.platform_admin.pk), returned_ids)
        self.assertNotIn(str(self.foreign_user.pk), returned_ids)
        for row in rows:
            self.assertNotIn("password", row)
            self.assertIn("roles", row)
            self.assertIn("branches", row)
            self.assertIn("created_at", row)

        # Queue excludes other main company accountants and foreign tenants
        queue_res = self.client.get(reverse("password-reset-request-list"))
        self.assertEqual(queue_res.status_code, 200)
        queue_logins = {item["login_id"] for item in queue_res.json()["results"]}
        self.assertEqual(
            queue_logins, {self.investor.login_id, self.branch_accountant.login_id}
        )

        # Resetting investor fulfills pending reset request automatically
        reset_res = self.client.post(
            reverse("account-reset", args=[self.investor.pk]),
            data=json.dumps({"reason": "Verified user phone call"}),
            content_type="application/json",
        )
        self.assertEqual(reset_res.status_code, 200)
        self.assertTrue(reset_res.json()["temporary_password"])
        inv_req = PasswordResetRequest.objects.get(user=self.investor)
        self.assertEqual(inv_req.status, PasswordResetRequest.Status.FULFILLED)
        self.assertEqual(inv_req.resolved_by_id, self.main_accountant.pk)
        self.assertIsNotNone(inv_req.resolved_at)

        # Dismissing branch accountant request marks DISMISSED & creates audit event
        branch_req = PasswordResetRequest.objects.get(user=self.branch_accountant)
        dismiss_res = self.client.post(
            reverse("password-reset-request-dismiss", args=[branch_req.pk])
        )
        self.assertEqual(dismiss_res.status_code, 200)
        branch_req.refresh_from_db()
        self.assertEqual(branch_req.status, PasswordResetRequest.Status.DISMISSED)
        self.assertEqual(branch_req.resolved_by_id, self.main_accountant.pk)
        self.assertTrue(
            AccountSecurityEvent.objects.filter(
                action="password_reset_dismiss",
                actor=self.main_accountant,
                subject=self.branch_accountant,
            ).exists()
        )
        # Re-dismissing returns 409
        self.assertEqual(
            self.client.post(
                reverse("password-reset-request-dismiss", args=[branch_req.pk])
            ).status_code,
            409,
        )
        # Cannot dismiss main accountant or foreign tenant request (404)
        other_main_req = PasswordResetRequest.objects.get(
            user=self.other_main_accountant
        )
        foreign_req = PasswordResetRequest.objects.get(user=self.foreign_user)
        for hidden_req in (other_main_req, foreign_req):
            self.assertEqual(
                self.client.post(
                    reverse("password-reset-request-dismiss", args=[hidden_req.pk])
                ).status_code,
                404,
            )

    def test_django_admin_shows_main_accountant_reset_requests_to_platform_back_office(
        self,
    ):
        main_req = PasswordResetRequest.objects.create(
            user=self.other_main_accountant,
            tenant=self.company,
            requested_login_id=self.other_main_accountant.login_id,
            note="Company accountant forgot password",
        )
        foreign_req = PasswordResetRequest.objects.create(
            user=self.foreign_user,
            tenant=self.other_company,
            requested_login_id=self.foreign_user.login_id,
            note="Foreign company request",
        )
        self.client.force_login(self.platform_admin)
        changelist = self.client.get(
            reverse("admin:accounts_passwordresetrequest_changelist")
        )
        self.assertEqual(changelist.status_code, 200)
        self.assertContains(changelist, self.other_main_accountant.login_id)
        self.assertNotContains(changelist, self.foreign_user.login_id)

        # Platform Back Office resetting main accountant fulfills the request
        temp = reset_account(
            actor=self.platform_admin,
            user_id=self.other_main_accountant.pk,
            reason="Platform Back Office verified identity",
        )
        self.assertTrue(temp)
        main_req.refresh_from_db()
        self.assertEqual(main_req.status, PasswordResetRequest.Status.FULFILLED)
        self.assertEqual(main_req.resolved_by_id, self.platform_admin.pk)
        foreign_req.refresh_from_db()
        self.assertEqual(foreign_req.status, PasswordResetRequest.Status.PENDING)

    def test_branch_accountant_and_owner_cannot_provision_or_reset(self):
        for denied_actor in (self.branch_accountant, self.owner):
            with self.assertRaises(PermissionDenied):
                provision_company_account(
                    actor=denied_actor,
                    company_id=self.company.pk,
                    role="investor",
                    login_id="denied-inv",
                    email="denied-inv@example.invalid",
                )
            with self.assertRaises(PermissionDenied):
                reset_account(
                    actor=denied_actor,
                    user_id=self.investor.pk,
                    reason="Not allowed",
                )
