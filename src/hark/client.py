"""The Hark Pro clients: :class:`HarkClient` (sync) and :class:`AsyncHarkClient`.

Transport pipeline (identical for both flavors)::

    request
      -> build URL: {base_url}/api{path}          (default base: app.hark.com)
      -> default headers: Origin/Referer (Better Auth origin check),
         User-Agent, Content-Type: application/json
      -> send via httpx (timeout, cookie jar)
      <- on 429: wait per Retry-After (or jittered backoff), retry
      <- on 502/503/504 or network error: jittered exponential backoff, retry
      <- on 401 (non-auth route): verify the session once, retry once,
         then raise SessionExpiredError
      <- other non-2xx: mapped to the exceptions hierarchy

Both clients are context managers, persist sessions to a
:class:`~hark.utils.SessionStore` (keyring when available), and log under
the ``hark`` logger namespace.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Mapping
from typing import Any

import httpx

from .auth import SESSION_COOKIE_NAME as SESSION_COOKIE_NAME_IMPORT
from .auth import AsyncAuthService, SyncAuthService
from .chat import AsyncChatService, SyncChatService
from .exceptions import (
    APIError,
    AuthenticationError,
    CaptchaRequiredError,
    HarkError,
    HarkTimeoutError,
    NotFoundError,
    PermissionDeniedError,
    RateLimitError,
    ServerError,
    SessionExpiredError,
    TransportError,
    ValidationError,
)
from .settings import AsyncSettingsService, SyncSettingsService
from .utils import (
    SessionStore,
    StoredSession,
    asleep_backoff,
    default_store,
    mask_secret,
    parse_retry_after,
    sleep_backoff,
)

log = logging.getLogger("hark.client")

DEFAULT_BASE_URL = "https://app.hark.com"
API_PREFIX = "/api"
DEFAULT_TIMEOUT = httpx.Timeout(30.0, connect=10.0)
DEFAULT_USER_AGENT = "hark-pro-sdk/0.1.0 (+https://github.com/BolinoIR/chark) unofficial"
RETRIABLE_STATUS = frozenset({429, 502, 503, 504})
MAX_RETRIES_DEFAULT = 3


class _ClientBase:
    """Configuration and state shared by the sync and async clients."""

    #: Set by the concrete client subclasses right after construction.
    #: Typed ``Any`` on purpose: the sync/async clients share this base and
    #: httpx's Client/AsyncClient request methods differ in return type.
    _http: Any
    auth: Any
    chat: Any
    settings: Any

    def __init__(
        self,
        *,
        base_url: str = DEFAULT_BASE_URL,
        session_token: str | None = None,
        cookie_header: str | None = None,
        timeout: httpx.Timeout | float = DEFAULT_TIMEOUT,
        max_retries: int = MAX_RETRIES_DEFAULT,
        backoff_base: float = 0.5,
        backoff_cap: float = 30.0,
        region: str | None = None,
        user_agent: str = DEFAULT_USER_AGENT,
        headers: Mapping[str, str] | None = None,
        store: SessionStore | None = None,
        session_name: str | None = None,
        auto_load_session: bool = True,
        transport: Any | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_retries = max(0, int(max_retries))
        self.backoff_base = backoff_base
        self.backoff_cap = backoff_cap
        #: Hark region override (e.g. ``"us"``).  Observed on the wire as the
        #: ``hark_region`` query param on auth routes and the
        #: ``x-hark-served-region`` response header.
        self.region = region
        #: Region the server last reported serving us from.
        self.served_region: str | None = None
        self._current_user: Any = None
        self._reauth_attempted = False
        if store is not None and session_name is not None:
            raise ValueError("Pass either store or session_name, not both")
        self.session_name = session_name if session_name is not None else "default"
        self.store: SessionStore | None = (
            store if store is not None else default_store(session_name=self.session_name)
        )
        self._default_headers = {
            "User-Agent": user_agent,
            "Origin": self.base_url,
            "Referer": self.base_url + "/",
            **(dict(headers) if headers else {}),
        }
        self._http_kwargs: dict[str, Any] = {
            "base_url": self.base_url,
            "timeout": timeout,
            "headers": self._default_headers,
            "follow_redirects": True,
        }
        if transport is not None:
            self._http_kwargs["transport"] = transport
        self._pending_session_token = session_token
        self._pending_cookie_header = cookie_header
        self._auto_load_session = auto_load_session

    def _finish_init(self) -> None:
        """Apply session bootstrap after the subclass has created ``_http``."""
        from .auth import SESSION_COOKIE_NAME

        if self._pending_session_token:
            self._http.cookies.set(
                SESSION_COOKIE_NAME, self._pending_session_token, domain=".hark.com"
            )
            log.info(
                "session token supplied via constructor (%s)",
                mask_secret(self._pending_session_token),
            )
        if self._pending_cookie_header:
            for part in self._pending_cookie_header.split(";"):
                if "=" not in part:
                    continue
                name, _, value = part.strip().partition("=")
                if name:
                    self._http.cookies.set(name, value, domain=".hark.com")
            log.info("imported cookie header (%d cookies)", len(self._pending_cookie_header.split(";")))
        if self._auto_load_session and not self._pending_session_token and not self._pending_cookie_header:
            loaded = self._load_from_store()
            if loaded:
                log.info("restored saved session for %s", loaded.account or "<unknown account>")

    # ------------------------------------------------------------------
    # URL / header construction
    # ------------------------------------------------------------------
    def _build_headers(self, headers: Mapping[str, str] | None) -> dict[str, str]:
        out = dict(self._default_headers)
        if headers:
            out.update({k: v for k, v in headers.items() if v is not None})
        return out

    def _url(self, path: str) -> str:
        if not path.startswith("/"):
            path = "/" + path
        return f"{self.base_url}{API_PREFIX}{path}"

    def _apply_region(self, path: str, params: dict[str, Any] | None) -> dict[str, Any]:
        params = dict(params or {})
        if self.region and path.startswith("/auth/") and "hark_region" not in params:
            params["hark_region"] = self.region
        return params

    def _record_region(self, response: httpx.Response) -> None:
        served = response.headers.get("x-hark-served-region") or response.headers.get("x-hark-region")
        if served and served != self.served_region:
            if self.served_region is not None:
                log.info("hark region changed: %s -> %s", self.served_region, served)
            self.served_region = served

    # ------------------------------------------------------------------
    # Error mapping
    # ------------------------------------------------------------------
    @staticmethod
    def _error_payload(response: httpx.Response) -> dict[str, Any]:
        try:
            data = response.json()
            return data if isinstance(data, dict) else {"message": str(data)}
        except Exception:
            return {"message": response.text[:500]}

    def _raise_for_status(self, response: httpx.Response) -> None:
        if response.is_success:
            return
        payload = self._error_payload(response)
        status = response.status_code
        code = payload.get("code")
        message = payload.get("message") or payload.get("error") or f"HTTP {status}"
        request_id = response.headers.get("x-request-id")
        kwargs: dict[str, Any] = {
            "status": status,
            "code": code,
            "request_id": request_id,
            "payload": payload,
        }
        if status == 400 and (code == "VALIDATION_ERROR" or "Invalid input" in str(message)):
            raise ValidationError(str(message), **kwargs)
        if status == 401:
            raise AuthenticationError(str(message), **kwargs)
        if status == 403 and code == "CAPTCHA_REQUIRED":
            raise CaptchaRequiredError(str(message), **kwargs)
        if status == 403:
            raise PermissionDeniedError(str(message), **kwargs)
        if status == 404:
            raise NotFoundError(str(message), **kwargs)
        if status == 429:
            raise RateLimitError(
                str(message),
                retry_after=parse_retry_after(response.headers.get("retry-after")),
                **kwargs,
            )
        if 500 <= status < 600:
            raise ServerError(str(message), **kwargs)
        raise APIError(str(message), **kwargs)

    def _should_retry(self, method: str, status: int | None, exc: Exception | None) -> bool:
        if status is not None:
            if status == 429:
                return True
            return status in (502, 503, 504) and method in ("GET", "PUT", "DELETE", "HEAD")
        if isinstance(exc, (httpx.TimeoutException, httpx.TransportError)):
            return method in ("GET", "HEAD")
        return False

    # ------------------------------------------------------------------
    # Session persistence
    # ------------------------------------------------------------------
    def _load_from_store(self) -> StoredSession | None:
        if self.store is None:
            return None
        stored = self.store.load()
        if stored is None:
            return None
        for name, value in stored.cookies.items():
            self._http.cookies.set(name, value, domain=".hark.com")
        if stored.region and not self.region:
            self.region = stored.region
        return stored

    def _raise_session_expired(self, response: httpx.Response) -> None:
        payload = self._error_payload(response)
        raise SessionExpiredError(
            payload.get("message") or "Session is no longer valid. Re-import a session token or log in again.",
            status=401,
            code=payload.get("code"),
            request_id=response.headers.get("x-request-id"),
            payload=payload,
        )

    def save_session(self) -> StoredSession:
        """Persist the current cookie jar (keyring or file)."""
        stored = self.auth.export_session()
        if self.store is not None:
            self.store.save(stored)
        return stored

    def import_session_token(self, token: str, cookie_name: str = SESSION_COOKIE_NAME_IMPORT) -> None:
        """Adopt a session cookie copied from your logged-in browser.

        See :meth:`hark.auth.SyncAuthService.import_session_token`.
        """
        self.auth.import_session_token(token, cookie_name)

    def import_cookie_header(self, header: str) -> None:
        """Adopt a raw ``Cookie:`` header string (all cookies are kept)."""
        self.auth.import_cookie_header(header)

    def export_session(self) -> StoredSession:
        """Snapshot the current cookie jar."""
        return self.auth.export_session()

    def load_session(self) -> bool:
        """Reload a persisted session.  Returns True when one was found."""
        return self._load_from_store() is not None

    def clear_session(self) -> None:
        """Forget the persisted session and drop cookies from this client."""
        if self.store is not None:
            self.store.clear()
        self._http.cookies.clear()
        self._current_user = None
        log.info("session cleared")

    def _auth_path(self, path: str) -> bool:
        return path.startswith("/auth/")


class HarkClient(_ClientBase):
    """Synchronous Hark Pro client.

    Example::

        from hark import HarkClient

        client = HarkClient(session_token="...")   # or session import later
        me = client.whoami()
        client.send_message("Summarize my day")
    """

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._http = httpx.Client(**self._http_kwargs)
        self._finish_init()
        #: Auth operations (see :mod:`hark.auth`).
        self.auth = SyncAuthService(self)
        #: Chat operations (see :mod:`hark.chat`).
        self.chat = SyncChatService(self)
        #: Settings operations (see :mod:`hark.settings`).
        self.settings = SyncSettingsService(self)

    # ------------------------------------------------------------------
    # Convenience facade (spec: login() / logout() / get current user)
    # ------------------------------------------------------------------
    def login(
        self,
        email: str | None = None,
        otp: str | None = None,
        *,
        password: str | None = None,
        phone: str | None = None,
        code: str | None = None,
        captcha_token: str | None = None,
    ) -> Any:
        """Log in with any supported credential combination.

        * ``login(email, otp)`` - emailed one-time code
          (call :meth:`request_login_code` first, or let this method do it
          when ``otp`` is ``None``).
        * ``login(email, password=...)`` - email + password.
        * ``login(phone, code)`` - SMS/iMessage code
          (:meth:`request_login_code` with ``phone=`` first).

        Returns the signed-in :class:`~hark.models.User` and persists the
        session.
        """
        if phone:
            if not code:
                self.auth.request_phone_otp(phone, captcha_token=captcha_token)
                raise HarkError(
                    "A sign-in code was texted to you. Call login(phone=..., code=...) with it."
                )
            user = self.auth.login_phone(phone, code)
        elif email:
            if password:
                user = self.auth.login_password(email, password, captcha_token=captcha_token)
            elif otp:
                user = self.auth.login_email_otp(email, otp)
            else:
                self.auth.request_email_otp(email, captcha_token=captcha_token)
                raise HarkError(
                    "A sign-in code was emailed to you. Call login(email=..., otp=...) with it."
                )
        else:
            raise ValueError("Provide email=... or phone=...")
        self.save_session()
        return user

    def request_login_code(
        self, email: str | None = None, *, phone: str | None = None, captcha_token: str | None = None
    ) -> None:
        """Trigger a sign-in code by email or phone."""
        if phone:
            self.auth.request_phone_otp(phone, captcha_token=captcha_token)
        elif email:
            self.auth.request_email_otp(email, captcha_token=captcha_token)
        else:
            raise ValueError("Provide email=... or phone=...")

    def logout(self) -> None:
        """Sign out on the server, clear local cookies and persisted session."""
        try:
            self.auth.sign_out()
        except HarkError as exc:
            log.warning("sign-out call failed (%s); clearing local session anyway", exc)
        self.clear_session()

    def get_current_user(self) -> Any:
        """The signed-in user (spec: *get current user / profile*)."""
        return self.auth.whoami()

    def get_profile(self) -> Any:
        return self.settings.get_profile()

    # ------------------------------------------------------------------
    # Chat convenience delegates (full API on ``client.chat``)
    # ------------------------------------------------------------------
    def list_conversations(self) -> list[Any]:
        return self.chat.list_conversations()

    def get_main_conversation(self) -> Any:
        return self.chat.get_main_conversation()

    def get_history(self, conversation_id: str, **kw: Any) -> Any:
        return self.chat.get_history(conversation_id, **kw)

    def iter_messages(self, conversation_id: str, **kw: Any) -> Any:
        return self.chat.iter_messages(conversation_id, **kw)

    def send_message(self, message: str, **kw: Any) -> dict[str, Any]:
        """Send a chat message (see :meth:`hark.chat.SyncChatService.send_message`)."""
        return self.chat.send_message(message, **kw)

    def search_messages(self, query: str) -> Any:
        return self.chat.search_messages(query)

    # ------------------------------------------------------------------
    # Generic request API (escape hatch for future endpoints)
    # ------------------------------------------------------------------
    def get(self, path: str, *, params: Mapping[str, Any] | None = None, **kw: Any) -> Any:
        """``GET {base}/api{path}`` and return parsed JSON."""
        return self._request_json("GET", path, params=dict(params or {}), **kw)

    def post(self, path: str, *, json: Any = None, **kw: Any) -> Any:
        return self._request_json("POST", path, json=json, **kw)

    def put(self, path: str, *, json: Any = None, **kw: Any) -> Any:
        return self._request_json("PUT", path, json=json, **kw)

    def delete(self, path: str, **kw: Any) -> Any:
        return self._request_json("DELETE", path, **kw)

    # ------------------------------------------------------------------
    # Transport
    # ------------------------------------------------------------------
    def _request_json(
        self,
        method: str,
        path: str,
        *,
        json: Any = None,
        params: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
        retries: int | None = None,
        _reauth: bool = True,
    ) -> Any:
        response = self._request_raw(
            method, path, json=json, params=params, headers=headers, retries=retries, _reauth=_reauth
        )
        if response.status_code == 204 or not response.content:
            return None
        return response.json()

    def _request_bytes(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
        retries: int | None = None,
    ) -> bytes:
        response = self._request_raw(method, path, params=params, headers=headers, retries=retries)
        return response.content

    def _request_raw(
        self,
        method: str,
        path: str,
        *,
        json: Any = None,
        params: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
        retries: int | None = None,
        _reauth: bool = True,
    ) -> httpx.Response:
        max_attempts = (self.max_retries + 1) if retries is None else (retries + 1)
        url = self._url(path)
        method = method.upper()
        merged_headers = self._build_headers(headers)
        if json is not None:
            merged_headers.setdefault("Content-Type", "application/json")
        query = self._apply_region(path, dict(params or {}))

        attempt = 0
        while True:
            attempt += 1
            try:
                response = self._http.request(
                    method, url, json=json, params=query or None, headers=merged_headers
                )
            except httpx.TimeoutException as exc:
                if attempt < max_attempts and self._should_retry(method, None, exc):
                    slept = sleep_backoff(attempt, base=self.backoff_base, cap=self.backoff_cap)
                    log.warning("timeout on %s %s (attempt %d), retrying in %.1fs", method, path, attempt, slept)
                    continue
                raise HarkTimeoutError(f"Request timed out: {method} {path}") from exc
            except httpx.TransportError as exc:
                if attempt < max_attempts and self._should_retry(method, None, exc):
                    slept = sleep_backoff(attempt, base=self.backoff_base, cap=self.backoff_cap)
                    log.warning("transport error on %s %s (%s), retrying in %.1fs", method, path, exc, slept)
                    continue
                raise TransportError(f"Network failure: {method} {path}: {exc}") from exc

            self._record_region(response)
            log.debug("%s %s -> %d", method, path, response.status_code)

            if response.status_code == 401 and _reauth and not self._auth_path(path):
                handled = self._try_reauth()
                if handled:
                    return self._request_raw(
                        method, path, json=json, params=params, headers=headers,
                        retries=retries, _reauth=False,
                    )
                self._raise_session_expired(response)

            if response.is_success:
                return response

            retriable = self._should_retry(method, response.status_code, None)
            if attempt < max_attempts and retriable:
                if response.status_code == 429:
                    wait = parse_retry_after(response.headers.get("retry-after"))
                    if wait is not None:
                        time.sleep(wait)
                        log.warning("rate limited on %s %s; waited %.1fs (Retry-After)", method, path, wait)
                        continue
                slept = sleep_backoff(attempt, base=self.backoff_base, cap=self.backoff_cap)
                log.warning(
                    "%d on %s %s (attempt %d/%d), retrying in %.1fs",
                    response.status_code, method, path, attempt, max_attempts, slept,
                )
                continue
            self._raise_for_status(response)

    def _try_reauth(self) -> bool:
        """Verify the session once after a 401; returns True to retry."""
        if self._reauth_attempted:
            return False
        self._reauth_attempted = True
        try:
            payload = self._request_json("GET", "/auth/get-session", _reauth=False)
            if payload and isinstance(payload, dict) and payload.get("session"):
                log.info("session still valid after 401; retrying request once")
                return True
        except HarkError:
            pass
        # A persisted store may hold a fresher token (another device logged in
        # again).  Try reloading it once.
        if self.store is not None:
            before = dict(self._http.cookies)
            stored = self.store.load()
            if stored and stored.cookies != before:
                for name, value in stored.cookies.items():
                    self._http.cookies.set(name, value, domain=".hark.com")
                log.info("reloaded persisted session after 401")
                return True
        return False

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def __enter__(self) -> HarkClient:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def close(self) -> None:
        """Close the underlying HTTP connection pool."""
        self._http.close()


class AsyncHarkClient(_ClientBase):
    """Asynchronous Hark Pro client (mirrors :class:`HarkClient`)."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._http = httpx.AsyncClient(**self._http_kwargs)
        self._finish_init()
        self.auth = AsyncAuthService(self)
        self.chat = AsyncChatService(self)
        self.settings = AsyncSettingsService(self)

    # ------------------------------------------------------------------
    # Convenience facade
    # ------------------------------------------------------------------
    async def login(
        self,
        email: str | None = None,
        otp: str | None = None,
        *,
        password: str | None = None,
        phone: str | None = None,
        code: str | None = None,
        captcha_token: str | None = None,
    ) -> Any:
        if phone:
            if not code:
                await self.auth.request_phone_otp(phone, captcha_token=captcha_token)
                raise HarkError("A sign-in code was texted. Call login(phone=..., code=...) with it.")
            user = await self.auth.login_phone(phone, code)
        elif email:
            if password:
                user = await self.auth.login_password(email, password, captcha_token=captcha_token)
            elif otp:
                user = await self.auth.login_email_otp(email, otp)
            else:
                await self.auth.request_email_otp(email, captcha_token=captcha_token)
                raise HarkError("A sign-in code was emailed. Call login(email=..., otp=...) with it.")
        else:
            raise ValueError("Provide email=... or phone=...")
        self.save_session()
        return user

    async def request_login_code(
        self, email: str | None = None, *, phone: str | None = None, captcha_token: str | None = None
    ) -> None:
        if phone:
            await self.auth.request_phone_otp(phone, captcha_token=captcha_token)
        elif email:
            await self.auth.request_email_otp(email, captcha_token=captcha_token)
        else:
            raise ValueError("Provide email=... or phone=...")

    async def logout(self) -> None:
        try:
            await self.auth.sign_out()
        except HarkError as exc:
            log.warning("sign-out failed (%s); clearing local session anyway", exc)
        self.clear_session()

    async def get_current_user(self) -> Any:
        return await self.auth.whoami()

    async def get_profile(self) -> Any:
        return await self.settings.get_profile()

    # ------------------------------------------------------------------
    # Chat convenience delegates (full API on ``client.chat``)
    # ------------------------------------------------------------------
    async def list_conversations(self) -> list[Any]:
        return await self.chat.list_conversations()

    async def get_main_conversation(self) -> Any:
        return await self.chat.get_main_conversation()

    async def get_history(self, conversation_id: str, **kw: Any) -> Any:
        return await self.chat.get_history(conversation_id, **kw)

    async def send_message(self, message: str, **kw: Any) -> dict[str, Any]:
        return await self.chat.send_message(message, **kw)

    async def search_messages(self, query: str) -> Any:
        return await self.chat.search_messages(query)

    # ------------------------------------------------------------------
    # Generic request API
    # ------------------------------------------------------------------
    async def get(self, path: str, *, params: Mapping[str, Any] | None = None, **kw: Any) -> Any:
        return await self._request_json("GET", path, params=dict(params or {}), **kw)

    async def post(self, path: str, *, json: Any = None, **kw: Any) -> Any:
        return await self._request_json("POST", path, json=json, **kw)

    async def put(self, path: str, *, json: Any = None, **kw: Any) -> Any:
        return await self._request_json("PUT", path, json=json, **kw)

    async def delete(self, path: str, **kw: Any) -> Any:
        return await self._request_json("DELETE", path, **kw)

    # ------------------------------------------------------------------
    # Transport
    # ------------------------------------------------------------------
    async def _request_json(
        self,
        method: str,
        path: str,
        *,
        json: Any = None,
        params: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
        retries: int | None = None,
        _reauth: bool = True,
    ) -> Any:
        response = await self._request_raw(
            method, path, json=json, params=params, headers=headers, retries=retries, _reauth=_reauth
        )
        if response.status_code == 204 or not response.content:
            return None
        return response.json()

    async def _request_bytes(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
        retries: int | None = None,
    ) -> bytes:
        response = await self._request_raw(method, path, params=params, headers=headers, retries=retries)
        return response.content

    async def _request_raw(
        self,
        method: str,
        path: str,
        *,
        json: Any = None,
        params: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
        retries: int | None = None,
        _reauth: bool = True,
    ) -> httpx.Response:
        max_attempts = (self.max_retries + 1) if retries is None else (retries + 1)
        url = self._url(path)
        method = method.upper()
        merged_headers = self._build_headers(headers)
        if json is not None:
            merged_headers.setdefault("Content-Type", "application/json")
        query = self._apply_region(path, dict(params or {}))

        attempt = 0
        while True:
            attempt += 1
            try:
                response = await self._http.request(
                    method, url, json=json, params=query or None, headers=merged_headers
                )
            except httpx.TimeoutException as exc:
                if attempt < max_attempts and self._should_retry(method, None, exc):
                    slept = await asleep_backoff(attempt, base=self.backoff_base, cap=self.backoff_cap)
                    log.warning("timeout on %s %s (attempt %d), retrying in %.1fs", method, path, attempt, slept)
                    continue
                raise HarkTimeoutError(f"Request timed out: {method} {path}") from exc
            except httpx.TransportError as exc:
                if attempt < max_attempts and self._should_retry(method, None, exc):
                    slept = await asleep_backoff(attempt, base=self.backoff_base, cap=self.backoff_cap)
                    log.warning("transport error on %s %s (%s), retrying in %.1fs", method, path, exc, slept)
                    continue
                raise TransportError(f"Network failure: {method} {path}: {exc}") from exc

            self._record_region(response)
            log.debug("%s %s -> %d", method, path, response.status_code)

            if response.status_code == 401 and _reauth and not self._auth_path(path):
                handled = await self._try_reauth()
                if handled:
                    return await self._request_raw(
                        method, path, json=json, params=params, headers=headers,
                        retries=retries, _reauth=False,
                    )
                self._raise_session_expired(response)

            if response.is_success:
                return response

            retriable = self._should_retry(method, response.status_code, None)
            if attempt < max_attempts and retriable:
                if response.status_code == 429:
                    wait = parse_retry_after(response.headers.get("retry-after"))
                    if wait is not None:
                        import asyncio

                        await asyncio.sleep(wait)
                        log.warning("rate limited on %s %s; waited %.1fs (Retry-After)", method, path, wait)
                        continue
                slept = await asleep_backoff(attempt, base=self.backoff_base, cap=self.backoff_cap)
                log.warning(
                    "%d on %s %s (attempt %d/%d), retrying in %.1fs",
                    response.status_code, method, path, attempt, max_attempts, slept,
                )
                continue
            self._raise_for_status(response)

    async def _try_reauth(self) -> bool:
        if self._reauth_attempted:
            return False
        self._reauth_attempted = True
        try:
            payload = await self._request_json("GET", "/auth/get-session", _reauth=False)
            if payload and isinstance(payload, dict) and payload.get("session"):
                log.info("session still valid after 401; retrying request once")
                return True
        except HarkError:
            pass
        if self.store is not None:
            before = dict(self._http.cookies)
            stored = self.store.load()
            if stored and stored.cookies != before:
                for name, value in stored.cookies.items():
                    self._http.cookies.set(name, value, domain=".hark.com")
                log.info("reloaded persisted session after 401")
                return True
        return False

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    async def __aenter__(self) -> AsyncHarkClient:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.close()

    async def close(self) -> None:
        await self._http.aclose()
