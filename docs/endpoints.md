# Hark Pro Web API — observed endpoint reference

Base URL: **`https://app.hark.com`** — these are Hark's first-party web-app
HTTP endpoints, served under the **`/api`** prefix and used by its own web
client. Most routes require an authenticated Hark account and use Hark's
normal sign-in/session authentication. This is an observed endpoint reference,
not an official third-party developer API specification or support commitment.
Chark is user-operated, but remains a Python SDK making programmatic HTTP
requests; this reference does not determine how Hark classifies or permits a
particular use. See the [project scope and terms note](index.md).
Auth lives under **`/api/auth`** and is powered by **Better Auth**. Voice
dictation uses a WebSocket at
`wss://app.hark.com/api/dictation/stream` (out of scope for this SDK).

## Verification legend

* ✅ **verified-live** — the route was probed against the real server and
  answered (401/400/405 prove existence; 200 bodies were read).
* 🔍 **verified-bundle** — the route, method and payload were read directly
  from the official web client's JavaScript bundles.
* 🟡 **inferred** — derived from framework conventions (e.g. Better Auth
  defaults) or the client's generic request factories; treat as
  best-effort.

## Conventions

* All bodies are JSON (`Content-Type: application/json`).
* Authenticated calls are cookie-based (`credentials: include`) and must
  carry `Origin: https://app.hark.com` (Better Auth's CSRF check).
* Errors are `{"message": "...", "code": "..."}` with codes such as
  `VALIDATION_ERROR`, `CAPTCHA_REQUIRED`, plus `x-request-id` headers.
* Timestamps are epoch **milliseconds**; ids are opaque strings.
* Region: responses expose `x-hark-region` / `x-hark-served-region`;
  auth routes accept a `hark_region` query parameter.

---

## Authentication — `POST/GET /api/auth/...`

### Better Auth core

| Endpoint | Method | Status | Notes |
| --- | --- | --- | --- |
| `/auth/get-session` | GET | ✅ verified-live | `null` when signed out; `{session, user}` when in |
| `/auth/sign-out` | POST | ✅ verified-live | `{success: true}` |
| `/auth/sign-in/email` | POST | ✅ verified-live | `{email, password}` → `{session, user}`; captcha-gated |
| `/auth/sign-in/email-otp` | POST | ✅ verified-live | `{email, otp}` (email-otp plugin) |
| `/auth/email-otp/send-verification-otp` | POST | ✅ verified-live | `{email, type: "sign-in"}`; captcha-gated |
| `/auth/sign-in/social` | POST | ✅ verified-live | `{provider, callbackURL}` → `{url, redirect}` |
| `/auth/list-sessions` | GET | ✅ verified-live (401) | Better Auth session list |
| `/auth/set-password` | POST | 🔍 verified-bundle | `{newPassword}` |
| `/auth/reset-password` | POST | 🔍 verified-bundle | `{newPassword, token}` |
| `/auth/two-factor/*` | POST | 🟡 inferred | Better Auth standard TOTP routes (e.g. `verify-totp`) |

### Hark custom auth routes

| Endpoint | Method | Status | Notes |
| --- | --- | --- | --- |
| `/auth/account-discovery` | POST | ✅ verified-live | `{identifier}` → `{exists, hasPassword}`; **no captcha** |
| `/auth/phone-number/send-otp` | POST | ✅ verified-live | `{phoneNumber}`; captcha-gated; header `x-hark-signup-route: texting` for iMessage |
| `/auth/phone-number/verify` | POST | 🔍 verified-bundle | `{phoneNumber, code}` |
| `/auth/sign-in/sso` | POST | 🔍 verified-bundle | `{email, loginHint, callbackURL, errorCallbackURL}` → `{url}` |
| `/auth/sso/return/last` | GET | 🔍 verified-bundle | last SSO round-trip |
| `/auth/2fa/methods` | GET | 🔍 verified-bundle | available second factors |
| `/auth/signup-age` / `/auth/signup-card` | POST | 🔍 verified-bundle | age-gate during signup `{identifier, kind, ...}` |
| `/auth/age-check/card` | POST | 🔍 verified-bundle | age-check outcome |
| `/auth/accounts` | GET | ✅ verified-live | account switcher state (`accounts`, active/signed-in IDs) |
| `/auth/accounts/enter` | POST | 🔍 verified-bundle | account switcher `{accountId}`; may rotate session cookies |
| `/auth/account-switch/remember` | POST | 🔍 verified-bundle | `{}` |
| `/auth/desktop-sign-in/redeem` | POST | 🔍 verified-bundle | desktop (Tauri) flow: `{code, verifier, setCookies}` |
| `/auth/one-time-codes` *(app API)* | POST | 🔍 verified-bundle | create a one-time code (`/api/one-time-codes`) |

OAuth error codes observed in bundles: `region_mismatch` (with
`region_retry` + `hark_region` params), `state_mismatch`, `state_lost`,
`internal_server_error`, `user_creation_failed`, `unable_to_link_account`,
`unable_to_get_user_info`, `oauth_code_verification_failed`,
`oauth_provider_not_found`, `region_unavailable`.

---

## Conversations

| Endpoint | Method | Status | Notes |
| --- | --- | --- | --- |
| `/api/conversations` | GET | ✅ verified-live (401) | list all threads (main + Projects) |
| `/api/conversations/main` | GET | ✅ verified-live (401) | `?timezone=…` — main thread snapshot 🔍 |
| `/api/conversations/{id}` | GET | 🔍 verified-bundle | conversation detail; returned 405 for a live Project ID |
| `/api/conversations/status` | GET | ✅ verified-live (401) | → `{statuses: [{conversationId, status, unread, …}]}` 🔍 |
| `/api/conversations/{id}/archive` | POST | 🔍 verified-bundle | |
| `/api/conversations/{id}/unarchive` | POST | 🔍 verified-bundle | |
| `/api/conversations/{id}/viewed` | POST | 🔍 verified-bundle | sent `keepalive` |
| `/api/conversations/{id}/unread` | POST | 🔍 verified-bundle | |
| `/api/conversations/clear` | POST | 🔍 verified-bundle | destructive; `{...}` payload 🟡 |
| `/api/conversations/onboarding/close-tail` | POST | 🔍 verified-bundle | onboarding helper |

**Creating conversations:** no dedicated create endpoint exists in the web
client — Projects are created by asking Hark in chat (it dispatches a
tool). The SDK therefore has no `create_conversation()`; send a message and
let Hark do it, exactly like the app.

A Project is represented by the same `Conversation` model as the main thread.
`chat.list_projects()` filters the conversation list, and conversation-scoped
operations accept a Project's `id` (history, send, archive/unarchive,
mark-read/unread, stop-tool, and realtime monitoring). It accepts
`include_archived=False` to return only active Projects. Creation is currently
performed through Hark in chat; no verified direct create, rename, or delete
endpoint is available to the SDK. `chat.get_conversation(id)` falls back to
the collection response when the per-ID detail route returns 405, which was
observed for a live Project. See [`PROJECTS.md`](PROJECTS.md) for the supported
lifecycle and boundaries.

