"""Dataclass models for Hark Pro API objects.

Design notes
------------
* **Zero third-party dependencies** - plain :mod:`dataclasses`.
* **Lenient parsing**: Hark's web API is undocumented and evolves with the web client.
  ``from_dict`` picks the fields it knows and never fails on unknown ones.
  The untouched source document is always available on ``.raw`` so callers
  can reach new fields without waiting for an SDK update.
* Field names are converted from ``camelCase`` (wire format, e.g.
  ``dispatchId``) to ``snake_case`` attributes.

Everything documented in ``docs/endpoints.md`` as "verified" was observed in
the official web client's JavaScript; response *shapes* below are best-effort
and completed lazily from ``raw``.
"""

from __future__ import annotations

import dataclasses
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from datetime import timezone as dt_timezone
from typing import Any, TypeVar

if sys.version_info >= (3, 11):
    from typing import Self
else:  # Python 3.10
    from typing_extensions import Self

__all__ = [
    "AccountSwitcher",
    "BillingSummary",
    "ConnectionInventory",
    "Connector",
    "Conversation",
    "ConversationStatus",
    "Cursor",
    "HarkAccount",
    "HarkModel",
    "HistoryPage",
    "Message",
    "PagePointer",
    "SearchResults",
    "SessionInfo",
    "ToolCall",
    "User",
]


def _camelize(name: str) -> str:
    head, *rest = name.split("_")
    return head + "".join(part.title() for part in rest)


def _parse_ts(value: Any) -> datetime | None:
    """Parse epoch-seconds/millis or ISO-8601 timestamps."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        # Epoch milliseconds vs seconds heuristic.
        seconds = value / 1000.0 if value > 1e11 else float(value)
        try:
            return datetime.fromtimestamp(seconds, tz=dt_timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    return None


class HarkModel:
    """Base class implementing lenient ``from_dict`` parsing."""

    _datetime_fields_: tuple[str, ...] = ()

    _M = TypeVar("_M", bound="HarkModel")

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        if not isinstance(data, Mapping):
            raise TypeError(f"{cls.__name__}.from_dict expects a mapping, got {type(data).__name__}")
        kwargs: dict[str, Any] = {"raw": dict(data)}
        for f in dataclasses.fields(cls):  # type: ignore[arg-type]
            if f.name == "raw" or not f.init:
                continue
            wire_name = _camelize(f.name)
            value = data.get(wire_name, data.get(f.name))
            if f.name in cls._datetime_fields_:
                value = _parse_ts(value)
            kwargs[f.name] = value
        return cls(**kwargs)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for f in dataclasses.fields(self):  # type: ignore[arg-type]
            value = getattr(self, f.name)
            if isinstance(value, HarkModel):
                value = value.to_dict()
            elif isinstance(value, list):
                value = [v.to_dict() if isinstance(v, HarkModel) else v for v in value]
            elif isinstance(value, datetime):
                value = value.isoformat()
            if f.name != "raw":
                out[f.name] = value
        return out

    def __str__(self) -> str:  # pragma: no cover - convenience
        title = getattr(self, "title", None) or getattr(self, "id", None) or ""
        return f"{self.__class__.__name__}({title})"


@dataclass
class User(HarkModel):
    """The signed-in Hark account (Better Auth ``user`` object)."""

    id: str | None = None
    name: str | None = None
    email: str | None = None
    email_verified: bool | None = None
    image: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    raw: dict[str, Any] = field(default_factory=dict)

    _datetime_fields_ = ("created_at", "updated_at")


@dataclass
class SessionInfo(HarkModel):
    """A Hark session (one signed-in device/browser)."""

    id: str | None = None
    user_id: str | None = None
    expires_at: datetime | None = None
    created_at: datetime | None = None
    ip_address: str | None = None
    user_agent: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)

    _datetime_fields_ = ("expires_at", "created_at")


@dataclass
class HarkAccount(HarkModel):
    """An account available in Hark's authenticated account switcher."""

    id: str | None = None
    organization: Any = None
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass
class AccountSwitcher(HarkModel):
    """Current account-switcher state from Better Auth's ``/accounts`` route."""

    accounts: list[HarkAccount] = field(default_factory=list)
    active_account_id: str | None = None
    last_account_id: str | None = None
    signed_in_account_id: str | None = None
    behind_sign_in: bool | None = None
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> AccountSwitcher:
        switcher = super().from_dict(data)
        accounts = data.get("accounts")
        switcher.accounts = (
            [HarkAccount.from_dict(account) for account in accounts if isinstance(account, Mapping)]
            if isinstance(accounts, list)
            else []
        )
        return switcher


