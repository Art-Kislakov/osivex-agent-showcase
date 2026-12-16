"""Google sign-in (OAuth installed-app flow) for the tracker now and Gmail drafts later.

Why OAuth and not a service account: our Workspace policy blocks service-account
keys, and Stage 3 needs a user login for Gmail anyway (DECISIONS.md, Stage 2).

- Client: an OAuth "Desktop app" client, Internal consent screen, stored in
  `OSIVEX_OAUTH_CLIENT` (default secrets/oauth-client.json).
- Token: cached in `OSIVEX_OAUTH_TOKEN` (default secrets/token.json), file mode 0600,
  refreshed automatically. One token file per Google account.
- First run, or when a new scope is needed: the browser opens, Art approves.
- Without a terminal (GitHub Actions) the browser flow is never started: a clear
  error is raised instead of hanging.

Scopes live in SCOPES, one entry per service. Asking for a service whose scope the
cached token lacks triggers one new consent, keeping the scopes already granted.
Nothing here ever prints the client file, the token or the client id.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Callable, Iterable

ROOT = Path(__file__).resolve().parent.parent

SCOPES: dict[str, list[str]] = {
    "sheets": ["https://www.googleapis.com/auth/spreadsheets"],
    # Drafts only. gmail.compose also allows sending; osivex/gmail.py refuses every
    # request except create / update a draft (tests/test_never_send.py).
    "gmail": ["https://www.googleapis.com/auth/gmail.compose"],
}

DEFAULT_CLIENT = "secrets/oauth-client.json"
DEFAULT_TOKEN = "secrets/token.json"


class GoogleAuthError(RuntimeError):
    """Sign-in is impossible right now; the message says what to do."""


def resolve(path: str | os.PathLike) -> Path:
    """Relative paths in .env are relative to the project root, not the cwd."""
    p = Path(path).expanduser()
    return p if p.is_absolute() else ROOT / p


def client_path(env: dict | None = None) -> Path:
    env = os.environ if env is None else env
    return resolve(env.get("OSIVEX_OAUTH_CLIENT") or DEFAULT_CLIENT)


def token_path(env: dict | None = None) -> Path:
    env = os.environ if env is None else env
    return resolve(env.get("OSIVEX_OAUTH_TOKEN") or DEFAULT_TOKEN)


def scopes_for(services: Iterable[str]) -> list[str]:
    out: list[str] = []
    for s in services:
        if s not in SCOPES:
            raise ValueError(f"unknown Google service {s!r} (known: {', '.join(SCOPES)})")
        out += [x for x in SCOPES[s] if x not in out]
    return out


def granted_scopes(token: dict | None) -> set[str]:
    """Scopes recorded in a cached token file (google-auth writes them as `scopes`)."""
    if not token:
        return set()
    raw = token.get("scopes") or token.get("scope") or []
    return set(raw.split() if isinstance(raw, str) else raw)


def needs_consent(token: dict | None, required: Iterable[str]) -> bool:
    """True when the browser flow must run: no token, no refresh token, or a missing scope."""
    if not token or not token.get("refresh_token"):
        return True
    return not set(required) <= granted_scopes(token)


def _read_token(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def save_token(path: Path, data: str) -> None:
    """Write the token readable by the owner only (0600), even on first creation."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(data)
    os.chmod(path, 0o600)


def _interactive() -> bool:
    return sys.stdin.isatty() and not os.environ.get("CI")


def get_credentials(services: Iterable[str] = ("sheets",), *, env: dict | None = None,
                    interactive: bool | None = None,
                    log: Callable[[str], None] = print):
    """Credentials for the given services, signing in through the browser if needed."""
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    required = scopes_for(services)
    tok_path, cli_path = token_path(env), client_path(env)
    token = _read_token(tok_path)
    interactive = _interactive() if interactive is None else interactive

    if not needs_consent(token, required):
        creds = Credentials.from_authorized_user_info(token, sorted(granted_scopes(token)))
        if creds.valid:
            return creds
        try:
            creds.refresh(Request())
            save_token(tok_path, creds.to_json())
            return creds
        except RefreshError:
            log("Google sign-in expired or was revoked; a new sign-in is needed.")

    if not interactive:
        if os.environ.get("GITHUB_ACTIONS"):
            raise GoogleAuthError(
                "Google sign-in expired, was revoked or lacks a scope. On your Mac run "
                "`python -m osivex.google_auth sheets gmail`, then `python "
                "scripts/print_github_secrets.py` and paste the new OSIVEX_OAUTH_TOKEN_JSON "
                "into the repository secrets (docs/operations.md, Cloud schedule).")
        raise GoogleAuthError(
            "Google sign-in is needed but there is no terminal to open the browser from. "
            f"Run once locally to create {tok_path.name}.")
    if not cli_path.exists():
        raise GoogleAuthError(
            f"OAuth client file not found ({cli_path.name}; set OSIVEX_OAUTH_CLIENT). "
            "Download the Desktop-app client JSON from Google Cloud Console into secrets/.")

    from google_auth_oauthlib.flow import InstalledAppFlow
    wanted = sorted(set(required) | granted_scopes(token))
    flow = InstalledAppFlow.from_client_secrets_file(str(cli_path), wanted)
    log("Opening the browser for Google sign-in. Approve access, then come back here.")
    # No URL in the prompt: it contains the client id, which we never print.
    creds = flow.run_local_server(port=0, open_browser=True,
                                  authorization_prompt_message="",
                                  success_message="Signed in. You can close this tab.")
    save_token(tok_path, creds.to_json())
    log(f"Google sign-in saved to {tok_path.name}.")
    return creds


def main() -> None:
    """`python -m osivex.google_auth [service ...]`: sign in once, on purpose
    (`python -m osivex.google_auth sheets gmail` adds Gmail drafts to the tracker login).

    Opens the browser even without a terminal check (it is run by hand), saves the
    token and prints only which scopes were granted.
    """
    from osivex.env import load_env
    load_env()
    services = sys.argv[1:] or ["sheets"]
    try:
        creds = get_credentials(services, interactive=True)
    except GoogleAuthError as e:
        sys.exit(str(e))
    print("Signed in. Scopes:", ", ".join(sorted(creds.scopes or [])))


if __name__ == "__main__":
    main()
