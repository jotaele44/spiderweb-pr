#!/usr/bin/env python3
"""Rescore Spiderweb Pins into distributed ILAP clusters.

Input:  configs/master_pin_registry.yaml
Output: outputs/RESCORED_ILAP_CLUSTER_LEDGER_v1.yaml by default

The script groups atomic Pins by ``ilap_cluster_id`` and computes a bounded coherence score from
functional-role diversity, domain diversity, evidence tier, contradiction penalties, and cluster
size. When the registry is still labels-only (``pins: []``), it emits an explicit empty coverage
ledger instead of inventing cluster assignments.

``cluster_geometry`` is the convex hull of the positions of a cluster's Pins, and nothing more:
fewer than three positions, or positions on one line, give ``null``, never a buffer or a guess.
``cluster_geometry_basis`` lists the Pins used and those left out for having no position. The hull
is the extent of the evidence points, not the outline of a site.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List

REPO_ROOT = Path(__file__).resolve().parent.parent
GEOMETRY_METHOD = "convex_hull_of_pin_positions"
# Square degrees, about 0.01 m2: below this, a hull is only rounding noise around a line.
MIN_HULL_AREA = 1e-12
DEFAULT_REGISTRY = REPO_ROOT / "configs" / "master_pin_registry.yaml"
DEFAULT_OUTPUT = REPO_ROOT / "outputs" / "RESCORED_ILAP_CLUSTER_LEDGER_v1.yaml"

TIER_VALUE = {"T1": 15, "T2": 10, "T3": 5, "T4": 1}
TIER_ORDER = {"T1": 4, "T2": 3, "T3": 2, "T4": 1, None: 0}

CONFIDENCE_BANDS = [
    (85, "high_confidence_cluster_requires_T1_or_T2_anchor"),
    (70, "strong_analytic_cluster"),
    (50, "plausible_cluster"),
    (30, "candidate_cluster"),
    (0, "weak_context"),
]


def confidence_band(score: float) -> str:
    for floor, label in CONFIDENCE_BANDS:
        if score >= floor:
            return label
    return "weak_context"


def dominant_tier(tiers: Iterable[str]) -> str | None:
    values = [tier for tier in tiers if tier in TIER_ORDER]
    if not values:
        return None
    return sorted(values, key=lambda tier: TIER_ORDER[tier], reverse=True)[0]


def bounded(value: float) -> float:
    return max(0.0, min(100.0, round(value, 2)))


def score_cluster(nodes: List[Dict]) -> float:
    """Score cluster coherence without asserting confirmation."""
    if not nodes:
        return 0.0

    roles = {node.get("node_role") for node in nodes if node.get("node_role")}
    domains = {node.get("domain") for node in nodes if node.get("domain")}
    functions = {node.get("system_function") for node in nodes if node.get("system_function")}
    tiers = [node.get("evidence_tier") for node in nodes]
    contradictions = [flag for node in nodes for flag in node.get("contradiction_flags", [])]

    score = 0.0
    score += min(len(nodes), 5) * 5                       # cluster size, capped at 25
    score += min(len(roles), 4) * 7.5                     # role complementarity, capped at 30
    score += min(len(domains), 3) * 6                     # cross-domain convergence, capped at 18
    score += min(len(functions), 3) * 4                   # functional coherence, capped at 12
    score += max(TIER_VALUE.get(tier, 0) for tier in tiers) if tiers else 0
    score -= min(len(contradictions), 3) * 10

    if len(nodes) < 2:
        score = min(score, 29)
    if score > 70 and (len(roles) < 2 or len(domains) < 2):
        score = 69
    if score > 85 and not any(tier in {"T1", "T2"} for tier in tiers):
        score = 84
    return bounded(score)


def pin_position(node: Dict) -> tuple[float, float] | None:
    """(lon, lat) of a Pin: its own coordinates, else a Point geometry, else nothing."""
    lon, lat = node.get("lon"), node.get("lat")
    if lon is not None and lat is not None:
        return float(lon), float(lat)
    geometry = node.get("geometry") or {}
    if geometry.get("type") == "Point":
        x, y = geometry["coordinates"][:2]
        return float(x), float(y)
    return None


def cluster_hull(nodes: List[Dict]) -> tuple[Dict | None, Dict]:
    """Convex hull of the Pin positions as GeoJSON (or None), and what it was made from."""
    from shapely.geometry import MultiPoint, mapping
    from shapely.geometry.polygon import orient

    positions = {node.get("pin_uid"): pin_position(node) for node in nodes}
    used = sorted(uid for uid, position in positions.items() if position)
    distinct = sorted({position for position in positions.values() if position})
    basis = {
        "method": GEOMETRY_METHOD,
        "pins_used": used,
        "pins_without_position": sorted(uid for uid, position in positions.items() if not position),
        "null_reason": None,
    }
    if len(distinct) < 3:
        basis["null_reason"] = "fewer_than_three_distinct_positions"
        return None, basis
    hull = MultiPoint(distinct).convex_hull
    if hull.geom_type != "Polygon" or hull.area <= MIN_HULL_AREA:
        basis["null_reason"] = "positions_on_one_line"
        return None, basis
    ring = mapping(orient(hull))["coordinates"][0]
    return {"type": "Polygon", "coordinates": [[list(point) for point in ring]]}, basis


def build_ledger(registry: Dict) -> Dict:
    pins = registry.get("pins") or []
    grouped: Dict[str, List[Dict]] = defaultdict(list)
    unresolved = []

    for pin in pins:
        cluster_id = pin.get("ilap_cluster_id")
        if cluster_id:
            grouped[cluster_id].append(pin)
        else:
            unresolved.append(pin.get("pin_uid"))

    clusters = []
    for cluster_id, nodes in sorted(grouped.items()):
        area_ids = sorted({node.get("ilap_area_id") for node in nodes if node.get("ilap_area_id")})
        roles = sorted({node.get("node_role") or "UNRESOLVED_NODE" for node in nodes})
        geometry, geometry_basis = cluster_hull(nodes)
        functions = sorted({node.get("system_function") or "unknown" for node in nodes})
        contradictions = sorted({flag for node in nodes for flag in node.get("contradiction_flags", [])})
        score = score_cluster(nodes)
        clusters.append(
            {
                "ilap_area_id": area_ids[0] if area_ids else "ILAP_AREA_UNASSIGNED_000",
                "ilap_cluster_id": cluster_id,
                "cluster_name": cluster_id.replace("ILAP_CLUSTER_", "").replace("_", " ").title(),
                "cluster_geometry": geometry,
                "cluster_geometry_basis": geometry_basis,
                "node_count": len(nodes),
                "pin_uids": [node.get("pin_uid") for node in nodes if node.get("pin_uid")],
                "role_mix": roles,
                "system_functions": functions,
                "dominant_evidence_tier": dominant_tier(node.get("evidence_tier") for node in nodes),
                "cluster_coherence_score": score,
                "confidence_band": confidence_band(score),
                "contradiction_flags": contradictions,
                "gap_flags": [] if len(nodes) >= 2 else ["single_node_cluster"],
                "review_status": "needs_review" if contradictions or len(nodes) < 2 else "unreviewed",
                "notes": "Generated by scripts/rescore_ilap_clusters.py; analytic cluster, not proof.",
            }
        )

    total_expected = len(pins)
    assigned = sum(len(nodes) for nodes in grouped.values())
    coverage_pct = round((assigned / total_expected) * 100, 2) if total_expected else 0.0

    return {
        "version": "RESCORED_ILAP_CLUSTER_LEDGER_v1",
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "producer_module": "scripts.rescore_ilap_clusters",
        "source_registry": str(DEFAULT_REGISTRY.relative_to(REPO_ROOT)),
        "coverage_ledger": {
            "expected_universe": "atomic pins in configs/master_pin_registry.yaml:pins[]",
            "pin_count": total_expected,
            "assigned_pin_count": assigned,
            "unassigned_pin_count": len(unresolved),
            "cluster_count": len(clusters),
            "coverage_pct": coverage_pct,
            "blocker": "registry is labels-only" if total_expected == 0 else None,
            "unresolved_pin_uids": unresolved,
        },
        "clusters": clusters,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()

    import yaml

    registry = yaml.safe_load(args.registry.read_text(encoding="utf-8")) or {}
    ledger = build_ledger(registry)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(yaml.safe_dump(ledger, sort_keys=False, allow_unicode=True, width=100), encoding="utf-8")
    coverage = ledger["coverage_ledger"]
    print(f"wrote {args.output}")
    print(f"clusters={coverage['cluster_count']} coverage={coverage['coverage_pct']}%")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
