"""Orchestration: snapshot -> validate -> render -> receipt -> files."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from federation.spatial_core import canonical_json_sha256

from . import RENDERER, VERSION, exports
from .frame import footer, watermark
from .receipt import build_receipt, render_id_for
from .render_3d import render_3d
from .render_section import render_section
from .render_xy import render_xy
from .snapshot import load_snapshot
from .validate import status_of, validate_snapshot

VIEWS = {
    "xy": ("svg", render_xy),
    "section": ("svg", render_section),
    "3d": ("gltf", render_3d),
}


class PublicationBlocked(RuntimeError):
    """Raised when a FAIL artifact is exported as a publication."""


@dataclass
class RenderResult:
    artifact: Path
    receipt_path: Path
    receipt: dict[str, Any]

    @property
    def status(self) -> str:
        return str(self.receipt["validation"]["status"])

    def output(self, fmt: str | None = None) -> tuple[Path, str]:
        """Path and recorded sha256 of the artifact, or of one of its extra formats."""
        if fmt is None:
            return self.artifact, str(self.receipt["output"]["sha256"])
        for entry in self.receipt.get("outputs", []):
            if entry["format"] == fmt:
                return self.artifact.parent / entry["file"], str(entry["sha256"])
        raise KeyError(fmt)


def render(
    snapshot_dir: str | Path,
    view: str,
    config: dict[str, Any],
    out_dir: str | Path,
    formats: list[str] | None = None,
) -> RenderResult:
    if view not in VIEWS:
        raise ValueError(f"unknown view {view!r}; expected one of {sorted(VIEWS)}")
    # The view becomes part of the file names, so use the table's own copy of it.
    view = next(known for known in VIEWS if known == view)
    ext, renderer = VIEWS[view]
    wanted = exports.check_formats(view, formats or [])
    snap = load_snapshot(snapshot_dir)  # raises SnapshotIntegrityError on changed bytes
    render_id = render_id_for(snap, view, config)
    issues = validate_snapshot(snap)
    product, drawn, steps, extra = renderer(snap, config, render_id, issues)
    seen = {(i["code"], i["message"]) for i in issues}
    issues += [i for i in extra if (i["code"], i["message"]) not in seen]
    status = status_of(issues)
    if ext == "svg":
        footer(product, product.footer_y, render_id, status, issues, product.title)
        if status == "FAIL":
            watermark(product, issues)
        content = product.render(
            f"{RENDERER} {VERSION} render_id={render_id} view={view} snapshot={snap.manifest_sha256}"
        )
    else:
        doc = json.loads(product)
        doc["asset"]["extras"]["validation_status"] = status
        content = json.dumps(doc, sort_keys=True, separators=(",", ":")) + "\n"
    data = content.encode("utf-8")
    stem = f"{snap.manifest['snapshot_id']}_{view}"
    name = f"{stem}.{ext}"
    files, more = exports.make(
        snap, view, config, wanted, product, data, render_id, status
    )
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / name).write_bytes(data)
    outputs = []
    # As with the view, file names come from the fixed table, not from the request.
    for fmt, suffix in exports.SUFFIX.items():
        if fmt in files:
            file = stem + suffix
            (out / file).write_bytes(files[fmt])
            outputs.append(exports.describe(fmt, file, files[fmt]))
    receipt = build_receipt(
        snap,
        view,
        config,
        render_id,
        issues,
        drawn,
        steps + more,
        name,
        hashlib.sha256(data).hexdigest(),
        len(data),
        outputs,
    )
    receipt_path = out / f"{name}.receipt.json"
    receipt_path.write_text(
        json.dumps(receipt, indent=1, sort_keys=True) + "\n", encoding="utf-8"
    )
    return RenderResult(out / name, receipt_path, receipt)


def validated_publication_bytes(
    result: RenderResult, fmt: str | None = None
) -> tuple[bytes, bytes]:
    """Return the verified bytes without creating a publication directory.

    *fmt* picks an extra format; ``KeyError`` if the receipt does not list it.
    """
    if result.status != "PASS" or not result.receipt.get("publication_ready"):
        codes = sorted(
            {
                i["code"]
                for i in result.receipt["validation"]["issues"]
                if i["severity"] == "error"
            }
        )
        raise PublicationBlocked(
            f"validation FAIL ({', '.join(codes)}); not exportable as publication"
        )
    receipt_bytes = result.receipt_path.read_bytes()
    on_disk = json.loads(receipt_bytes)
    path, recorded = result.output(fmt)
    artifact_bytes = path.read_bytes()
    artifact_sha = hashlib.sha256(artifact_bytes).hexdigest()
    receipt_body = {
        key: value for key, value in on_disk.items() if key != "receipt_sha256"
    }
    if (
        on_disk != result.receipt
        or canonical_json_sha256(receipt_body) != result.receipt["receipt_sha256"]
        or artifact_sha != recorded
    ):
        raise PublicationBlocked(
            "artifact or receipt on disk no longer matches the validated render "
            "(overwritten by a later render?); not exportable as publication"
        )
    return artifact_bytes, receipt_bytes


def export_publication(result: RenderResult, dest_dir: str | Path) -> Path:
    """Persist verified artifact and receipt for explicit CLI publication export."""
    artifact_bytes, receipt_bytes = validated_publication_bytes(result)
    files = {result.artifact.name: artifact_bytes}
    for entry in result.receipt.get("outputs", []):
        files[entry["file"]], _ = validated_publication_bytes(result, entry["format"])
    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)
    for file, content in files.items():
        (dest / file).write_bytes(content)
    (dest / result.receipt_path.name).write_bytes(receipt_bytes)
    return dest / result.artifact.name


def verify_artifact(artifact: str | Path, receipt_path: str | Path) -> bool:
    """True if the bytes still match the hash the receipt records for that file."""
    receipt = json.loads(Path(receipt_path).read_text(encoding="utf-8"))
    recorded = receipt["output"]["sha256"]
    for entry in receipt.get("outputs", []):
        if entry["file"] == Path(artifact).name:
            recorded = entry["sha256"]
    return hashlib.sha256(Path(artifact).read_bytes()).hexdigest() == recorded
