"""SSURGO dependent-stage planner for Spiderweb LOCATION_QUERY.

Stage 1 is the AOI WFS acquisition emitted by location_query_sources. This module
consumes the preserved MapunitPoly raw manifestation, extracts the exact MUKEY
set, and emits bounded SDA tabular POST requests for mapunit and component.
It never infers historical equivalence and never flattens MUKEY->COKEY 1:N.
"""
from __future__ import annotations

import hashlib
import json
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from spiderweb.errors import SpiderwebError

SDA_TABULAR_ENDPOINT = "https://sdmdataaccess.sc.egov.usda.gov/Tabular/post.rest"


class SSURGOChainError(SpiderwebError, ValueError):
    """Fail-closed SSURGO chain error."""


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def extract_mukeys_from_gml(raw: bytes) -> list[str]:
    if not raw:
        raise SSURGOChainError("MapunitPoly raw bytes are empty")
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise SSURGOChainError(f"MapunitPoly XML parse failure: {exc}") from exc
    values: list[str] = []
    for element in root.iter():
        if element.tag.rsplit("}", 1)[-1].casefold() != "mukey":
            continue
        value = (element.text or "").strip()
        if not value:
            raise SSURGOChainError("MapunitPoly contains null/empty MUKEY")
        if not value.isdigit():
            raise SSURGOChainError(f"MapunitPoly contains non-numeric MUKEY: {value!r}")
        values.append(value)
    if not values:
        raise SSURGOChainError("MapunitPoly contains no MUKEY values")
    return sorted(set(values), key=int)


def canonical_mukey_sha256(mukeys: list[str]) -> str:
    return sha256_bytes(("\n".join(mukeys) + "\n").encode("utf-8"))


def _quoted_in(mukeys: list[str]) -> str:
    if not mukeys or any(not value.isdigit() for value in mukeys):
        raise SSURGOChainError("certified MUKEY vector is empty or non-numeric")
    return ", ".join(f"'{value}'" for value in mukeys)


