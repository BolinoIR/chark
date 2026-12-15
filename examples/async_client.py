"""Async usage: the same SDK, await-flavored.

Run:
    export HARK_SESSION_TOKEN="<your session cookie value>"
    python examples/async_client.py
"""

import asyncio
import os

from hark import AsyncHarkClient
from hark.realtime import poll_events


async def main() -> None:
    token = os.environ.get("HARK_SESSION_TOKEN")
    if not token:
        raise SystemExit("Set HARK_SESSION_TOKEN before running this example.")
    async with AsyncHarkClient(session_token=token) as client:
        me = await client.get_current_user()
        print(f"Signed in as {me.name}")

        # Send and poll concurrently.
        main_conversation = await client.chat.get_main_conversation()
        main_id = (
            main_conversation.id
            or main_conversation.raw.get("conversationId")
            or main_conversation.raw.get("threadId")
        )
        if not main_id:
            raise RuntimeError("The main conversation response did not include a conversation ID.")
        main_id = str(main_id)

        async def sender() -> None:
            await asyncio.sleep(0.5)
            await client.send_message("What can you help me with today?")

        async def watcher() -> None:
            async for event in poll_events(
                client, conversation_id=main_id, interval=3.0, follow_status=True
            ):
                if event.kind == "status_change":
                    print(f"[status_change] {event.payload}")
                    continue
                reply_ready = False
                for message in event.messages:
                    if message.role == "assistant":
                        narration_line = (
                            message.narration.get("line") if message.narration else None
                        )
                        if message.content and message.is_streaming is not True:
                            print(f"[{event.kind}] assistant: {message.content}")
                        elif isinstance(narration_line, str) and narration_line.strip():
                            print(f"[assistant_activity] {narration_line}")
                        elif message.content:
                            print("[assistant_activity] streaming answer")
                        else:
                            activity = []
                            if message.job_status:
                                activity.append(f"job={message.job_status}")
                            if message.is_streaming:
                                activity.append("streaming")
                            activity.extend(
                                f"{call.tool_name or 'tool'}={call.status or 'active'}"
                                for call in message.tool_calls
                            )
                            print(f"[assistant_activity] {', '.join(activity) or 'Hark is working'}")
                        reply_ready = bool(message.content.strip()) and message.is_streaming is not True
                    else:
                        print(f"[{event.kind}] {message.role or 'hark'}: {message.content}")
                # Empty assistant job records are progress, not the final reply.
                if reply_ready:
                    break

        await asyncio.wait_for(
            asyncio.gather(sender(), watcher()), timeout=120
        )


if __name__ == "__main__":
    asyncio.run(main())
