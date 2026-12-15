"""Tests for auth flows: OTP login, captcha, session import/export, logout."""

import pytest

from hark import (
    LEGACY_SESSION_COOKIE_NAME,
    SESSION_COOKIE_NAME,
    AsyncHarkClient,
    CaptchaRequiredError,
    HarkClient,
    SessionExpiredError,
)
from hark.utils import FileSessionStore


def test_get_session_when_signed_out(transport, tmp_path):
    client = HarkClient(transport=transport, store=None, auto_load_session=False)
    assert client.auth.get_session() is None
    client.close()


def test_get_session_when_signed_in(client):
    parsed = client.auth.get_session()
    assert parsed is not None
    user, session = parsed
    assert user.email == "ada@example.com"
    assert session.id == "ses_abc"
    # region header is recorded
    assert client.served_region == "us"


def test_whoami(client):
    me = client.get_current_user()
    assert me.id == "usr_123"
    assert me.name == "Ada Lovelace"


def test_account_discovery(client):
    result = client.auth.account_discovery("ada@example.com")
    assert result == {"exists": True, "hasPassword": True}


def test_list_and_switch_accounts(transport, state, tmp_path):
    store = FileSessionStore(tmp_path / "work.json")
    client = HarkClient(
        session_token="good", transport=transport, store=store, auto_load_session=False
    )
    switcher = client.auth.list_accounts()
    assert [account.id for account in switcher.accounts] == ["account_primary", "account_work"]
    assert switcher.active_account_id == "account_primary"
    assert switcher.accounts[1].organization == {"name": "Work"}

    client.get_current_user()
    response = client.auth.switch_account("account_work")
    assert response == {"success": True, "accountId": "account_work"}
    assert state["switched_account_id"] == "account_work"
    assert client._current_user is None
    assert store.load().cookies[SESSION_COOKIE_NAME] == "switched"
    client.close()


def test_switch_account_rejects_empty_id(client):
    with pytest.raises(ValueError, match="account_id must be a non-empty string"):
        client.auth.switch_account(" ")


async def test_async_list_and_switch_accounts(transport, tmp_path):
    store = FileSessionStore(tmp_path / "async-work.json")
    async with AsyncHarkClient(
        session_token="good", transport=transport, store=store, auto_load_session=False
    ) as client:
        switcher = await client.auth.list_accounts()
        assert switcher.accounts[0].id == "account_primary"
        response = await client.auth.switch_account("account_work")
        assert response["accountId"] == "account_work"
        assert store.load().cookies[SESSION_COOKIE_NAME] == "switched"


def test_email_otp_login_full_flow(transport, state, tmp_path):
    store = FileSessionStore(tmp_path / "session.json")
    client = HarkClient(transport=transport, store=store, auto_load_session=False)

    # 1. requesting a code without a captcha token is rejected by the server
    with pytest.raises(CaptchaRequiredError):
        client.auth.request_email_otp("ada@example.com")

    # 2. with a captcha token (minted in the user's own browser) it succeeds
    client.auth.request_email_otp("ada@example.com", captcha_token="tok")
    assert state["otp_sent"]

    # 3. verify the code -> session cookie set + user returned
    user = client.auth.login_email_otp("ada@example.com", "424242")
    assert user.email == "ada@example.com"

    # 4. persistence roundtrip into a fresh client
    client.save_session()
    client.close()
    client2 = HarkClient(transport=transport, store=store, auto_load_session=True)
    assert client2.get_current_user().email == "ada@example.com"
    client2.close()


def test_login_facade_requests_code_when_otp_missing(transport, state):
    client = HarkClient(transport=transport, store=None, auto_load_session=False)
    with pytest.raises(Exception, match="sign-in code was emailed"):
        client.login(email="ada@example.com", captcha_token="tok")
    client.close()


def test_login_facade_with_otp(transport, state, tmp_path):
    client = HarkClient(
        transport=transport, store=FileSessionStore(tmp_path / "s.json"), auto_load_session=False
    )
    user = client.login(email="ada@example.com", otp="424242")
    assert user.email == "ada@example.com"
    client.close()


def test_bad_otp_raises_auth_error(transport):
    client = HarkClient(transport=transport, store=None, auto_load_session=False)
    with pytest.raises(Exception) as excinfo:
        client.auth.login_email_otp("ada@example.com", "000000")
    assert "Invalid OTP" in str(excinfo.value)
    client.close()


def test_session_token_import(transport):
    client = HarkClient(transport=transport, store=None, auto_load_session=False)
    client.import_session_token("good")
    assert SESSION_COOKIE_NAME in client._http.cookies
    assert client.get_current_user().id == "usr_123"
    client.close()


def test_legacy_session_cookie_name_can_be_selected(transport):
    client = HarkClient(transport=transport, store=None, auto_load_session=False)
    client.import_session_token("legacy", cookie_name=LEGACY_SESSION_COOKIE_NAME)
    assert client._http.cookies.get(LEGACY_SESSION_COOKIE_NAME) == "legacy"
    client.close()


def test_cookie_header_import(transport):
    client = HarkClient(transport=transport, store=None, auto_load_session=False)
    client.import_cookie_header(f"cf_bm=xyz; {SESSION_COOKIE_NAME}=good; other=1")
    assert client.get_current_user().id == "usr_123"
    stored = client.auth.export_session()
    assert stored.cookies.get(SESSION_COOKIE_NAME) == "good"
    assert stored.cookies.get("cf_bm") == "xyz"
    client.close()


def test_logout(transport, state, tmp_path):
    store = FileSessionStore(tmp_path / "s.json")
    client = HarkClient(transport=transport, store=store, auto_load_session=False)
    client.import_session_token("good")
    client.save_session()
    assert (tmp_path / "s.json").exists()

    client.logout()
    assert not (tmp_path / "s.json").exists()
    assert client.auth.get_session() is None


def test_expired_session_raises_friendly_error(transport, tmp_path):
    client = HarkClient(transport=transport, store=None, auto_load_session=False)
    client.import_session_token("expired-token")
    with pytest.raises(SessionExpiredError):
        client.chat.list_conversations()
    client.close()


def test_social_and_sso_urls_use_auth_routes(transport, state):
    client = HarkClient(transport=transport, store=None, auto_load_session=False)
    requests_before = len(state.get("requests", []))

    url = client.auth.social_sign_in_url("google")
    assert "accounts.google" in url
    url = client.auth.sso_sign_in_url("ada@company.com")
    assert url.startswith("https://idp.")

    hits = [r for r in state["requests"][requests_before:] if "/auth/sign-in/" in r["url"]]
    assert any("sign-in/social" in r["url"] for r in hits)
    assert any("sign-in/sso" in r["url"] for r in hits)
    client.close()


def test_raw_auth_call_escape_hatch(transport, state):
    client = HarkClient(transport=transport, store=None, auto_load_session=False)
    client.auth.raw_auth_call("POST", "/account-discovery", json={"identifier": "ada@example.com"})
    assert any(r["url"].endswith("/auth/account-discovery") for r in state["requests"])
    client.close()
