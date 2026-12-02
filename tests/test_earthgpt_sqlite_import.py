"""Tests for integration/earthgpt_sqlite_import.py (EarthGPT → priis.db)."""

import asyncio
import json
import re
import sqlite3
from pathlib import Path

import pytest

from earthgpt.corridor_graph import build_corridor_candidates
from earthgpt.target_ranker import run_target_ranker
from integration import earthgpt_sqlite_import as imp

REPO = Path(__file__).resolve().parent.parent
SCHEMA = REPO / "server" / "database" / "schema_sqlite.sql"
PRIIS_TS = REPO / "server" / "frontend" / "src" / "schemas" / "priis.ts"


# ── Fixtures built from the real producers' output shapes ─────────────────────


def _tile(node_id, lat, lon, risk, *, decision=None, status="ok", zoom=16):
    """A row shaped like earthgpt.pipeline.analyze_node() output."""
    return {
        "node_id": node_id,
        "lat": lat,
        "lon": lon,
        "x": 1,
        "y": 2,
        "zoom": zoom,
        "ts_epoch": 1_700_000_000,
        "entropy": 55.0,
        "edge_density": 0.2,
        "banding": 12.0,
        "axis_coherence": 40.0,
        "risk_final_v2_0_100": risk,
        "score": round(risk / 100.0, 4),
        "decision": decision or ("anomaly" if risk >= 50 else "normal"),
        "status": status,
    }


@pytest.fixture
def tiles():
    return [
        _tile("16_1_1", 18.3000, -66.7000, 80.0),
        _tile("16_1_2", 18.3010, -66.7010, 60.0),
        _tile("16_9_9", 18.4500, -66.1000, 35.0),
        _tile("16_9_8", 18.4505, -66.1005, 10.0),
    ]


@pytest.fixture
def ranked_targets(tiles):
    """Ranked targets exactly as run_target_ranker() emits them."""
    candidates = build_corridor_candidates(
        tiles, seams=[], max_gap_deg=0.01, min_tiles=2
    )
    ranked = run_target_ranker(candidates, min_score=0.0, min_nodes=1)
    assert ranked, "fixture must produce at least one ranked corridor"
    assert "lat" not in ranked[0] and "centroid_lat" in ranked[0]
    return ranked


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "priis.db"
    con = sqlite3.connect(path)
    con.executescript(SCHEMA.read_text())
    con.commit()
    con.close()
    return path


def _write_jsonl(path, rows):
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    return path


def _counts(db):
    con = sqlite3.connect(db)
    try:
        sites = con.execute("SELECT COUNT(*) FROM sites").fetchone()[0]
        anomalies = con.execute("SELECT COUNT(*) FROM anomalies").fetchone()[0]
        null_island = con.execute(
            "SELECT COUNT(*) FROM sites WHERE lat = 0 AND lng = 0"
        ).fetchone()[0]
        return sites, anomalies, null_island
    finally:
        con.close()


# ── normalise_row ─────────────────────────────────────────────────────────────


def test_tile_row_normalises(tiles):
    node = imp.normalise_row(tiles[0])
    assert node["shape"] == "tile"
    assert (node["lat"], node["lon"]) == (18.3, -66.7)
    assert node["risk_score"] == 80.0
    assert node["band"] == "hi"
    assert node["node_id"] == "16_1_1"


def test_ranked_target_row_normalises(ranked_targets):
    top = ranked_targets[0]
    node = imp.normalise_row(top)
    assert node["shape"] == "corridor"
    assert node["lat"] == top["centroid_lat"]
    assert node["lon"] == top["centroid_lon"]
    assert node["risk_score"] == top["max_risk"]
    assert node["node_count"] == top["node_count"]


