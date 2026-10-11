"""Shared helper functions used across multiple API modules."""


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
