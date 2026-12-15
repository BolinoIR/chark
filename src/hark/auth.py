"""Authentication for Hark Pro.

Hark's web app authenticates through **Better Auth** mounted at
``https://app.hark.com/api/auth`` (verified from the web client bundles).
Sessions are httpOnly cookies; every request the browser makes is sent with
``credentials: "include"`` plus an ``Origin`` header (Better Auth's CSRF
defense is an origin check, not a token).

Supported login paths, all of them the *official* ones:

1. **Email + one-time code** - ``request_email_otp`` then ``login_email_otp``.
   The server may demand a Cloudflare Turnstile solution
   (``x-captcha-response`` header); the SDK surfaces this as
   :class:`~hark.exceptions.CaptchaRequiredError` and never tries to
   circumvent it.  Supply a token minted in *your own* browser with
   ``captcha_token=...`` if you want the interactive flow.
2. **Email + password** - ``login_password`` (subject to the same captcha).
3. **Phone (SMS/iMessage)** - ``request_phone_otp`` / ``login_phone``.
4. **OAuth (Google / Apple) / SSO** - ``social_sign_in_url`` /
   ``sso_sign_in_url`` return the URL to open in a browser; after you
   finish, the session cookie lives in that browser (use session import,
   below, to bring it into the SDK).
5. **Session import** (recommended for headless use) - copy the
   ``__Secure-hark.session_token`` cookie value from a logged-in browser and
   call ``import_session_token``.  No captcha involved; it is your own
   session.

Sessions persist via :class:`~hark.utils.SessionStore` (OS keyring when
available, otherwise a 0600 JSON file).
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from .exceptions import CaptchaRequiredError, HarkError
from .models import AccountSwitcher, SessionInfo, User
from .utils import ServiceBase, StoredSession, mask_secret

log = logging.getLogger("hark.auth")

#: Current Hark session cookie name (httpOnly; readable by an authorized
#: browser extension using the cookies permission, but not page JavaScript).
SESSION_COOKIE_NAME = "__Secure-hark.session_token"
LEGACY_SESSION_COOKIE_NAME = "better-auth.session_token"

CAPTCHA_HEADER = "x-captcha-response"


class AuthServiceMixin:
    """Shared implementation; mixed into the auth services (which provide
    ``_client``/``_http`` via :class:`~hark.utils.ServiceBase`)."""

    _client: Any
    _http: Any

    # ------------------------------------------------------------------
    # Session inspection
    # ------------------------------------------------------------------
    def _parse_session_payload(self, payload: Any) -> tuple[User, SessionInfo] | None:
        if not payload or not isinstance(payload, Mapping):
            return None
        if payload.get("session") is None and payload.get("user") is None:
            return None
        user = User.from_dict(payload.get("user") or {})
        session = SessionInfo.from_dict(payload.get("session") or {})
        return user, session

    def _captcha_headers(self, captcha_token: str | None) -> dict[str, str]:
        if not captcha_token:
            return {}
        return {CAPTCHA_HEADER: captcha_token}

    # ------------------------------------------------------------------
    # Session import / export / persistence (transport-agnostic)
    # ------------------------------------------------------------------
    def import_session_token(self, token: str, cookie_name: str = SESSION_COOKIE_NAME) -> None:
        """Adopt a session cookie copied from your logged-in browser.

        In the web app open DevTools -> Application -> Cookies ->
        ``https://app.hark.com`` and copy the ``__Secure-hark.session_token``
        value.  See ``docs/AUTH.md`` for a step-by-step guide.
        """
        self._http.cookies.set(cookie_name, token, domain=".hark.com")
        log.info("imported session cookie %s (%s)", cookie_name, mask_secret(token))

    def import_cookie_header(self, header: str) -> None:
        """Adopt a raw ``Cookie:`` request header string.

        Useful when exporting cookies from a browser extension or ``curl``.
        Unknown cookies are kept too - Hark's edge (Cloudflare) may expect
        them on subsequent requests.
        """
        for part in header.split(";"):
            if "=" not in part:
                continue
            name, _, value = part.strip().partition("=")
            if name:
                self._http.cookies.set(name, value, domain=".hark.com")
        log.info("imported cookie header with %d cookies", len(self._http.cookies))

    def export_session(self) -> StoredSession:
        """Snapshot the current cookie jar (for persistence or debugging)."""
        account = None
        user = getattr(self._client, "_current_user", None)
        if user is not None:
            account = getattr(user, "email", None)
        return StoredSession(
            # Cookies.items() calls get(name), which raises CookieConflict
            # when the response jar contains same-name cookies with different
            # domain scopes (for example, a host-only rotated auth cookie).
            # Iterating the underlying jar preserves all distinct names and
            # deterministically lets the later jar entry win that limitation
            # of the name->value StoredSession format.
            cookies={cookie.name: cookie.value for cookie in self._http.cookies.jar},
            saved_at=__import__("time").time(),
            account=account,
            region=self._client.served_region,
        )

    # ------------------------------------------------------------------
    # Auth endpoints (sync part lives in HarkClient, async in AsyncHarkClient)
    # ------------------------------------------------------------------
    @staticmethod
    def _account_discovery_body(identifier: str) -> dict[str, Any]:
        return {"identifier": identifier}


class SyncAuthService(AuthServiceMixin, ServiceBase):
    """Synchronous auth operations (used by :class:`HarkClient`)."""

    def get_session(self) -> tuple[User, SessionInfo] | None:
        """Return the current ``(user, session)`` or ``None`` when signed out.

        Calls Better Auth's ``GET /api/auth/get-session`` - the same call the
        web client makes on every page load.
        """
        payload = self._request_json("GET", "/auth/get-session")
        parsed = self._parse_session_payload(payload)
        if parsed:
            self._client._current_user = parsed[0]
        return parsed

    def whoami(self) -> User:
        """Current user; raises :class:`SessionExpiredError` if signed out."""
        parsed = self.get_session()
        if parsed is None:
            raise HarkError("No active Hark session. Sign in or import a session token (docs/AUTH.md).")
        return parsed[0]

    def account_discovery(self, identifier: str) -> dict[str, Any]:
        """Check whether an email/phone has a Hark account.

        ``POST /api/auth/account-discovery`` -> ``{"exists": bool, "hasPassword": bool}``
        (no captcha required, verified live).
        """
        return self._request_json(
            "POST", "/auth/account-discovery", json=self._account_discovery_body(identifier)
        )

    def request_email_otp(self, email: str, *, captcha_token: str | None = None) -> None:
        """Ask Hark to email a sign-in code (Better Auth ``email-otp`` plugin).

        Raises :class:`CaptchaRequiredError` when a Turnstile solution is
        needed - pass ``captcha_token`` minted in your own browser to
        proceed.  This is Hark's anti-abuse mechanism and is respected.
        """
        self._request_json(
            "POST",
            "/auth/email-otp/send-verification-otp",
            json={"email": email, "type": "sign-in"},
            headers=self._captcha_headers(captcha_token),
            retries=0,  # never blindly re-send OTP emails
        )
        log.info("sign-in code requested for %s", email)

    def login_email_otp(self, email: str, otp: str) -> User:
        """Sign in with the emailed code.  Returns the signed-in user."""
        payload = self._request_json("POST", "/auth/sign-in/email-otp", json={"email": email, "otp": otp})
        parsed = self._parse_session_payload(payload) or (
            User.from_dict(payload) if isinstance(payload, Mapping) else None
        )
        if parsed is None:
            raise HarkError(f"Unexpected sign-in response: {payload!r}")
        user = parsed[0] if isinstance(parsed, tuple) else parsed
        self._client._current_user = user
        log.info("signed in as %s", getattr(user, "email", "<unknown>"))
        return user

    def login_password(self, email: str, password: str, *, captcha_token: str | None = None) -> User:
        """Sign in with email + password (Better Auth ``sign-in/email``)."""
        payload = self._request_json(
            "POST",
            "/auth/sign-in/email",
            json={"email": email, "password": password},
            headers=self._captcha_headers(captcha_token),
        )
        parsed = self._parse_session_payload(payload)
        if parsed is None:
            raise CaptchaRequiredError(
                "Password sign-in was rejected. If the server asked for a captcha, "
                "pass captcha_token obtained in your own browser.",
                payload=payload,
            )
        self._client._current_user = parsed[0]
        return parsed[0]

    def request_phone_otp(self, phone_number: str, *, captcha_token: str | None = None) -> None:
        """Ask Hark to text a sign-in code (``POST /auth/phone-number/send-otp``)."""
        self._request_json(
            "POST",
            "/auth/phone-number/send-otp",
            json={"phoneNumber": phone_number},
            headers=self._captcha_headers(captcha_token),
            retries=0,
        )

    def login_phone(self, phone_number: str, code: str) -> User:
        """Sign in with the texted code (``POST /auth/phone-number/verify``)."""
        payload = self._request_json(
            "POST", "/auth/phone-number/verify", json={"phoneNumber": phone_number, "code": code}
        )
        parsed = self._parse_session_payload(payload)
        if parsed is None:
            raise HarkError(f"Unexpected phone verify response: {payload!r}")
        self._client._current_user = parsed[0]
        return parsed[0]

    def social_sign_in_url(self, provider: str, callback_url: str = "https://app.hark.com/") -> str:
        """Get the OAuth start URL for ``provider`` (``"google"`` or ``"apple"``).

        Open the URL in a browser, complete the consent, and the session
        cookie lands in that browser.  For SDK use, copy the session cookie
        afterwards (see ``import_session_token``).
        """
        payload = self._request_json(
            "POST", "/auth/sign-in/social", json={"provider": provider, "callbackURL": callback_url}
        )
        url = payload.get("url") if isinstance(payload, Mapping) else None
        if not url:
            raise HarkError(f"No OAuth URL in response: {payload!r}")
        return url

    def sso_sign_in_url(
        self,
        email: str,
        callback_url: str = "https://app.hark.com/",
        error_callback_url: str = "https://app.hark.com/login",
    ) -> str:
        """Get the SSO (organization) sign-in URL for a work email."""
        payload = self._request_json(
            "POST",
            "/auth/sign-in/sso",
            json={"email": email, "loginHint": email, "callbackURL": callback_url, "errorCallbackURL": error_callback_url},
        )
        url = payload.get("url") if isinstance(payload, Mapping) else None
        if not url:
            raise HarkError(f"No SSO URL in response: {payload!r}")
        return url

    def sign_out(self) -> None:
        """Sign out of *this* session only (``POST /auth/sign-out``)."""
        self._request_json("POST", "/auth/sign-out", json={})
        self._client._current_user = None
        log.info("signed out")

    def set_password(self, new_password: str) -> None:
        """Set/Change the account password (``POST /auth/set-password``)."""
        self._request_json("POST", "/auth/set-password", json={"newPassword": new_password})

    def two_factor_methods(self) -> Any:
        """List available 2FA methods (``GET /auth/2fa/methods``)."""
        return self._request_json("GET", "/auth/2fa/methods")

    def list_auth_sessions(self) -> list[SessionInfo]:
        """List sessions via Better Auth (``GET /auth/list-sessions``)."""
        payload = self._request_json("GET", "/auth/list-sessions")
        if isinstance(payload, list):
            return [SessionInfo.from_dict(s) for s in payload if isinstance(s, Mapping)]
        return []

    def list_accounts(self) -> AccountSwitcher:
        """List accounts available to the signed-in user.

        Uses Better Auth's ``GET /api/auth/accounts`` account-switcher route.
        This is distinct from device sessions returned by
        :meth:`list_auth_sessions`.
        """
        payload = self._request_json("GET", "/auth/accounts")
        if not isinstance(payload, Mapping):
            raise HarkError(f"Unexpected account-switcher response: {payload!r}")
        return AccountSwitcher.from_dict(payload)

    def switch_account(self, account_id: str) -> Any:
        """Switch this client to an account listed by :meth:`list_accounts`.

        Hark may rotate the session cookie as part of this operation. The SDK
        saves the resulting cookie jar to this client's session store; call
        :meth:`hark.client.HarkClient.get_current_user` to refresh the user.
        """
        if not isinstance(account_id, str) or not account_id.strip():
            raise ValueError("account_id must be a non-empty string")
        payload = self._request_json("POST", "/auth/accounts/enter", json={"accountId": account_id})
        self._client._current_user = None
        self._client.save_session()
        return payload

    def raw_auth_call(self, method: str, path: str, *, json: Any = None, **kwargs: Any) -> Any:
        """Escape hatch to any Better Auth route (``path`` without ``/api/auth``).

        Example: ``client.auth.raw_auth_call("POST", "/two-factor/verify-totp",
        json={"code": "123456"})``
        """
        return self._request_json(method.upper(), f"/auth/{path.lstrip('/')}", json=json, **kwargs)


class AsyncAuthService(AuthServiceMixin, ServiceBase):
    """Async twin of :class:`SyncAuthService` (used by :class:`AsyncHarkClient`)."""

    async def get_session(self) -> tuple[User, SessionInfo] | None:
        payload = await self._request_json("GET", "/auth/get-session")
        parsed = self._parse_session_payload(payload)
        if parsed:
            self._client._current_user = parsed[0]
        return parsed

    async def whoami(self) -> User:
        parsed = await self.get_session()
        if parsed is None:
            raise HarkError("No active Hark session. Sign in or import a session token (docs/AUTH.md).")
        return parsed[0]

    async def account_discovery(self, identifier: str) -> dict[str, Any]:
        return await self._request_json(
            "POST", "/auth/account-discovery", json=self._account_discovery_body(identifier)
        )

    async def request_email_otp(self, email: str, *, captcha_token: str | None = None) -> None:
        await self._request_json(
            "POST",
            "/auth/email-otp/send-verification-otp",
            json={"email": email, "type": "sign-in"},
            headers=self._captcha_headers(captcha_token),
            retries=0,
        )

    async def login_email_otp(self, email: str, otp: str) -> User:
        payload = await self._request_json("POST", "/auth/sign-in/email-otp", json={"email": email, "otp": otp})
        parsed = self._parse_session_payload(payload)
        if parsed is None:
            raise HarkError(f"Unexpected sign-in response: {payload!r}")
        self._client._current_user = parsed[0]
        return parsed[0]

    async def login_password(self, email: str, password: str, *, captcha_token: str | None = None) -> User:
        payload = await self._request_json(
            "POST",
            "/auth/sign-in/email",
            json={"email": email, "password": password},
            headers=self._captcha_headers(captcha_token),
        )
        parsed = self._parse_session_payload(payload)
        if parsed is None:
            raise CaptchaRequiredError("Password sign-in rejected; see login_password docs.", payload=payload)
        self._client._current_user = parsed[0]
        return parsed[0]

    async def request_phone_otp(self, phone_number: str, *, captcha_token: str | None = None) -> None:
        await self._request_json(
            "POST",
            "/auth/phone-number/send-otp",
            json={"phoneNumber": phone_number},
            headers=self._captcha_headers(captcha_token),
            retries=0,
        )

    async def login_phone(self, phone_number: str, code: str) -> User:
        payload = await self._request_json(
            "POST", "/auth/phone-number/verify", json={"phoneNumber": phone_number, "code": code}
        )
        parsed = self._parse_session_payload(payload)
        if parsed is None:
            raise HarkError(f"Unexpected phone verify response: {payload!r}")
        self._client._current_user = parsed[0]
        return parsed[0]

    async def social_sign_in_url(self, provider: str, callback_url: str = "https://app.hark.com/") -> str:
        payload = await self._request_json(
            "POST", "/auth/sign-in/social", json={"provider": provider, "callbackURL": callback_url}
        )
        url = payload.get("url") if isinstance(payload, Mapping) else None
        if not url:
            raise HarkError(f"No OAuth URL in response: {payload!r}")
        return url

    async def sso_sign_in_url(
        self,
        email: str,
        callback_url: str = "https://app.hark.com/",
        error_callback_url: str = "https://app.hark.com/login",
    ) -> str:
        payload = await self._request_json(
            "POST",
            "/auth/sign-in/sso",
            json={"email": email, "loginHint": email, "callbackURL": callback_url, "errorCallbackURL": error_callback_url},
        )
        url = payload.get("url") if isinstance(payload, Mapping) else None
        if not url:
            raise HarkError(f"No SSO URL in response: {payload!r}")
        return url

    async def sign_out(self) -> None:
        await self._request_json("POST", "/auth/sign-out", json={})
        self._client._current_user = None

    async def set_password(self, new_password: str) -> None:
        await self._request_json("POST", "/auth/set-password", json={"newPassword": new_password})

    async def two_factor_methods(self) -> Any:
        return await self._request_json("GET", "/auth/2fa/methods")

    async def list_auth_sessions(self) -> list[SessionInfo]:
        payload = await self._request_json("GET", "/auth/list-sessions")
        if isinstance(payload, list):
            return [SessionInfo.from_dict(s) for s in payload if isinstance(s, Mapping)]
        return []

    async def list_accounts(self) -> AccountSwitcher:
        """Async variant: list accounts available to the signed-in user."""
        payload = await self._request_json("GET", "/auth/accounts")
        if not isinstance(payload, Mapping):
            raise HarkError(f"Unexpected account-switcher response: {payload!r}")
        return AccountSwitcher.from_dict(payload)

    async def switch_account(self, account_id: str) -> Any:
        """Switch this async client to an account and persist the resulting session."""
        if not isinstance(account_id, str) or not account_id.strip():
            raise ValueError("account_id must be a non-empty string")
        payload = await self._request_json(
            "POST", "/auth/accounts/enter", json={"accountId": account_id}
        )
        self._client._current_user = None
        self._client.save_session()
        return payload

    async def raw_auth_call(self, method: str, path: str, *, json: Any = None, **kwargs: Any) -> Any:
        return await self._request_json(method.upper(), f"/auth/{path.lstrip('/')}", json=json, **kwargs)