def build_stage2_plan(
    *,
    query: dict[str, Any],
    mapunitpoly_raw: bytes,
    mapunitpoly_receipt: dict[str, Any],
    certified_mukeys: list[str] | None = None,
    spatial_denominator_sha256: str | None = None,
) -> dict[str, Any]:
    if mapunitpoly_receipt.get("provider_id") != "SSURGO_SOILS":
        raise SSURGOChainError("receipt provider_id is not SSURGO_SOILS")
    if mapunitpoly_receipt.get("request_role") != "MapunitPoly":
        raise SSURGOChainError("receipt request_role is not MapunitPoly")
    if mapunitpoly_receipt.get("state") != "PASS":
        raise SSURGOChainError("MapunitPoly acquisition receipt is not PASS")

    actual_raw_sha = sha256_bytes(mapunitpoly_raw)
    if mapunitpoly_receipt.get("sha256") != actual_raw_sha:
        raise SSURGOChainError("MapunitPoly raw SHA256 does not match receipt")

    source_mukeys = extract_mukeys_from_gml(mapunitpoly_raw)
    source_set = set(source_mukeys)

    if certified_mukeys is None:
        mukeys = source_mukeys
        selection_scope = "WFS_ENVELOPE_PRESELECTION"
    else:
        normalized = [str(value).strip() for value in certified_mukeys]
        if not normalized:
            raise SSURGOChainError("certified spatial MUKEY denominator is empty")
        if any(not value.isdigit() for value in normalized):
            raise SSURGOChainError(
                "certified spatial MUKEY denominator contains non-numeric value"
            )
        if len(normalized) != len(set(normalized)):
            raise SSURGOChainError(
                "certified spatial MUKEY denominator contains duplicates"
            )
        mukeys = sorted(normalized, key=int)
        foreign = sorted(set(mukeys) - source_set, key=int)
        if foreign:
            raise SSURGOChainError(
                f"certified spatial MUKEYs absent from raw MapunitPoly: {foreign[:20]}"
            )
        if (
            not isinstance(spatial_denominator_sha256, str)
            or len(spatial_denominator_sha256) != 64
            or any(
                ch not in "0123456789abcdefABCDEF"
                for ch in spatial_denominator_sha256
            )
        ):
            raise SSURGOChainError(
                "exact spatial Stage 2 requires a valid spatial denominator SHA256"
            )
        spatial_denominator_sha256 = spatial_denominator_sha256.lower()
        selection_scope = "EXACT_AOI_SPATIAL_CERTIFICATION"

    parent_sha = canonical_mukey_sha256(mukeys)
    in_clause = _quoted_in(mukeys)
    sqls = (
        (
            "mapunit",
            "SELECT * FROM mapunit "
            + f"WHERE mukey IN ({in_clause}) ORDER BY mukey",
        ),
        (
            "component",
            "SELECT * FROM component "
            + f"WHERE mukey IN ({in_clause}) ORDER BY mukey, cokey",
        ),
    )

    requests = []
    for role, sql in sqls:
        requests.append({
            "provider_id": "SSURGO_SOILS",
            "request_role": role,
            "identity_state": "DEPENDENT_PRODUCTION_ACQUISITION",
            "protocol": "SDA_TABULAR",
            "method": "POST",
            "url": SDA_TABULAR_ENDPOINT,
            "media_type": "application/json",
            "json_body": {"query": sql, "format": "JSON+COLUMNNAME"},
            "parent_denominator_sha256": parent_sha,
            "parent_denominator": {
                "key": "mukey",
                "count": len(mukeys),
                "canonical_set_sha256": parent_sha,
                "selection_scope": selection_scope,
                "spatial_denominator_sha256": spatial_denominator_sha256,
            },
        })

    return {
        "schema_version": "spiderweb.ssurgo_stage2_plan.v1.1",
        "query": dict(query, mode="fetch"),
        "provider_denominator_count": 1,
        "route_state_counts": {"ROUTABLE": 1},
        "providers": [{
            "provider_id": "SSURGO_SOILS",
            "family": "soils",
            "status": "RESOLVER_ONLY",
            "route_state": "DEPENDENT_STAGE_ROUTABLE",
            "reason": (
                "Certified spatial MUKEY denominator frozen; "
                "tabular production acquisition may proceed"
            ),
        }],
        "request_count": len(requests),
        "requests": requests,
        "fetch_gate": "READY",
        "ssurgo_denominator": {
            "selection_scope": selection_scope,
            "source_wfs_mukey_count": len(source_mukeys),
            "mukey_count": len(mukeys),
            "mukeys": mukeys,
            "canonical_mukey_set_sha256": parent_sha,
            "spatial_denominator_sha256": spatial_denominator_sha256,
            "mapunitpoly_raw_sha256": actual_raw_sha,
            "historical_equivalence": "UNRESOLVED",
        },
        "policy": {
            "plan_before_download": True,
            "raw_bytes_before_derivation": True,
            "whole_rows_preserved": True,
            "one_to_n_flattening": False,
            "count_equality_used_as_identity": False,
            "exact_aoi_spatial_denominator_required_for_canonical_runtime": (
                certified_mukeys is not None
            ),
        },
    }


