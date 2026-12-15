# Multiple Hark sessions

The SDK supports two related but distinct workflows:

> Multi-session support is a local convenience for one user managing Hark
> accounts they are authorized to access. It is not for sharing accounts or
> session tokens with other people, or for using multiple accounts to bypass
> usage limits, plan restrictions, or other Hark controls. Keep each account's
> credentials private and follow Hark's current Terms of Service.

1. **Named session profiles** keep independent cookie jars for multiple
   Hark accounts. Create one client per profile; the clients can be active at
   the same time.
2. **Hark account switching** enters another account available to the
   currently signed-in identity. This changes one client's active account.

## Independent named profiles

`session_name` selects a separate keyring entry or fallback file. The default
profile retains the existing `~/.hark/session.json` / keyring `default` entry,
so existing installations keep working. Names must start with a letter or
number and contain only letters, numbers, `.`, `_`, or `-` (up to 64 chars).

Bootstrap each profile once from a browser session token, then let the SDK load
the saved profiles on later runs:

```python
import os

from hark import HarkClient

for profile, variable in (
    ("personal", "HARK_PERSONAL_SESSION_TOKEN"),
    ("work", "HARK_WORK_SESSION_TOKEN"),
):
    token = os.environ.get(variable)
    if token:
        with HarkClient(session_name=profile, session_token=token) as client:
            client.save_session()

with HarkClient(session_name="personal") as personal, HarkClient(session_name="work") as work:
    print(personal.get_current_user().email)
    print(work.get_current_user().email)
    print(personal.settings.get_remaining_usage())
    print(work.settings.get_remaining_usage())
```

Alternatively use `AsyncHarkClient(session_name=...)` for each account. Named
profiles are saved independently in the OS keyring when available. Without a
keyring, the default remains `~/.hark/session.json`; non-default profiles use
distinct files under `~/.hark/sessions/`, with owner-only permissions.

You can also inject explicit `store=` instances. Do not combine `store=` and
`session_name=` on the same client; choose one persistence configuration.

## Hark's account switcher

The authenticated `GET /api/auth/accounts` route lists accounts available to
the current identity. The SDK models its observed fields as `AccountSwitcher`
and `HarkAccount`:

```python
with HarkClient(session_name="work") as client:
    switcher = client.auth.list_accounts()
    for account in switcher.accounts:
        print(account.id, account.organization)

    target = next(
        (account for account in switcher.accounts
         if account.id and account.id != switcher.active_account_id),
        None,
    )
    if target is not None:
        client.auth.switch_account(target.id)
        current_user = client.get_current_user()  # refresh identity after switching
        print(current_user.email)
```

`switch_account()` uses the web client's `POST /api/auth/accounts/enter`
route with `{ "accountId": ... }`, clears the cached user, and persists the
resulting cookie jar to that client's store. Use separate named profiles when
you need both identities active concurrently; account switching intentionally
changes only the current client. Device sessions (login sessions/devices) are
a separate API exposed by `auth.list_auth_sessions()` and
`settings.list_device_sessions()`.

The account list route has been read against an authenticated account. The
switch route's request shape is verified from the web client bundle; the
SDK's automated tests use a mock and do not perform a live account switch.
