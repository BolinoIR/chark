"""Tests for the polling-based realtime monitor."""

import time
from types import SimpleNamespace

from hark.models import ConversationStatus, HistoryPage
from hark.realtime import RealtimeEvent, RealtimeMonitor, _cursor_for, poll_events


def _records_page(*messages: dict[str, object]) -> HistoryPage:
    records = {str(message["id"]): message for message in messages}
    return HistoryPage.from_dict({
        "shape": "records",
        "messages": records,
        "log": [{"id": message["id"], "kind": "message"} for message in messages],
    })


def test_monitor_detects_assistant_in_updated_records_snapshot(client, monkeypatch):
    user_message = {"id": "user-1", "role": "user", "content": "Hi"}
    assistant_job = {
        "id": "assistant-1", "role": "assistant", "content": "",
        "jobStatus": "running", "isStreaming": True, "triggeredByMessageId": "user-1",
        "timestamp": 1760001000000,
    }
    assistant_job_timestamp_update = {**assistant_job, "timestamp": 1760001001000}
    assistant_answer = {
        **assistant_job, "content": "Hello", "jobStatus": "completed", "isStreaming": False,
    }
    pages = iter([
        _records_page(user_message),
        _records_page(user_message, assistant_job),
        _records_page(user_message, assistant_job_timestamp_update),
        _records_page(user_message, assistant_answer),
        _records_page(user_message, assistant_answer),
    ])
    calls: list[dict[str, object]] = []

    def get_history(_conversation_id: str, **kwargs: object) -> HistoryPage:
        calls.append(kwargs)
        return next(pages)

    monkeypatch.setattr(client.chat, "get_history", get_history)
    monitor = RealtimeMonitor(client, interval=2.0)
    monitor._poll_conversation("conv_main")  # establish a baseline
    monitor._poll_conversation("conv_main")  # empty assistant job record appears
    monitor._poll_conversation("conv_main")  # timestamp-only changes are ignored
    monitor._poll_conversation("conv_main")  # same record is updated with the answer
    monitor._poll_conversation("conv_main")  # unchanged snapshot must not duplicate it

    received = monitor._queue.get_nowait()
    updated = monitor._queue.get_nowait()
    assert received.kind == "message_received"
    assert received.messages[0].id == "assistant-1"
    assert received.messages[0].content == ""
    assert updated.kind == "message_updated"
    assert updated.messages[0].id == "assistant-1"
    assert updated.messages[0].content == "Hello"
    assert monitor._queue.empty()
    assert calls == [{}, {}, {}, {}, {}]  # records snapshots do not use `after`


def test_monitor_status_change(client):
    monitor = RealtimeMonitor(client, interval=2.0, follow_all_conversations=True)
    monitor._last_status = {}
    monitor._poll_status()  # baseline
    assert monitor._queue.empty()

    # same snapshot -> no event
    monitor._poll_status()
    assert monitor._queue.empty()

    # change the remembered snapshot -> event emitted
    monitor._last_status["conv_main"] = {"status": "idle"}
    monitor._poll_status()
    event = monitor._queue.get_nowait()
    assert event.kind == "status_change"
    assert event.conversation_id == "conv_main"


def test_monitor_thread_lifecycle(client):
    monitor = RealtimeMonitor(client, interval=2.0)
    monitor.start()
    assert monitor.is_running
    time.sleep(0.3)
    monitor.stop()
    assert not monitor.is_running


def test_cursor_for():
    assert _cursor_for(None) is None
    cursor = _cursor_for("msg_9")
    assert cursor is not None and cursor.id == "msg_9"


def test_event_str():
    event = RealtimeEvent(kind="message_received", messages=[])
    assert "message_received" in str(event)


