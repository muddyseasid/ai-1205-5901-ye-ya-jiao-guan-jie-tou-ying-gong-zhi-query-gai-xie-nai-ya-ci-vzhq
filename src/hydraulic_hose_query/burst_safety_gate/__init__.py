"""M4: Mining zone half-open UTC recall/suspension time window and 4:1 burst safety gate."""

from .burst_guard import (
    is_series_suspended,
    suspended_equivalents,
    window_matches_series,
)
from .contracts import GateDecision, MiningZoneWindow, WindowMatch
from .service import BurstSafetyGateService

__all__ = [
    "BurstSafetyGateService",
    "GateDecision",
    "MiningZoneWindow",
    "WindowMatch",
    "is_series_suspended",
    "suspended_equivalents",
    "window_matches_series",
]
