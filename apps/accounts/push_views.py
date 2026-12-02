from django.core.exceptions import PermissionDenied, ValidationError
from django.views.decorators.cache import never_cache
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .push_notifications import (
    register_push_subscription,
    remove_push_subscription,
    vapid_public_key,
)


@never_cache
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def vapid_key_view(request):
    key = vapid_public_key()
    return Response({"enabled": bool(key), "public_key": key})


@never_cache
@api_view(["POST", "DELETE"])
@permission_classes([IsAuthenticated])
def push_subscription_view(request):
    company_id = request.data.get("company_id")
    endpoint = str(request.data.get("endpoint") or "").strip()
    if not company_id or not endpoint:
        return Response({"detail": "company_id and endpoint are required."}, status=400)

    if request.method == "DELETE":
        remove_push_subscription(user=request.user, company_id=company_id, endpoint=endpoint)
        return Response({"subscribed": False})

    keys = request.data.get("keys") or {}
    p256dh = str(keys.get("p256dh") or request.data.get("p256dh") or "").strip()
    auth = str(keys.get("auth") or request.data.get("auth") or "").strip()
    role_scope = str(request.data.get("role_scope") or "").strip()
    try:
        sub = register_push_subscription(
            user=request.user,
            company_id=company_id,
            endpoint=endpoint,
            p256dh=p256dh,
            auth=auth,
            role_scope=role_scope,
        )
    except PermissionDenied:
        return Response({"detail": "Not authorized"}, status=403)
    except ValidationError as exc:
        return Response({"detail": str(exc.messages[0] if exc.messages else exc)}, status=400)

    return Response({"subscribed": True, "id": str(sub.pk)}, status=201)