async def test_async_poll_events(transport):
    import asyncio

    from hark import AsyncHarkClient
    from hark.realtime import poll_events

    async with AsyncHarkClient(transport=transport, store=None, auto_load_session=False) as client:
        client.import_session_token("good")

        gen = poll_events(client, conversation_id="conv_main", interval=0.05,
                          baseline_on_start=False)
        # Without a baseline the very first poll yields every message as an
        # event; take the first one then stop.
        event = await asyncio.wait_for(gen.__anext__(), timeout=3)
        assert event.kind == "message_received"
        assert event.conversation_id == "conv_main"
        assert event.messages[0].id == "msg_001"
        await gen.aclose()


async def test_async_poll_events_detects_assistant_in_records_snapshot():
    user_message = {"id": "user-1", "role": "user", "content": "Hi"}
    assistant_message = {"id": "assistant-1", "role": "assistant", "content": "Hello"}
    pages = iter([
        _records_page(user_message),
        _records_page(user_message, assistant_message),
    ])
    calls: list[dict[str, object]] = []

    async def get_history(_conversation_id: str, **kwargs: object) -> HistoryPage:
        calls.append(kwargs)
        return next(pages)

    client = SimpleNamespace(chat=SimpleNamespace(get_history=get_history))
    gen = poll_events(client, conversation_id="conv_main", interval=0.01)
    event = await gen.__anext__()
    assert event.kind == "message_received"
    assert event.messages[0].id == "assistant-1"
    assert event.messages[0].role == "assistant"
    assert calls == [{}, {}]  # baseline and update both use full snapshots
    await gen.aclose()


async def test_async_poll_events_emits_update_when_job_record_gets_answer():
    user_message = {"id": "user-1", "role": "user", "content": "Check my server"}
    assistant_job = {
        "id": "assistant-1", "role": "assistant", "content": "",
        "jobStatus": "running", "isStreaming": True, "triggeredByMessageId": "user-1",
    }
    assistant_narrating = {
        **assistant_job,
        "narration": {"line": "Checking recent project changes"},
    }
    assistant_answer = {
        **assistant_narrating,
        "content": "Your server is healthy.",
        "jobStatus": "completed",
        "isStreaming": False,
        "narration": None,
    }
    pages = iter([
        _records_page(user_message),
        _records_page(user_message, assistant_job),
        _records_page(user_message, assistant_narrating),
        _records_page(user_message, assistant_answer),
    ])

    async def get_history(_conversation_id: str, **_kwargs: object) -> HistoryPage:
        return next(pages)

    client = SimpleNamespace(chat=SimpleNamespace(get_history=get_history))
    gen = poll_events(client, conversation_id="conv_main", interval=0.001)
    received = await gen.__anext__()
    activity = await gen.__anext__()
    updated = await gen.__anext__()

    assert received.kind == "message_received"
    assert received.messages[0].content == ""
    assert received.messages[0].job_status == "running"
    assert received.messages[0].is_streaming is True
    assert activity.kind == "message_updated"
    assert activity.messages[0].narration == {"line": "Checking recent project changes"}
    assert updated.kind == "message_updated"
    assert updated.messages[0].id == received.messages[0].id
    assert updated.messages[0].content == "Your server is healthy."
    assert updated.messages[0].job_status == "completed"
    await gen.aclose()


async def test_async_poll_events_can_follow_conversation_status():
    user_message = {"id": "user-1", "role": "user", "content": "Hi"}
    status_responses = iter([
        [ConversationStatus.from_dict({
            "conversationId": "conv_main", "status": "awaiting", "unread": False,
        })],
        [ConversationStatus.from_dict({
            "conversationId": "conv_main", "status": "idle", "unread": False,
        })],
    ])

    async def get_history(_conversation_id: str, **_kwargs: object) -> HistoryPage:
        return _records_page(user_message)

    async def get_status() -> list[ConversationStatus]:
        return next(status_responses)

    client = SimpleNamespace(chat=SimpleNamespace(
        get_history=get_history,
        get_conversation_status=get_status,
    ))
    gen = poll_events(
        client,
        conversation_id="conv_main",
        interval=0.001,
        follow_status=True,
    )
    event = await gen.__anext__()

    assert event.kind == "status_change"
    assert event.conversation_id == "conv_main"
    assert event.payload["status"] == "idle"
    await gen.aclose()