def test_seam_chain_row_has_no_coordinates():
    from earthgpt.seam_chain import build_seam_chains

    seams = [
        {"seam_id": "s1", "x1": 1, "y1": 1, "x2": 1, "y2": 2, "seam_score": 0.8},
        {"seam_id": "s2", "x1": 1, "y1": 2, "x2": 1, "y2": 3, "seam_score": 0.7},
    ]
    chains = build_seam_chains(seams)
    assert chains
    for chain in chains:
        assert imp.normalise_row(chain) is None


def test_zero_risk_is_kept_not_replaced_by_score():
    row = {"lat": 18.0, "lon": -66.0, "risk_final_v2_0_100": 0, "score": 0.9}
    assert imp.normalise_row(row)["risk_score"] == 0.0


def test_v3_risk_is_not_rescaled():
    row = {"lat": 18.0, "lon": -66.0, "risk_final_v3_0_100": 0.8}
    assert imp.normalise_row(row)["risk_score"] == 0.8


def test_score_only_row_is_scaled_to_0_100():
    row = {"lat": 18.0, "lon": -66.0, "score": 0.42}
    assert imp.normalise_row(row)["risk_score"] == 42.0


def test_zero_latitude_is_a_coordinate():
    assert imp.normalise_row({"lat": 0.0, "lon": 10.0, "score": 0.1})["lat"] == 0.0


@pytest.mark.parametrize(
    "risk,band",
    [
        (0, "lo"),
        (49.99, "lo"),
        (50, "md"),
        (74.99, "md"),
        (75, "hi"),
        (100, "hi"),
    ],
)
def test_risk_to_band(risk, band):
    assert imp.risk_to_band(risk) == band


# ── import_rows / upsert_nodes ────────────────────────────────────────────────


def test_import_is_idempotent(db, tiles, ranked_targets):
    rows = tiles + ranked_targets
    for _ in range(2):
        con = sqlite3.connect(db)
        imp.ensure_schema(con)
        stats = imp.import_rows(rows, con)
        con.commit()
        con.close()
    sites, anomalies, null_island = _counts(db)
    assert sites == len(tiles) + len(ranked_targets)
    # tiles at 80/60/35 and every corridor (max_risk >= 35) get an anomaly row
    assert anomalies == 3 + len(ranked_targets)
    assert null_island == 0
    assert stats["sites_upserted"] == sites


def test_rows_are_tagged_predicted(db, tiles):
    con = sqlite3.connect(db)
    imp.import_rows(tiles, con)
    con.commit()
    kinds = {
        r[0] for r in con.execute("SELECT DISTINCT infrastructure_class FROM sites")
    }
    cats = {r[0] for r in con.execute("SELECT DISTINCT category FROM anomalies")}
    factors = json.loads(
        con.execute("SELECT factors FROM anomalies LIMIT 1").fetchone()[0]
    )
    con.close()
    assert kinds == {imp.SOURCE_TAG}
    assert cats == {"imagery"}
    assert any(f["tag"] == "source" and imp.SOURCE_TAG in f["note"] for f in factors)


def test_skips_are_counted(db, tiles):
    rows = tiles + [
        _tile("16_5_5", 18.2, -66.2, 90.0, status="no_image", decision="no_data"),
        {"chain_id": "chain_0", "max_seam_score": 0.9},
        "not a dict",
    ]
    con = sqlite3.connect(db)
    stats = imp.import_rows(rows, con, min_risk=30)
    con.commit()
    con.close()
    assert stats["rows_read"] == 7
    assert stats["skipped_no_coords"] == 2
    assert stats["skipped_failed"] == 1
    assert stats["skipped_min_risk"] == 1  # the 10.0 tile
    assert stats["sites_upserted"] == 3


def test_dry_run_writes_nothing(db, tiles):
    stats = imp.import_rows(tiles, None, dry_run=True)
    assert stats["sites_upserted"] == 4
    assert stats["anomalies_upserted"] == 3
    assert _counts(db)[:2] == (0, 0)


def test_upsert_without_connection_requires_dry_run(tiles):
    with pytest.raises(ValueError):
        imp.upsert_nodes([imp.normalise_row(tiles[0])], None)


