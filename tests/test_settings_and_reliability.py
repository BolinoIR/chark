"""Tests for settings, user endpoints and the reliability machinery."""

import pytest

from hark import APIError, HarkClient, ServerError, User


def test_get_and_update_profile(client):
    profile = client.get_profile()
    assert profile.id == "usr_123"
    updated = client.settings.update_profile({"name": "Ada King"})
    assert updated.name == "Ada King"


def test_location_preference(client):
    assert client.settings.get_location_preference() == {"enabled": True}
    client.settings.set_location_preference(False)


def test_device_sessions(client, state):
    sessions = client.settings.list_device_sessions()
    assert sessions[0].id == "ses_abc"
    client.settings.revoke_device_session("ses_abc")
    assert state["revoked"] is True


def test_list_connections(client):
    connections = client.settings.list_connections()
    assert [connector.id for connector in connections.connectors] == ["github", "slack"]
    assert connections.connectors[0].connected is True
    assert connections.connectors[0].accounts[0]["usable"] is True
    assert connections.custom_connectors[0]["host"] == "example.test"
    assert connections.managed_accounts[0]["status"] == "connected"
    assert connections.managed_logins[0]["status"] == "not_signed_in"


def test_billing_summary(client):
    summary = client.settings.get_billing_summary()
    assert summary.raw["plan"] == "pro"
    assert summary.plan == "pro"  # lenient passthrough


def test_remaining_usage(client):
    usage = client.settings.get_remaining_usage()
    assert usage["hark_tokens"]["daily"]["remaining"] == 970
    assert usage["hark_tokens"]["daily"]["used_percent"] == 3
    assert usage["hark_tokens"]["monthly"]["remaining"] == 4050
    assert usage["hark_tokens"]["monthly"]["used_percent"] == 19
    assert usage["per_feature"][0]["count"]["remaining"] == 2


def test_billing_options_retries_on_429(client, state):
    """A 429 with Retry-After: 0 must be retried transparently."""
    options = client.settings.get_billing_options()
    assert options["plans"] == ["free", "pro"]
    assert state["billing_options_calls"] == 2


def test_5xx_retried_then_raises(client):
    """GETs are retried on 503; when it persists, ServerError is raised."""
    with pytest.raises(ServerError):
        client.get("/home/weather")


def test_post_503_not_retried(client, state):
    """A POST that 503s surfaces immediately (no blind replay of mutations)."""
    with pytest.raises(ServerError):
        client.post("/home/weather", json={"x": 1})


def test_unmapped_error_raises_api_error(client):
    with pytest.raises(APIError):
        client.get("/totally/unknown")


def test_generic_escape_hatch_get(client):
    data = client.get("/home/location")
    assert data["lat"] == 37.7


def test_region_query_param_on_auth_routes(transport, state):
    client = HarkClient(transport=transport, store=None, auto_load_session=False, region="eu")
    try:
        client.auth.account_discovery("ada@example.com")
    except Exception:
        pass
    hit = [r for r in state["requests"] if "account-discovery" in r["url"]]
    assert hit and "hark_region=eu" in hit[0]["url"]
    client.close()


def test_headers_include_origin_and_referer(transport, state):
    client = HarkClient(transport=transport, store=None, auto_load_session=False)
    client.auth.account_discovery("ada@example.com")
    request = state["requests"][-1]
    assert request["headers"].get("origin") == "https://app.hark.com"
    assert request["headers"].get("referer") == "https://app.hark.com/"
    assert "hark-pro-sdk" in request["headers"].get("user-agent", "")
    client.close()


def test_session_persistence_file_roundtrip(tmp_path, transport):
    from hark.utils import FileSessionStore

    store = FileSessionStore(tmp_path / "session.json")
    client = HarkClient(transport=transport, store=store, auto_load_session=False)
    client.import_session_token("good")
    client.save_session()
    client.close()

    fresh = HarkClient(transport=transport, store=store, auto_load_session=True)
    assert fresh.get_current_user().email == "ada@example.com"
    fresh.close()


def test_clear_session(transport, tmp_path):
    from hark.utils import FileSessionStore

    store = FileSessionStore(tmp_path / "session.json")
    client = HarkClient(transport=transport, store=store, auto_load_session=False)
    client.import_session_token("good")
    client.save_session()
    client.clear_session()
    assert not (tmp_path / "session.json").exists()
    assert len(client._http.cookies) == 0
    client.close()


# ---------------------------------------------------------------------- async

async def test_async_client_end_to_end(transport, tmp_path):
    from hark import AsyncHarkClient
    from hark.utils import FileSessionStore

    client = AsyncHarkClient(
        transport=transport,
        store=FileSessionStore(tmp_path / "s.json"),
        auto_load_session=False,
    )
    async with client:
        client.import_session_token("good")
        me = await client.get_current_user()
        assert me.email == "ada@example.com"

        conversations = await client.chat.list_conversations()
        assert len(conversations) == 3

        page = await client.chat.get_history("conv_main")
        assert page.seq == 42

        response = await client.send_message("async hello")
        assert response["messageId"] == "msg_004"

        profile = await client.settings.get_profile()
        assert isinstance(profile, User)

        options = await client.settings.get_billing_options()  # exercises 429 retry path
        assert "plans" in options


async def test_async_connections_and_remaining_usage(transport):
    from hark import AsyncHarkClient

    async with AsyncHarkClient(transport=transport, store=None, auto_load_session=False) as client:
        client.import_session_token("good")
        connections = await client.settings.list_connections()
        assert [connector.id for connector in connections.connectors] == ["github", "slack"]
        assert connections.custom_connectors[0]["service"] == "custom"

        usage = await client.settings.get_remaining_usage()
        assert usage["hark_tokens"]["daily"]["remaining"] == 970
        assert usage["hark_tokens"]["monthly"]["remaining"] == 4050


async def test_async_iter_messages(transport):
    from hark import AsyncHarkClient

    async with AsyncHarkClient(transport=transport, store=None, auto_load_session=False) as client:
        client.import_session_token("good")
        messages = await client.chat.iter_messages("conv_main")
        assert [m.id for m in messages] == ["msg_001", "msg_002", "msg_003"]
