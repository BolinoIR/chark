"""Realtime-ish message monitoring.

How the *web app* gets live updates
-----------------------------------
The browser client receives push notifications (FCM / Web Push) whose
payload kinds are (from the client bundles)::

    message_received, question, user_input_required, task_completed
    (task_result), managed_login_ready, home_card, order_action_settled

and folds incremental *patches* from the history endpoint into its local
message list.  Push delivery requires browser service-worker machinery that
a Python client cannot (and should not) impersonate.

What this SDK does instead
--------------------------
It emulates the same event kinds with **polling of official, read-only
endpoints** - exactly what the web app falls back to:

* ``GET /api/conversations/status`` - detects state changes per thread
  (new unread messages, agent awaiting input, tasks finishing).
* ``GET /api/messages/history?conversationId=..&after=<messageId>`` -
  fetches only messages newer than the last one seen, using the same
  cursor protocol as the web client.

No security mechanism is bypassed; this is ordinary authenticated polling
at a modest, configurable interval (default 5 s, with jitter to be kind to
the servers).

Example::

    from hark import HarkClient
    from hark.realtime import RealtimeMonitor

    client = HarkClient(session_token=TOKEN)
    monitor = RealtimeMonitor(client, on_event=lambda e: print(e.kind, e.messages))
    monitor.start()
    ...
    monitor.stop()
"""

from __future__ import annotations

import asyncio
import logging
import queue
import random
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from .models import Message

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .client import AsyncHarkClient, HarkClient

log = logging.getLogger("hark.realtime")

#: Push-notification kinds observed in the web client, used as event kinds.
EVENT_KINDS = (
    "message_received",
    "question",
    "user_input_required",
    "task_completed",
    "managed_login_ready",
    "home_card",
    "order_action_settled",
    "status_change",
    "error",
)


@dataclass
class RealtimeEvent:
    """A realtime event emitted by the monitor.

    ``kind`` mirrors the web app's notification kinds (see
    :data:`EVENT_KINDS`); ``messages`` carries any freshly fetched
    :class:`~hark.models.Message` objects.
    """

    kind: str
    conversation_id: str | None = None
    messages: list[Message] = field(default_factory=list)
    payload: dict[str, Any] = field(default_factory=dict)

    def __str__(self) -> str:  # pragma: no cover - convenience
        extra = f" ({len(self.messages)} messages)" if self.messages else ""
        return f"<RealtimeEvent {self.kind}{extra}>"


