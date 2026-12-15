"""Quickstart: sign in with an emailed one-time code and chat with Hark.

Run:
    python examples/quickstart.py you@example.com
"""

import sys

from hark import HarkClient, setup_logging


def main() -> None:
    email = sys.argv[1] if len(sys.argv) > 1 else input("Email: ").strip()
    setup_logging()

    client = HarkClient()

    # 1) Ask Hark to email a sign-in code.
    #    If Hark challenges you (CaptchaRequiredError), either:
    #      - pass captcha_token="<token from your own browser>", or
    #      - use session import instead (examples/session_import.py).
    client.request_login_code(email)

    # 2) Complete the login with the code from your inbox.
    otp = input(f"Code emailed to {email}: ").strip()
    user = client.login(email=email, otp=otp)
    print(f"Signed in as {user.name} <{user.email}>")

    # 3) Chat.
    main_conversation = client.chat.get_main_conversation()
    print(f"Main conversation: {main_conversation.id}")

    client.send_message("Give me a one-line summary of what you can do.")

    print("Recent messages:")
    for message in client.chat.iter_messages(main_conversation.id, limit_pages=1):
        prefix = message.role or message.raw.get("kind", "?")
        print(f"  [{message.created_at}] {prefix}: {message.content[:100]}")

    client.logout()  # signs out and forgets the persisted session


if __name__ == "__main__":
    main()