def test_ensure_schema_rejects_db_without_sites(tmp_path):
    con = sqlite3.connect(tmp_path / "empty.db")
    with pytest.raises(sqlite3.OperationalError):
        imp.ensure_schema(con)
    con.close()


def test_ensure_schema_adds_missing_column(tmp_path):
    con = sqlite3.connect(tmp_path / "old.db")
    con.execute(
        "CREATE TABLE sites (id TEXT PRIMARY KEY, name TEXT, kind TEXT, lat REAL, "
        "lng REAL, sensitive INTEGER)"
    )
    imp.ensure_schema(con)
    cols = {r[1] for r in con.execute("PRAGMA table_info(sites)")}
    con.close()
    assert "infrastructure_class" in cols


# ── CLI ───────────────────────────────────────────────────────────────────────


def test_cli_imports_ranked_targets(db, tmp_path, ranked_targets, capsys):
    src = _write_jsonl(tmp_path / "ranked_targets.jsonl", ranked_targets)
    assert imp.main(["--input", str(src), "--db", str(db)]) == 0
    assert _counts(db)[0] == len(ranked_targets)
    assert "sites upserted" in capsys.readouterr().out


def test_cli_dry_run_needs_no_db(tmp_path, tiles):
    src = _write_jsonl(tmp_path / "phase2.jsonl", tiles)
    assert (
        imp.main(
            ["--input", str(src), "--db", str(tmp_path / "absent.db"), "--dry-run"]
        )
        == 0
    )


def test_cli_missing_input_exits_1(tmp_path):
    assert imp.main(["--input", str(tmp_path / "nope.jsonl")]) == 1


def test_cli_missing_db_exits_2(tmp_path, tiles):
    src = _write_jsonl(tmp_path / "phase2.jsonl", tiles)
    assert imp.main(["--input", str(src), "--db", str(tmp_path / "absent.db")]) == 2


def test_cli_db_without_schema_exits_2(tmp_path, tiles):
    src = _write_jsonl(tmp_path / "phase2.jsonl", tiles)
    bare = tmp_path / "bare.db"
    sqlite3.connect(bare).close()
    assert imp.main(["--input", str(src), "--db", str(bare)]) == 2


def test_cli_empty_input_exits_3(tmp_path):
    src = tmp_path / "empty.jsonl"
    src.write_text("\n{not json}\n")
    assert imp.main(["--input", str(src), "--dry-run"]) == 3


def test_cli_rows_without_coordinates_exit_3(tmp_path):
    src = _write_jsonl(
        tmp_path / "seam_chains.jsonl", [{"chain_id": "c", "max_seam_score": 1}]
    )
    assert imp.main(["--input", str(src), "--dry-run"]) == 3


# ── Re-scoring reconciles earlier anomalies ───────────────────────────────────


def _anomaly_rows(db):
    con = sqlite3.connect(db)
    try:
        return con.execute("SELECT id, score, band FROM anomalies").fetchall()
    finally:
        con.close()


def _import(db, rows, **kwargs):
    con = sqlite3.connect(db)
    try:
        stats = imp.import_rows(rows, con, **kwargs)
        con.commit()
        return stats
    finally:
        con.close()


def test_rescore_below_threshold_removes_stale_anomaly(db):
    _import(db, [_tile("16_1_1", 18.3, -66.7, 80.0)])
    assert len(_anomaly_rows(db)) == 1

    stats = _import(db, [_tile("16_1_1", 18.3, -66.7, 10.0)])
    assert stats["anomalies_removed"] == 1
    assert _anomaly_rows(db) == []
    assert _counts(db)[0] == 1  # the site itself stays, with its latest import


def test_rescore_above_threshold_updates_in_place(db):
    _import(db, [_tile("16_1_1", 18.3, -66.7, 80.0)])
    _import(db, [_tile("16_1_1", 18.3, -66.7, 55.0)])
    rows = _anomaly_rows(db)
    assert len(rows) == 1
    assert rows[0][1:] == (0.55, "md")


