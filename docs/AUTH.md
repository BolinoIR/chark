# Authentication

How the official Hark Pro web client authenticates, and how this SDK maps
onto it. Everything below was verified against `app.hark.com` in
December 2026 unless marked *inferred*.

## The platform's auth stack

| Piece | What Hark uses | Where it lives |
| --- | --- | --- |
| Auth framework | **Better Auth** (server + client SDK) | mounted at `https://app.hark.com/api/auth/*` |
| Session | httpOnly **cookie** (`__Secure-hark.session_token`, observed live; legacy SDK compatibility name `better-auth.session_token`) | whole `hark.com` domain |
| CSRF | **Origin check** — the browser sends `Origin: https://app.hark.com`; there is no CSRF token | every mutating request |
| Anti-abuse | **Cloudflare Turnstile** — invisible challenge solved in the browser, token sent as the `x-captcha-response` header | credential flows (OTP send, password sign-in, phone OTP) |
| OAuth | Google / Apple ("Continue with …") via Better Auth `sign-in/social` | browser redirect |
| SSO | SAML / OpenID Connect for organizations via `sign-in/sso` | browser redirect |
| 2FA | TOTP (+ custom `/api/auth/2fa/methods`) | after password sign-in |
| Regions | Accounts are partitioned by region; responses carry `x-hark-served-region` (e.g. `us`); auth accepts a `hark_region` query param | edge |

The SDK replicates the *headers and flows* the browser sends
(`Origin`/`Referer`, JSON bodies, `credentials: include` semantics via
httpx's cookie jar) — it does not, and cannot, forge anything.

## Login methods in this SDK

### 1. Email + one-time code

```python
client = HarkClient()
client.request_login_code("you@example.com")          # sends the code
client.login(email="you@example.com", otp="424242")   # verifies it
```

Wire calls (Better Auth `email-otp` plugin):

```
POST /api/auth/email-otp/send-verification-otp   {"email": "...", "type": "sign-in"}
POST /api/auth/sign-in/email-otp                 {"email": "...", "otp": "..."}
```

**Captcha:** the send-OTP call usually requires a Turnstile solution. If
so, the SDK raises `CaptchaRequiredError` — it never tries to defeat the
challenge. To use this flow programmatically, pass a token you minted in
*your own* browser on the login page:

```python
client.request_login_code("you@example.com", captcha_token="<cf-turnstile-token>")
```

### 2. Email + password

```python
client.login(email="you@example.com", password="s3cret")
```

```
POST /api/auth/sign-in/email   {"email": "...", "password": "..."}
```

Also captcha-gated from untrusted contexts; same `captcha_token` parameter.
If the account has 2FA, the server returns a two-factor challenge — handle
it via the escape hatch:

```python
client.auth.raw_auth_call("POST", "/two-factor/verify-totp", json={"code": "123456"})
```

### 3. Phone (SMS / iMessage)

```python
client.request_login_code(phone="+15551234567")
client.login(phone="+15551234567", code="4242")

# underlying calls:
# POST /api/auth/phone-number/send-otp   {"phoneNumber": "+15551234567"}
# POST /api/auth/phone-number/verify     {"phoneNumber": "...", "code": "..."}
```

### 4. OAuth (Google / Apple) and SSO — URL generation

```python
url = client.auth.social_sign_in_url("google")   # or "apple"
print(url)   # open this in your browser

url = client.auth.sso_sign_in_url("you@company.com")
```

The consent screen lands the session cookie in the *browser*, not in the
SDK. After completing it, copy the session cookie (next section) into the
SDK. There is deliberately no localhost-redirect interception: Hark's
OAuth `callbackURL` must stay on `app.hark.com`.

### 5. Session import (recommended for headless use)

The most robust headless login — no captcha, no browser automation:

1. Sign in to <https://app.hark.com> in your normal browser.
2. Open DevTools → **Application** → **Cookies** → `https://app.hark.com`.
3. Copy the value of **`__Secure-hark.session_token`**.
4. Use it:

```python
from hark import HarkClient

client = HarkClient(session_token="PASTE_VALUE")
# or later: client.import_session_token("PASTE_VALUE")
# or a whole header: client.import_cookie_header("cf_bm=...; __Secure-hark.session_token=...")
```

That cookie *is* your session — treat it like a password. The SDK stores it
only in your OS keyring (or a `0600` file), never logs it, and masks it in
any debug output.

You can also use the optional [local Chrome extension](https://github.com/BolinoIR/chark/tree/main/extensions/chrome)
to read and copy a session cookie with an explicit click. It supports the
current `__Secure-hark.session_token` name as well as the legacy
`better-auth.session_token` name. The current cookie name is the SDK default;
pass `cookie_name="better-auth.session_token"` when importing a legacy cookie.

```python
token = "PASTE_VALUE"
client = HarkClient(auto_load_session=False)
client.import_session_token(token)
client.save_session()
```

### Account discovery (no captcha required)

```python
client.auth.account_discovery("someone@example.com")
# -> {"exists": bool, "hasPassword": bool}     (verified live)
```

## Session lifecycle

* **Check** — `client.auth.get_session()` → `(User, SessionInfo)` or `None`
  (`GET /api/auth/get-session`; the browser calls this on every load).
* **Persist** — after any successful login the SDK saves the cookie jar via
  a `SessionStore`:
  * `KeyringSessionStore` (default when the `keyring` extra is installed) —
    macOS Keychain / Windows Credential Manager / GNOME Keyring, entry
    `hark-pro-sdk / default`.
  * `FileSessionStore` — `~/.hark/session.json`, `0600`.
* **Auto-load** — a new `HarkClient()` loads a saved session automatically.
* **Refresh** — Better Auth sessions extend on activity; httpx keeps
  whatever cookies the server rotates in. Call `client.save_session()` after
  long-lived sessions to persist rotations.
* **Re-auth on 401** — the transport verifies the session once, reloads the
  persisted jar if it changed (e.g. another device re-logged-in), retries
  the request once, then raises `SessionExpiredError`.
* **Logout** — `client.logout()` calls `POST /api/auth/sign-out`, clears the
  local jar and the persisted store. `client.auth.sign_out()` only
  invalidates the server session; `client.settings.revoke_other_sessions()`
  signs out every *other* device.

## Multiple accounts

Use a named session profile to keep accounts logged in concurrently, with one
client per account:

```python
from hark import HarkClient

with HarkClient(session_name="personal") as personal, HarkClient(session_name="work") as work:
    print(personal.get_current_user().email)
    print(work.get_current_user().email)
```

The default profile remains `default`; named profiles use separate keyring
entries and, when keyring is unavailable, files under `~/.hark/sessions/`.
For accounts offered by Hark's in-app account switcher, use
`client.auth.list_accounts()` and `client.auth.switch_account(account_id)`;
this switches the identity in that one profile rather than opening a parallel
session. See [`MULTI_SESSION.md`](MULTI_SESSION.md) for examples and the
verification boundary for the switch route.

## Security notes

* The SDK implements **only** what a signed-in user can do in the official
  web client. It does not bypass, evade or defeat captchas, rate limits,
  region checks or any other control.
* Turnstile is an anti-abuse mechanism. If you hit `CaptchaRequiredError`,
  either use session import or supply a token from your own browser. Do not
  attempt to automate captcha solving.
* Rotation/expiry: session tokens eventually expire (Better Auth default is
  ~7 days *inferred*). Re-import when you get `SessionExpiredError`.
* Everything you do through this SDK is subject to Hark's Terms of Service.
