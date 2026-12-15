"""Chats: conversations, message history, sending, search.

Endpoint map (verified from the official web client - see
``docs/endpoints.md`` for request/response detail):

============================  ==============================================
Operation                     Endpoint
============================  ==============================================
List conversations            ``GET  /api/conversations``
List Projects                  local filter of ``GET /api/conversations``
Main thread snapshot          ``GET  /api/conversations/main?timezone=...``
Conversation detail           ``GET  /api/conversations/{id}``
Live thread statuses          ``GET  /api/conversations/status``
Archive / unarchive           ``POST /api/conversations/{id}/archive`` / ``unarchive``
Mark viewed / unread          ``POST /api/conversations/{id}/viewed`` / ``unread``
Clear all threads             ``POST /api/conversations/clear``
Fetch message history         ``GET  /api/messages/history?conversationId=&v=2...``
Send a message                ``POST /api/messages/send?cid={conversationId}``
Stop a running tool           ``POST /api/messages/stop-tool``
Pause the agent               ``POST /api/messages/pause-agent``
React to a message            ``POST /api/messages/feedback``
Export a message as PDF       ``GET  /api/messages/{id}/pdf``
Search messages               ``GET  /api/search/messages?q=``
============================  ==============================================

Pagination: history requests accept ``before=``/``after=`` message cursors.
Legacy snapshot responses use a ``data`` list and explicit cursors. Current
``shape="records"`` responses use a message map plus an ordered ``log``; the
model normalizes both forms to :class:`~hark.models.HistoryPage`.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Iterator, Mapping
from typing import Any

from .exceptions import APIError, HarkError
from .models import Conversation, ConversationStatus, Cursor, HistoryPage, Message, SearchResults
from .utils import ServiceBase, generate_idempotency_key, local_timezone

log = logging.getLogger("hark.chat")

#: The web client pins the history endpoint to v2 (``v=2`` query param).
HISTORY_VERSION = "2"


def _history_params(
    conversation_id: str,
    *,
    before: Cursor | Message | None = None,
    after: Cursor | Message | None = None,
    around: str | None = None,
) -> dict[str, str]:
    if not isinstance(conversation_id, str) or not conversation_id.strip():
        raise ValueError("conversation_id must be a non-empty string")
    params: dict[str, str] = {"conversationId": conversation_id, "v": HISTORY_VERSION}
    if before is not None:
        cursor = before if isinstance(before, Cursor) else Cursor.of(before)
        params["before"] = cursor.id or ""
        created_at = cursor.raw.get("createdAt")
        if created_at is None:
            created_at = cursor.raw.get("timestamp")
        if created_at is None and cursor.created_at is not None:
            created_at = int(cursor.created_at.timestamp() * 1000)
        if created_at is not None:
            params["beforeCreatedAt"] = str(created_at)
    if after is not None:
        cursor = after if isinstance(after, Cursor) else Cursor.of(after)
        params["after"] = cursor.id or ""
    if around is not None:
        params["around"] = around
    return params


class SyncChatService(ServiceBase):
    """Chat operations for :class:`HarkClient`."""

    # ------------------------------------------------------------------
    # Conversations
    # ------------------------------------------------------------------
    def list_conversations(self) -> list[Conversation]:
        """All conversations (main thread + Projects)."""
        payload = self._request_json("GET", "/conversations")
        items = payload if isinstance(payload, list) else (payload or {}).get("conversations", [])
        return [Conversation.from_dict(c) for c in items if isinstance(c, Mapping)]

    def list_projects(self, *, include_archived: bool = True) -> list[Conversation]:
        """List Projects, optionally excluding archived conversations.

        Projects are represented by conversations, so their IDs can be passed
        to the existing history, send, archive, read-state, and realtime APIs.
        """
        projects = [
            conversation for conversation in self.list_conversations() if conversation.kind == "project"
        ]
        if not include_archived:
            projects = [project for project in projects if not project.archived]
        return projects

    def get_main_conversation(self, timezone: str | None = None) -> Conversation:
        """The single persistent main thread (with its latest snapshot)."""
        tz = timezone or local_timezone()
        payload = self._request_json("GET", "/conversations/main", params={"timezone": tz})
        if isinstance(payload, Mapping):
            return Conversation.from_dict(payload)
        raise HarkError(f"Unexpected /conversations/main payload: {payload!r}")

    def get_conversation(self, conversation_id: str) -> Conversation:
        """Fetch metadata, falling back to the collection for Projects.

        The detail route currently returns HTTP 405 for Project IDs even
        though the conversations collection includes their metadata.
        """
        try:
            payload = self._request_json("GET", f"/conversations/{conversation_id}")
        except APIError as exc:
            if exc.status != 405:
                raise
            for conversation in self.list_conversations():
                if conversation.id == conversation_id:
                    return conversation
            raise
        return Conversation.from_dict(payload)

    def get_conversation_status(self) -> list[ConversationStatus]:
        """Live status (unread/awaiting/...) for every thread.

        Mirrors the web client's polling endpoint
        ``GET /api/conversations/status`` -> ``{"statuses": [...]}``.
        """
        payload = self._request_json("GET", "/conversations/status")
        statuses = payload.get("statuses", []) if isinstance(payload, Mapping) else []
        return [ConversationStatus.from_dict(s) for s in statuses if isinstance(s, Mapping)]

    def archive_conversation(self, conversation_id: str) -> None:
        self._request_json("POST", f"/conversations/{conversation_id}/archive")

    def unarchive_conversation(self, conversation_id: str) -> None:
        self._request_json("POST", f"/conversations/{conversation_id}/unarchive")

    def mark_conversation_viewed(self, conversation_id: str) -> None:
        self._request_json("POST", f"/conversations/{conversation_id}/viewed")

    def mark_conversation_unread(self, conversation_id: str) -> None:
        self._request_json("POST", f"/conversations/{conversation_id}/unread")

    def clear_conversations(self, payload: Mapping[str, Any] | None = None) -> None:
        """Clear conversation content (``POST /api/conversations/clear``).

        Destructive - the web app shows a confirmation before calling this.
        """
        self._request_json("POST", "/conversations/clear", json=dict(payload or {}))

    # ------------------------------------------------------------------
    # Messages
    # ------------------------------------------------------------------
    def get_history(
        self,
        conversation_id: str,
        *,
        before: Cursor | Message | None = None,
        after: Cursor | Message | None = None,
        around: str | None = None,
    ) -> HistoryPage:
        """Fetch one page of message history (snapshot or patches)."""
        params = _history_params(conversation_id, before=before, after=after, around=around)
        payload = self._request_json("GET", "/messages/history", params=params)
        return HistoryPage.from_dict(payload)

    def iter_messages(
        self,
        conversation_id: str,
        *,
        limit_pages: int | None = None,
        newest_first: bool = False,
    ) -> Iterator[Message]:
        """Walk the full history by following ``older`` cursors.

        Yields :class:`~hark.models.Message` objects.  Set ``newest_first``
        to yield in reverse chronological order.
        """
        pages = 0
        page: HistoryPage | None = self.get_history(conversation_id)
        collected_pages: list[list[Message]] = []
        while page is not None:
            collected_pages.append(page.messages)
            pages += 1
            if limit_pages is not None and pages >= limit_pages:
                break
            cursor = page.older.cursor if page.older.cursor and page.older.cursor.id else None
            if not page.older.has_more or cursor is None:
                break
            page = self.get_history(conversation_id, before=cursor)
        # Each page is internally chronological, but paging walks from newest
        # to oldest. Reverse the page groups to return the full history in
        # chronological order without reversing messages inside each page.
        collected = [message for group in reversed(collected_pages) for message in group]
        if newest_first:
            collected.reverse()
        yield from collected

    def send_message(
        self,
        message: str,
        *,
        conversation_id: str | None = None,
        reply_to: str | None = None,
        tool_use_id: str | None = None,
        connector: str | None = None,
        attachments: Iterable[Mapping[str, Any]] | None = None,
        geo: Mapping[str, Any] | None = None,
        accept_home_card_id: str | None = None,
        expected_user_id: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Send a chat message and return the raw response.

        ``conversation_id`` defaults to the main thread (resolved
        automatically).  Every send carries a client-generated
        ``idempotencyKey`` (like the web client), which also makes the
        automatic retry logic safe.
        """
        cid = conversation_id or self._require_main_conversation_id()
        body: dict[str, Any] = {
            "timezone": local_timezone(),
            "conversationId": cid,
            "message": message,
            "idempotencyKey": idempotency_key or generate_idempotency_key(),
        }
        if reply_to:
            body["replyTo"] = reply_to
        if tool_use_id:
            body["toolUseId"] = tool_use_id
        if connector:
            body["connector"] = connector
        if attachments:
            body["attachments"] = list(attachments)
        if geo:
            body["geo"] = dict(geo)
        if accept_home_card_id:
            body["acceptHomeCardId"] = accept_home_card_id
        if expected_user_id:
            body["expectedUserId"] = expected_user_id
        # The web client mirrors the conversation id in a `cid` query param.
        return self._request_json("POST", "/messages/send", params={"cid": cid}, json=body)

    def stop_tool(self, conversation_id: str, dispatch_id: str) -> None:
        """Ask Hark to stop a running tool call (``POST /api/messages/stop-tool``)."""
        self._request_json(
            "POST", "/messages/stop-tool", json={"conversationId": conversation_id, "dispatchId": dispatch_id}
        )

    def pause_agent(self, conversation_id: str | None = None) -> None:
        """Pause the agent's current run (``POST /api/messages/pause-agent``)."""
        payload: dict[str, Any] = {}
        if conversation_id:
            payload["conversationId"] = conversation_id
        self._request_json("POST", "/messages/pause-agent", json=payload)

    def react(self, message_id: str, reaction: str | None) -> None:
        """Leave feedback on a message (``POST /api/messages/feedback``)."""
        self._request_json("POST", "/messages/feedback", json={"messageId": message_id, "reaction": reaction})

    def get_message_pdf(self, message_id: str) -> bytes:
        """Download a message rendered as PDF (what the web app's share does)."""
        return self._request_bytes("GET", f"/messages/{message_id}/pdf")

    def search_messages(self, query: str) -> SearchResults:
        """Full-text search across your messages (``GET /api/search/messages``)."""
        payload = self._request_json("GET", "/search/messages", params={"q": query})
        return SearchResults.from_dict(payload)

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------
    def _require_main_conversation_id(self) -> str:
        main = self.get_main_conversation()
        cid = main.id or main.raw.get("conversationId") or main.raw.get("threadId")
        if not cid:
            raise HarkError("Could not resolve the main conversation id.")
        return str(cid)


