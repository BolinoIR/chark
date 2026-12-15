# hark-pro-sdk (unofficial)

An unofficial, community Python client library for **Hark Pro** — the personal
AI assistant at [hark.com](https://hark.com) / [app.hark.com](https://app.hark.com).

> **Not affiliated with Hark.** This SDK wraps the same private REST API the
> official web client uses, for **authenticated access to your own account
> only**. It intentionally implements no mechanism to bypass authentication,
> captchas, rate limits or any other security measure — see
> [Scope & ethics](#scope--ethics).

The API surface was reverse-engineered from the official web client's
JavaScript bundles and verified against the live servers (December 2026).
Every endpoint, header and auth flow in this SDK is documented with its
verification status in [`docs/endpoints.md`](docs/endpoints.md).

---

## Features

| Area | What you get |
| --- | --- |
| **Auth** | Email one-time-code login, email+password, phone (SMS), OAuth (Google/Apple) & SSO URL generation, session import, session persistence (OS keyring or 0600 file), automatic re-auth on 401, logout |
| **Chats** | List conversations (main thread + Projects), conversation metadata, cursor-paginated message history, send messages (idempotent), stop tool runs, pause agent, reactions/feedback, message-PDF export, full-text search, archive/unarchive, mark read/unread, clear |
| **User** | Current user, profile get/update |
| **Settings** | Location / marketing-email / memory preferences, training consent, device session management (list, revoke, revoke-others), billing summary/options/portal, onboarding, feedback — plus a generic `client.get()/post()/put()/delete()` escape hatch for anything new |
| **Realtime** | Polling-based monitor emitting the web app's event kinds (`message_received`, `user_input_required`, `task_completed`, …) |
| **Reliability** | Retries with `Retry-After` + jittered exponential backoff, timeouts, full exception hierarchy, structured logging, sync **and** asyncio clients |

## Installation

For copying a browser session cookie into the SDK, see the optional [local Chrome extension](extensions/chrome/README.md).

```bash
pip install hark-pro-sdk            # core (httpx; typing_extensions on Python 3.10)
pip install "hark-pro-sdk[keyring]" # + OS keyring session storage
```

From source:

```bash
git clone https://github.com/BolinoIR/hark
cd hark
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

# Projects are conversations too
for conv in client.chat.list_conversations():
    print(conv.id, conv.title, conv.raw.get("kind"))

# Search, archive, react, export
client.chat.search_messages("dentist")
client.chat.archive_conversation("conv_xxx")
client.chat.react("msg_123", "thumbs_up")
open("msg.pdf", "wb").write(client.chat.get_message_pdf("msg_123"))
```

### Realtime monitoring (polling-based)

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

## Scope & ethics

This SDK is a convenience wrapper for **your own authenticated account**:

* ✅ same endpoints, headers and auth flows the official web client uses
* ✅ respects captchas (surfaces `CaptchaRequiredError`, accepts a token you
  mint in your own browser), rate limits (`Retry-After` honored) and session
  rules
* ❌ no scraping of other users' data, no auth bypass, no automation that
  defeats Hark's security mechanisms
* ⚠️ Hark's private API can change at any time without notice; this is an
  unofficial project and Hark's Terms of Service apply to your usage. Check
  them before automating.

If Hark ships an official public API, prefer it.

## Documentation

* [`docs/AUTH.md`](docs/AUTH.md) — authentication deep-dive: flows, cookies,
  captcha, session import, keyring storage, security notes
* [`docs/endpoints.md`](docs/endpoints.md) — every discovered endpoint with
  methods, request/response schemas and **verification status**
* [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — module map, transport
  pipeline, how to add endpoints
* [`examples/`](examples/) — quickstart, session import, realtime monitor,
  async

## Development

```bash
pip install -e ".[dev]"
pytest                # 60+ tests against a mock of the real API surface
ruff check src tests  # lint
mypy src              # type-check
```

## License

MIT — see [LICENSE](LICENSE).
