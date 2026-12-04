import time

import pytest

from app.services.auth import Authenticator, AuthError
from app.services.libraries import Libraries
from tests.fakes import fake_embed


def test_verified_tokens_are_cached_until_they_expire():
    calls = []

    def verifier(token):
        calls.append(token)
        return {"sub": "alice", "exp": time.time() + 3600}

    auth = Authenticator(verifier)
    assert auth.user_for("t").uid == "alice"
    assert auth.user_for("t").uid == "alice"
    assert calls == ["t"]


def test_expired_cache_entry_is_checked_again():
    calls = []

    def verifier(token):
        calls.append(token)
        return {"sub": "alice", "exp": time.time() - 1}   # already expired

    auth = Authenticator(verifier)
    auth.user_for("t")
    auth.user_for("t")
    assert calls == ["t", "t"]


def test_bad_tokens_and_bad_user_ids_are_refused():
    def verifier(token):
        if token == "bad":
            raise ValueError("signature")
        return {"sub": "../../etc", "exp": time.time() + 60}

    auth = Authenticator(verifier)
    with pytest.raises(AuthError):
        auth.user_for("bad")
    with pytest.raises(AuthError):
        auth.user_for("weird-uid")
    with pytest.raises(AuthError):
        Authenticator(None).user_for("anything")


def test_user_ids_cannot_escape_the_users_folder(tmp_path):
    libraries = Libraries(tmp_path / "recipes", tmp_path / "data", fake_embed)
    for uid in ("../shared", "a/b", "", "..\\x"):
        with pytest.raises(ValueError):
            libraries.private(uid, create=True)
    assert libraries.private("abc123") is None                 # nothing created just by looking
    assert not (tmp_path / "recipes" / "users").exists()
    space = libraries.private("abc123", create=True)
    assert space.library.recipes_dir == tmp_path / "recipes" / "users" / "abc123"
