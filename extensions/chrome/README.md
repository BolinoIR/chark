# Hark SDK Session Cookie — Chrome extension

A small Manifest V3 extension for copying the current Hark session cookie into
the Python SDK. It reads a cookie only after you click **Read session token**.
The token remains in the popup's memory until you clear it or close the popup;
the extension does not write it to storage, make network requests, or modify
cookies.

The extension requests only the `cookies` and `clipboardWrite` permissions and
host access to `https://app.hark.com/*`. It recognizes these cookie names, in
order:

1. `__Secure-hark.session_token`
2. `better-auth.session_token` (legacy)

## Install locally

1. Open `chrome://extensions` in Chrome.
2. Enable **Developer mode**.
3. Choose **Load unpacked** and select this `extensions/chrome` directory.
4. Sign in to `https://app.hark.com` in the same Chrome profile.
5. Open the extension, click **Read session token**, then **Copy token**.

## Use with the SDK

For the current `__Secure-hark.session_token` cookie, the SDK default matches
the browser cookie name:

```python
from hark import HarkClient

token = "PASTE_COPIED_TOKEN_HERE"
client = HarkClient(auto_load_session=False)
client.import_session_token(token)
client.save_session()
```

For a legacy `better-auth.session_token`, pass
`cookie_name="better-auth.session_token"` to `import_session_token()`. Treat
the copied value as a password: don't commit it, log it, or put it in shared
scripts.