def write_stage2_plan(
    *,
    query: dict[str, Any],
    mapunitpoly_raw_path: Path,
    mapunitpoly_receipt_path: Path,
    output: Path,
    spatial_denominator_path: Path | None = None,
) -> dict[str, Any]:
    raw = mapunitpoly_raw_path.read_bytes()
    receipt = json.loads(
        mapunitpoly_receipt_path.read_text(encoding="utf-8")
    )

    certified_mukeys = None
    spatial_sha = None
    if spatial_denominator_path is not None:
        spatial_bytes = spatial_denominator_path.read_bytes()
        spatial = json.loads(spatial_bytes.decode("utf-8"))
        state = spatial.get("state")
        if state not in {"PASS", "PARTIAL"}:
            raise SSURGOChainError(
                f"spatial denominator state is not PASS/PARTIAL: {state!r}"
            )
        if state == "PARTIAL" and not bool(query.get("allow_partial", False)):
            raise SSURGOChainError(
                "PARTIAL spatial denominator requires query.allow_partial=true"
            )
        selection = spatial.get("selection") or {}
        certified_mukeys = selection.get("mukeys")
        if not isinstance(certified_mukeys, list):
            raise SSURGOChainError(
                "spatial denominator lacks selection.mukeys"
            )
        expected = canonical_mukey_sha256(
            sorted([str(value) for value in certified_mukeys], key=int)
        )
        if selection.get("canonical_mukey_set_sha256") != expected:
            raise SSURGOChainError(
                "spatial denominator canonical MUKEY hash drift"
            )
        source = (
            (spatial.get("source_manifestations") or {})
            .get("MapunitPoly")
            or {}
        )
        if source.get("sha256") != sha256_bytes(raw):
            raise SSURGOChainError(
                "spatial denominator MapunitPoly source hash mismatch"
            )
        spatial_sha = sha256_bytes(spatial_bytes)

    plan = build_stage2_plan(
        query=query,
        mapunitpoly_raw=raw,
        mapunitpoly_receipt=receipt,
        certified_mukeys=certified_mukeys,
        spatial_denominator_sha256=spatial_sha,
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(plan, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return plan


def extract_cokeys_from_sda(raw: bytes) -> tuple[list[str], list[str], list[str]]:
    if not raw:
        raise SSURGOChainError("component raw bytes are empty")
    try:
        obj = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SSURGOChainError(f"component JSON parse failure: {exc}") from exc
    table = obj.get("Table") if isinstance(obj, dict) else None
    if not isinstance(table, list) or len(table) < 1:
        raise SSURGOChainError("component response lacks Table")
    header = table[0]
    rows = table[1:]
    if not isinstance(header, list) or any(not isinstance(v, str) for v in header):
        raise SSURGOChainError("component header malformed")
    if "mukey" not in header or "cokey" not in header:
        raise SSURGOChainError("component response lacks mukey/cokey")
    mukey_idx = header.index("mukey")
    cokey_idx = header.index("cokey")
    cokeys: list[str] = []
    mukeys: list[str] = []
    for row_number, row in enumerate(rows, 1):
        if not isinstance(row, list) or len(row) != len(header):
            raise SSURGOChainError(f"component row-width mismatch at row {row_number}")
        mukey = "" if row[mukey_idx] is None else str(row[mukey_idx]).strip()
        cokey = "" if row[cokey_idx] is None else str(row[cokey_idx]).strip()
        if not mukey or not mukey.isdigit():
            raise SSURGOChainError(f"component invalid MUKEY at row {row_number}")
        if not cokey or not cokey.isdigit():
            raise SSURGOChainError(f"component invalid COKEY at row {row_number}")
        mukeys.append(mukey)
        cokeys.append(cokey)
    if not cokeys:
        raise SSURGOChainError("component response contains zero COKEY rows")
    if len(cokeys) != len(set(cokeys)):
        raise SSURGOChainError("component response contains duplicate COKEYs")
    return sorted(cokeys, key=int), header, mukeys


def canonical_cokey_sha256(cokeys: list[str]) -> str:
    return sha256_bytes(("\n".join(cokeys) + "\n").encode("utf-8"))


def build_stage3_child_plan(
    *,
    query: dict[str, Any],
    component_raw: bytes,
    component_receipt: dict[str, Any],
    child_contract: dict[str, Any],
    certified_mukeys: list[str],
) -> dict[str, Any]:
    if component_receipt.get("provider_id") != "SSURGO_SOILS":
        raise SSURGOChainError("component receipt provider_id is not SSURGO_SOILS")
    if component_receipt.get("request_role") != "component":
        raise SSURGOChainError("component receipt request_role is not component")
    if component_receipt.get("state") != "PASS":
        raise SSURGOChainError("component acquisition receipt is not PASS")
    actual_sha = sha256_bytes(component_raw)
    if component_receipt.get("sha256") != actual_sha:
        raise SSURGOChainError("component raw SHA256 does not match receipt")

    normalized_parent_mukeys = [str(value).strip() for value in certified_mukeys]
    if not normalized_parent_mukeys:
        raise SSURGOChainError("certified MUKEY denominator is empty")
    if any(not value.isdigit() for value in normalized_parent_mukeys):
        raise SSURGOChainError("certified MUKEY denominator contains non-numeric value")
    if len(normalized_parent_mukeys) != len(set(normalized_parent_mukeys)):
        raise SSURGOChainError("certified MUKEY denominator contains duplicates")
    normalized_parent_mukeys = sorted(normalized_parent_mukeys, key=int)
    expected_mukey_sha = canonical_mukey_sha256(normalized_parent_mukeys)
    if component_receipt.get("parent_denominator_sha256") != expected_mukey_sha:
        raise SSURGOChainError("component receipt parent MUKEY denominator hash mismatch")

    cokeys, component_header, returned_mukeys = extract_cokeys_from_sda(component_raw)
    returned_mukey_set = set(returned_mukeys)
    certified_mukey_set = set(normalized_parent_mukeys)
    foreign_mukeys = sorted(returned_mukey_set - certified_mukey_set, key=int)
    if foreign_mukeys:
        raise SSURGOChainError(
            f"component response contains foreign MUKEYs: {foreign_mukeys[:20]}"
        )
    missing_mukeys = sorted(certified_mukey_set - returned_mukey_set, key=int)
    if child_contract.get("schema_version") != "spiderweb.ssurgo_component_children.v1.1":
        raise SSURGOChainError(
            "unsupported component child contract schema_version"
        )
    if child_contract.get("parent_table") != "component" or child_contract.get("parent_key") != "cokey":
        raise SSURGOChainError("component child contract parent binding drift")
    records = child_contract.get("records")
    if not isinstance(records, list) or not records:
        raise SSURGOChainError("component child contract lacks records")
    expected_count = child_contract.get("relationship_count")
    if expected_count != len(records):
        raise SSURGOChainError("component child contract relationship_count invariant drift")

    contract_bytes = json.dumps(
        child_contract,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    child_contract_sha = sha256_bytes(contract_bytes)

    seen_tables: set[str] = set()
    seen_stable_keys: set[str] = set()
    in_clause = _quoted_in(cokeys)
    requests: list[dict[str, Any]] = []

    for row in records:
        if not isinstance(row, dict):
            raise SSURGOChainError("component child contract contains non-object")
        table = str(row.get("table", "")).strip()
        stable_key = str(row.get("stable_key", "")).strip()
        parent_key = str(row.get("parent_key", "")).strip()
        if not table or not stable_key or parent_key != "cokey":
            raise SSURGOChainError(f"malformed component child contract row: {row!r}")
        if table in seen_tables:
            raise SSURGOChainError(f"duplicate child table in contract: {table}")
        if stable_key in seen_stable_keys:
            raise SSURGOChainError(f"duplicate child stable key in contract: {stable_key}")
        seen_tables.add(table)
        seen_stable_keys.add(stable_key)
        sql = (
            f"SELECT * FROM {table} "
            f"WHERE cokey IN ({in_clause}) "
            f"ORDER BY cokey, {stable_key}"
        )
        requests.append({
            "provider_id": "SSURGO_SOILS",
            "request_role": f"component_child:{table}",
            "identity_state": "DEPENDENT_PRODUCTION_ACQUISITION",
            "protocol": "SDA_TABULAR",
            "method": "POST",
            "url": SDA_TABULAR_ENDPOINT,
            "media_type": "application/json",
            "json_body": {"query": sql, "format": "JSON+COLUMNNAME"},
            "sda_empty_result_policy": "ALLOW_ZERO_ROWS",
            "parent_denominator_sha256": canonical_cokey_sha256(cokeys),
            "ssurgo_child_contract_sha256": child_contract_sha,
            "ssurgo_child_contract": {
                "table": table,
                "parent_key": "cokey",
                "stable_key": stable_key,
                "key_evidence": row.get("key_evidence"),
                "cardinality": row.get("cardinality"),
            },
        })

    return {
        "schema_version": "spiderweb.ssurgo_stage3_child_plan.v1.0",
        "query": dict(query, mode="fetch"),
        "fetch_gate": "READY",
        "provider_denominator_count": 1,
        "route_state_counts": {"DEPENDENT_STAGE_ROUTABLE": 1},
        "providers": [{
            "provider_id": "SSURGO_SOILS",
            "family": "soils",
            "status": "RESOLVER_ONLY",
            "route_state": "DEPENDENT_STAGE_ROUTABLE",
        }],
        "request_count": len(requests),
        "requests": requests,
        "component_parent": {
            "raw_sha256": actual_sha,
            "runtime_schema_columns": len(component_header),
            "row_count": len(cokeys),
            "certified_mukey_count": len(normalized_parent_mukeys),
            "returned_mukey_count": len(returned_mukey_set),
            "foreign_mukey_count": 0,
            "missing_mukey_count": len(missing_mukeys),
            "missing_mukeys": missing_mukeys,
            "parent_denominator_sha256": expected_mukey_sha,
            "returned_parent_subset": returned_mukey_set <= certified_mukey_set,
        },
        "ssurgo_cokey_denominator": {
            "cokey_count": len(cokeys),
            "cokeys": cokeys,
            "canonical_cokey_set_sha256": canonical_cokey_sha256(cokeys),
        },
        "child_table_denominator": {
            "schema_version": child_contract.get("schema_version"),
            "canonical_contract_sha256": child_contract_sha,
            "table_count": len(records),
            "tables": [request["ssurgo_child_contract"] for request in requests],
            "documentation_epoch": child_contract.get("current_documentation_epoch"),
            "prior_frozen_count": (child_contract.get("lineage") or {}).get("prior_frozen_relationship_count"),
            "historical_21_table_equivalence": "SUPERSEDED_FOR_CURRENT_DENOMINATOR",
        },
        "policy": {
            "plan_before_download": True,
            "raw_bytes_before_derivation": True,
            "whole_rows_preserved": True,
            "one_to_n_flattening": False,
            "zero_child_parent_is_failure": False,
            "count_equality_used_as_identity": False,
            "stable_child_key_required": True,
        },
    }


def certify_child_table_response(
    *,
    raw: bytes,
    receipt: dict[str, Any],
    contract: dict[str, Any],
    certified_cokeys: list[str],
) -> dict[str, Any]:
    table = str(contract.get("table", "")).strip()
    parent_key = str(contract.get("parent_key", "")).strip()
    stable_key = str(contract.get("stable_key", "")).strip()
    if not table or parent_key != "cokey" or not stable_key:
        raise SSURGOChainError("malformed child-table contract")
    if any(not value.isdigit() for value in certified_cokeys):
        raise SSURGOChainError("certified COKEY denominator contains non-numeric value")
    if len(certified_cokeys) != len(set(certified_cokeys)):
        raise SSURGOChainError("certified COKEY denominator contains duplicates")
    expected_parent_sha = canonical_cokey_sha256(certified_cokeys)

    if receipt.get("provider_id") != "SSURGO_SOILS":
        raise SSURGOChainError(f"{table}: receipt provider mismatch")
    if receipt.get("request_role") != f"component_child:{table}":
        raise SSURGOChainError(f"{table}: receipt role mismatch")
    receipt_state = receipt.get("state")
    if receipt_state not in {"PASS", "NO_COVERAGE"}:
        raise SSURGOChainError(f"{table}: acquisition receipt is not PASS/NO_COVERAGE")
    actual_sha = sha256_bytes(raw)
    if receipt.get("sha256") != actual_sha:
        raise SSURGOChainError(f"{table}: raw SHA256 does not match receipt")
    if receipt.get("parent_denominator_sha256") != expected_parent_sha:
        raise SSURGOChainError(f"{table}: parent COKEY denominator hash mismatch")

    try:
        obj = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SSURGOChainError(f"{table}: response JSON parse failure: {exc}") from exc

    if receipt_state == "NO_COVERAGE":
        if obj != {}:
            raise SSURGOChainError(
                f"{table}: NO_COVERAGE receipt must bind the canonical empty SDA object"
            )
        zero = sorted(certified_cokeys, key=int)
        return {
            "schema_version": "spiderweb.ssurgo_child_table_certification.v1.0",
            "provider_id": "SSURGO_SOILS",
            "table": table,
            "state": "PASS",
            "source_result_state": "NO_COVERAGE",
            "raw_sha256": actual_sha,
            "parent_denominator_sha256": expected_parent_sha,
            "parent_key": parent_key,
            "stable_key": stable_key,
            "runtime_schema_columns": None,
            "row_count": 0,
            "unique_stable_keys": 0,
            "certified_parent_count": len(certified_cokeys),
            "returned_parent_count": 0,
            "foreign_parent_count": 0,
            "zero_child_parent_count": len(zero),
            "one_child_parent_count": 0,
            "multi_child_parent_count": 0,
            "zero_child_parent_keys": zero,
            "arithmetic_closure": True,
            "stable_key_uniqueness": True,
            "policy": {
                "zero_child_parent_is_not_failure_by_default": True,
                "one_to_n_preserved": True,
                "whole_rows_preserved_in_raw_bytes": True,
                "count_equality_used_as_identity": False,
                "empty_sda_object_interpreted_as_zero_rows_only_when_request_opted_in": True,
            },
        }

    payload = obj.get("Table") if isinstance(obj, dict) else None
    if not isinstance(payload, list) or not payload:
        raise SSURGOChainError(f"{table}: response lacks Table")
    header = payload[0]
    rows = payload[1:]
    if not isinstance(header, list) or any(not isinstance(v, str) for v in header):
        raise SSURGOChainError(f"{table}: malformed header")
    if parent_key not in header or stable_key not in header:
        raise SSURGOChainError(f"{table}: parent/stable key missing from runtime schema")

    parent_idx = header.index(parent_key)
    stable_idx = header.index(stable_key)
    expected_parent_set = set(certified_cokeys)
    returned_parents: list[str] = []
    stable_values: list[str] = []

    for row_number, row in enumerate(rows, 1):
        if not isinstance(row, list) or len(row) != len(header):
            raise SSURGOChainError(f"{table}: row-width mismatch at row {row_number}")
        parent = "" if row[parent_idx] is None else str(row[parent_idx]).strip()
        stable = "" if row[stable_idx] is None else str(row[stable_idx]).strip()
        if not parent or not parent.isdigit():
            raise SSURGOChainError(f"{table}: invalid parent COKEY at row {row_number}")
        if parent not in expected_parent_set:
            raise SSURGOChainError(f"{table}: foreign parent COKEY {parent}")
        if not stable:
            raise SSURGOChainError(f"{table}: null/empty stable key at row {row_number}")
        returned_parents.append(parent)
        stable_values.append(stable)

    if len(stable_values) != len(set(stable_values)):
        raise SSURGOChainError(f"{table}: duplicate stable keys")

    counts = {value: 0 for value in certified_cokeys}
    for parent in returned_parents:
        counts[parent] += 1
    if sum(counts.values()) != len(rows):
        raise SSURGOChainError(f"{table}: parent-child arithmetic closure failed")

    zero = sorted((key for key, count in counts.items() if count == 0), key=int)
    one = sorted((key for key, count in counts.items() if count == 1), key=int)
    multi = sorted((key for key, count in counts.items() if count > 1), key=int)
    return {
        "schema_version": "spiderweb.ssurgo_child_table_certification.v1.0",
        "provider_id": "SSURGO_SOILS",
        "table": table,
        "state": "PASS",
        "raw_sha256": actual_sha,
        "parent_denominator_sha256": expected_parent_sha,
        "parent_key": parent_key,
        "stable_key": stable_key,
        "runtime_schema_columns": len(header),
        "row_count": len(rows),
        "unique_stable_keys": len(stable_values),
        "certified_parent_count": len(certified_cokeys),
        "returned_parent_count": len(set(returned_parents)),
        "foreign_parent_count": 0,
        "zero_child_parent_count": len(zero),
        "one_child_parent_count": len(one),
        "multi_child_parent_count": len(multi),
        "zero_child_parent_keys": zero,
        "arithmetic_closure": sum(counts.values()) == len(rows),
        "stable_key_uniqueness": len(stable_values) == len(set(stable_values)),
        "policy": {
            "zero_child_parent_is_not_failure_by_default": True,
            "one_to_n_preserved": True,
            "whole_rows_preserved_in_raw_bytes": True,
            "count_equality_used_as_identity": False,
        },
    }


def certify_stage3_fetch(
    *,
    stage3_plan: dict[str, Any],
    fetch_receipt: dict[str, Any],
) -> dict[str, Any]:
    if stage3_plan.get("schema_version") != "spiderweb.ssurgo_stage3_child_plan.v1.0":
        raise SSURGOChainError("unsupported stage3 plan schema_version")
    if fetch_receipt.get("execution_scope") != "PRODUCTION_OR_BOUNDED_DEPENDENT":
        raise SSURGOChainError("stage3 fetch receipt execution scope mismatch")
    if fetch_receipt.get("state") != "PASS":
        raise SSURGOChainError("stage3 fetch receipt is not PASS")

    plan_bytes = json.dumps(
        stage3_plan,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    plan_sha = sha256_bytes(plan_bytes)
    if fetch_receipt.get("plan_sha256") != plan_sha:
        raise SSURGOChainError("stage3 fetch receipt plan SHA256 mismatch")

    parent = stage3_plan.get("ssurgo_cokey_denominator") or {}
    cokeys = parent.get("cokeys")
    if not isinstance(cokeys, list) or not cokeys:
        raise SSURGOChainError("stage3 plan lacks COKEY denominator")
    certified_cokeys = [str(value).strip() for value in cokeys]
    if any(not value.isdigit() for value in certified_cokeys):
        raise SSURGOChainError("stage3 COKEY denominator contains non-numeric value")
    expected_parent_sha = canonical_cokey_sha256(certified_cokeys)
    if parent.get("canonical_cokey_set_sha256") != expected_parent_sha:
        raise SSURGOChainError("stage3 canonical COKEY denominator hash drift")

    child = stage3_plan.get("child_table_denominator") or {}
    contracts = child.get("tables")
    if not isinstance(contracts, list) or not contracts:
        raise SSURGOChainError("stage3 plan lacks child table denominator")
    if child.get("table_count") != len(contracts):
        raise SSURGOChainError("stage3 child table count drift")

    receipt_rows = fetch_receipt.get("requests")
    if not isinstance(receipt_rows, list):
        raise SSURGOChainError("stage3 fetch receipt lacks requests")
    if fetch_receipt.get("request_count") != len(receipt_rows):
        raise SSURGOChainError("stage3 fetch request-count arithmetic drift")
    if len(receipt_rows) != len(contracts):
        raise SSURGOChainError(
            f"stage3 fetch child count mismatch expected={len(contracts)} got={len(receipt_rows)}"
        )

    by_role: dict[str, dict[str, Any]] = {}
    for row in receipt_rows:
        if not isinstance(row, dict):
            raise SSURGOChainError("stage3 fetch receipt contains non-object request")
        role = str(row.get("request_role", ""))
        if not role.startswith("component_child:"):
            raise SSURGOChainError(f"unexpected stage3 request role: {role!r}")
        if role in by_role:
            raise SSURGOChainError(f"duplicate stage3 request role: {role}")
        by_role[role] = row

    certifications: list[dict[str, Any]] = []
    total_rows = 0
    total_zero_parent_relations = 0
    seen_tables: set[str] = set()

    for contract in contracts:
        if not isinstance(contract, dict):
            raise SSURGOChainError("stage3 child contract contains non-object")
        table = str(contract.get("table", "")).strip()
        if not table or table in seen_tables:
            raise SSURGOChainError(f"invalid/duplicate stage3 child table: {table!r}")
        seen_tables.add(table)
        role = f"component_child:{table}"
        receipt = by_role.get(role)
        if receipt is None:
            raise SSURGOChainError(f"missing stage3 child receipt: {role}")
        raw_path_value = receipt.get("raw_path")
        if not isinstance(raw_path_value, str) or not raw_path_value:
            raise SSURGOChainError(f"{table}: child receipt lacks raw_path")
        raw_path = Path(raw_path_value)
        if not raw_path.is_file():
            raise SSURGOChainError(f"{table}: child raw file missing: {raw_path}")
        cert = certify_child_table_response(
            raw=raw_path.read_bytes(),
            receipt=receipt,
            contract=contract,
            certified_cokeys=certified_cokeys,
        )
        certifications.append(cert)
        total_rows += int(cert["row_count"])
        total_zero_parent_relations += int(cert["zero_child_parent_count"])

    if len(certifications) != len(contracts):
        raise SSURGOChainError("stage3 certification denominator did not close")
    if any(cert.get("state") != "PASS" for cert in certifications):
        raise SSURGOChainError("stage3 child certification contains non-PASS row")

    return {
        "schema_version": "spiderweb.ssurgo_stage3_certification.v1.0",
        "provider_id": "SSURGO_SOILS",
        "state": "PASS",
        "stage3_plan_sha256": plan_sha,
        "stage3_fetch_receipt_sha256": sha256_bytes(
            json.dumps(
                fetch_receipt,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=False,
            ).encode("utf-8")
        ),
        "parent_cokey_count": len(certified_cokeys),
        "parent_denominator_sha256": expected_parent_sha,
        "child_table_count": len(certifications),
        "total_child_rows": total_rows,
        "total_zero_child_parent_relations": total_zero_parent_relations,
        "documentation_epoch": child.get("documentation_epoch"),
        "prior_frozen_child_count": child.get("prior_frozen_count"),
        "child_contract_sha256": child.get("canonical_contract_sha256"),
        "records": certifications,
        "invariants": {
            "child_table_count_closed": len(certifications) == len(contracts),
            "all_child_states_pass": all(cert.get("state") == "PASS" for cert in certifications),
            "foreign_parent_count_zero": all(cert.get("foreign_parent_count") == 0 for cert in certifications),
            "stable_keys_unique": all(cert.get("stable_key_uniqueness") is True for cert in certifications),
            "arithmetic_closure": all(cert.get("arithmetic_closure") is True for cert in certifications),
            "zero_child_parents_preserved": True,
            "one_to_n_preserved": True,
            "raw_bytes_preserved": True,
        },
    }
