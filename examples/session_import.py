"""Headless session import: use your browser's session cookie with the SDK.

No captcha, no browser automation — this is the recommended way to run
scripts against your own account.

Steps:
  1. Sign in at https://app.hark.com in your browser.
  2. DevTools -> Application -> Cookies -> https://app.hark.com
  3. Copy the value of `__Secure-hark.session_token`.
  4. Export it and run:
       export HARK_SESSION_TOKEN="<pasted value>"
       python examples/session_import.py
"""

import os
import sys

from hark import HarkClient


def main() -> None:
    token = os.environ.get("HARK_SESSION_TOKEN")
    if not token:
        sys.exit("Set HARK_SESSION_TOKEN first (see this file's docstring).")

    client = HarkClient(session_token=token)

    me = client.get_current_user()
    print(f"Signed in as {me.name} <{me.email or 'no email on file'}>")

    # Everything the web client can do with your own account:
    for conversation in client.chat.list_conversations():
        print(f"- {conversation.id}: {conversation.title!r} "
              f"(kind={conversation.raw.get('kind', '?')}, "
              f"archived={conversation.raw.get('archived', False)})")

    main_id = client.chat.get_main_conversation().id
    page = client.chat.get_history(main_id)
    print(f"\nMain thread has {len(page.messages)} messages on this page "
          f"(hasMore={page.has_more}).")

    if page.messages:
        last = page.newest
        print(f"Last message: {last.content[:120]!r}")

        # Fetch anything newer than the last message (live-update pattern).
        fresh = client.chat.get_history(main_id, after=last)
        print(f"Messages newer than that: {len(fresh.messages)}")

    # Persist for next time (keyring when available, else ~/.hark/session.json)
    client.save_session()
    print("Session saved.")


if __name__ == "__main__":
    main()
