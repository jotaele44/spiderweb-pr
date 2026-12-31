#!/usr/bin/env python3
"""Ratchet repo-wide ruff findings down instead of gating an allowlist.

Every tracked Python file must pass ``ruff check`` (with the rules configured
in ``pyproject.toml``) unless it is listed in ``tools/ruff_denylist.txt``. The
denylist records the files that still carry lint debt, and it may only shrink:

* a file that is **not** on the denylist and has findings fails the check
  (new debt);
* a file that **is** on the denylist but is now clean, or no longer exists,
  fails the check too, so the entry is removed in the same change (the list
  stays an honest record of what is left).

Usage::

    python tools/check_ruff_ratchet.py          # check; exit 1 on violations
    python tools/check_ruff_ratchet.py --write  # regenerate the denylist

``--write`` is for shrinking the list after fixing files, or for recording the
starting point. Do not use it to add a file you just broke: fix the file.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DENYLIST = Path("tools/ruff_denylist.txt")
HEADER = (
    "# Tracked Python files that still fail `ruff check` (SPW-015).\n"
    "# This list may only shrink. tools/check_ruff_ratchet.py fails when a file\n"
    "# not listed here has findings, or when a listed file is clean or gone.\n"
    "# Regenerate with: python tools/check_ruff_ratchet.py --write\n"
)


def tracked_python_files(root: Path) -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "-z", "--", "*.py"],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return sorted(p for p in out.split("\0") if p and (root / p).is_file())


def files_with_findings(root: Path, files: list[str]) -> set[str]:
    """Return the subset of ``files`` (repo-relative) that ruff reports on."""
    if not files:
        return set()
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "ruff",
            "check",
            "--output-format",
            "json",
            "--exit-zero",
            "--force-exclude",
            "--no-cache",
            *files,
        ],
        cwd=root,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ruff failed to run:\n{proc.stderr}")
    dirty: set[str] = set()
    resolved_root = root.resolve()
    for finding in json.loads(proc.stdout or "[]"):
        path = Path(finding["filename"]).resolve()
        dirty.add(path.relative_to(resolved_root).as_posix())
    return dirty


def read_denylist(path: Path) -> set[str]:
    if not path.exists():
        return set()
    entries = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            entries.add(line)
    return entries


def evaluate(dirty: set[str], denylist: set[str]) -> tuple[list[str], list[str]]:
    """Return (new_debt, stale_entries).

    ``new_debt`` are dirty files missing from the denylist; ``stale_entries``
    are denylisted files that are clean now or no longer tracked.
    """
    new_debt = sorted(dirty - denylist)
    stale = sorted(denylist - dirty)
    return new_debt, stale


def write_denylist(path: Path, dirty: set[str]) -> None:
    body = "".join(f"{p}\n" for p in sorted(dirty))
    path.write_text(HEADER + body, encoding="utf-8")


def main(argv: list[str] | None = None, root: Path = REPO_ROOT) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--write", action="store_true", help="regenerate the denylist and exit"
    )
    args = parser.parse_args(argv)

    files = tracked_python_files(root)
    dirty = files_with_findings(root, files)
    denylist_path = root / DENYLIST

    if args.write:
        write_denylist(denylist_path, dirty)
        print(f"ruff-ratchet: wrote {len(dirty)} entries to {DENYLIST}")
        return 0

    new_debt, stale = evaluate(dirty, read_denylist(denylist_path))
    clean = len(files) - len(dirty)
    print(
        f"ruff-ratchet: {clean} of {len(files)} tracked Python files clean, "
        f"{len(dirty)} on the denylist"
    )
    if new_debt:
        print("\nNew lint debt (fix these; run `ruff check <file>` for details):")
        for p in new_debt:
            print(f"  {p}")
    if stale:
        print(f"\nNo longer failing; remove from {DENYLIST} (or run --write):")
        for p in stale:
            print(f"  {p}")
    return 1 if (new_debt or stale) else 0


if __name__ == "__main__":
    sys.exit(main())
