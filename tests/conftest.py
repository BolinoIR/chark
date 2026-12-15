"""Shared test fixtures: a mock Hark API implemented with httpx.MockTransport.

The mock mirrors the endpoint map documented in docs/endpoints.md so the
tests exercise the real request paths, headers and parsing logic without
touching hark.com.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from hark import SESSION_COOKIE_NAME, HarkClient

API = "https://app.hark.com/api"

# ---------------------------------------------------------------- endpoints

USER = {
    "id": "usr_123",
    "name": "Ada Lovelace",
    "email": "ada@example.com",
    "emailVerified": True,
    "image": None,
    "createdAt": 1760000000000,
}

SESSION = {
    "id": "ses_abc",
    "userId": "usr_123",
    "expiresAt": 1799999999999,
    "ipAddress": "203.0.113.7",
    "userAgent": "hark-pro-sdk-tests",
}

CONVERSATIONS = [
    {"id": "conv_main", "title": "Main", "kind": "main", "archived": False},
    {"id": "conv_proj_1", "title": "Trip planning", "kind": "project", "archived": False},
    {"id": "conv_proj_archived", "title": "Past project", "kind": "project", "archived": True},
]

MESSAGES: list[dict[str, Any]] = [
    {"id": "msg_001", "role": "user", "text": "Book me a table for two on Friday", "createdAt": 1760001000000},
    {"id": "msg_002", "role": "assistant", "text": "Done - Friday 19:30 at Trattoria.", "createdAt": 1760001200000,
     "toolCalls": [{"dispatchId": "disp_1", "toolName": "reserve", "status": "completed"}]},
    {"id": "msg_003", "role": "user", "text": "Thanks!", "createdAt": 1760001300000},
]

HISTORY_SNAPSHOT = {
    "type": "snapshot",
    "data": MESSAGES,
    "hasMore": False,
    "oldestCursor": {"id": MESSAGES[0]["id"], "createdAt": MESSAGES[0]["createdAt"]},
    "older": {"cursor": None, "hasMore": False},
    "newer": {"cursor": None, "hasMore": False},
    "anchorId": "msg_002",
    "seq": 42,
}

CONNECTORS_RESPONSE = {
    "connectors": [
        {
            "id": "github",
            "displayName": "GitHub",
            "connected": True,
            "configured": True,
            "needsReconnect": False,
            "accounts": [{"id": "account_1", "label": "primary", "usable": True}],
        },
        {
            "id": "slack",
            "displayName": "Slack",
            "connected": False,
            "configured": True,
            "needsReconnect": False,
            "accounts": [],
        },
    ]
}

CUSTOM_CONNECTORS_RESPONSE = {
    "connectors": [{"service": "custom", "host": "example.test", "secretId": "secret_1"}]
}

MANAGED_CREDENTIALS_RESPONSE = {
    "accounts": [{"id": "login_1", "domain": "github.com", "status": "connected"}],
    "logins": [{"domain": "google.com", "status": "not_signed_in"}],
}


def build_transport(state: dict[str, Any]) -> httpx.MockTransport:
    """A small stateful fake of the Hark API."""

    def handler(request: httpx.Request) -> httpx.Response:
        state.setdefault("requests", []).append(
            {"method": request.method, "url": str(request.url), "headers": dict(request.headers)}
        )
        path = request.url.path
        authed_cookie = f"{SESSION_COOKIE_NAME}=good" in request.headers.get("cookie", "")

        # ---------------- auth ----------------
        if path == "/api/auth/get-session":
            if authed_cookie:
                return httpx.Response(200, json={"session": SESSION, "user": USER},
                                      headers={"x-hark-served-region": "us"})
            return httpx.Response(200, json=None)

        if path == "/api/auth/accounts" and request.method == "GET":
            if not authed_cookie:
                return httpx.Response(401, json={"message": "Unauthorized"})
            return httpx.Response(200, json={
                "accounts": [
                    {"id": "account_primary", "organization": {"name": "Primary"}},
                    {"id": "account_work", "organization": {"name": "Work"}},
                ],
                "activeAccountId": "account_primary",
                "lastAccountId": "account_primary",
                "signedInAccountId": "account_primary",
                "behindSignIn": False,
            })

        if path == "/api/auth/accounts/enter" and request.method == "POST":
            if not authed_cookie:
                return httpx.Response(401, json={"message": "Unauthorized"})
            body = json.loads(request.content or b"{}")
            if body.get("accountId") not in {"account_primary", "account_work"}:
                return httpx.Response(404, json={"message": "Unknown account"})
            state["switched_account_id"] = body["accountId"]
            return httpx.Response(
                200,
                json={"success": True, "accountId": body["accountId"]},
                # Host-only cookie can coexist with the imported .hark.com
                # cookie; session export must tolerate that jar shape.
                headers={"set-cookie": f"{SESSION_COOKIE_NAME}=switched; Path=/; HttpOnly"},
            )

        if path == "/api/auth/account-discovery" and request.method == "POST":
            body = json.loads(request.content or b"{}")
            return httpx.Response(200, json={"exists": body.get("identifier") == "ada@example.com",
                                             "hasPassword": True})

        if path == "/api/auth/email-otp/send-verification-otp" and request.method == "POST":
            if "x-captcha-response" not in request.headers:
                return httpx.Response(403, json={"code": "CAPTCHA_REQUIRED",
                                                 "message": "Complete the verification and try again."})
            state["otp_sent"] = True
            return httpx.Response(200, json={"success": True})

        if path == "/api/auth/sign-in/email-otp" and request.method == "POST":
            body = json.loads(request.content or b"{}")
            if body.get("email") == "ada@example.com" and body.get("otp") == "424242":
                return httpx.Response(
                    200,
                    json={"session": SESSION, "user": USER},
                    headers={"set-cookie": f"{SESSION_COOKIE_NAME}=good; Path=/; HttpOnly"},
                )
            return httpx.Response(401, json={"code": "INVALID_OTP", "message": "Invalid OTP"})

        if path == "/api/auth/sign-in/social" and request.method == "POST":
            body = json.loads(request.content or b"{}")
            provider = body.get("provider", "google")
            return httpx.Response(200, json={"url": f"https://accounts.{provider}.test/o/oauth2/auth", "redirect": True})

        if path == "/api/auth/sign-in/sso" and request.method == "POST":
            return httpx.Response(200, json={"url": "https://idp.example.com/saml/sso"})

        if path == "/api/auth/sign-out" and request.method == "POST":
            return httpx.Response(200, json={"success": True})

        # ---------------- guarded app API ----------------
        if path.startswith("/api/auth/"):
            return httpx.Response(404, json={"message": "unknown auth route"})

        if not authed_cookie:
            if path == "/api/messages/send":
                return httpx.Response(405, json={"message": "method not allowed"})
            return httpx.Response(401, json={"message": "Unauthorized"})

        if path == "/api/conversations" and request.method == "GET":
            return httpx.Response(200, json={"conversations": CONVERSATIONS})

        if path == "/api/conversations/conv_proj_1" and request.method == "GET":
            return httpx.Response(405, json={"message": "Method Not Allowed"})

        if path == "/api/conversations/main":
            tz = request.url.params.get("timezone")
            assert tz, "the web client always sends timezone"
            return httpx.Response(200, json={**CONVERSATIONS[0], "timezone": tz})

        if path == "/api/conversations/status":
            return httpx.Response(200, json={"statuses": [
                {"conversationId": "conv_main", "status": "awaiting", "unread": False},
            ]})

        if path == "/api/conversations/conv_proj_1/archive" and request.method == "POST":
            state["archived"] = True
            return httpx.Response(200, json={"success": True})

        if path == "/api/conversations/clear" and request.method == "POST":
            state["cleared"] = True
            return httpx.Response(200, json={"success": True})

        if path == "/api/messages/history":
            assert request.url.params["conversationId"] == "conv_main"
            assert request.url.params["v"] == "2"
            after = request.url.params.get("after")
            if after:
                fresh = [m for m in MESSAGES if m["id"] > after]
                return httpx.Response(200, json={"type": "patches", "data": fresh, "seq": 43})
            return httpx.Response(200, json=HISTORY_SNAPSHOT)

        if path == "/api/messages/send" and request.method == "POST":
            body = json.loads(request.content or b"{}")
            assert request.url.params.get("cid"), "send mirrors the conversation id in ?cid="
            assert body.get("idempotencyKey"), "send always carries an idempotency key"
            assert body.get("timezone")
            state["sent"] = body
            return httpx.Response(200, json={"messageId": "msg_004", "dispatchId": "disp_9"})

        if path == "/api/messages/feedback" and request.method == "POST":
            state["feedback"] = json.loads(request.content or b"{}")
            return httpx.Response(200, json={"success": True})

        if path == "/api/messages/msg_002/pdf":
            return httpx.Response(200, content=b"%PDF-1.7 fake", headers={"content-type": "application/pdf"})

        if path == "/api/search/messages":
            assert request.url.params.get("q")
            return httpx.Response(200, json={"results": [MESSAGES[1]]})

        if path == "/api/profile" and request.method == "GET":
            return httpx.Response(200, json=USER)

        if path == "/api/profile" and request.method == "PUT":
            body = json.loads(request.content or b"{}")
            assert "updates" in body
            return httpx.Response(200, json={**USER, **body["updates"]})

        if path == "/api/preferences/location" and request.method == "GET":
            return httpx.Response(200, json={"enabled": True})

        if path == "/api/preferences/location" and request.method == "POST":
            body = json.loads(request.content or b"{}")
            state["location_pref"] = body
            return httpx.Response(200, json=body)

        if path == "/api/sessions" and request.method == "GET":
            return httpx.Response(200, json={"sessions": [SESSION]})

        if path == "/api/sessions/ses_abc" and request.method == "DELETE":
            state["revoked"] = True
            return httpx.Response(200, json={"success": True})

        if path == "/api/connectors" and request.method == "GET":
            return httpx.Response(200, json=CONNECTORS_RESPONSE)

        if path == "/api/connectors/custom" and request.method == "GET":
            return httpx.Response(200, json=CUSTOM_CONNECTORS_RESPONSE)

        if path == "/api/managed-credentials" and request.method == "GET":
            return httpx.Response(200, json=MANAGED_CREDENTIALS_RESPONSE)

        if path == "/api/billing/summary":
            return httpx.Response(200, json={
                "plan": "pro",
                "usagePercent": 41,
                "meters": {
                    "harkTokens": {
                        "dailyLimit": 1000,
                        "dailyUsed": 30,
                        "dailyResetsAt": "daily-reset",
                        "poolLimit": 5000,
                        "poolUsed": 950,
                        "poolResetsAt": "monthly-reset",
                    },
                    "perFeature": [{
                        "feature": "voice",
                        "meter": "count",
                        "period": "daily",
                        "countLimit": 3,
                        "countUsed": 1,
                        "resetsAt": "daily-reset",
                    }],
                },
            })

        # ---------------- reliability drills ----------------
        if path == "/api/billing/options":
            calls = state.setdefault("billing_options_calls", 0) + 1
            state["billing_options_calls"] = calls
            if calls == 1:
                return httpx.Response(429, json={"message": "slow down"},
                                      headers={"retry-after": "0"})
            return httpx.Response(200, json={"plans": ["free", "pro"]})

        if path == "/api/home/weather":
            return httpx.Response(503, json={"message": "try again"})
        if path == "/api/home/location":
            return httpx.Response(200, json={"lat": 37.7, "lng": -122.4})

        return httpx.Response(404, json={"message": f"unmocked: {request.method} {path}"})

    return httpx.MockTransport(handler)


@pytest.fixture()
def state() -> dict[str, Any]:
    return {}


@pytest.fixture()
def transport(state: dict[str, Any]) -> httpx.MockTransport:
    return build_transport(state)


@pytest.fixture()
def client(transport: httpx.MockTransport, tmp_path) -> HarkClient:
    """A client wired to the mock API with a session cookie already set."""
    c = HarkClient(
        session_token="good",
        transport=transport,
        store=None,
        auto_load_session=False,
        backoff_base=0.01,
        backoff_cap=0.02,
    )
    yield c
    c.close()