class RealtimeMonitor:
    """Background thread that polls a Hark conversation and emits events.

    Parameters
    ----------
    client:
        A signed-in :class:`~hark.client.HarkClient`.
    conversation_ids:
        Threads to watch.  ``None`` (default) resolves the main thread
        lazily on start.
    interval:
        Seconds between polls (jitter of +/-20% is applied).
    on_event:
        Optional callback invoked with each :class:`RealtimeEvent`.
    follow_all_conversations:
        Also poll ``/conversations/status`` and emit ``status_change``
        events for any thread whose status changes.
    """

    def __init__(
        self,
        client: HarkClient,
        *,
        conversation_ids: list[str] | None = None,
        interval: float = 5.0,
        on_event: Callable[[RealtimeEvent], None] | None = None,
        follow_all_conversations: bool = False,
    ) -> None:
        self._client = client
        self._conversation_ids = conversation_ids
        self._interval = max(2.0, float(interval))
        self._on_event = on_event
        self._follow_all = follow_all_conversations
        self._queue: queue.Queue[RealtimeEvent] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._last_seen: dict[str, str | None] = {}
        self._last_status: dict[str, Any] = {}

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def start(self) -> None:
        """Start monitoring (non-blocking)."""
        if self._thread and self._thread.is_alive():
            return
        if self._conversation_ids is None:
            main = self._client.chat.get_main_conversation()
            cid = main.id or main.raw.get("conversationId")
            self._conversation_ids = [str(cid)] if cid else []
        for cid in self._conversation_ids:
            self._last_seen.setdefault(cid, None)
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="hark-realtime", daemon=True)
        self._thread.start()
        log.info("realtime monitor started (conversations=%s, interval=%.1fs)",
                 self._conversation_ids, self._interval)

    def stop(self, timeout: float = 5.0) -> None:
        """Stop monitoring."""
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=timeout)
        log.info("realtime monitor stopped")

    def events(self, timeout: float | None = None) -> Iterator[RealtimeEvent]:
        """Iterate events as they arrive (blocking iterator over a queue)."""
        while True:
            try:
                yield self._queue.get(timeout=timeout)
            except queue.Empty:
                return

    @property
    def is_running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------
    def _emit(self, event: RealtimeEvent) -> None:
        self._queue.put(event)
        if self._on_event:
            try:
                self._on_event(event)
            except Exception:  # pragma: no cover - user callback isolation
                log.exception("on_event callback raised")

    def _run(self) -> None:
        while not self._stop.is_set():
            started = time.monotonic()
            try:
                if self._follow_all:
                    self._poll_status()
                for cid in self._conversation_ids or []:
                    self._poll_conversation(cid)
            except Exception as exc:  # keep the thread alive on errors
                self._emit(RealtimeEvent(kind="error", payload={"error": str(exc)}))
                log.warning("poll cycle failed: %s", exc)
            # sleep with jitter, in small slices so stop() is responsive
            delay = self._interval * random.uniform(0.8, 1.2)
            remaining = delay - (time.monotonic() - started)
            deadline = time.monotonic() + max(0.0, remaining)
            while time.monotonic() < deadline and not self._stop.is_set():
                self._stop.wait(0.25)

    def _poll_conversation(self, conversation_id: str) -> None:
        last = self._last_seen.get(conversation_id)
        page = self._client.chat.get_history(conversation_id, after=_cursor_for(last))
        fresh = [m for m in page.messages if m.id and m.id != last]
        if not last and page.messages:
            # First fetch: baseline only, but still announce the tail.
            newest = page.newest
            self._last_seen[conversation_id] = newest.id if newest else None
            return
        if fresh:
            self._last_seen[conversation_id] = fresh[-1].id
            for message in fresh:
                kind = "message_received"
                raw = message.raw
                if raw.get("userInputRequest") or raw.get("kind") == "question":
                    kind = "user_input_required"
                elif raw.get("kind") == "task_result":
                    kind = "task_completed"
                self._emit(RealtimeEvent(kind=kind, conversation_id=conversation_id, messages=[message]))

    def _poll_status(self) -> None:
        statuses = self._client.chat.get_conversation_status()
        snapshot: dict[str, Any] = {}
        for status in statuses:
            cid = status.conversation_id or status.raw.get("conversationId")
            if not cid:
                continue
            snapshot[str(cid)] = status.raw
        if self._last_status and snapshot != self._last_status:
            for cid, value in snapshot.items():
                if self._last_status.get(cid) != value:
                    self._emit(RealtimeEvent(kind="status_change", conversation_id=cid, payload=value))
        self._last_status = snapshot


def _cursor_for(message_id: str | None) -> Message | None:
    """A minimal after-anchor (the API only needs the message id)."""
    if not message_id:
        return None
    return Message(id=message_id, raw={})  # type: ignore[call-arg]


async def poll_events(
    client: AsyncHarkClient,
    *,
    conversation_id: str,
    interval: float = 5.0,
    baseline_on_start: bool = True,
) -> Any:
    """Async generator yielding :class:`RealtimeEvent` for one conversation.

    Example::

        async for event in poll_events(client, conversation_id=cid):
            if event.kind == "message_received":
                print(event.messages[0].content)
    """
    last_seen: str | None = None
    if baseline_on_start:
        page = await client.chat.get_history(conversation_id)
        if page.newest and page.newest.id:
            last_seen = page.newest.id
    while True:
        page = await client.chat.get_history(conversation_id, after=_cursor_for(last_seen))
        for message in page.messages:
            if message.id and message.id != last_seen:
                last_seen = message.id
                raw = message.raw
                kind = "message_received"
                if raw.get("userInputRequest") or raw.get("kind") == "question":
                    kind = "user_input_required"
                elif raw.get("kind") == "task_result":
                    kind = "task_completed"
                yield RealtimeEvent(kind=kind, conversation_id=conversation_id, messages=[message])
        await asyncio.sleep(interval * random.uniform(0.8, 1.2))