Named client session stores let scripts keep separate cookie jars for
different accounts (see [`MULTI_SESSION.md`](MULTI_SESSION.md)). Better Auth's
account-switcher endpoints are separate: `auth.list_accounts()` enumerates
accounts available to one signed-in identity, and `auth.switch_account(id)`
changes that client's active account and saves the resulting cookies to its
configured session profile.

---

## Messages

### `GET /api/messages/history` — ✅ verified-live (401), shape 🔍 verified-bundle

Query params:

```
conversationId=<id>    required
v=2                    required (client pins v2)
before=<msgId>&beforeCreatedAt=<ms>    page older than a cursor
after=<msgId>                            page newer than a cursor
around=<msgId>                           page centered on a message
```

Legacy response (snapshot):

```json
{
  "type": "snapshot",
  "data": [ /* Message */ ],
  "hasMore": true,
  "oldestCursor": {"id": "msg_1", "createdAt": 1760001000000},
  "older":  {"cursor": {"id": "msg_1", "createdAt": 1760001000000}, "hasMore": true},
  "newer":  {"cursor": null, "hasMore": false},
  "anchorId": "msg_2",
  "seq": 42,
  "repliedMessages": []
}
```

or (incremental):

```json
{ "type": "patches", "data": [ /* patch ops */ ], "seq": 43, "repliedMessages": [] }
```

Current live responses use the `shape: "records"` envelope. `messages` is an
object keyed by message ID, and `log` supplies display order. The `older` and
`newer` pointers may contain only `hasMore` (no explicit cursor); the SDK
normalizes records to `Message` objects, orders them by `log`, and derives an
edge cursor from the oldest/newest returned record when needed:

