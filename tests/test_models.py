"""Tests for models: lenient parsing, camelCase mapping, pagination shapes."""

from hark.models import (
    BillingSummary,
    ConnectionInventory,
    Connector,
    Conversation,
    Cursor,
    HistoryPage,
    Message,
    PagePointer,
    SearchResults,
    SessionInfo,
    User,
)


def test_user_from_dict():
    user = User.from_dict({
        "id": "u1", "name": "Ada", "email": "ada@example.com",
        "emailVerified": True, "createdAt": 1760000000000,
        "brandNewField": {"nested": True},   # unknown field must not break parsing
    })
    assert user.id == "u1"
    assert user.email_verified is True
    assert user.created_at is not None and user.created_at.year == 2025
    assert user.raw["brandNewField"] == {"nested": True}


def test_connector_and_connection_inventory_models_are_public_and_lenient():
    connector = Connector.from_dict({
        "id": "github",
        "displayName": "GitHub",
        "connected": True,
        "accounts": [{"label": "primary", "futureAccountField": True}],
        "futureField": "kept",
    })
    inventory = ConnectionInventory(connectors=[connector], raw={"future": True})

    assert connector.display_name == "GitHub"
    assert connector.accounts[0]["futureAccountField"] is True
    assert connector.raw["futureField"] == "kept"
    assert inventory.connectors[0] is connector
    assert inventory.raw["future"] is True


def test_billing_summary_remaining_usage_handles_missing_and_over_limit_values():
    summary = BillingSummary.from_dict({
        "meters": {
            "harkTokens": {
                "dailyUsed": 125,
                "dailyLimit": 100,
                "dailyResetsAt": "reset",
                "poolUsed": 12,
                "poolLimit": None,
            },
        },
    })

    usage = summary.remaining_usage["hark_tokens"]
    assert usage["daily"]["remaining"] == 0
    assert usage["daily"]["used_percent"] == 100
    assert usage["daily"]["remaining_percent"] == 0
    assert usage["daily"]["resets_at"] == "reset"
    assert usage["monthly"]["remaining"] is None
    assert usage["monthly"]["used_percent"] is None


def test_message_parses_tool_calls_and_content():
    msg = Message.from_dict({
        "id": "m1", "dispatchId": "d1", "text": "hello",
        "toolCalls": [{"dispatchId": "t1", "toolName": "reserve"}],
    })
    assert msg.dispatch_id == "d1"
    assert len(msg.tool_calls) == 1
    assert msg.tool_calls[0].tool_name == "reserve"
    assert msg.content == "hello"


def test_message_parses_live_job_state_and_normalizes_null_tool_calls():
    msg = Message.from_dict({
        "id": "m1",
        "role": "assistant",
        "content": None,
        "jobStatus": "completed",
        "isStreaming": False,
        "narration": {"line": "Checking recent project changes"},
        "answersPerson": True,
        "triggeredByMessageId": "user-1",
        "answersMessageIds": ["user-1"],
        "toolCalls": None,
    })

    assert msg.job_status == "completed"
    assert msg.is_streaming is False
    assert msg.narration == {"line": "Checking recent project changes"}
    assert msg.answers_person is True
    assert msg.triggered_by_message_id == "user-1"
    assert msg.answers_message_ids == ["user-1"]
    assert msg.tool_calls == []


def test_message_content_falls_back():
    msg = Message.from_dict({"id": "m2", "rendered": "fallback body"})
    assert msg.content == "fallback body"


def test_history_page_snapshot():
    page = HistoryPage.from_dict({
        "type": "snapshot",
        "data": [{"id": "a"}, {"id": "b"}, {"id": "c"}],
        "hasMore": True,
        "oldestCursor": {"id": "a", "createdAt": 1760001000000},
        "older": {"cursor": {"id": "a", "createdAt": 1760001000000}, "hasMore": True},
        "newer": {"cursor": None, "hasMore": False},
        "seq": 7,
    })
    assert page.type == "snapshot"
    assert [m.id for m in page.messages] == ["a", "b", "c"]
    assert page.older.has_more is True and page.older.cursor.id == "a"
    assert page.newer.has_more is False and page.newer.cursor is None
    assert page.oldest_cursor is not None and page.oldest_cursor.id == "a"
    assert page.seq == 7
    assert page.oldest.id == "a" and page.newest.id == "c"


def test_history_page_patches_shape():
    page = HistoryPage.from_dict({"type": "patches", "data": [{"id": "z"}], "seq": 43})
    assert page.type == "patches"
    assert page.has_more is False


def test_history_page_records_shape_uses_log_order_and_timestamp():
    timestamp = 1760001000000
    page = HistoryPage.from_dict({
        "shape": "records",
        "messages": {
            "m2": {"id": "m2", "role": "assistant", "content": "second", "timestamp": timestamp + 1000},
            "m1": {"id": "m1", "role": "user", "content": "first", "timestamp": timestamp},
        },
        "log": [{"id": "m1", "kind": "message"}, {"id": "m2", "kind": "message"}],
        "hasMore": True,
        "older": {"hasMore": True},
        "newer": {"hasMore": False},
    })

    assert [message.id for message in page.messages] == ["m1", "m2"]
    assert [message.content for message in page.messages] == ["first", "second"]
    assert page.messages[0].created_at is not None
    assert page.messages[0].created_at.timestamp() * 1000 == timestamp
    assert page.oldest_cursor is not None and page.oldest_cursor.id == "m1"
    assert page.older.cursor is not None and page.older.cursor.id == "m1"
    assert page.older.cursor.raw["createdAt"] == timestamp
    assert page.newer.cursor is None


def test_history_page_empty_records_shape():
    page = HistoryPage.from_dict({
        "shape": "records",
        "messages": {},
        "log": [],
        "hasMore": False,
        "older": {"hasMore": False},
        "newer": {"hasMore": False},
    })
    assert page.messages == []
    assert page.oldest is None and page.newest is None


def test_cursor_of_message():
    msg = Message.from_dict({"id": "m9", "createdAt": 1760001300000})
    cursor = Cursor.of(msg)
    assert cursor.id == "m9"
    assert cursor.created_at is not None


def test_search_results_accepts_multiple_keys():
    a = SearchResults.from_dict({"results": [{"id": "r1"}]})
    b = SearchResults.from_dict({"messages": [{"id": "r2"}]})
    assert a.results[0].id == "r1"
    assert b.results[0].id == "r2"


def test_conversation_and_session_models():
    conv = Conversation.from_dict({"id": "c1", "title": "Main", "kind": "main"})
    assert conv.title == "Main"
    assert conv.id == "c1"
    assert Conversation.from_dict({"conversationId": "c2"}).id == "c2"
    assert Conversation.from_dict({"threadId": "c3"}).id == "c3"
    session = SessionInfo.from_dict({"id": "s1", "userId": "u1", "expiresAt": 1799999999999})
    assert session.expires_at is not None
    assert session.user_id == "u1"


def test_page_pointer_defaults():
    pointer = PagePointer.from_dict({})
    assert pointer.has_more is False and pointer.cursor is None


def test_to_dict_roundtrip():
    conv = Conversation.from_dict({"id": "c1", "title": "T", "futureField": 1})
    data = conv.to_dict()
    assert data["id"] == "c1"
    assert conv.raw["futureField"] == 1
