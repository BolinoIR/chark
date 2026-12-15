"""Watch the main thread and print events as they happen.

The web app gets push notifications; a Python client polls the same
read-only endpoints instead (see hark/realtime.py). Event kinds mirror the
web app's notification kinds: message_received, user_input_required,
task_completed, ...

Run:
    export HARK_SESSION_TOKEN="<your session cookie value>"
    python examples/realtime_monitor.py
"""

import os
import sys
import time

from hark import HarkClient
from hark.realtime import RealtimeMonitor


def on_event(event) -> None:
    for message in event.messages:
        who = message.role or "hark"
        print(f"[{event.kind}] {who}: {message.content[:140]}")
    if not event.messages:
        print(f"[{event.kind}] conversation={event.conversation_id} {event.payload}")


def main() -> None:
    token = os.environ.get("HARK_SESSION_TOKEN")
    if not token:
        sys.exit("Set HARK_SESSION_TOKEN first.")

    client = HarkClient(session_token=token)
    main_id = client.chat.get_main_conversation().id
    print(f"Watching conversation {main_id} (Ctrl-C to stop)")

    monitor = RealtimeMonitor(
        client,
        conversation_ids=[main_id],
        interval=5.0,
        on_event=on_event,
        follow_all_conversations=True,
    )
    monitor.start()
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        monitor.stop()
        client.close()


if __name__ == "__main__":
    main()
