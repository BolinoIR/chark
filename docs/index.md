# Chark SDK

An independent, user-operated Python SDK for Hark Pro. Chark calls Hark's
first-party web-app endpoints at `app.hark.com`—the same-origin `/api` routes
used by Hark's own web client—and uses Hark's normal sign-in/session
authentication. It provides synchronous and asynchronous clients for chat and
Projects, realtime polling, connections, and usage information.

```{note}
This project is not affiliated with or endorsed by Hark. It calls the same
internet-reachable first-party web-app endpoints; most require authentication,
and their behavior may change without notice. Chark does not bypass or replace
Hark's authentication system, CAPTCHA, rate limits, or other access controls.
The account holder initiates its operations; it is not a hosted Hark service
or an autonomous agent. It remains a Python SDK making programmatic HTTP
requests, so Hark may classify a particular use under its rules for scripts
or automated access. Public reachability does not make these routes an
officially supported third-party developer API.

Chark is not for account or session-token sharing, or for using multiple
accounts to bypass usage limits or plan restrictions; multi-session support is
for one user managing accounts they are authorized to access.

As checked on December 15, 2026, Hark's [Terms of Service](https://hark.com/terms)
(last updated December 1, 2026) restrict access through automated measures,
including scripts, unless explicitly permitted. Chark is intended for
user-directed account actions, not unattended automation; whether a particular
software-client use falls within the terms depends on its details and Hark's
current policies.

Public reachability, account ownership, and valid credentials alone do not
settle contractual permission or legal status. Contract terms and applicable
law are separate considerations, and laws can depend on the facts and
jurisdiction. Check the current terms and applicable law for your intended
use, and ask Hark if the terms do not clearly allow it.
```

## Install

```console
python -m pip install chark
```

For optional operating-system keyring persistence:

```console
python -m pip install "chark[keyring]"
```

## Quick start

```python
from hark import HarkClient

with HarkClient() as client:
    user = client.get_current_user()
    print(f"Signed in as {user.name or user.email}")
    for project in client.chat.list_projects(include_archived=False):
        print(project.id, project.title)
```

The client loads a previously saved session automatically. See
[Authentication](AUTH.md) for login and browser-session import instructions.

## Guides

```{toctree}
:maxdepth: 2
:caption: Guides

AUTH
MULTI_SESSION
PROJECTS
ARCHITECTURE
endpoints
```

## API reference

```{toctree}
:maxdepth: 2
:caption: API reference

api
```

Source code and issue tracking are on
[GitHub](https://github.com/BolinoIR/chark). The package is published on
[PyPI](https://pypi.org/project/chark/).
