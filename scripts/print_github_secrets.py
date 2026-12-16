"""Print the values to paste into GitHub repository secrets for the daily run.

Run it yourself, on your Mac, in a normal terminal window:

    python scripts/print_github_secrets.py            # all secrets
    python scripts/print_github_secrets.py OSIVEX_OAUTH_TOKEN_JSON   # just one

It only reads local files (.env and secrets/) and prints to your terminal. Nothing is
sent anywhere. Do not run it through an AI assistant or in a shared screen: the output
is the keys themselves. Clear the terminal afterwards.

Where to paste: GitHub > the repository > Settings > Secrets and variables > Actions >
New repository secret. Name = the line above each value, Secret = the value.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from osivex import google_auth as ga  # noqa: E402
from osivex.env import ENV_FILE, parse  # noqa: E402

REQUIRED = ("ANTHROPIC_API_KEY", "OSIVEX_SHEET_ID", "OSIVEX_OAUTH_TOKEN_JSON")
OPTIONAL = ("OSIVEX_OAUTH_CLIENT_JSON", "OSIVEX_POSTAL_ADDRESS", "USAJOBS_API_KEY",
            "USAJOBS_EMAIL")


def _compact(path: Path) -> str | None:
    """The JSON file on one line (GitHub secrets keep newlines too, but one line is
    easier to copy), or None when missing / not JSON."""
    try:
        return json.dumps(json.loads(path.read_text(encoding="utf-8")), separators=(",", ":"))
    except (OSError, ValueError):
        return None


def collect(env_values: dict, client: Path, token: Path) -> tuple[dict, list[str]]:
    """(secret name -> value, problems). Pure apart from reading the two files."""
    values: dict[str, str] = {}
    problems: list[str] = []
    for name in ("ANTHROPIC_API_KEY", "OSIVEX_SHEET_ID", "OSIVEX_POSTAL_ADDRESS",
                 "USAJOBS_API_KEY", "USAJOBS_EMAIL"):
        v = (env_values.get(name) or "").strip()
        if v:
            values[name] = v
    tok = _compact(token)
    if tok:
        values["OSIVEX_OAUTH_TOKEN_JSON"] = tok
        data = json.loads(tok)
        if not data.get("refresh_token"):
            problems.append("the token has no refresh_token: sign in again with "
                            "`python -m osivex.google_auth sheets gmail`")
        need = set(ga.scopes_for(["sheets", "gmail"]))
        if not need <= ga.granted_scopes(data):
            problems.append("the token lacks Sheets or Gmail drafts access: run "
                            "`python -m osivex.google_auth sheets gmail` first")
    cli = _compact(client)
    if cli:
        values["OSIVEX_OAUTH_CLIENT_JSON"] = cli
    for name in REQUIRED:
        if name not in values:
            problems.append(f"{name}: no value found locally")
    if "OSIVEX_POSTAL_ADDRESS" not in values:
        problems.append("OSIVEX_POSTAL_ADDRESS is empty: drafts will keep the NOT READY "
                        "line until the postal address is set (rule 7)")
    return values, problems


def main(argv: list[str]) -> int:
    import os
    env_values = {**(parse(ENV_FILE.read_text(encoding="utf-8")) if ENV_FILE.exists() else {}),
                  **{k: v for k, v in os.environ.items() if k.startswith(("OSIVEX_",
                                                                          "ANTHROPIC_",
                                                                          "USAJOBS_"))}}
    values, problems = collect(env_values, ga.client_path(env_values), ga.token_path(env_values))
    wanted = argv or [*REQUIRED, *OPTIONAL]
    for name in wanted:
        if name not in (*REQUIRED, *OPTIONAL):
            print(f"Unknown secret {name}; known: {', '.join((*REQUIRED, *OPTIONAL))}")
            return 2
    for name in wanted:
        if name in values:
            print(f"\n===== {name} =====\n{values[name]}")
    if problems:
        print("\nCheck before pasting:")
        for p in problems:
            print(f"  - {p}")
    print("\nPaste each value into GitHub > Settings > Secrets and variables > Actions, "
          "then clear this terminal.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
