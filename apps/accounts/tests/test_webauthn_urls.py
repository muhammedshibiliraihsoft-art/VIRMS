from django.test import SimpleTestCase
from django.urls import resolve

from apps.accounts import webauthn_views


class WebAuthnUrlResolutionTests(SimpleTestCase):
    def test_webauthn_routes_resolve_to_views(self):
        cases = [
            ("/api/v1/auth/webauthn/register/options/", webauthn_views.webauthn_register_options_view),
            ("/api/v1/auth/webauthn/register/verify/", webauthn_views.webauthn_register_verify_view),
            ("/api/v1/auth/webauthn/login/options/", webauthn_views.webauthn_login_options_view),
            ("/api/v1/auth/webauthn/login/verify/", webauthn_views.webauthn_login_verify_view),
            ("/api/v1/auth/webauthn/credentials/", webauthn_views.webauthn_credentials_view),
            (
                "/api/v1/auth/webauthn/credentials/11111111-1111-4111-8111-111111111111/",
                webauthn_views.webauthn_credential_delete_view,
            ),
        ]
        for path, expected_view in cases:
            with self.subTest(path=path):
                match = resolve(path)
                self.assertIs(match.func, expected_view)
