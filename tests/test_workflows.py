"""The GitHub Actions workflows and the secrets helper: secrets are never printed and
never uploaded. Plain text checks (no YAML library needed)."""
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
WF = ROOT / ".github" / "workflows"
DAILY_FILE = WF / "daily.yml"
# The scheduled daily run needs the working repository's secrets, so this showcase copy
# ships without it; the checks of that workflow are skipped here, not deleted.
DAILY = DAILY_FILE.read_text(encoding="utf-8") if DAILY_FILE.exists() else ""
needs_daily = pytest.mark.skipif(
    not DAILY_FILE.exists(),
    reason="daily.yml is not in this showcase copy (it needs the private repository's secrets)")
TESTS = (WF / "tests.yml").read_text(encoding="utf-8")


def test_ci_runs_pytest_on_push_and_pull_request_without_secrets():
    assert "push:" in TESTS and "pull_request:" in TESTS and "pytest" in TESTS
    assert "secrets." not in TESTS


@needs_daily
def test_daily_runs_on_weekdays_and_by_hand_never_overlapping():
    assert re.search(r'cron: "\d+ \d+ \* \* 1-5"', DAILY)
    assert "workflow_dispatch:" in DAILY
    assert "concurrency:" in DAILY and "cancel-in-progress: false" in DAILY
    assert "python run.py --daily" in DAILY and "playwright install" in DAILY


@needs_daily
def test_secrets_are_only_used_through_env():
    for line in DAILY.splitlines():
        if "secrets." in line and not line.strip().startswith("#"):
            assert re.fullmatch(r"\s+[A-Z_]+: \$\{\{ secrets\.[A-Z_]+ \}\}", line), line


@needs_daily
def test_secrets_are_never_echoed_or_traced():
    assert "set -x" not in DAILY
    for line in DAILY.splitlines():
        if re.search(r"\becho\b", line):
            assert not re.search(r"\$\{?(OAUTH_|ANTHROPIC|OSIVEX_SHEET)", line), line
    writes = re.findall(r"printf '%s' \"\$(\w+)\" > (\S+)", DAILY)
    assert writes and all(dest.startswith("secrets/") for _, dest in writes)
    assert "umask 077" in DAILY and "rm -rf secrets" in DAILY


@needs_daily
def test_only_out_is_uploaded_and_only_for_7_days():
    uploads = re.findall(r"uses: actions/upload-artifact@\S+\n(?:\s+.+\n)+", DAILY)
    assert len(uploads) == 1
    paths = re.findall(r"path: (.+)", uploads[0])
    assert paths == ["out/"] and "retention-days: 7" in uploads[0]


def test_secret_files_are_git_ignored():
    ignored = (ROOT / ".gitignore").read_text().split()
    assert {"secrets/", ".env", "out/"} <= set(ignored)


# ---- scripts/print_github_secrets.py ------------------------------------------------

def test_helper_collects_values_and_warns(tmp_path):
    import sys
    sys.path.insert(0, str(ROOT / "scripts"))
    import print_github_secrets as p
    token = tmp_path / "token.json"
    token.write_text(json.dumps({"refresh_token": "r", "scopes": [
        "https://www.googleapis.com/auth/spreadsheets"]}, indent=2))
    values, problems = p.collect({"ANTHROPIC_API_KEY": "k", "OSIVEX_SHEET_ID": "s"},
                                 tmp_path / "missing.json", token)
    assert values["OSIVEX_OAUTH_TOKEN_JSON"] == json.dumps(json.loads(token.read_text()),
                                                           separators=(",", ":"))
    assert "\n" not in values["OSIVEX_OAUTH_TOKEN_JSON"]
    assert any("lacks Sheets or Gmail" in x for x in problems)
    assert any("POSTAL_ADDRESS" in x for x in problems)
    assert "OSIVEX_OAUTH_CLIENT_JSON" not in values


# The first major version of each action that runs on Node.js 24 (older ones run on
# Node.js 20, which GitHub warns about and is retiring). Checked in each action.yml.
NODE24_FROM = {"actions/checkout": 5, "actions/setup-python": 6, "actions/cache": 5,
               "actions/upload-artifact": 6}


def test_every_action_runs_on_node_24():
    used = re.findall(r"uses: ([\w-]+/[\w-]+)@v(\d+)", DAILY + TESTS)
    assert used
    for action, major in used:
        assert action in NODE24_FROM, f"{action}: add its first Node 24 major here"
        assert int(major) >= NODE24_FROM[action], f"{action}@v{major} runs on Node 20"
