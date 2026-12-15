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
            async for event in poll_events(client, conversation_id=main_id, interval=3.0):
                for message in event.messages:
                    print(f"[{event.kind}] {message.role or 'hark'}: {message.content[:140]}")
                # stop after the agent's first reply
                if event.kind == "message_received" and event.messages and \
                        event.messages[0].role == "assistant":
                    break

        await asyncio.wait_for(
            asyncio.gather(sender(), watcher()), timeout=120
        )


if __name__ == "__main__":
    asyncio.run(main())
