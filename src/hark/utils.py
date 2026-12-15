"""Utility helpers: backoff, Retry-After parsing, session persistence stores.

The session stores persist an httpx cookie jar (as a plain dict) either to a
JSON file with owner-only permissions (0600) or to the operating system
keyring (via the optional ``keyring`` package).  Only the user's own
session cookie is stored - never credentials.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import random
import re
import sys
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from .exceptions import HarkError

log = logging.getLogger("hark")

DEFAULT_SESSION_FILE = Path.home() / ".hark" / "session.json"
KEYRING_SERVICE = "hark-pro-sdk"
_SESSION_NAME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def generate_idempotency_key() -> str:
    """A random idempotency key, mirroring the web client's ``idempotencyKey``."""
    return uuid.uuid4().hex


def local_timezone() -> str:
    """IANA timezone name for this machine (the web client sends the same)."""
    if time.tzname and time.tzname[0] not in ("UTC", "GMT"):
        # Prefer the offset-accurate zoneinfo name when possible.
        import zoneinfo

        try:
            for candidate in (
                os.environ.get("TZ", ""),
                "/etc/localtime",
            ):
                if not candidate:
                    continue
                real = os.path.realpath(candidate)
                if "/zoneinfo/" in real:
                    return real.split("/zoneinfo/")[-1]
            return str(zoneinfo.ZoneInfo("UTC"))
        except Exception:  # pragma: no cover - defensive
            pass
    return "UTC"


def mask_secret(value: str | None, keep: int = 6) -> str | None:
    """Mask a secret for logging, keeping only a short prefix."""
    if not value:
        return None
    if len(value) <= keep:
        return "*" * len(value)
    return value[:keep] + "..." + str(len(value)) + "chars"


def parse_retry_after(value: str | None, now: float | None = None) -> float | None:
    """Parse a ``Retry-After`` header (seconds or HTTP-date)."""
    if not value:
        return None
    now = now if now is not None else time.time()
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        from email.utils import parsedate_to_datetime

        target = parsedate_to_datetime(value).timestamp()
        return max(0.0, target - now)
    except Exception:
        return None


def sleep_backoff(
    attempt: int,
    *,
    base: float = 0.5,
    cap: float = 30.0,
    multiplier: float = 2.0,
    jitter: float = 0.25,
) -> float:
    """Compute (and sleep for) an exponential backoff with jitter.

    Returns the seconds slept.  ``attempt`` starts at 1 for the first retry.
    """
    delay = min(cap, base * (multiplier ** max(0, attempt - 1)))
    delay *= 1.0 + random.uniform(-jitter, jitter)
    delay = max(0.0, delay)
    time.sleep(delay)
    return delay


async def asleep_backoff(
    attempt: int,
    *,
    base: float = 0.5,
    cap: float = 30.0,
    multiplier: float = 2.0,
    jitter: float = 0.25,
) -> float:
    """Async twin of :func:`sleep_backoff`."""
    import asyncio

    delay = min(cap, base * (multiplier ** max(0, attempt - 1)))
    delay *= 1.0 + random.uniform(-jitter, jitter)
    delay = max(0.0, delay)
    await asyncio.sleep(delay)
    return delay


def setup_logging(level: int | str = logging.INFO) -> None:
    """Configure the ``hark`` logger for readable console output.

    The SDK never logs secrets: tokens are masked via :func:`mask_secret`.
    """
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(asctime)s %(name)s %(levelname)s %(message)s"))
    logger = logging.getLogger("hark")
    logger.setLevel(level)
    if not logger.handlers:
        logger.addHandler(handler)
    logger.propagate = False


# ---------------------------------------------------------------------------
# Session persistence
# ---------------------------------------------------------------------------

@dataclass
class StoredSession:
    """A persisted session: the cookie jar plus a little metadata."""

    cookies: dict[str, str]
    saved_at: float
    account: str | None = None
    region: str | None = None

    def to_json(self) -> str:
        return json.dumps(
            {"cookies": self.cookies, "saved_at": self.saved_at, "account": self.account, "region": self.region},
            indent=2,
            sort_keys=True,
        )

    @classmethod
    def from_mapping(cls, data: dict[str, Any]) -> StoredSession:
        cookies = data.get("cookies")
        if not isinstance(cookies, dict):
            raise HarkError("Stored session is malformed: no cookie dict found.")
        return cls(
            cookies={str(k): str(v) for k, v in cookies.items()},
            saved_at=float(data.get("saved_at", 0.0)),
            account=data.get("account"),
            region=data.get("region"),
        )


class SessionStore(Protocol):
    """Where the session cookie jar is persisted between runs."""

    def save(self, session: StoredSession) -> None: ...

    def load(self) -> StoredSession | None: ...

    def clear(self) -> None: ...


