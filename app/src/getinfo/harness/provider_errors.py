from __future__ import annotations


_TRANSIENT_PROVIDER_ERRORS = frozenset(
    {
        "http_408",
        "http_409",
        "http_425",
        "http_429",
        "http_500",
        "http_502",
        "http_503",
        "http_504",
        # Legacy receipts created before transport exceptions were normalized.
        "remotedisconnected",
        "timeout",
        "network_error",
    }
)


def is_transient_provider_error(error_type: str | None) -> bool:
    """Return whether a provider failure is safe to retry without rerouting."""

    return str(error_type or "").strip().lower() in _TRANSIENT_PROVIDER_ERRORS
