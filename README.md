# Chark SDK

[![PyPI version](https://img.shields.io/pypi/v/chark)](https://pypi.org/project/chark/)
[![Python versions](https://img.shields.io/pypi/pyversions/chark)](https://pypi.org/project/chark/)
[![Documentation](https://img.shields.io/badge/docs-Furo-blue)](https://chark.protobuf.lol/)
[![License](https://img.shields.io/github/license/BolinoIR/chark)](LICENSE)

An independent Python client library for **Hark Pro**, the personal AI
assistant at [hark.com](https://hark.com) / [app.hark.com](https://app.hark.com).

Chark is an independent, user-operated client for Hark Pro. It calls Hark's
first-party web-app endpoints at `app.hark.com`—the same-origin `/api` routes
used by Hark's own web client—and uses Hark's normal sign-in/session
authentication. It does not bypass or replace Hark's authentication system.

The account holder chooses and initiates client operations; Chark is not a
hosted Hark service or an autonomous agent. It is still a Python SDK making
programmatic HTTP requests, so Hark may classify a particular use under its
rules for scripts or automated access. Here, *publicly reachable* describes
network accessibility; it does **not** mean Hark publishes or supports these
routes as a third-party developer API. Chark is not affiliated with or
endorsed by Hark.

The API behavior documented here was observed in the web client and checked
against live responses (December 2026). See
[`docs/endpoints.md`](docs/endpoints.md) for endpoint details and verification
status.

---

## Features

| Area | What you get |
| --- | --- |
| **Auth** | Email one-time-code login, email+password, phone (SMS), OAuth (Google/Apple) & SSO URL generation, named multi-account session profiles, Better Auth account switching, automatic re-auth on 401, logout |
| **Chats** | List conversations and Projects, cursor-paginated message history, send messages (idempotent), stop tool runs, pause agent, reactions/feedback, message-PDF export, full-text search, archive/unarchive, mark read/unread, clear |
| **User** | Current user, profile get/update |
| **Settings** | Preferences, device sessions, connected integrations and managed accounts, daily/monthly remaining usage, billing, onboarding, feedback — plus a generic `client.get()/post()/put()/delete()` escape hatch |
| **Realtime** | Polling monitor for new and updated assistant records (`message_received`, `message_updated`, `user_input_required`, `task_completed`, …) |
| **Reliability** | Retries with `Retry-After` + jittered exponential backoff, timeouts, full exception hierarchy, structured logging, sync **and** asyncio clients |

## Installation

For copying a browser session cookie into the SDK, see the optional [local Chrome extension](extensions/chrome/README.md).

```bash
pip install chark                    # core (httpx; typing_extensions on Python 3.10)
pip install "chark[keyring]"         # + OS keyring session storage
```

API documentation: **[chark.protobuf.lol](https://chark.protobuf.lol/)**. For
contributors building the documentation locally, install `.[docs]` and run
`sphinx-build -W --keep-going -b html docs docs/_build/html`.

From source:

```bash
git clone https://github.com/BolinoIR/chark
cd chark
pip install -e ".[dev]"
```

Requires Python 3.10+.

## Quickstart

### Option A — email one-time code (interactive)

```python
from hark import HarkClient

client = HarkClient()

client.request_login_code("you@example.com")   # Hark emails a code
# If Hark asks for a captcha, pass a token from your own browser:
# client.request_login_code("you@example.com", captcha_token="...")

client.login(email="you@example.com", otp="424242")
print(client.get_current_user())
```

### Option B — session import (headless, recommended)

```python
from hark import HarkClient

# Copy the `__Secure-hark.session_token` cookie from your logged-in browser
# (see docs/AUTH.md for a 60-second guide with screenshots-in-words).
client = HarkClient(session_token="PASTE_TOKEN_HERE")
print(client.get_current_user().email)
```

### Using the chat

```python
main = client.chat.get_main_conversation()

# Send a message (auto-resolves the main thread, adds an idempotency key)
client.send_message("What's on my plate today?")

# Walk the whole history (cursor pagination is handled for you)
for message in client.chat.iter_messages(main.id):
    print(message.created_at, message.role or "?", message.content[:80])

# Newer-than-X updates (what the web app's live view uses)
page = client.chat.get_history(main.id, after=page.newest)

# Projects are conversations; the same history/send/archive methods work by ID
for project in client.chat.list_projects():
    print(project.id, project.title)
    history = client.chat.get_history(project.id)
    client.send_message("Summarize this project", conversation_id=project.id)

# Archive a project only when you choose to:
# client.chat.archive_conversation(project_id)

# Project creation is initiated through Hark chat (there is no direct create endpoint).
# Ask Hark, wait for its confirmation, then refresh the list:
# client.send_message('Create a Project called "Trip Planning" for my next vacation.')
projects = client.chat.list_projects()

# Search, archive, react, export
client.chat.search_messages("dentist")
client.chat.archive_conversation("conv_xxx")
client.chat.react("msg_123", "thumbs_up")
open("msg.pdf", "wb").write(client.chat.get_message_pdf("msg_123"))
```

### Connections and usage

```python
connections = client.settings.list_connections()
for connector in connections.connectors:
    print(connector.display_name, connector.connected, connector.accounts)
for account in connections.managed_accounts:
    print(account.get("domain"), account.get("status"))

usage = client.settings.get_remaining_usage()
daily = usage["hark_tokens"]["daily"]
monthly = usage["hark_tokens"]["monthly"]
if daily["remaining"] is not None:
    print(f"Daily: {daily['remaining']:,} tokens remaining ({daily['used_percent']}% used)")
if monthly["remaining"] is not None:
    print(f"Monthly: {monthly['remaining']:,} tokens remaining ({monthly['used_percent']}% used)")
```

`list_connections()` combines the provider connectors, custom connectors, and
managed account/login records shown on Hark's Connections page. The raw
responses remain available as `connections.raw`. Usage counters and reset
timestamps come from the billing summary; per-feature meters are also returned
when Hark includes them.

To print usage using your existing authenticated session, run
`python examples/usage.py`. It uses `HARK_SESSION_TOKEN` when set; otherwise,
the SDK loads its saved session from the configured session store.

For separate simultaneously active accounts and the in-app account switcher,
see [`docs/MULTI_SESSION.md`](docs/MULTI_SESSION.md). Project operations and
unsupported lifecycle actions are covered in [`docs/PROJECTS.md`](docs/PROJECTS.md).

### Realtime monitoring (polling-based)

In addition to new messages, `poll_events()` and `RealtimeMonitor` emit
`message_updated` when an existing history record changes. Assistant job
records expose `job_status`, `is_streaming`, and `narration` (for example,
“Checking recent project changes”); empty assistant records are activity
updates, not necessarily the final answer. Pass `follow_status=True` to
`poll_events()` to include status-endpoint changes and their raw payloads.

```python
from hark.realtime import RealtimeMonitor

monitor = RealtimeMonitor(
    client,
    interval=5.0,
    on_event=lambda event: print(event.kind, event.messages[:1]),
)
monitor.start()
...
monitor.stop()
```

### Async

```python
import asyncio
from hark import AsyncHarkClient

async def main():
    async with AsyncHarkClient(session_token=TOKEN) as client:
        me = await client.get_current_user()
        await client.send_message("Summarize my day")
        messages = await client.chat.iter_messages("conv_main")
        print(messages[-1].content)

asyncio.run(main())
```

More runnable scripts in [`examples/`](examples/).

## Session persistence

The first client that logs in saves the session automatically (OS keyring
when available, otherwise `~/.hark/session.json` with `0600` permissions).
Later clients pick it up automatically:

```python
client = HarkClient()          # loads the saved session
client.auth.get_session()      # -> (User, SessionInfo) or None
client.save_session()          # persist explicitly
client.clear_session()         # forget it
```

## Error handling

```python
from hark import (
    HarkError, SessionExpiredError, CaptchaRequiredError,
    RateLimitError, NotFoundError, ValidationError,
)

try:
    client.chat.get_conversation("missing")
except NotFoundError:
    ...
except SessionExpiredError:
    client = HarkClient(session_token=get_fresh_token())  # re-import
except RateLimitError as exc:
    wait = exc.retry_after  # seconds, when the server sent Retry-After
except HarkError:
    ...
```

## Reliability behavior

* **Retries** — 429 (honoring `Retry-After`, falling back to jittered
  exponential backoff), 502/503/504 on idempotent verbs, connection/timeouts
  on GET. Mutating POSTs are *never* blindly replayed (message sends carry a
  client-generated `idempotencyKey` exactly like the web client).
* **Automatic re-authentication** — on a 401 the client verifies the session
  once, reloads the persisted cookie jar if another device refreshed it, and
  retries the request once before raising `SessionExpiredError`.
* **Timeouts** — 30 s default (10 s connect), configurable.
* **Logging** — everything under the `hark` logger; secrets are always masked.

```python
from hark import HarkClient, setup_logging
import logging
setup_logging(logging.DEBUG)
client = HarkClient(max_retries=5, backoff_base=0.25, region="us")
```

## API status and terms of use

Chark uses Hark Pro's publicly reachable, authenticated web API—the HTTP
endpoints served by `app.hark.com` and used by Hark's own web client. The
endpoints are internet-reachable, but they are not an officially documented or
supported third-party developer API. Their behavior can change without notice.

Chark is intended to act through the Hark account and credentials supplied by
the account holder, with the account holder initiating each operation. It does
not bypass authentication, CAPTCHA, rate limits, or other access controls, and
it surfaces those controls to the caller. The intended user-directed use is
distinct from unattended bots, scraping, or bulk automation, but does not
determine how Hark classifies a particular programmatic use.

Chark is not for sharing Hark accounts or session tokens, or for using multiple
accounts to bypass usage limits, plan restrictions, or other Hark controls.
Multi-session support is for one user managing separate accounts they are
authorized to access.

As checked on December 15, 2026, Hark's [Terms of Service](https://hark.com/terms)
(last updated December 1, 2026) restrict access through automated measures,
including scripts, unless explicitly permitted. That clause may be relevant to
some uses of software clients, but this project is intended for user-directed
account actions, not unattended automation. Whether a particular user-directed
client use falls within the terms depends on the use and Hark's current
policies; the SDK itself cannot settle that question.

Public reachability, account ownership, and valid credentials alone do not
settle either contractual permission or legal status. Contract terms and
applicable law are separate considerations, and laws can depend on the facts
and jurisdiction. This project does not claim that every possible use is
lawful or Hark-authorized, nor that ordinary user-directed use is
categorically illegal. Check the current terms and applicable law for your
intended use, and ask Hark for permission if the terms do not clearly allow it.
If Hark provides an official developer API for this use, prefer that supported
interface.

## Documentation

* [`docs/AUTH.md`](docs/AUTH.md) — authentication deep-dive: flows, cookies,
  captcha, session import, keyring storage, security notes
* [`docs/MULTI_SESSION.md`](docs/MULTI_SESSION.md) — named sessions and account switching
* [`docs/PROJECTS.md`](docs/PROJECTS.md) — Project conversation lifecycle and limits
* [`docs/endpoints.md`](docs/endpoints.md) — every discovered endpoint with
  methods, request/response schemas and **verification status**
* [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — module map, transport
  pipeline, how to add endpoints
* [`CHANGELOG.md`](CHANGELOG.md) — release notes
* [`examples/`](examples/) — quickstart, session import, realtime monitor,
  async

## Development

```bash
pip install -e ".[dev]"
pytest                # tests against a mock of the Hark web API surface
ruff check src tests  # lint
mypy src              # type-check
```

## License

MIT — see [LICENSE](LICENSE).
