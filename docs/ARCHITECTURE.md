# Architecture

How the package is organized, how a request travels through it, and how to
extend it.

```
src/hark/
├── __init__.py       public API: HarkClient, AsyncHarkClient, models,
│                     exceptions, session stores, __version__
├── client.py         the two clients + the transport pipeline
│                     (URL building, headers, retries, re-auth, error
│                     mapping, region tracking, persistence hooks)
├── auth.py           SyncAuthService / AsyncAuthService — login flows,
│                     session import/export, Better Auth escape hatch
├── chat.py           SyncChatService / AsyncChatService — conversations,
│                     history paging, send, search, feedback; Projects use the same Conversation ID APIs
├── settings.py       SyncSettingsService / AsyncSettingsService — profile,
│                     preferences, devices, connections, billing, onboarding
├── realtime.py       RealtimeMonitor (thread) + async poll_events() —
│                     polling-based emulation of the web app's push kinds
├── models.py         lenient dataclass models (from_dict keeps .raw)
├── exceptions.py     HarkError hierarchy
├── utils.py          backoff/jitter, Retry-After parsing, session stores
│                     (keyring/file), ServiceBase, logging setup
└── py.typed          PEP 561 marker
```

## Design principles

1. **One transport, many thin services.** All HTTP behavior lives in
   `client.py`. Services (`auth`, `chat`, `settings`) are endpoint mappers
   that delegate every request through
   `ServiceBase._request_json/_request_bytes` back to the client. A new
   endpoint family is a new service or a few lines in an existing one —
   never a change to retry/error logic.
2. **Sync and async are first-class twins.** Each service has a `Sync…`
   and `Async…` class; the clients share `_ClientBase` for configuration,
   URL building, error mapping and persistence, so behavior cannot drift
   between the two flavors.
3. **Lenient models.** Hark's web API is undocumented and versionless. Models map
   known fields and keep the full document on `.raw`. History parsing accepts
   legacy list snapshots and the current `shape="records"` envelope.
4. **Honest capability boundaries.** Anything the web client cannot do
   without a browser (captcha solving, Web Push) is surfaced as a clear
   error or an explicitly polling-based alternative — never faked or
   bypassed.

## Request pipeline

```
 service method (e.g. chat.send_message)
        │
        ▼
 ServiceBase._request_json ──► HarkClient._request_raw
        │
        ├─ build URL: https://app.hark.com/api + path
        ├─ merge headers: User-Agent, Origin, Referer, Content-Type,
        │  request-specific (e.g. x-captcha-response)
        ├─ region: add hark_region=… on /auth/* when client(region=…)
        ▼
 httpx (sync Client / AsyncClient) — cookies, timeout
        │
        ▼
 response ── record x-hark-served-region
        │
        ├─ 2xx ──────────────────────────────► parse JSON ──► models
        ├─ 401 (non-auth route):
        │      verify session once (get-session)
        │      ├─ still valid ─► retry request once
        │      ├─ persisted jar changed ─► reload cookies, retry once
        │      └─ dead ─► SessionExpiredError
        ├─ 429: wait per Retry-After (else backoff+jitter) ─► retry
        ├─ 502/503/504 (idempotent verbs): backoff+jitter ─► retry
        ├─ timeout/transport error (GET): backoff+jitter ─► retry
        └─ other non-2xx ─► exceptions hierarchy
             400→ValidationError  403+CAPTCHA_REQUIRED→CaptchaRequiredError
             403→PermissionDeniedError  404→NotFoundError
             429→RateLimitError(retry_after)  5xx→ServerError
```

Retry policy details: `max_retries` attempts *after* the first try; backoff
is exponential (`backoff_base * 2^attempt`, capped at `backoff_cap`) with
±25% jitter; mutating POSTs are never replayed on 5xx (message sends are
safe to retry at a higher level because they carry `idempotencyKey`, same
as the web client).

## Session lifecycle

```
 login / import_session_token
        │
        ▼
 httpx cookie jar  ──save_session()──►  SessionStore
        ▲                                     │
        └──── auto-load on HarkClient() ◄─────┘

 401 mid-flight ─► get-session check ─► reload store if it changed
                ─► still bad ─► SessionExpiredError (caller re-imports)
 logout ─► POST /api/auth/sign-out ─► clear jar ─► clear store
```

Stores: `KeyringSessionStore` (OS keyring via the optional `keyring`
extra; auto-fallback) and `FileSessionStore` (`~/.hark/session.json`,
mode 0600). Both serialize the full cookie jar — including Cloudflare
cookies — as plain JSON. `session_name=` selects an independent keyring
entry and file fallback, so multiple clients can keep separate accounts
active concurrently. `auth.switch_account()` instead changes the account
inside one client's current profile.

## Realtime design

The browser gets push via FCM/Web Push; a Python client cannot and should
not impersonate that. `realtime.py` polls `/conversations/status` for state
changes and `/messages/history` for new messages. Legacy history shapes use
`after` cursor polling; the current `shape="records"` response is polled as a
full snapshot and diffed by message ID and record state. This detects both new
assistant replies and updates to existing job records (`jobStatus`,
`isStreaming`, and `narration.line`), emitting `message_updated` when a seen
record changes. Live checks found that an `after` request can return an empty
records envelope even when the full snapshot already contains the assistant
reply. Interval defaults to 5 s with about 20% jitter; polls are authenticated
GETs.

Projects are `Conversation` records too. `chat.list_projects()` filters the
conversation list; history, send, archive, and other conversation-scoped
methods accept a Project ID. `get_conversation()` falls back to the collection
if the per-ID route returns 405 for a Project. Project creation is initiated
through Hark in chat because no direct creation endpoint has been verified.

## Extending

* **New endpoint (existing family):** add a method to the service, e.g.
  `self._request_json("POST", "/widgets", json=payload)`. That is the whole
  change — retries, errors, logging and cookies come along.
* **New family:** create `widgets.py` with `SyncWidgetService(ServiceBase)`
  + async twin, add `self.widgets = SyncWidgetService(self)` in both
  clients, export in `__init__.py`, document in `docs/endpoints.md`.
* **Ad-hoc:** `client.get("/home/weather")`, `client.post("/feedback", json={…})`
  work against any `/api/…` path today.
* **New model:** subclass `HarkModel` in `models.py`; wire timestamps via
  `_datetime_fields_`.

## Testing

`tests/` runs the whole surface against an `httpx.MockTransport` fake of
the API (same paths, headers, cookies, status codes as observed live),
including: OTP login flow with captcha rejection, session persistence
round-trips, 401 re-auth, 429 Retry-After retry, 5xx retry semantics for
GET vs POST, cursor paging, and the realtime diffing logic.
