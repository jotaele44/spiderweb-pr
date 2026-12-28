"""Tests for tools/check_ruff_ratchet.py."""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "check_ruff_ratchet", ROOT / "tools" / "check_ruff_ratchet.py"
)
ratchet = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ratchet)


def test_evaluate_clean_state_passes():
    assert ratchet.evaluate({"a.py"}, {"a.py"}) == ([], [])


def test_evaluate_flags_new_debt():
    new_debt, stale = ratchet.evaluate({"a.py", "b.py"}, {"a.py"})
    assert new_debt == ["b.py"]
    assert stale == []


def test_evaluate_flags_stale_entries():
    new_debt, stale = ratchet.evaluate(set(), {"fixed.py"})
    assert new_debt == []
    assert stale == ["fixed.py"]


def test_read_denylist_ignores_comments_and_blanks(tmp_path):
    p = tmp_path / "deny.txt"
    p.write_text("# header\n\na.py\n  b.py  \n", encoding="utf-8")
    assert ratchet.read_denylist(p) == {"a.py", "b.py"}
    assert ratchet.read_denylist(tmp_path / "missing.txt") == set()


@pytest.fixture
def repo(tmp_path):
    if shutil.which("git") is None:
        pytest.skip("git not available")
    pytest.importorskip("ruff")
    (tmp_path / "pyproject.toml").write_text(
        '[tool.ruff]\nline-length = 88\n[tool.ruff.lint]\nselect = ["F"]\n',
        encoding="utf-8",
    )
    (tmp_path / "clean.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "dirty.py").write_text("import os\n", encoding="utf-8")
    (tmp_path / "tools").mkdir()
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    return tmp_path


def test_main_write_then_check_passes(repo, capsys):
    assert ratchet.main(["--write"], root=repo) == 0
    listed = ratchet.read_denylist(repo / ratchet.DENYLIST)
    assert listed == {"dirty.py"}
    assert ratchet.main([], root=repo) == 0


def test_main_fails_on_new_debt(repo, capsys):
    ratchet.main(["--write"], root=repo)
    (repo / "clean.py").write_text("import sys\n", encoding="utf-8")
    assert ratchet.main([], root=repo) == 1
    assert "clean.py" in capsys.readouterr().out


def test_main_fails_when_listed_file_is_fixed(repo, capsys):
    ratchet.main(["--write"], root=repo)
    (repo / "dirty.py").write_text("y = 2\n", encoding="utf-8")
    assert ratchet.main([], root=repo) == 1
    assert "No longer failing" in capsys.readouterr().out
