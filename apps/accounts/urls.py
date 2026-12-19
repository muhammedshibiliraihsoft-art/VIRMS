from django.urls import path

from .auth_views import (
    change_password_view,
    csrf,
    login_view,
    logout_view,
    me_view,
    password_reset_request_view,
)
from .views import (
    dismiss_password_reset_request,
    list_company_accounts,
    list_password_reset_requests,
    provision_account,
    reset_account_password,
    revoke_account_sessions_view,
    set_account_active,
)
from .push_views import push_subscription_view, vapid_key_view
from .webauthn_views import (
    webauthn_credential_delete_view,
    webauthn_credentials_view,
    webauthn_login_options_view,
    webauthn_login_verify_view,
    webauthn_register_options_view,
    webauthn_register_verify_view,
)

urlpatterns = [
    path("csrf/", csrf, name="auth-csrf"),
    path("login/", login_view, name="auth-login"),
    path("logout/", logout_view, name="auth-logout"),
    path("me/", me_view, name="auth-me"),
    path("password/change/", change_password_view, name="auth-password-change"),
    path(
        "password/reset-request/",
        password_reset_request_view,
        name="auth-password-reset-request",
    ),
    path(
        "password/reset-requests/",
        list_password_reset_requests,
        name="password-reset-request-list",
    ),
    path(
        "password/reset-requests/<uuid:request_id>/dismiss/",
        dismiss_password_reset_request,
        name="password-reset-request-dismiss",
    ),
    path("accounts/", list_company_accounts, name="account-list"),
    path("accounts/provision/", provision_account, name="account-provision"),
    path("push/vapid-key/", vapid_key_view, name="push-vapid-key"),
    path("push/subscriptions/", push_subscription_view, name="push-subscription"),
    path(
        "webauthn/register/options/",
        webauthn_register_options_view,
        name="webauthn-register-options",
    ),
    path(
        "webauthn/register/verify/",
        webauthn_register_verify_view,
        name="webauthn-register-verify",
    ),
    path(
        "webauthn/login/options/",
        webauthn_login_options_view,
        name="webauthn-login-options",
    ),
    path(
        "webauthn/login/verify/",
        webauthn_login_verify_view,
        name="webauthn-login-verify",
    ),
    path(
        "webauthn/credentials/",
        webauthn_credentials_view,
        name="webauthn-credentials",
    ),
    path(
        "webauthn/credentials/<uuid:credential_pk>/",
        webauthn_credential_delete_view,
        name="webauthn-credential-delete",
    ),
    path(
        "accounts/<uuid:user_id>/reset/", reset_account_password, name="account-reset"
    ),
    path("accounts/<uuid:user_id>/status/", set_account_active, name="account-status"),
    path(
        "accounts/<uuid:user_id>/revoke/",
        revoke_account_sessions_view,
        name="account-revoke",
    ),
]