class FileSessionStore:
    """Persist the cookie jar to a JSON file with 0600 permissions."""

    def __init__(self, path: str | Path = DEFAULT_SESSION_FILE) -> None:
        self.path = Path(path)

    def save(self, session: StoredSession) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write(session.to_json())
        log.debug("session saved to %s", self.path)

    def load(self) -> StoredSession | None:
        if not self.path.exists():
            return None
        try:
            data = json.loads(self.path.read_text())
            return StoredSession.from_mapping(data)
        except (OSError, ValueError, HarkError) as exc:
            log.warning("could not load session from %s: %s", self.path, exc)
            return None

    def clear(self) -> None:
        try:
            self.path.unlink(missing_ok=True)
            log.debug("session file removed: %s", self.path)
        except OSError as exc:  # pragma: no cover - defensive
            log.warning("could not remove session file: %s", exc)


class KeyringSessionStore:
    """Persist the cookie jar in the OS keyring (recommended on desktops).

    Falls back to :class:`FileSessionStore` automatically when no keyring
    backend is available (headless servers, some containers).
    """

    def __init__(self, account: str = "default", fallback_path: str | Path | None = None) -> None:
        self.account = account
        if fallback_path is None:
            fallback_path = _session_file_for_account(account)
        self._fallback = FileSessionStore(fallback_path)
        try:
            import keyring  # noqa: F401

            self._keyring_ok = True
        except Exception:
            log.warning("keyring package unavailable; falling back to file store at %s", fallback_path)
            self._keyring_ok = False

    def save(self, session: StoredSession) -> None:
        if not self._keyring_ok:
            self._fallback.save(session)
            return
        import keyring

        keyring.set_password(KEYRING_SERVICE, self.account, session.to_json())
        log.debug("session saved to keyring (%s/%s)", KEYRING_SERVICE, self.account)

    def load(self) -> StoredSession | None:
        if not self._keyring_ok:
            return self._fallback.load()
        import keyring

        try:
            raw = keyring.get_password(KEYRING_SERVICE, self.account)
        except Exception as exc:
            log.warning("keyring read failed (%s); trying file store", exc)
            return self._fallback.load()
        if not raw:
            return None
        try:
            return StoredSession.from_mapping(json.loads(raw))
        except (ValueError, HarkError) as exc:
            log.warning("keyring session malformed: %s", exc)
            return None

    def clear(self) -> None:
        if self._keyring_ok:
            try:
                import keyring

                keyring.delete_password(KEYRING_SERVICE, self.account)
            except Exception:
                pass
        self._fallback.clear()


def _session_file_for_name(session_name: str) -> Path:
    """Return a distinct, safe fallback file for a named session profile."""
    if not _SESSION_NAME_PATTERN.fullmatch(session_name):
        raise ValueError(
            "session_name must start with an alphanumeric character and contain only "
            "letters, numbers, '.', '_' or '-' (max 64 characters)"
        )
    return _session_file_for_account(session_name)


def _session_file_for_account(account: str) -> Path:
    """Map any keyring account name to a path-safe distinct fallback file."""
    if account == "default":
        return DEFAULT_SESSION_FILE
    label = re.sub(r"[^A-Za-z0-9._-]+", "_", account).strip("._-") or "account"
    digest = hashlib.sha256(account.encode("utf-8")).hexdigest()[:10]
    return DEFAULT_SESSION_FILE.parent / "sessions" / f"{label[:32]}-{digest}.session.json"


def default_store(prefer_keyring: bool = True, *, session_name: str = "default") -> SessionStore:
    """Pick an isolated session store for a profile, using keyring when available."""
    fallback_path = _session_file_for_name(session_name)
    if prefer_keyring:
        try:
            store = KeyringSessionStore(account=session_name, fallback_path=fallback_path)
            if store._keyring_ok:
                return store
        except Exception:  # pragma: no cover - defensive
            pass
    return FileSessionStore(fallback_path)


class ServiceBase:
    """Base class for API services (auth/chat/settings).

    Services are constructed with a reference to their owning client and
    delegate all transport work (retries, error mapping, cookies, logging)
    back to it, so each service stays a thin, focused endpoint mapper.
    """

    def __init__(self, client: Any) -> None:
        self._client = client

    @property
    def _http(self) -> Any:
        """The client's httpx.Client / AsyncClient (cookie jar included)."""
        return self._client._http

    def _request_json(self, *args: Any, **kwargs: Any) -> Any:
        return self._client._request_json(*args, **kwargs)

    def _request_bytes(self, *args: Any, **kwargs: Any) -> Any:
        return self._client._request_bytes(*args, **kwargs)
