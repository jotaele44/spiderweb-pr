"""SPW-003: shared error base and narrowed exception handlers."""

from __future__ import annotations

import importlib
import inspect
import logging
import re
import sqlite3
from pathlib import Path

import pytest

from spiderweb.errors import SpiderwebError

ROOT = Path(__file__).resolve().parent.parent
_CLASS_DEF = re.compile(r"^class (\w+(?:Error|Exception))\(", re.M)


def _error_classes():
    """Every error class defined at module level in spiderweb/ and pipeline/."""
    found = []
    for package in ("spiderweb", "pipeline"):
        for path in sorted((ROOT / package).rglob("*.py")):
            names = _CLASS_DEF.findall(path.read_text(encoding="utf-8"))
            if not names:
                continue
            module_name = ".".join(path.relative_to(ROOT).with_suffix("").parts)
            try:
                module = importlib.import_module(module_name)
            except ImportError:  # optional extra (e.g. shapely) not installed here
                continue
            for name in names:
                found.append(getattr(module, name))
    return found


ERROR_CLASSES = _error_classes()


def test_discovery_finds_the_known_classes():
    names = {cls.__name__ for cls in ERROR_CLASSES}
    assert {"GisQueryError", "PipelineError", "BatchError", "ConfigError"} <= names
    assert len(ERROR_CLASSES) >= 48


@pytest.mark.parametrize("cls", ERROR_CLASSES, ids=lambda c: f"{c.__module__}.{c.__name__}")
def test_every_library_error_derives_from_the_shared_base(cls):
    assert issubclass(cls, SpiderwebError)
    assert re.fullmatch(r"[a-z][a-z0-9_]*", cls.code)


def test_error_codes_are_unique():
    codes = [cls.code for cls in ERROR_CLASSES if inspect.isclass(cls)]
    duplicates = {c for c in codes if codes.count(c) > 1}
    assert not duplicates


def test_builtin_parents_are_kept_for_compatibility():
    from pipeline.errors import BatchError, PipelineError
    from spiderweb.gis_query import GisQueryError

    assert issubclass(GisQueryError, ValueError)
    assert issubclass(BatchError, ValueError)
    assert not issubclass(PipelineError, ValueError)
    with pytest.raises(ValueError):
        raise GisQueryError("bad AOI")


def test_code_defaults_to_snake_case_and_can_be_overridden():
    class HTTPTimeoutError(SpiderwebError):
        pass

    class Custom(SpiderwebError):
        code = "custom_code"

    assert HTTPTimeoutError.code == "http_timeout_error"
    assert Custom.code == "custom_code"
    assert SpiderwebError.code == "spiderweb_error"


def test_to_dict_is_stable():
    from spiderweb.gis_query import GisQueryError

    assert GisQueryError("bad AOI").to_dict() == {
        "code": "gis_query_error",
        "type": "GisQueryError",
        "message": "bad AOI",
    }


# ── Narrowed handlers ────────────────────────────────────────────────────────


def test_missing_table_still_degrades_to_empty(tmp_path):
    from pipeline.operational_intelligence import ReportGenerator

    db = tmp_path / "empty.db"
    sqlite3.connect(db).close()
    assert ReportGenerator(str(db)).severity_breakdown() == {}


def test_non_database_errors_now_propagate(tmp_path, monkeypatch):
    import pipeline.operational_intelligence as oi

    class Broken:
        row_factory = None

        def execute(self, *args, **kwargs):
            raise RuntimeError("programming bug")

        def close(self):
            pass

    monkeypatch.setattr(oi.sqlite3, "connect", lambda *a, **k: Broken())
    with pytest.raises(RuntimeError, match="programming bug"):
        oi.ReportGenerator(str(tmp_path / "x.db")).severity_breakdown()


def test_malformed_timestamps_fall_back_to_defaults(tmp_path):
    from pipeline.mission_inference import (
        MarkovChainPredictor,
        MultiFactorMissionScorer,
    )

    scorer = MultiFactorMissionScorer(str(tmp_path / "x.db"))
    assert scorer._score_time_pattern("not-a-time", "daytime") == 0.5
    assert scorer._score_time_pattern(None, "daytime") == 0.5
    predictor = MarkovChainPredictor(str(tmp_path / "x.db"))
    predictor.train([{"callsign": "N1", "takeoff_time": "garbage"}])


def test_aircraft_lookup_failure_is_logged_not_hidden(tmp_path, caplog):
    from pipeline.aircraft_intelligence import AircraftIntelligence, AircraftProfile

    db = tmp_path / "empty.db"
    sqlite3.connect(db).close()
    profile = AircraftProfile(callsign="N123")
    with caplog.at_level(logging.WARNING, logger="pipeline.aircraft_intelligence"):
        AircraftIntelligence(str(db))._enrich_from_db(profile)
    assert "flight history lookup failed for N123" in caplog.text
    assert profile.total_flights == 0
