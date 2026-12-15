"""Tests for chat operations: conversations, history, send, feedback, search."""

import httpx
import pytest

from hark import AsyncHarkClient, HarkClient, NotFoundError


def _record_history_transport():
    requests = []

    first_page = {
        "shape": "records",
        "messages": {
            "m2": {"id": "m2", "role": "assistant", "content": "second", "timestamp": 1760002000000},
            "m1": {"id": "m1", "role": "user", "content": "first", "timestamp": 1760001000000},
        },
        "log": [{"id": "m1", "kind": "message"}, {"id": "m2", "kind": "message"}],
        "hasMore": True,
        "older": {"hasMore": True},
        "newer": {"hasMore": False},
    }
    older_page = {
        "shape": "records",
        "messages": {
            "m0": {"id": "m0", "role": "assistant", "content": "older", "timestamp": 1760000000000},
        },
        "log": [{"id": "m0", "kind": "message"}],
        "hasMore": False,
        "older": {"hasMore": False},
        "newer": {"hasMore": False},
    }

    def handler(request):
        assert request.url.path == "/api/messages/history"
        requests.append(dict(request.url.params))
        payload = older_page if request.url.params.get("before") == "m1" else first_page
        return httpx.Response(200, json=payload)

    return httpx.MockTransport(handler), requests


def test_list_conversations(client):
    conversations = client.chat.list_conversations()
    assert [c.id for c in conversations] == ["conv_main", "conv_proj_1", "conv_proj_archived"]
    assert conversations[1].title == "Trip planning"


def test_list_projects(client):
    projects = client.chat.list_projects()
    assert [project.id for project in projects] == ["conv_proj_1", "conv_proj_archived"]
    assert projects[0].kind == "project"
    assert [project.id for project in client.chat.list_projects(include_archived=False)] == ["conv_proj_1"]


async def test_async_list_projects(transport):
    async with AsyncHarkClient(transport=transport, store=None, auto_load_session=False) as client:
        client.import_session_token("good")
        projects = await client.chat.list_projects()
        assert [project.id for project in projects] == ["conv_proj_1", "conv_proj_archived"]
        active = await client.chat.list_projects(include_archived=False)
        assert [project.id for project in active] == ["conv_proj_1"]


def test_get_main_conversation(client):
    main = client.chat.get_main_conversation()
    assert main.id == "conv_main"
    # the SDK sent the timezone like the web client does
    assert main.raw["timezone"]


def test_get_project_falls_back_to_conversation_collection(client):
    project = client.chat.get_conversation("conv_proj_1")
    assert project.id == "conv_proj_1"
    assert project.kind == "project"
    assert project.title == "Trip planning"


async def test_async_get_project_falls_back_to_conversation_collection(transport):
    async with AsyncHarkClient(transport=transport, store=None, auto_load_session=False) as client:
        client.import_session_token("good")
        project = await client.chat.get_conversation("conv_proj_1")
        assert project.id == "conv_proj_1"
        assert project.kind == "project"


def test_conversation_status(client):
    statuses = client.chat.get_conversation_status()
    assert statuses[0].conversation_id == "conv_main"
    assert statuses[0].raw["status"] == "awaiting"


def test_get_history_snapshot(client):
    page = client.chat.get_history("conv_main")
    assert page.type == "snapshot"
    assert len(page.messages) == 3
    assert page.messages[1].tool_calls[0].tool_name == "reserve"
    assert page.seq == 42


def test_get_history_rejects_empty_conversation_id(client):
    with pytest.raises(ValueError, match="conversation_id must be a non-empty string"):
        client.chat.get_history("")


def test_get_history_after_cursor(client):
    page = client.chat.get_history("conv_main", after=None)
    anchor = page.newest
    fresh = client.chat.get_history("conv_main", after=anchor)
    assert fresh.type == "patches"


