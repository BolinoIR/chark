"""Exception hierarchy for the unofficial Hark Pro SDK.

Every error raised by this library derives from :class:`HarkError`, so
callers can catch the whole family with a single ``except HarkError``.

The HTTP status codes and machine-readable ``code`` values mirror what the
Hark Pro web API actually returns (reverse-engineered from the official web
client, see ``docs/endpoints.md``).
"""

from __future__ import annotations

from typing import Any

__all__ = [
    "APIError",
    "AuthenticationError",
    "CaptchaRequiredError",
    "HarkError",
    "HarkTimeoutError",
    "NotFoundError",
    "PermissionDeniedError",
    "RateLimitError",
    "RegionMismatchError",
    "ServerError",
    "SessionExpiredError",
    "TransportError",
    "ValidationError",
]


class HarkError(Exception):
    """Base class for every exception raised by this SDK."""

    def __init__(
        self,
        message: str,
        *,
        status: int | None = None,
        code: str | None = None,
        request_id: str | None = None,
        payload: Any = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code
        self.request_id = request_id
        self.payload = payload

    def __repr__(self) -> str:  # pragma: no cover - trivial
        parts = [self.__class__.__name__, repr(self.message)]
        if self.status is not None:
            parts.append(f"status={self.status}")
        if self.code is not None:
            parts.append(f"code={self.code!r}")
        if self.request_id is not None:
            parts.append(f"request_id={self.request_id!r}")
        return "<" + " ".join(parts) + ">"


class TransportError(HarkError):
    """A network-level failure (DNS, connection reset, TLS, ...)."""


class HarkTimeoutError(TransportError):
    """The request exceeded the configured timeout."""


class APIError(HarkError):
    """The server answered with a non-2xx HTTP status.

    Subclasses below map the common statuses; anything unmapped is raised
    as a plain :class:`APIError` so no information is lost.
    """


class AuthenticationError(APIError):
    """Credentials missing or rejected (HTTP 401)."""


class SessionExpiredError(AuthenticationError):
    """The imported/loaded session cookie is no longer valid.

    Re-authenticate (see ``docs/AUTH.md``) and re-import a session token.
    """


class CaptchaRequiredError(APIError):
    """Hark requires a Cloudflare Turnstile solution for this request.

    The web app solves an invisible Turnstile challenge in the browser and
    sends the token in the ``x-captcha-response`` header.  This SDK does not
    bypass that mechanism.  You can pass a token obtained from your own
    browser session via ``captcha_token=...`` on the login helpers, or use
    session import (recommended) instead.
    """


class PermissionDeniedError(APIError):
    """The authenticated user is not allowed to do this (HTTP 403)."""


class NotFoundError(APIError):
    """The requested resource does not exist (HTTP 404)."""


class RateLimitError(APIError):
    """HTTP 429 - too many requests.

    ``retry_after`` carries the server-provided wait time in seconds when a
    ``Retry-After`` header was present.  The transport already retries
    rate-limited requests automatically (with backoff); seeing this error
    means the retries were exhausted.
    """

    def __init__(self, *args: Any, retry_after: float | None = None, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.retry_after = retry_after


class ValidationError(APIError):
    """HTTP 400 - the request body failed schema validation (code VALIDATION_ERROR)."""


class ServerError(APIError):
    """HTTP 5xx - something failed on Hark's side (already retried if configured)."""


class RegionMismatchError(APIError):
    """The account lives in a different Hark region.

    Hark partitions accounts by region (the ``x-hark-region`` response
    header exposes it).  Re-create the client with ``region=...`` set to the
    region named in the error, then retry.
    """
