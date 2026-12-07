import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from webauthn.helpers import bytes_to_base64url

from apps.accounts.models import WebAuthnCredential

User = get_user_model()


class WebAuthnEndpointsTestCase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            login_id="investor_bio",
            email="investor_bio@example.com",
            password="StrongPassword123!",
            must_change_password=False,
        )
        self.other_user = User.objects.create_user(
            login_id="other_bio",
            email="other_bio@example.com",
            password="StrongPassword123!",
            must_change_password=False,
        )

    def test_register_options_requires_auth(self):
        res = self.client.post(
            "/api/v1/auth/webauthn/register/options/",
            data="{}",
            content_type="application/json",
        )
        self.assertEqual(res.status_code, 401)

    def test_register_options_blocks_temp_password_user(self):
        self.user.must_change_password = True
        self.user.save(update_fields=["must_change_password"])
        self.client.force_login(self.user)
        res = self.client.post(
            "/api/v1/auth/webauthn/register/options/",
            data="{}",
            content_type="application/json",
        )
        self.assertEqual(res.status_code, 403)

    def test_register_flow_and_list_and_delete(self):
        self.client.force_login(self.user)
        opt_res = self.client.post(
            "/api/v1/auth/webauthn/register/options/",
            data="{}",
            content_type="application/json",
        )
        self.assertEqual(opt_res.status_code, 200)
        opts = opt_res.json()
        self.assertIn("challenge", opts)
        self.assertEqual(opts["user"]["name"], "investor_bio")

        fake_cred_id = b"test-cred-id-001"
        fake_pubkey = b"test-cose-pubkey"

        class _FakeVerification:
            credential_id = fake_cred_id
            credential_public_key = fake_pubkey
            sign_count = 1

        with patch("apps.accounts.webauthn_views.verify_registration_response", return_value=_FakeVerification()):
            ver_res = self.client.post(
                "/api/v1/auth/webauthn/register/verify/",
                data=json.dumps(
                    {
                        "device_name": "iPhone Face ID",
                        "credential": {
                            "id": bytes_to_base64url(fake_cred_id),
                            "rawId": bytes_to_base64url(fake_cred_id),
                            "type": "public-key",
                            "response": {"transports": ["internal"]},
                        },
                    }
                ),
                content_type="application/json",
            )
        self.assertEqual(ver_res.status_code, 201)
        cred_pk = ver_res.json()["credential"]["id"]

        # List credentials
        list_res = self.client.get("/api/v1/auth/webauthn/credentials/")
        self.assertEqual(list_res.status_code, 200)
        self.assertEqual(len(list_res.json()["credentials"]), 1)
        self.assertEqual(list_res.json()["credentials"][0]["device_name"], "iPhone Face ID")

        # Other user cannot delete
        self.client.force_login(self.other_user)
        del_other = self.client.delete(f"/api/v1/auth/webauthn/credentials/{cred_pk}/")
        self.assertEqual(del_other.status_code, 404)

        # Owner can delete
        self.client.force_login(self.user)
        del_own = self.client.delete(f"/api/v1/auth/webauthn/credentials/{cred_pk}/")
        self.assertEqual(del_own.status_code, 200)
        self.assertFalse(WebAuthnCredential.objects.get(pk=cred_pk).is_active)

    def test_login_flow_verifies_and_logs_in_user(self):
        raw_cred_id = b"login-cred-002"
        cred_id_b64 = bytes_to_base64url(raw_cred_id)
        WebAuthnCredential.objects.create(
            user=self.user,
            credential_id=cred_id_b64,
            public_key=b"cose-key",
            sign_count=2,
            device_name="Touch ID",
        )

        opt_res = self.client.post(
            "/api/v1/auth/webauthn/login/options/",
            data=json.dumps({"login_id": "investor_bio"}),
            content_type="application/json",
        )
        self.assertEqual(opt_res.status_code, 200)
        opts = opt_res.json()
        self.assertEqual(opts["allowCredentials"][0]["id"], cred_id_b64)

        class _FakeAuthVerification:
            new_sign_count = 3

        with patch("apps.accounts.webauthn_views.verify_authentication_response", return_value=_FakeAuthVerification()):
            ver_res = self.client.post(
                "/api/v1/auth/webauthn/login/verify/",
                data=json.dumps(
                    {
                        "credential": {
                            "id": cred_id_b64,
                            "rawId": cred_id_b64,
                            "type": "public-key",
                            "response": {},
                        }
                    }
                ),
                content_type="application/json",
            )
        self.assertEqual(ver_res.status_code, 200)
        self.assertFalse(ver_res.json()["must_change_password"])
        cred = WebAuthnCredential.objects.get(credential_id=cred_id_b64)
        self.assertEqual(cred.sign_count, 3)
        self.assertIsNotNone(cred.last_used_at)

        # Replay of same challenge must fail
        replay_res = self.client.post(
            "/api/v1/auth/webauthn/login/verify/",
            data=json.dumps({"credential": {"id": cred_id_b64}}),
            content_type="application/json",
        )
        self.assertEqual(replay_res.status_code, 400)