```json
{
  "shape": "records",
  "messages": { "<message-id>": { "id": "<message-id>", "role": "user", "content": "...", "timestamp": 1760001000000 } },
  "log": [{ "id": "<message-id>", "kind": "message" }],
  "hasMore": false,
  "older": { "hasMore": false },
  "newer": { "hasMore": false },
  "asks": {},
  "windows": {}
}
```

`timestamp` is epoch milliseconds and is mapped to `Message.created_at`.
Legacy list snapshots and `type: "patches"` responses remain accepted for
compatibility.

In live checks, requesting `after=<user-message-id>` returned an empty records
envelope while a fresh full snapshot already contained the assistant reply.
Realtime polling therefore diffs full snapshots for this shape and retains
cursor polling for legacy response shapes.

Patch ops (from the client's reducer): `message_add {messageId, afterId,
value}`, `message_update {messageId, fields}`, `tool_add / tool_update
{dispatchId, …}`, `panel_update`, `panel_remove`.

Message fields (🔍): `id`, `createdAt/updatedAt` (epoch ms), `dispatchId`,
`toolUseId`, `turnId`, `status`, `jobStatus`, `isStreaming`,
`narration {line}` (assistant activity), `answersPerson`,
`triggeredByMessageId`, `answersMessageIds`, `dispatchedAt`, `parentDispatchId`,
`toolCalls[] {dispatchId, toolName, input, status, request, resolution}`,
`userInputRequest`, `userInputResolution`, `handle`, `query`, `metadata`,
`rendered`, `cursor`/`cursorLive`.

### `POST /api/messages/send` — ✅ verified-live (405 on GET), body 🔍 verified-bundle

Query: `?cid={conversationId}` (mirrors the body's conversation id).

```json
{
  "timezone": "America/Los_Angeles",   // client-local IANA zone
  "conversationId": "conv_main",
  "message": "Book me a table for two on Friday",
  "idempotencyKey": "b4c9…",           // client-generated per send
  "responseMessageId": "…",            // optional: reply context
  "expectedUserId": "…",               // optional guard
  "toolUseId": "…",                    // optional tool follow-up
  "connector": "…",                    // optional connector routing
  "attachments": [ /* … */ ],          // optional
  "replyTo": "msg_123",                // optional
  "acceptHomeCardId": "…",             // optional (Action Buttons)
  "geo": {                             // optional, only when location is on
    "coordinates": {"lat": 0, "lng": 0}, "observedAt": "ISO8601"
    // or {"label": "Home", "region": "US-CA"}
  }
}
```

### Other message routes

| Endpoint | Method | Status | Notes |
| --- | --- | --- | --- |
| `/api/messages/stop-tool` | POST | 🔍 verified-bundle | `{conversationId, dispatchId}` |
| `/api/messages/pause-agent` | POST | 🔍 verified-bundle | pause the running agent |
| `/api/messages/feedback` | POST | 🔍 verified-bundle | `{messageId, reaction}` |
| `/api/messages/{id}/pdf` | GET | 🔍 verified-bundle | message rendered as PDF |
| `/api/search/messages` | GET | ✅ verified-live (401) | `?q=…` |

---

## User & settings

| Endpoint | Method | Status | Notes |
| --- | --- | --- | --- |
| `/api/profile` | GET | ✅ verified-live (401) | profile object |
| `/api/profile` | PUT | 🟡 inferred (verb) / 🔍 body | `{"updates": {...}}` — e.g. `{birthday}`, `{ageCardVerified}` (observed as `profile.update.mutate({updates})`) |
| `/api/preferences/location` | GET/POST | ✅ GET verified-live | `{enabled}` |
| `/api/preferences/marketing-emails` | GET/POST | 🔍 verified-bundle | |
| `/api/preferences/memory` | GET/POST | 🔍 verified-bundle | |
| `/api/training-consent` | POST | 🔍 verified-bundle | model-training consent |
| `/api/sessions` | GET | ✅ verified-live (401) | device sessions (Settings → Devices) |
| `/api/sessions/{id}` | DELETE | 🔍 verified-bundle | revoke one device |
| `/api/sessions` | DELETE | 🔍 verified-bundle | revoke all others |
| `/api/connectors` | GET | ✅ verified-live | configured integration providers and linked accounts |
| `/api/connectors/custom` | GET | ✅ verified-live | user-configured custom connector hosts |
| `/api/managed-credentials` | GET | ✅ verified-live | managed website accounts and login records |
| `/api/feedback` | POST | 🔍 verified-bundle | Settings → Send Feedback |
| `/api/feedback/screenshot/presign` | POST | 🔍 verified-bundle | upload pre-signing |
| `/api/onboarding/prompts` `seen` `typing` | GET/POST | 🔍 verified-bundle | |
| `/api/billing/summary` | GET | ✅ verified-live | plan, billing state, and usage meters |
| `/api/billing/options` | GET | 🔍 verified-bundle | available plans |
| `/api/billing/checkout` | POST | 🔍 verified-bundle | |
| `/api/billing/portal` | POST | 🔍 verified-bundle | Stripe-style portal session |
| `/api/billing/topup/charge` | POST | 🔍 verified-bundle | |
| `/api/billing/auto-topup` (+`/setup`) | GET/POST | 🔍 verified-bundle | |
| `/api/billing/continue-free` | POST | 🔍 verified-bundle | |

`GET /api/billing/summary` returns usage under `meters`. `meters.harkTokens`
contains `dailyUsed`/`dailyLimit`/`dailyResetsAt` and
`poolUsed`/`poolLimit`/`poolResetsAt`; the UI presents the pool meter as the
monthly limit. `meters.perFeature` contains feature-specific count, token, or
duration counters. `settings.get_remaining_usage()` computes remaining
amounts and floored used/remaining percentages without discarding the raw
summary or reset timestamps.

`settings.list_connections()` combines the three read-only Connections page
responses into a `ConnectionInventory`: `connectors` is a list of typed
`Connector` objects, while `custom_connectors`, `managed_accounts`, and
`managed_logins` retain their full response dictionaries for forward
compatibility. The raw endpoint responses are also available on `.raw`.

### Additional surfaces present in the web client (exposed via the generic `client.get/post(...)` escape hatch)

`/api/home/cards` (+`/order`, `/seen`), `/api/home/location`,
`/api/home/weather`, `/api/home/panels/connected`, `/api/connectors/link-sessions`,
`/api/managed-credentials/disconnect`,
`/api/secrets` (CRUD + `/default`, `/billing-address`),
`/api/channel-bindings/*` (Slack/Telegram), `/api/organization` (+`/memory`,
`/memory/files`, `/memory/proposals`, `/skills`, `/mcp-servers`),
`/api/scheduled-tasks`, `/api/shared-skills`, `/api/kernel-profile/delete`,
`/api/browser-flags`, `/api/device/telemetry`, `/api/images/presign`,
`/api/one-time-codes`, `/api/invite` (+`/claim`), `/api/invitations/accept`,
`/api/safebrowsing/check`, `/api/cards/page`, `/api/hark-card/*` (virtual
card: funding, wallet, statements, disputes, …),
`/api/project/{id}/preview-url`, `/api/project/artifact`, `/api/site/{id}`,
`/api/realtime/observability/*`, `/api/otlp/v1/traces|metrics` (telemetry),
`/api/devices/{installId}/live` (desktop heartbeat: POST every 30 s,
DELETE to unregister).

---

## Realtime

The web client's push payload kinds (from the bundles):

```
message_received, question, user_input_required, task_completed (task_result),
managed_login_ready, home_card, order_action_settled
```

Delivery in the browser is Web Push (FCM) + `BroadcastChannel` fan-out to
tabs, with the history endpoint's *patch* responses (see above) as the
delta format. This SDK emulates the push kinds by polling conversation status and message
history. It also emits the SDK-specific `message_updated` event when a
previously seen message record changes (for example, an assistant job record
becoming a completed answer). Async `poll_events(..., follow_status=True)`
also emits `status_change` events containing the raw status record. See
`hark/realtime.py`.

## Schemas as dataclasses

`hark/models.py` maps the wire objects above to dataclasses (`User`,
`SessionInfo`, `Conversation`, `ConversationStatus`, `Connector`,
`ConnectionInventory`, `Message`, `ToolCall`,
`Cursor`, `PagePointer`, `HistoryPage`, `SearchResults`,
`BillingSummary`). Parsing is lenient: known fields are mapped, unknown
fields remain on `.raw`, so Hark adding fields never breaks the SDK.
