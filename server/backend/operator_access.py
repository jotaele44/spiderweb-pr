"""Producer-local execution admission using the shared PRII operator handoff.

An unmanaged API is read-only until its operator sets a dedicated credential.
The desktop launcher supplies an ephemeral token for Operator mode. Guest is
denied even if an inherited environment contains a credential. Loopback and
CORS are transport settings, never admission.
"""
from __future__ import annotations

import os
import re
import secrets

from fastapi import HTTPException, Request

TOKEN_ENV = "SPIDERWEB_WRITE_TOKEN"
ACCESS_MODE_ENV = "PRII_ACCESS_MODE"
_TOKEN_FORMAT = re.compile(r"[A-Za-z0-9_-]{32,256}")


def require_write_access(request: Request) -> None:
    mode = os.environ.get(ACCESS_MODE_ENV, "")
    if mode not in ("", "operator"):
        raise HTTPException(403, "Operator execution is unavailable in this session")
    expected = os.environ.get(TOKEN_ENV, "")
    if not _TOKEN_FORMAT.fullmatch(expected):
        raise HTTPException(503, "Operator execution is not configured")
    headers = request.headers.getlist("authorization")
    if len(headers) == 1:
        scheme, _, token = headers[0].partition(" ")
        if (
            scheme.lower() == "bearer"
            and _TOKEN_FORMAT.fullmatch(token)
            and secrets.compare_digest(token, expected)
        ):
            return
    raise HTTPException(401, "Missing or invalid operator credential")


def execution_environment() -> dict[str, str]:
    """Do not pass the execution admission secret to worker subprocesses."""
    return {key: value for key, value in os.environ.items() if key != TOKEN_ENV}
