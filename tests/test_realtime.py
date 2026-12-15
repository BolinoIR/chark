"""Tests for the polling-based realtime monitor."""

import time

from hark.realtime import RealtimeEvent, RealtimeMonitor, _cursor_for


def test_monitor_emits_new_messages(client):
    monitor = RealtimeMonitor(client, interval=2.0)
    monitor._conversation_ids = ["conv_main"]
    monitor._last_seen = {"conv_main": None}
    # baseline cycle (first poll sets the baseline, no events)
    monitor._poll_conversation("conv_main")
    assert monitor._last_seen["conv_main"] == "msg_003"

    # no new messages -> no events
    monitor._poll_conversation("conv_main")
    assert monitor._queue.empty()

    # pretend only msg_003 existed before; the after-poll returns [] (mock
    # returns messages with id > after), so simulate a new message by
    # lowering the baseline
    monitor._last_seen["conv_main"] = "msg_001"
    monitor._poll_conversation("conv_main")
    events = []
    while not monitor._queue.empty():
        events.append(monitor._queue.get())
    assert events, "expected events after baseline moved back"
    kinds = [e.kind for e in events]
    assert "message_received" in kinds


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