@pytest.mark.parametrize(
    "rescore, kwargs",
    [
        (_tile("16_1_1", 18.3, -66.7, 0.0, status="no_image", decision="no_data"), {}),
        (_tile("16_1_1", 18.3, -66.7, 10.0), {"min_risk": 30}),
    ],
    ids=["failed-tile", "below-min-risk"],
)
def test_skipped_rows_leave_existing_anomaly(db, rescore, kwargs):
    _import(db, [_tile("16_1_1", 18.3, -66.7, 80.0)])
    stats = _import(db, [rescore], **kwargs)
    assert stats["anomalies_removed"] == 0
    assert len(_anomaly_rows(db)) == 1


def test_reconcile_never_touches_other_anomalies(db):
    con = sqlite3.connect(db)
    con.execute(
        "INSERT INTO anomalies (id, title, category, score, band, summary) "
        "VALUES ('DEMO-AN-1', 'other', 'imagery', 0.9, 'hi', 'not ours')"
    )
    con.commit()
    con.close()
    _import(db, [_tile("16_1_1", 18.3, -66.7, 10.0)])
    assert [r[0] for r in _anomaly_rows(db)] == ["DEMO-AN-1"]


# ── PRIIS API contract (what the frontend validates) ──────────────────────────


def _zod_object(name):
    text = PRIIS_TS.read_text()
    match = re.search(rf"export const {name} = z\.object\(\{{(.*?)\n\}}\);", text, re.S)
    assert match, f"{name} not found in {PRIIS_TS}"
    return match.group(1)


def _zod_enum(schema, field):
    match = re.search(rf"\b{field}: z\.enum\(\[(.*?)\]\)", _zod_object(schema), re.S)
    assert match, f"{schema}.{field} enum not found"
    return set(re.findall(r'"([^"]+)"', match.group(1)))


def _confidence_literals():
    line = re.search(r"ConfidenceSchema = (.*);", PRIIS_TS.read_text()).group(1)
    return {int(v) for v in re.findall(r"z\.literal\((\d+)\)", line)}


def test_imported_rows_satisfy_priis_api_contract(
    db, tiles, ranked_targets, monkeypatch
):
    """Rows served by the real /anomalies and /sites handlers pass the frontend
    contract in server/frontend/src/schemas/priis.ts."""
    pytest.importorskip("fastapi")
    pytest.importorskip("aiosqlite")
    import server.backend.main as backend

    _import(db, tiles + ranked_targets)
    monkeypatch.setattr(backend, "DB_PATH", db)
    anomalies = asyncio.run(backend.list_anomalies())
    sites = asyncio.run(backend.list_sites())

    categories = _zod_enum("AnomalySchema", "category")
    bands = _zod_enum("AnomalySchema", "band")
    tags = _zod_enum("AnomalyFactorSchema", "tag")
    confidences = _confidence_literals()
    assert {"imagery", "spatial"} <= categories and bands == {"lo", "md", "hi"}

    assert {a["category"] for a in anomalies} == {"imagery", "spatial"}
    for a in anomalies:
        assert isinstance(a["id"], str) and isinstance(a["title"], str)
        assert isinstance(a["summary"], str) and isinstance(a["siteId"], str)
        assert a["category"] in categories
        assert a["band"] in bands
        assert isinstance(a["score"], float) and 0.0 <= a["score"] <= 1.0
        assert a["confidence"] in confidences
        for key in ("contracts", "events", "contradictions"):
            assert isinstance(a[key], list), key
        assert a["factors"], "every imported anomaly explains itself"
        for factor in a["factors"]:
            assert set(factor) == {"tag", "note"}
            assert factor["tag"] in tags and isinstance(factor["note"], str)

    assert len(sites) == len(tiles) + len(ranked_targets)
    for site in sites:
        assert isinstance(site["lat"], float) and isinstance(site["lng"], float)
        assert isinstance(site["sensitive"], bool) and isinstance(site["kind"], str)
