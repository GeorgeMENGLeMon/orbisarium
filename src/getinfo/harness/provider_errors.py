from __future__ import annotations


class OperationalProviderError(RuntimeError):
    """Expected provider failure that may be represented as a typed blocker."""


class ProviderTimeoutError(OperationalProviderError):
    pass


class ProviderTransportError(OperationalProviderError):
    pass


class ProviderRateLimitError(OperationalProviderError):
    pass


class ProviderUnavailableError(OperationalProviderError):
    pass


class ProviderInvalidResponseError(OperationalProviderError):
    pass


class ProviderTelemetryError(RuntimeError):
    """A health-receipt sink failure after a model result already exists."""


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


__all__ = [
    "OperationalProviderError",
    "ProviderInvalidResponseError",
    "ProviderRateLimitError",
    "ProviderTelemetryError",
    "ProviderTimeoutError",
    "ProviderTransportError",
    "ProviderUnavailableError",
    "is_transient_provider_error",
]