@dataclass
class Conversation(HarkModel):
    """A chat thread.

    The web app distinguishes the single *main* thread from *Projects*
    (topical threads).  Both are conversations here.
    """

    id: str | None = None
    title: str | None = None
    kind: str | None = None
    archived: bool | None = None
    unread: bool | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    raw: dict[str, Any] = field(default_factory=dict)

    _datetime_fields_ = ("created_at", "updated_at")

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Conversation:
        conversation = super().from_dict(data)
        if not conversation.id:
            for key in ("conversationId", "threadId"):
                candidate = data.get(key)
                if isinstance(candidate, str) and candidate:
                    conversation.id = candidate
                    break
        return conversation


@dataclass
class ConversationStatus(HarkModel):
    """One entry of ``GET /api/conversations/status`` (live thread state)."""

    conversation_id: str | None = None
    status: str | None = None
    unread: bool | None = None
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass
class Connector(HarkModel):
    """One provider returned by ``GET /api/connectors`` and its link state."""

    id: str | None = None
    display_name: str | None = None
    connected: bool | None = None
    configured: bool | None = None
    needs_reconnect: bool | None = None
    link_mode: str | None = None
    icon_url: str | None = None
    icon_url_dark: str | None = None
    accounts: list[dict[str, Any]] = field(default_factory=list)
    capabilities: Any = None
    setup: Any = None
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Connector:
        connector = super().from_dict(data)
        accounts = data.get("accounts")
        connector.accounts = (
            [dict(account) for account in accounts if isinstance(account, Mapping)]
            if isinstance(accounts, list)
            else []
        )
        return connector


@dataclass
class ConnectionInventory(HarkModel):
    """Combined response data shown on Hark's Connections settings page."""

    connectors: list[Connector] = field(default_factory=list)
    custom_connectors: list[dict[str, Any]] = field(default_factory=list)
    managed_accounts: list[dict[str, Any]] = field(default_factory=list)
    managed_logins: list[dict[str, Any]] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass
class Cursor(HarkModel):
    """Opaque pagination cursor: a message id plus its creation time."""

    id: str | None = None
    created_at: datetime | None = None
    raw: dict[str, Any] = field(default_factory=dict)

    _datetime_fields_ = ("created_at",)

    @classmethod
    def of(cls, message: Message) -> Cursor:
        created_at = message.raw.get("createdAt")
        if created_at is None:
            created_at = message.raw.get("timestamp")
        if created_at is None:
            created_at = message.raw.get("created_at")
        raw = {"createdAt": created_at} if created_at is not None else {}
        return cls(id=message.id, created_at=message.created_at, raw=raw)


@dataclass
class ToolCall(HarkModel):
    """A tool invocation attached to a message (``toolCalls`` entries)."""

    dispatch_id: str | None = None
    tool_use_id: str | None = None
    tool_name: str | None = None
    status: str | None = None
    input: Any = None
    request: Any = None
    resolution: Any = None
    updated_at: datetime | None = None
    raw: dict[str, Any] = field(default_factory=dict)

    _datetime_fields_ = ("updated_at",)