class AsyncChatService(ServiceBase):
    """Async twin of :class:`SyncChatService` for :class:`AsyncHarkClient`."""

    async def list_conversations(self) -> list[Conversation]:
        payload = await self._request_json("GET", "/conversations")
        items = payload if isinstance(payload, list) else (payload or {}).get("conversations", [])
        return [Conversation.from_dict(c) for c in items if isinstance(c, Mapping)]

    async def list_projects(self, *, include_archived: bool = True) -> list[Conversation]:
        """Async variant: list Projects, optionally excluding archived conversations."""
        projects = [
            conversation
            for conversation in await self.list_conversations()
            if conversation.kind == "project"
        ]
        if not include_archived:
            projects = [project for project in projects if not project.archived]
        return projects

    async def get_main_conversation(self, timezone: str | None = None) -> Conversation:
        tz = timezone or local_timezone()
        payload = await self._request_json("GET", "/conversations/main", params={"timezone": tz})
        if isinstance(payload, Mapping):
            return Conversation.from_dict(payload)
        raise HarkError(f"Unexpected /conversations/main payload: {payload!r}")

    async def get_conversation(self, conversation_id: str) -> Conversation:
        """Async variant; fall back to the collection for Project metadata."""
        try:
            payload = await self._request_json("GET", f"/conversations/{conversation_id}")
        except APIError as exc:
            if exc.status != 405:
                raise
            for conversation in await self.list_conversations():
                if conversation.id == conversation_id:
                    return conversation
            raise
        return Conversation.from_dict(payload)

    async def get_conversation_status(self) -> list[ConversationStatus]:
        payload = await self._request_json("GET", "/conversations/status")
        statuses = payload.get("statuses", []) if isinstance(payload, Mapping) else []
        return [ConversationStatus.from_dict(s) for s in statuses if isinstance(s, Mapping)]

    async def archive_conversation(self, conversation_id: str) -> None:
        await self._request_json("POST", f"/conversations/{conversation_id}/archive")

    async def unarchive_conversation(self, conversation_id: str) -> None:
        await self._request_json("POST", f"/conversations/{conversation_id}/unarchive")

    async def mark_conversation_viewed(self, conversation_id: str) -> None:
        await self._request_json("POST", f"/conversations/{conversation_id}/viewed")

    async def mark_conversation_unread(self, conversation_id: str) -> None:
        await self._request_json("POST", f"/conversations/{conversation_id}/unread")

    async def clear_conversations(self, payload: Mapping[str, Any] | None = None) -> None:
        await self._request_json("POST", "/conversations/clear", json=dict(payload or {}))

    async def get_history(
        self,
        conversation_id: str,
        *,
        before: Cursor | Message | None = None,
        after: Cursor | Message | None = None,
        around: str | None = None,
    ) -> HistoryPage:
        params = _history_params(conversation_id, before=before, after=after, around=around)
        payload = await self._request_json("GET", "/messages/history", params=params)
        return HistoryPage.from_dict(payload)

    async def iter_messages(
        self,
        conversation_id: str,
        *,
        limit_pages: int | None = None,
        newest_first: bool = False,
    ) -> list[Message]:
        """Async variant: returns the full (collected) message list.

        ``AsyncIterator`` paging is used internally via ``get_history``.
        """
        collected_pages: list[list[Message]] = []
        pages = 0
        page: HistoryPage | None = await self.get_history(conversation_id)
        while page is not None:
            collected_pages.append(page.messages)
            pages += 1
            if limit_pages is not None and pages >= limit_pages:
                break
            cursor = page.older.cursor if page.older.cursor and page.older.cursor.id else None
            if not page.older.has_more or cursor is None:
                break
            page = await self.get_history(conversation_id, before=cursor)
        collected = [message for group in reversed(collected_pages) for message in group]
        if newest_first:
            collected.reverse()
        return collected

    async def send_message(
        self,
        message: str,
        *,
        conversation_id: str | None = None,
        reply_to: str | None = None,
        tool_use_id: str | None = None,
        connector: str | None = None,
        attachments: Iterable[Mapping[str, Any]] | None = None,
        geo: Mapping[str, Any] | None = None,
        accept_home_card_id: str | None = None,
        expected_user_id: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        cid = conversation_id or await self._require_main_conversation_id()
        body: dict[str, Any] = {
            "timezone": local_timezone(),
            "conversationId": cid,
            "message": message,
            "idempotencyKey": idempotency_key or generate_idempotency_key(),
        }
        if reply_to:
            body["replyTo"] = reply_to
        if tool_use_id:
            body["toolUseId"] = tool_use_id
        if connector:
            body["connector"] = connector
        if attachments:
            body["attachments"] = list(attachments)
        if geo:
            body["geo"] = dict(geo)
        if accept_home_card_id:
            body["acceptHomeCardId"] = accept_home_card_id
        if expected_user_id:
            body["expectedUserId"] = expected_user_id
        return await self._request_json("POST", "/messages/send", params={"cid": cid}, json=body)

    async def stop_tool(self, conversation_id: str, dispatch_id: str) -> None:
        await self._request_json(
            "POST", "/messages/stop-tool", json={"conversationId": conversation_id, "dispatchId": dispatch_id}
        )

    async def pause_agent(self, conversation_id: str | None = None) -> None:
        payload: dict[str, Any] = {}
        if conversation_id:
            payload["conversationId"] = conversation_id
        await self._request_json("POST", "/messages/pause-agent", json=payload)

    async def react(self, message_id: str, reaction: str | None) -> None:
        await self._request_json("POST", "/messages/feedback", json={"messageId": message_id, "reaction": reaction})

    async def get_message_pdf(self, message_id: str) -> bytes:
        return await self._request_bytes("GET", f"/messages/{message_id}/pdf")

    async def search_messages(self, query: str) -> SearchResults:
        payload = await self._request_json("GET", "/search/messages", params={"q": query})
        return SearchResults.from_dict(payload)

    async def _require_main_conversation_id(self) -> str:
        main = await self.get_main_conversation()
        cid = main.id or main.raw.get("conversationId") or main.raw.get("threadId")
        if not cid:
            raise HarkError("Could not resolve the main conversation id.")
        return str(cid)
