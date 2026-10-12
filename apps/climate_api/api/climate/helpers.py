"""Shared queryset helpers for climate endpoints."""
from django.db.models import Avg, Min, Max, Count


def apply_month_filter(qs, month_value):
    if not month_value or month_value == "all":
        return qs

    try:
        month_int = int(month_value)
    except ValueError:
        return qs

    if 1 <= month_int <= 12:
        return qs.filter(month=month_int)

    return qs


def build_year_series(qs):
    rows = (
        qs.values("year")
        .annotate(
            average=Avg("value"),
            minimum=Min("value"),
            maximum=Max("value"),
            count=Count("id"),
        )
        .order_by("year")
    )

    return [
        {
            "year": row["year"],
            "average": round(row["average"], 4) if row["average"] is not None else None,
            "minimum": round(row["minimum"], 4) if row["minimum"] is not None else None,
            "maximum": round(row["maximum"], 4) if row["maximum"] is not None else None,
            "count": row["count"],
        }
        for row in rows
    ]


def summarize_queryset(qs):
    summary = qs.aggregate(
        average=Avg("value"),
        minimum=Min("value"),
        maximum=Max("value"),
        count=Count("id"),
    )

    return {
        "average": round(summary["average"], 4) if summary["average"] is not None else None,
        "minimum": round(summary["minimum"], 4) if summary["minimum"] is not None else None,
        "maximum": round(summary["maximum"], 4) if summary["maximum"] is not None else None,
        "count": summary["count"],
    }
