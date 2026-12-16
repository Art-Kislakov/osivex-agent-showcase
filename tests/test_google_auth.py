"""Google sign-in decisions. No browser, no network, no real secrets."""
import json
import os
import stat

import pytest

from osivex import google_auth as ga

SHEETS = "https://www.googleapis.com/auth/spreadsheets"
GMAIL = "https://www.googleapis.com/auth/gmail.compose"


def test_scopes_for_known_and_unknown_services():
    assert ga.scopes_for(["sheets"]) == [SHEETS]
    with pytest.raises(ValueError, match="unknown Google service"):
        ga.scopes_for(["drive"])


@pytest.mark.parametrize("token,required,expected", [
    (None, [SHEETS], True),
    ({"scopes": [SHEETS]}, [SHEETS], True),                          # no refresh token
    ({"refresh_token": "r", "scopes": [SHEETS]}, [SHEETS], False),
    ({"refresh_token": "r", "scopes": [SHEETS]}, [SHEETS, GMAIL], True),  # new scope (Stage 3)
    ({"refresh_token": "r", "scope": f"{SHEETS} {GMAIL}"}, [GMAIL], False),
])
def test_needs_consent(token, required, expected):
    assert ga.needs_consent(token, required) is expected


def test_relative_paths_resolve_from_project_root():
    env = {"OSIVEX_OAUTH_CLIENT": "secrets/c.json", "OSIVEX_OAUTH_TOKEN": "/abs/t.json"}
    assert ga.client_path(env) == ga.ROOT / "secrets/c.json"
    assert str(ga.token_path(env)) == "/abs/t.json"
    assert ga.token_path({}) == ga.ROOT / ga.DEFAULT_TOKEN


def test_token_is_saved_owner_only(tmp_path):
    p = tmp_path / "sub" / "token.json"
    ga.save_token(p, json.dumps({"refresh_token": "r"}))
    assert stat.S_IMODE(os.stat(p).st_mode) == 0o600


def test_no_terminal_never_opens_the_browser(tmp_path, monkeypatch):
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    env = {"OSIVEX_OAUTH_TOKEN": str(tmp_path / "none.json"),
           "OSIVEX_OAUTH_CLIENT": str(tmp_path / "client.json")}
    with pytest.raises(ga.GoogleAuthError, match="no terminal"):
        ga.get_credentials(env=env, interactive=False, log=lambda *_: None)


def test_on_github_actions_the_error_says_how_to_renew_the_secret(tmp_path, monkeypatch):
    monkeypatch.setenv("CI", "true")
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    env = {"OSIVEX_OAUTH_TOKEN": str(tmp_path / "none.json"),
           "OSIVEX_OAUTH_CLIENT": str(tmp_path / "client.json")}
    with pytest.raises(ga.GoogleAuthError) as e:
        ga.get_credentials(env=env, log=lambda *_: None)  # interactive from the env: no
    msg = str(e.value)
    assert msg.startswith("Google sign-in expired, was revoked or lacks a scope")
    assert "python -m osivex.google_auth sheets gmail" in msg
    assert "OSIVEX_OAUTH_TOKEN_JSON" in msg


def test_missing_client_file_is_explained(tmp_path):
    env = {"OSIVEX_OAUTH_TOKEN": str(tmp_path / "none.json"),
           "OSIVEX_OAUTH_CLIENT": str(tmp_path / "client.json")}
    with pytest.raises(ga.GoogleAuthError, match="client file not found"):
        ga.get_credentials(env=env, interactive=True, log=lambda *_: None)
