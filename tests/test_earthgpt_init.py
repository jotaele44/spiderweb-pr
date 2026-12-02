"""Tests for earthgpt/__init__.py: guarded optional imports and __all__."""

import importlib
import sys

import earthgpt


def test_full_environment_imports_everything():
    assert earthgpt.IMPORT_ERRORS == {}
    for name in earthgpt.__all__:
        assert hasattr(earthgpt, name), name


def test_failed_submodule_is_recorded_and_left_out(monkeypatch):
    # A None entry in sys.modules makes `from .pipeline import ...` raise
    # ImportError, which stands in for a missing optional dependency.
    monkeypatch.setitem(sys.modules, "earthgpt.pipeline", None)
    monkeypatch.delattr(earthgpt, "analyze_node")
    try:
        importlib.reload(earthgpt)
        assert "earthgpt.pipeline" in earthgpt.IMPORT_ERRORS["pipeline"]
        assert "analyze_node" not in earthgpt.__all__
        assert "tile_bbox" in earthgpt.__all__  # unaffected imports still export
        exec("from earthgpt import *", {})  # star import must not raise
    finally:
        monkeypatch.undo()
        importlib.reload(earthgpt)
    assert earthgpt.IMPORT_ERRORS == {}
    assert "analyze_node" in earthgpt.__all__
