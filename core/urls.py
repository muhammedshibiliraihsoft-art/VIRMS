from django.conf import settings
from django.contrib import admin
from django.urls import include, path, re_path
from django.views.static import serve

from apps.accounts.admin_password import VIRMSAdminPasswordChangeView
from core.health import live, ready

handler403 = "core.http.handler403"
handler404 = "core.http.handler404"
handler500 = "core.http.handler500"

urlpatterns = [
    path(
        "admin/password_change/",
        admin.site.admin_view(VIRMSAdminPasswordChangeView.as_view()),
    ),
    path("admin/", admin.site.urls),
    path("api/v1/auth/", include("apps.accounts.urls")),
    path("api/v1/tenants/", include("apps.tenants.urls")),
    path("api/v1/inventory/", include("apps.inventory.urls")),
    path("health/live/", live, name="health-live"),
    path("health/ready/", ready, name="health-ready"),
]

if settings.DJANGO_ENV == "local" and getattr(settings, "MEDIA_URL", None):
    _media_location = settings.STORAGES.get("default", {}).get("OPTIONS", {}).get("location")
    if _media_location:
        _media_prefix = settings.MEDIA_URL.lstrip("/")
        urlpatterns.append(
            re_path(
                rf"^{_media_prefix}(?P<path>.*)$",
                serve,
                {"document_root": _media_location},
            )
        )
