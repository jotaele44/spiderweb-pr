"""The infrastructure entity and relationship types in the producer federation schemas.

aguayluz-pr asked (research/pr_iom_v0_1/spatial_binding_request.json there) for types
that can carry an infrastructure component and the facility it sits in. The change is
additive: two entity types and one relationship type. No exporter emits them yet, so the
golden package is unchanged and must still validate.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

jsonschema = pytest.importorskip("jsonschema")

REPO = Path(__file__).resolve().parents[1]
GOLDEN = json.loads(
    (REPO / "tests" / "fixtures" / "federation_canonical.golden.json").read_text()
)


def _validator(name: str):
    schema = json.loads((REPO / "schemas" / f"{name}.schema.json").read_text())
    jsonschema.Draft7Validator.check_schema(schema)
    return jsonschema.Draft7Validator(schema)


ENTITY = _validator("federation_entity")
RELATIONSHIP = _validator("federation_relationship")


def _entity(entity_type: str) -> dict:
    row = copy.deepcopy(GOLDEN["streams"]["entities"][0])
    row["entity_type"] = entity_type
    row.pop("location", None)
    return row


def _relationship(relationship_type: str) -> dict:
    row = copy.deepcopy(GOLDEN["streams"]["relationships"][0])
    row["relationship_type"] = relationship_type
    return row


@pytest.mark.parametrize(
    "entity_type", ["infrastructure_facility", "infrastructure_component"]
)
def test_new_entity_types_validate(entity_type):
    row = _entity(entity_type)
    if entity_type == "infrastructure_component":
        # The component keeps the registry's own id verbatim, as a foreign reference.
        row["attributes"] = {"foreign_ref": "AYL_IOM_GEN_FY24CRP_20"}
    assert list(ENTITY.iter_errors(row)) == []


def test_located_at_relationship_validates():
    assert list(RELATIONSHIP.iter_errors(_relationship("located_at"))) == []


def test_unknown_types_are_still_rejected():
    assert list(ENTITY.iter_errors(_entity("infrastructure_asset")))
    assert list(RELATIONSHIP.iter_errors(_relationship("part_of")))


def test_existing_types_are_kept():
    entity_enum = ENTITY.schema["properties"]["entity_type"]["enum"]
    for kept in ("sensor_source", "inland_access_point", "access_point_registry"):
        assert kept in entity_enum
    assert {"reported_by", "observed"} <= set(
        RELATIONSHIP.schema["properties"]["relationship_type"]["enum"]
    )


def test_golden_package_still_validates_and_uses_no_new_type():
    for row in GOLDEN["streams"]["entities"]:
        assert list(ENTITY.iter_errors(row)) == []
        assert not row["entity_type"].startswith("infrastructure_")
    for row in GOLDEN["streams"]["relationships"]:
        assert list(RELATIONSHIP.iter_errors(row)) == []
        assert row["relationship_type"] != "located_at"
