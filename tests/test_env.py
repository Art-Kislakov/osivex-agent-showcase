""".env loading: run.py must work from any terminal without `source .env`.
Uses a temporary .env; the real one is never read."""
import sys

import pytest

import run
from osivex import env as envmod


def test_parse_formats():
    text = ("# comment\n\nA=1\nexport B=two\nC=\"quoted value\"\nD='single'\n"
            "E=\nF = spaced \nnot a line\n")
    assert envmod.parse(text) == {"A": "1", "B": "two", "C": "quoted value",
                                  "D": "single", "E": "", "F": "spaced"}


def test_existing_variables_win(tmp_path):
    f = tmp_path / ".env"
    f.write_text("OSIVEX_SHEET_ID=from-file\nOSIVEX_MODEL=m\n")
    environ = {"OSIVEX_SHEET_ID": "from-ci"}
    assert envmod.load_env(f, environ) == ["OSIVEX_MODEL"]
    assert environ == {"OSIVEX_SHEET_ID": "from-ci", "OSIVEX_MODEL": "m"}


def test_empty_variable_in_the_terminal_is_filled(tmp_path):
    f = tmp_path / ".env"
    f.write_text("OSIVEX_SHEET_ID=from-file\n")
    environ = {"OSIVEX_SHEET_ID": ""}
    envmod.load_env(f, environ)
    assert environ["OSIVEX_SHEET_ID"] == "from-file"


def test_missing_file_is_fine(tmp_path):
    assert envmod.load_env(tmp_path / "none", {}) == []


def test_env_file_is_the_project_root_not_the_cwd():
    assert envmod.ENV_FILE == envmod.ROOT / ".env"


def test_run_py_reads_env_without_source(tmp_path, monkeypatch):
    """The bug: `python run.py --sync-tracker` from a fresh terminal said
    'OSIVEX_SHEET_ID not set' because nothing loaded .env."""
    f = tmp_path / ".env"
    f.write_text("OSIVEX_SHEET_ID=1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789\n")
    monkeypatch.setattr(envmod, "ENV_FILE", f)
    monkeypatch.delenv("OSIVEX_SHEET_ID", raising=False)
    monkeypatch.chdir(tmp_path.parent)  # any working directory
    seen = {}

    def fake_open_tracker(**kw):
        import os
        seen["sheet_id_set"] = bool(os.environ.get("OSIVEX_SHEET_ID"))
        raise SystemExit(0)
    monkeypatch.setattr(run, "open_tracker", fake_open_tracker)
    monkeypatch.setattr(sys, "argv", ["run.py", "--sync-tracker"])
    with pytest.raises(SystemExit):
        run.main()
    assert seen == {"sheet_id_set": True}