@dataclass
class Message(HarkModel):
    """A chat message (user turn, assistant turn, or tool event).

    The wire schema uses ``dispatchId``/``toolCalls`` etc. - all preserved
    verbatim in ``raw``.
    """

    id: str | None = None
    conversation_id: str | None = None
    role: str | None = None
    text: str | None = None
    status: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    dispatch_id: str | None = None
    tool_use_id: str | None = None
    turn_id: str | None = None
    job_status: str | None = None
    is_streaming: bool | None = None
    narration: dict[str, Any] | None = None
    answers_person: bool | None = None
    triggered_by_message_id: str | None = None
    answers_message_ids: list[str] = field(default_factory=list)
    tool_calls: list[ToolCall] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)

    _datetime_fields_ = ("created_at", "updated_at")

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Message:
        msg = super().from_dict(data)
        tool_calls = msg.raw.get("toolCalls")
        msg.tool_calls = (
            [ToolCall.from_dict(tc) for tc in tool_calls if isinstance(tc, Mapping)]
            if isinstance(tool_calls, list)
            else []
        )
        narration = msg.raw.get("narration")
        msg.narration = dict(narration) if isinstance(narration, Mapping) else None
        answer_ids = msg.raw.get("answersMessageIds")
        msg.answers_message_ids = (
            [str(message_id) for message_id in answer_ids if message_id is not None]
            if isinstance(answer_ids, list)
            else []
        )
        if msg.conversation_id is None and isinstance(msg.raw.get("conversationId"), str):
            msg.conversation_id = msg.raw["conversationId"]
        if msg.created_at is None and msg.raw.get("timestamp") is not None:
            msg.created_at = _parse_ts(msg.raw["timestamp"])
        return msg

    @property
    def content(self) -> str:
        """Best-effort human-readable body (text, else stringified content)."""
        for key in ("text", "message", "content", "body", "rendered"):
            value = self.raw.get(key)
            if isinstance(value, str) and value:
                return value
            if isinstance(value, Mapping):
                inner = value.get("text") or value.get("value")
                if isinstance(inner, str) and inner:
                    return inner
        return self.text or ""


@dataclass
class PagePointer(HarkModel):
    """A pagination direction: a cursor plus whether more pages exist."""

    cursor: Cursor | None = None
    has_more: bool = False

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> PagePointer:
        cursor = data.get("cursor")
        return cls(
            cursor=Cursor.from_dict(cursor) if isinstance(cursor, Mapping) else None,
            has_more=bool(data.get("hasMore", False)),
        )


@dataclass
class HistoryPage(HarkModel):
    """Result of ``GET /api/messages/history``.

    The endpoint may return a legacy list snapshot, a current ``records``
    envelope (message map plus ordered log), or incremental patches. The
    parser normalizes snapshots to ``messages`` while preserving the original
    wire payload on ``raw``.
    """

    type: str = "snapshot"
    messages: list[Message] = field(default_factory=list)
    has_more: bool = False
    oldest_cursor: Cursor | None = None
    older: PagePointer = field(default_factory=PagePointer)
    newer: PagePointer = field(default_factory=PagePointer)
    anchor_id: str | None = None
    seq: int | None = None
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> HistoryPage:
        page = super().from_dict(data)
        entries = data.get("data") or data.get("messages") or []
        if isinstance(entries, list):
            page.messages = [Message.from_dict(m) for m in entries if isinstance(m, Mapping)]
        elif isinstance(entries, Mapping):
            # Current Hark responses use a message map keyed by ID plus a log
            # array that defines display order (shape="records").
            ordered_records: list[Mapping[str, Any]] = []
            seen_ids: set[str] = set()
            log_entries = data.get("log")
            if isinstance(log_entries, list):
                for entry in log_entries:
                    if not isinstance(entry, Mapping):
                        continue
                    message_id = entry.get("id")
                    if message_id is None:
                        continue
                    message_id = str(message_id)
                    if message_id in seen_ids:
                        continue
                    record = entries.get(message_id)
                    if isinstance(record, Mapping):
                        if record.get("id") is None:
                            record = {**record, "id": message_id}
                        ordered_records.append(record)
                        seen_ids.add(message_id)
            # Preserve records absent from the log rather than dropping fields
            # if Hark returns a partial or newer log format.
            for key, record in entries.items():
                message_id = str(key)
                if message_id in seen_ids or not isinstance(record, Mapping):
                    continue
                if record.get("id") is None:
                    record = {**record, "id": message_id}
                ordered_records.append(record)
            page.messages = [Message.from_dict(record) for record in ordered_records]
        cursor = data.get("oldestCursor")
        if isinstance(cursor, Mapping):
            page.oldest_cursor = Cursor.from_dict(cursor)
        for attr, key in (("older", "older"), ("newer", "newer")):
            pointer = data.get(key)
            if isinstance(pointer, Mapping):
                setattr(page, attr, PagePointer.from_dict(pointer))
            else:
                setattr(page, attr, PagePointer())
        has_more = data.get("hasMore")
        if isinstance(has_more, bool):
            page.has_more = has_more
        else:
            page.has_more = page.older.has_more
        if page.messages:
            oldest = page.oldest
            newest = page.newest
            if oldest is not None:
                if page.oldest_cursor is None:
                    page.oldest_cursor = Cursor.of(oldest)
                if page.older.cursor is None and page.older.has_more:
                    page.older.cursor = Cursor.of(oldest)
            if newest is not None and page.newer.cursor is None and page.newer.has_more:
                page.newer.cursor = Cursor.of(newest)
        if page.type is None:
            page.type = "snapshot"
        page.type = str(data.get("type", "snapshot"))
        return page

    @property
    def oldest(self) -> Message | None:
        return self.messages[0] if self.messages else None

    @property
    def newest(self) -> Message | None:
        return self.messages[-1] if self.messages else None


