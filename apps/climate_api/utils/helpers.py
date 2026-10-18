"""Shared helper functions used across multiple API modules."""


from django.http import JsonResponse

from apps.climate_api.api.auth.permissions import IsAdminOrStaff


def paginate_queryset(queryset, request, page_size: int = 50):
    """Simple offset-based pagination helper.

    Returns (page_items, meta) where meta contains total, page, page_size.
    """
    try:
        page = int(request.query_params.get("page", 1))
    except ValueError:
        page = 1

    offset = (page - 1) * page_size
    total = queryset.count()
    items = list(queryset[offset: offset + page_size])

    return items, {
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": -(-total // page_size),  # ceiling division
    }


def json_error(message, status=400, **extra):
    payload = {"ok": False, "error": str(message)}
    payload.update(extra)
    return JsonResponse(payload, status=status, json_dumps_params={"ensure_ascii": False})


def auth_user(request):
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return False, json_error("Login required.", status=401)

    if not IsAdminOrStaff().has_permission(request, view=None):
        return False, json_error("Staff permission required.", status=403)

    return True, None
