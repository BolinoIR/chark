"""Independent Python SDK for Hark Pro (https://hark.com).

A clean, typed, user-operated client for Hark Pro. It calls Hark's first-party
web-app endpoints at app.hark.com using Hark's normal sign-in/session
authentication; it does not bypass or replace that authentication. The account
holder initiates its operations, but this remains a Python SDK making
programmatic HTTP requests. It is independent and is not affiliated with or
endorsed by Hark, and the endpoints are not an official third-party developer
API. See the project documentation and Hark's current Terms of Service.

Quickstart::

    from hark import HarkClient

    # 1) Sign in with your emailed one-time code ...
    client = HarkClient()
    client.request_login_code("you@example.com")   # check your inbox
    client.login(email="you@example.com", otp="123456")

    # ... or import the session cookie from your browser (headless-friendly):
    # client = HarkClient(session_token="__Secure-hark.session_token value")

    me = client.get_current_user()
    main = client.chat.get_main_conversation()
    client.send_message("What's on my plate today?")

    for message in client.chat.iter_messages(main.id):
        print(message.created_at, message.role, message.content[:80])

    client.logout()

This package exposes:

* :class:`HarkClient` - synchronous client
* :class:`AsyncHarkClient` - asyncio client (same API, ``await``-able)
* :mod:`hark.models` - lenient dataclass models
* :mod:`hark.exceptions` - full exception hierarchy rooted at
  :class:`HarkError`
* :mod:`hark.realtime` - polling-based message/event monitoring

See ``README.md`` for usage, ``docs/AUTH.md`` for authentication details and
``docs/endpoints.md`` for the observed web API endpoint map.
"""

from .auth import LEGACY_SESSION_COOKIE_NAME, SESSION_COOKIE_NAME, AsyncAuthService, SyncAuthService
from .chat import AsyncChatService, SyncChatService
from .client import AsyncHarkClient, HarkClient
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
from .models import (
    AccountSwitcher,
    BillingSummary,
    ConnectionInventory,
    Connector,
    Conversation,
    ConversationStatus,
    Cursor,
    HarkAccount,
    HistoryPage,
    Message,
    PagePointer,
    SearchResults,
    SessionInfo,
    ToolCall,
    User,
)
from .settings import AsyncSettingsService, SyncSettingsService
from .utils import FileSessionStore, KeyringSessionStore, SessionStore, StoredSession, setup_logging

__version__ = "0.1.1"

__all__ = [
    "LEGACY_SESSION_COOKIE_NAME",
    "SESSION_COOKIE_NAME",
    "APIError",
    "AccountSwitcher",
    "AsyncAuthService",
    "AsyncChatService",
    "AsyncHarkClient",
    "AsyncSettingsService",
    "AuthenticationError",
    "BillingSummary",
    "CaptchaRequiredError",
    "ConnectionInventory",
    "Connector",
    "Conversation",
    "ConversationStatus",
    "Cursor",
    "FileSessionStore",
    "HarkAccount",
    "HarkClient",
    "HarkError",
    "HarkTimeoutError",
    "HistoryPage",
    "KeyringSessionStore",
    "Message",
    "NotFoundError",
    "PagePointer",
    "PermissionDeniedError",
    "RateLimitError",
    "SearchResults",
    "ServerError",
    "SessionExpiredError",
    "SessionInfo",
    "SessionStore",
    "StoredSession",
    "SyncAuthService",
    "SyncChatService",
    "SyncSettingsService",
    "ToolCall",
    "TransportError",
    "User",
    "ValidationError",
    "__version__",
    "setup_logging",
]
