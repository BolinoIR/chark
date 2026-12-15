"""Use separate saved Hark sessions in one process.

Optional first-run bootstrap tokens (copied from each account's own browser)::

    $env:HARK_PERSONAL_SESSION_TOKEN = "..."
    $env:HARK_WORK_SESSION_TOKEN = "..."
    python examples/multi_session.py

After saving, the named profiles can be loaded on later runs without tokens.
"""

from __future__ import annotations

import os

from hark import HarkClient


def _client_for_profile(name: str, token_variable: str) -> HarkClient:
    """Open a named session, optionally importing and persisting its token."""
    token = os.environ.get(token_variable)
    client = HarkClient(session_name=name, session_token=token)
    if token:
        client.save_session()
    return client


def main() -> None:
    """Load two isolated account profiles and print their usage summaries."""
    personal = _client_for_profile("personal", "HARK_PERSONAL_SESSION_TOKEN")
    work = _client_for_profile("work", "HARK_WORK_SESSION_TOKEN")
    with personal, work:
        for label, client in (("personal", personal), ("work", work)):
            user = client.get_current_user()
            usage = client.settings.get_remaining_usage()
            print(f"[{label}] signed in as {user.email or user.name or 'Hark user'}")
            for period in ("daily", "monthly"):
                meter = usage.get("hark_tokens", {}).get(period)
                if not meter or meter.get("remaining") is None:
                    print(f"  {period}: usage not reported")
                    continue
                print(
                    f"  {period}: {meter['remaining']:,} tokens remaining "
                    f"({meter['used_percent']}% used)"
                )


if __name__ == "__main__":
    main()
