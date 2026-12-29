"""Non-publishing Puerto Rico postal designation discovery tools.

No USPS route, address, contract, or geometry authority is inferred here.
"""
from .identity import RouteContext, binding_eligible, reconcile_candidates
from .parser import Classification, DesignationCandidate, parse_designation

__all__ = ["Classification", "DesignationCandidate", "parse_designation",
           "RouteContext", "binding_eligible", "reconcile_candidates"]