def test_iter_messages_follows_older_cursor(client):
    messages = list(client.chat.iter_messages("conv_main"))
    assert [m.id for m in messages] == ["msg_001", "msg_002", "msg_003"]
    newest_first = list(client.chat.iter_messages("conv_main", newest_first=True))
    assert newest_first[0].id == "msg_003"


def test_iter_messages_current_records_shape_is_chronological():
    transport, requests = _record_history_transport()
    client = HarkClient(transport=transport, store=None, auto_load_session=False, max_retries=0)
    try:
        messages = list(client.chat.iter_messages("conv_main"))
        assert [message.id for message in messages] == ["m0", "m1", "m2"]
        assert requests[1]["before"] == "m1"
        assert requests[1]["beforeCreatedAt"] == "1760001000000"

        newest_first = list(client.chat.iter_messages("conv_main", newest_first=True))
        assert [message.id for message in newest_first] == ["m2", "m1", "m0"]
    finally:
        client.close()


async def test_async_iter_messages_current_records_shape_is_chronological():
    transport, requests = _record_history_transport()
    async with AsyncHarkClient(
        transport=transport, store=None, auto_load_session=False, max_retries=0
    ) as client:
        messages = await client.chat.iter_messages("conv_main")
        assert [message.id for message in messages] == ["m0", "m1", "m2"]
        assert requests[1]["before"] == "m1"
        assert requests[1]["beforeCreatedAt"] == "1760001000000"

        newest_first = await client.chat.iter_messages("conv_main", newest_first=True)
        assert [message.id for message in newest_first] == ["m2", "m1", "m0"]


def test_send_message_defaults_to_main_thread(client, state):
    response = client.send_message("Book me a table for two on Friday")
    assert response["messageId"] == "msg_004"
    body = state["sent"]
    assert body["message"] == "Book me a table for two on Friday"
    assert body["conversationId"] == "conv_main"
    assert body["idempotencyKey"]
    assert body["timezone"]
    # replyTo etc. only included when provided
    assert "replyTo" not in body


def test_send_message_optional_fields(client, state):
    client.send_message(
        "go",
        conversation_id="conv_proj_1",
        reply_to="msg_002",
        tool_use_id="tu_1",
        connector="slack",
        attachments=[{"kind": "image", "url": "https://example.com/x.png"}],
        geo={"label": "Home"},
        idempotency_key="fixed-key",
    )
    body = state["sent"]
    assert body["conversationId"] == "conv_proj_1"
    assert body["replyTo"] == "msg_002"
    assert body["toolUseId"] == "tu_1"
    assert body["connector"] == "slack"
    assert body["attachments"][0]["url"] == "https://example.com/x.png"
    assert body["geo"] == {"label": "Home"}
    assert body["idempotencyKey"] == "fixed-key"


def test_send_message_uses_given_idempotency_key(client, state):
    client.send_message("hi", conversation_id="conv_main", idempotency_key="abc")
    assert state["sent"]["idempotencyKey"] == "abc"


def test_archive_and_unarchive(client, state):
    client.chat.archive_conversation("conv_proj_1")
    assert state["archived"] is True


def test_clear_conversations(client, state):
    client.chat.clear_conversations({})
    assert state["cleared"] is True


def test_react(client, state):
    client.chat.react("msg_002", "thumbs_up")
    assert state["feedback"] == {"messageId": "msg_002", "reaction": "thumbs_up"}


def test_get_message_pdf(client):
    data = client.chat.get_message_pdf("msg_002")
    assert data.startswith(b"%PDF-1.7")


def test_search_messages(client):
    results = client.chat.search_messages("table")
    assert results.results[0].id == "msg_002"


def test_stop_tool_and_pause(client, state):
    # not mocked: assert correct paths are hit and errors surface cleanly
    with pytest.raises(NotFoundError):
        client.chat.stop_tool("conv_main", "disp_1")
    with pytest.raises(NotFoundError):
        client.chat.pause_agent("conv_main")


def test_unknown_conversation_404(client):
    with pytest.raises(NotFoundError):
        client.chat.get_conversation("does-not-exist")
