"""Shared base for every error type raised by Spiderweb library code.

Each error class in ``spiderweb/`` and ``pipeline/`` derives from
:class:`SpiderwebError` and still keeps its builtin parent (``ValueError``,
``RuntimeError`` and so on), so existing ``except ValueError`` handlers keep
working. Callers that want to handle any Spiderweb failure, or report one in a
stable shape, use the base::

    try:
        run()
    except SpiderwebError as exc:
        report(exc.to_dict())

``code`` is a stable, machine-readable identifier. It defaults to the class
name in snake_case (``GisQueryError`` -> ``gis_query_error``). A subclass can
set ``code`` explicitly, and must keep it stable once published.

This module imports nothing from the repository, so any package can depend on
it without an import cycle.
"""

from __future__ import annotations

import re
from typing import Any

_CAMEL_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")


def _snake_case(name: str) -> str:
    return _CAMEL_BOUNDARY.sub("_", name).lower()


class SpiderwebError(Exception):
    """Base class for errors raised by Spiderweb library code."""

    code: str = "spiderweb_error"

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        if "code" not in cls.__dict__:
            cls.code = _snake_case(cls.__name__)

    def to_dict(self) -> dict[str, str]:
        """Return a stable, JSON-safe description of the error."""
        return {"code": self.code, "type": type(self).__name__, "message": str(self)}
