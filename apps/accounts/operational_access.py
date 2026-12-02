"""User-facing status for requests to use operational data entry tools."""

DATA_ENTRY_ACCESS_REASON = "Request access to operational data entry tools to add and update records for my assigned regulatory office."


def data_entry_access_context(user):
    eligible = bool(
        getattr(user, "is_authenticated", False)
        and getattr(user, "is_active", False)
        and getattr(user, "role", "") == "reviewer"
        and not getattr(user, "operations_approved", False)
    )
    latest = user.operational_access_requests.order_by("-requested_at", "-pk").first() if eligible else None
    return {
        "eligible": eligible,
        "latest": latest,
        "pending": bool(latest and latest.status == "pending"),
        "reason": DATA_ENTRY_ACCESS_REASON,
    }
