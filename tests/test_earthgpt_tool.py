"""Tests for llm/earthgpt_tool.py. No network: tile fetches are stubbed."""

import json
import sqlite3
from pathlib import Path

import pytest

pytest.importorskip("PIL")
from PIL import Image  # noqa: E402

from earthgpt import tiles_provider  # noqa: E402
from earthgpt.corridor_graph import build_corridor_candidates  # noqa: E402
from earthgpt.target_ranker import run_target_ranker  # noqa: E402
from llm import earthgpt_tool  # noqa: E402

SCHEMA = (
    Path(__file__).resolve().parent.parent / "server" / "database" / "schema_sqlite.sql"
)


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "priis.db"
    con = sqlite3.connect(path)
    con.executescript(SCHEMA.read_text())
    con.commit()
    con.close()
    return path


def _noisy_image():
    img = Image.new("RGB", (64, 64))
    img.putdata(
        [((i * 37) % 256, (i * 91) % 256, (i * 13) % 256) for i in range(64 * 64)]
    )
    return img


@pytest.fixture
def stub_fetch(monkeypatch):
    """Stub the provider bridge; record which provider each call asked for."""
    calls = []

    def _with_provenance(x, y, zoom, *, provider=None, date_range=None):
        calls.append(provider)
        if provider == "gibs":
            return _noisy_image(), "gibs"
        return _noisy_image(), "osm"  # anything else falls back to OSM

    monkeypatch.setattr(
        tiles_provider, "fetch_tile_xy_with_provenance", _with_provenance
    )
    return calls


def test_reported_provider_matches_fetch_path(stub_fetch):
    result = earthgpt_tool.analyze_location(18.311, -66.747, 16, provider="gibs")
    assert stub_fetch == ["gibs"]
    assert result["provider"] == "gibs"
    assert result["provider_requested"] == "gibs"
    assert result["status"] == "ok"
    assert result["decision"] in ("anomaly", "normal")
    assert 0.0 <= result["risk_score"] <= 100.0


def test_fallback_is_reported_as_osm(stub_fetch):
    result = earthgpt_tool.analyze_location(18.311, -66.747, 16, provider="sentinelhub")
    assert result["provider_requested"] == "sentinelhub"
    assert result["provider"] == "osm"


def test_failed_fetch_is_an_error_and_not_written(monkeypatch, db):
    monkeypatch.setattr(
        tiles_provider,
        "fetch_tile_xy_with_provenance",
        lambda x, y, z, **kw: (None, "osm"),
    )
    result = earthgpt_tool.analyze_location(18.3, -66.7, 16, db_path=db)
    assert result["status"] == "error"
    assert result["decision"] == "no_data"
    assert result["site_written"] is False
    with sqlite3.connect(db) as con:
        assert con.execute("SELECT COUNT(*) FROM sites").fetchone()[0] == 0


def test_successful_analysis_is_written(stub_fetch, db):
    result = earthgpt_tool.analyze_location(
        18.3, -66.7, 16, provider="gibs", db_path=db
    )
    assert result["site_written"] is True
    with sqlite3.connect(db) as con:
        row = con.execute(
            "SELECT kind, lat, lng, infrastructure_class FROM sites"
        ).fetchone()
    assert row == ("earthgpt_tile", 18.3, -66.7, "earthgpt_predicted")


def test_dry_run_does_not_write(stub_fetch, db):
    earthgpt_tool.analyze_location(18.3, -66.7, 16, db_path=db, dry_run=True)
    with sqlite3.connect(db) as con:
        assert con.execute("SELECT COUNT(*) FROM sites").fetchone()[0] == 0


def test_db_error_is_reported_not_raised(stub_fetch, tmp_path):
    bare = tmp_path / "bare.db"
    sqlite3.connect(bare).close()
    result = earthgpt_tool.analyze_location(18.3, -66.7, 16, db_path=bare)
    assert result["status"] == "ok"
    assert "sites table not found" in result["db_error"]


def test_earthgpt_unavailable(monkeypatch):
    def _missing():
        raise ImportError("no earthgpt")

    monkeypatch.setattr(earthgpt_tool, "_load_earthgpt", _missing)
    result = earthgpt_tool.analyze_location(18.3, -66.7)
    assert result["status"] == "error"
    assert "no earthgpt" in result["error"]
    assert result["decision"] == "error"


def test_import_ranked_targets_places_nothing_at_null_island(db, tmp_path):
    nodes = [
        {
            "node_id": "a",
            "lat": 18.30,
            "lon": -66.70,
            "score": 0.8,
            "risk_final_v2_0_100": 80.0,
        },
        {
            "node_id": "b",
            "lat": 18.301,
            "lon": -66.701,
            "score": 0.6,
            "risk_final_v2_0_100": 60.0,
        },
    ]
    ranked = run_target_ranker(
        build_corridor_candidates(nodes, seams=[]), min_score=0.0
    )
    src = tmp_path / "ranked_targets.jsonl"
    src.write_text("\n".join(json.dumps(r) for r in ranked))

    stats = earthgpt_tool.import_results_to_db(src, db)
    assert stats["sites_upserted"] == len(ranked) >= 1
    with sqlite3.connect(db) as con:
        assert (
            con.execute(
                "SELECT COUNT(*) FROM sites WHERE lat = 0 AND lng = 0"
            ).fetchone()[0]
            == 0
        )
        kinds = {r[0] for r in con.execute("SELECT kind FROM sites")}
    assert kinds == {"earthgpt_corridor"}


def test_import_dry_run_and_missing_file(db, tmp_path):
    src = tmp_path / "rows.jsonl"
    src.write_text(
        json.dumps({"lat": 18.0, "lon": -66.0, "risk_final_v2_0_100": 40}) + "\n"
    )
    stats = earthgpt_tool.import_results_to_db(src, db, dry_run=True)
    assert stats["sites_upserted"] == 1 and stats["anomalies_upserted"] == 1
    with pytest.raises(FileNotFoundError):
        earthgpt_tool.import_results_to_db(tmp_path / "missing.jsonl", db)
