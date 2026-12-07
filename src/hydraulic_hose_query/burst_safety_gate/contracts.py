"""Public contracts for half-open UTC mining zone windows and burst safety gating."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass(frozen=True)
class MiningZoneWindow:
    """Half-open UTC time window [start_utc, end_utc) governing mining zone recalls/bans."""

    window_id: str
    zone_id: str
    target_series: str
    action: str
    reason: str
    start_utc: datetime
    end_utc: datetime
    max_allowed_mpa: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "window_id": self.window_id,
            "zone_id": self.zone_id,
            "target_series": self.target_series,
            "action": self.action,
            "reason": self.reason,
            "start_utc": self.start_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "end_utc": self.end_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "max_allowed_mpa": self.max_allowed_mpa,
        }


@dataclass(frozen=True)
class WindowMatch:
    """Recorded trigger of an active mining zone safety window."""

    window_id: str
    zone_id: str
    target_series: str
    action: str
    reason: str
    query_utc: str
    interval_repr: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "window_id": self.window_id,
            "zone_id": self.zone_id,
            "target_series": self.target_series,
            "action": self.action,
            "reason": self.reason,
            "query_utc": self.query_utc,
            "interval_repr": self.interval_repr,
        }


@dataclass(frozen=True)
class GateDecision:
    """Result of burst safety floor and mining-zone half-open time-window checks."""

    allowed: bool
    decision: str
    zone_id: str
    evaluated_at_utc: str
    edition_id: str
    config_hash: str
    matched_windows: tuple[WindowMatch, ...]
    blocked_reasons: tuple[str, ...]
    burst_floor_mpa: float
    impulse_floor_cycles: int
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "allowed": self.allowed,
            "decision": self.decision,
            "zone_id": self.zone_id,
            "evaluated_at_utc": self.evaluated_at_utc,
            "edition_id": self.edition_id,
            "config_hash": self.config_hash,
            "matched_windows": [item.to_dict() for item in self.matched_windows],
            "blocked_reasons": list(self.blocked_reasons),
            "burst_floor_mpa": round(self.burst_floor_mpa, 4),
            "impulse_floor_cycles": self.impulse_floor_cycles,
            "metadata": dict(self.metadata),
        }
