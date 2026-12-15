# Hark Pro SDK

An unofficial Python SDK for interacting with your own authenticated Hark Pro
account. It provides synchronous and asynchronous clients for authentication,
chat and Projects, realtime polling, connections, and usage information.

```{note}
This project is not affiliated with Hark. It uses the same private API as the
web client; that API may change without notice. The SDK does not bypass
authentication, CAPTCHA, rate limits, or other security controls.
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
