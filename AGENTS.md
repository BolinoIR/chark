# Agent guide

## Project

This repository is an independent, user-operated Python SDK for Hark Pro's
first-party, publicly reachable, authenticated web-app API. It uses Hark's
normal sign-in/session authentication and is intended for user-initiated
actions on accounts the user is authorized to access, not for account sharing,
unattended bots, or evading usage limits. Python 3.10+ is supported. Runtime
dependencies are intentionally small (`httpx`; `typing_extensions` on Python
3.10). Sync and async clients are first-class API twins.

## Where to work

* `src/hark/client.py` — sync/async HTTP lifecycle, sessions, retries, errors.
* `src/hark/auth.py` — authentication, session/account switching.
* `src/hark/chat.py` — conversations, Projects, history, sends, messages.
* `src/hark/settings.py` — profile, preferences, connections, billing.
* `src/hark/models.py` — typed dataclasses; unknown server fields stay in `.raw`.
* `src/hark/realtime.py` — polling monitor and async event generator.
* `tests/` — `httpx.MockTransport` fixtures and regression tests.
* `docs/endpoints.md` — endpoint inventory and evidence status.
* `docs/AUTH.md`, `docs/MULTI_SESSION.md`, `docs/PROJECTS.md` — auth and
  lifecycle guidance.

## Endpoint and security rules

1. Read the existing service/model/tests before changing behavior. Reuse the
   shared request pipeline; do not make a parallel HTTP client in a service.
2. The Hark web-app API is first-party and publicly reachable, but undocumented
   as a third-party developer API, and can change. Distinguish live-verified routes,
   bundle-verified routes, and inference in code/docs. Do not invent routes,
   payload fields, or successful outcomes to fill a feature gap.
3. Use only a user's normal authenticated session. Never bypass CAPTCHA,
   usage limits, or other controls. Do not use the project for account sharing
   or for evading plan/usage restrictions. Never commit tokens, cookies,
   account data, or live response fixtures. Do not print credentials in tests
   or examples.
4. Live checks should be read-only unless the user explicitly authorizes a
   specific action. Prefer mock tests for writes; a message send is a real
   account-side action.
5. Hark Projects are `Conversation` records. Existing history/send/archive/read
   methods accept Project IDs. Creation is assistant-mediated; no direct
   create/rename/hard-delete route is verified. See `docs/PROJECTS.md`.
6. Multi-account profiles (`session_name`) are independent clients/stores.
   `auth.switch_account()` instead changes one client's identity. Keep these
   concepts distinct; see `docs/MULTI_SESSION.md`.

## Change discipline

* Keep sync/async behavior aligned and update tests for both when practical.
* Preserve public API compatibility. Document unavoidable breaking changes.
* Update README and relevant docs/examples whenever public behavior changes.
* Do not make blanket claims that all uses are legal or Hark-authorized.
  Current Hark terms restrict automated access unless explicitly permitted;
  distinguish the intended user-operated client use from unattended
  automation, and point readers to current terms for their intended use.
* Do not delete tests to conceal a failure. Add a regression test for fixes.
* Before finishing, run:

  ```powershell
  .venv\Scripts\python.exe -m pytest -q
  .venv\Scripts\ruff.exe check src tests
  .venv\Scripts\mypy.exe src/hark
  git diff --check
  ```

* Commit or push only when explicitly requested by the user.
