"""Tests for isolated named session profiles."""

import pytest

from hark import utils
from hark.utils import FileSessionStore, KeyringSessionStore, StoredSession


def test_named_file_profiles_persist_sessions_independently(tmp_path, monkeypatch):
    monkeypatch.setattr(utils, "DEFAULT_SESSION_FILE", tmp_path / "session.json")
    personal = utils.default_store(prefer_keyring=False, session_name="personal")
    work = utils.default_store(prefer_keyring=False, session_name="work")

    assert isinstance(personal, FileSessionStore)
    assert isinstance(work, FileSessionStore)
    assert personal.path != work.path

    personal.save(StoredSession(cookies={"token": "personal"}, saved_at=1.0))
    work.save(StoredSession(cookies={"token": "work"}, saved_at=2.0))

    assert personal.load().cookies["token"] == "personal"
    assert work.load().cookies["token"] == "work"


def test_client_selects_named_profile_store(tmp_path, monkeypatch):
    from hark import HarkClient

    monkeypatch.setattr(utils, "DEFAULT_SESSION_FILE", tmp_path / "session.json")
    with HarkClient(session_name="personal", auto_load_session=False) as client:
        assert client.session_name == "personal"
        assert isinstance(client.store, (FileSessionStore, KeyringSessionStore))
        if isinstance(client.store, FileSessionStore):
            assert client.store.path.parent.name == "sessions"
        else:
            assert client.store.account == "personal"


@pytest.mark.parametrize("name", ["", "../work", "two profiles", "a" * 65])
def test_session_profile_name_rejects_unsafe_values(tmp_path, monkeypatch, name):
    monkeypatch.setattr(utils, "DEFAULT_SESSION_FILE", tmp_path / "session.json")
    with pytest.raises(ValueError, match="session_name must start with an alphanumeric"):
        utils.default_store(prefer_keyring=False, session_name=name)


def test_client_rejects_ambiguous_named_store(tmp_path):
    from hark import HarkClient

    with pytest.raises(ValueError, match="Pass either store or session_name"):
        HarkClient(store=FileSessionStore(tmp_path / "custom.json"), session_name="work")