@dataclass
class SearchResults(HarkModel):
    """Result of ``GET /api/search/messages``."""

    results: list[Message] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> SearchResults:
        res = super().from_dict(data)
        for key in ("results", "messages", "data", "hits"):
            entries = data.get(key)
            if isinstance(entries, list):
                res.results = [Message.from_dict(m) for m in entries if isinstance(m, Mapping)]
                break
        return res


@dataclass
class BillingSummary(HarkModel):
    """Usage/plan summary from ``GET /api/billing/summary``."""

    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def remaining_usage(self) -> dict[str, Any]:
        """Compute remaining token and per-feature allowances from the summary."""
        meters = self.raw.get("meters")
        if not isinstance(meters, Mapping):
            return {}

        result: dict[str, Any] = {}
        token_meter = meters.get("harkTokens")
        if isinstance(token_meter, Mapping):
            result["hark_tokens"] = {
                "daily": _usage_counter(
                    token_meter.get("dailyUsed"),
                    token_meter.get("dailyLimit"),
                    token_meter.get("dailyResetsAt"),
                ),
                "monthly": _usage_counter(
                    token_meter.get("poolUsed"),
                    token_meter.get("poolLimit"),
                    token_meter.get("poolResetsAt"),
                ),
            }

        feature_meters = meters.get("perFeature")
        if isinstance(feature_meters, list):
            result["per_feature"] = [
                _feature_usage(feature)
                for feature in feature_meters
                if isinstance(feature, Mapping)
            ]
        return result

    def __getattr__(self, item: str) -> Any:
        # Lenient passthrough for the many billing fields we do not model.
        try:
            return self.raw[_camelize(item)]
        except KeyError as exc:
            raise AttributeError(item) from exc


def _remaining_amount(used: Any, limit: Any) -> int | float | None:
    if (
        isinstance(used, (int, float))
        and not isinstance(used, bool)
        and isinstance(limit, (int, float))
        and not isinstance(limit, bool)
    ):
        return max(0, limit - used)
    return None


def _usage_counter(used: Any, limit: Any, resets_at: Any = None) -> dict[str, Any]:
    used_percent: int | None = None
    remaining_percent: int | None = None
    if (
        isinstance(used, (int, float))
        and not isinstance(used, bool)
        and isinstance(limit, (int, float))
        and not isinstance(limit, bool)
        and limit > 0
    ):
        used_percent = int(min(100, max(0, used / limit * 100)))
        remaining_percent = 100 - used_percent
    return {
        "used": used,
        "limit": limit,
        "remaining": _remaining_amount(used, limit),
        "used_percent": used_percent,
        "remaining_percent": remaining_percent,
        "resets_at": resets_at,
    }


def _feature_usage(feature: Mapping[str, Any]) -> dict[str, Any]:
    usage: dict[str, Any] = {
        "feature": feature.get("feature"),
        "meter": feature.get("meter"),
        "period": feature.get("period"),
        "resets_at": feature.get("resetsAt"),
    }
    counter_fields = (
        ("count", "countUsed", "countLimit"),
        ("hark_tokens", "harkUsed", "harkLimit"),
        ("duration_ms", "durationUsedMs", "durationLimitMs"),
    )
    for label, used_key, limit_key in counter_fields:
        if used_key in feature or limit_key in feature:
            usage[label] = _usage_counter(feature.get(used_key), feature.get(limit_key))
    return usage
