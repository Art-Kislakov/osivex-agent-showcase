"""Tests never write to the real out/ folder (it holds real organizations' data)."""
import pytest

from osivex import output, runlog


@pytest.fixture(autouse=True)
def isolated_out(tmp_path, monkeypatch):
    root = tmp_path / "out"
    monkeypatch.setattr(output, "OUT", root)
    monkeypatch.setattr(runlog, "OUT", root)
    return root


@pytest.fixture(autouse=True)
def not_in_ci(monkeypatch):
    """The suite runs the same locally and on GitHub Actions: CI / GITHUB_ACTIONS change
    messages and the browser sign-in decision, so they are cleared for every test.
    A test that needs the cloud behaviour sets them itself."""
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
