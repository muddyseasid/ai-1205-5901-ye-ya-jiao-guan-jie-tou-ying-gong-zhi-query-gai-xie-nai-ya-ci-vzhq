"""Public service for mining zone half-open UTC safety windows and 4:1 burst checks."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from hydraulic_hose_query.pressure_class_norm.service import PressureClassNormService

from .burst_guard import (
    compile_zone_windows,
    find_active_window_matches,
    is_series_suspended,
    parse_utc_timestamp,
    suspended_equivalents,
)
from .contracts import GateDecision, MiningZoneWindow, WindowMatch


class BurstSafetyGateService:
    """Evaluates candidate hose series against mining zone UTC windows and burst/impulse floors."""

    def __init__(
        self,
        raw_windows: list[dict[str, Any]],
        edition_id: str,
        config_hash: str,
        mandatory_burst_ratio: float = 4.0,
        min_coal_mine_impulse_cycles: int = 200000,
        pressure_service: PressureClassNormService | None = None,
    ) -> None:
        self._pressure_service = pressure_service or PressureClassNormService()
        self._mandatory_burst_ratio = mandatory_burst_ratio
        self._min_impulse_cycles = min_coal_mine_impulse_cycles
        self._active_edition_id = edition_id
        self._active_config_hash = config_hash
        self._window_cache: dict[str, dict[str, tuple[MiningZoneWindow, ...]]] = {}
        self.invalidate_edition(edition_id, config_hash, raw_windows)

    @property
    def active_edition_id(self) -> str:
        return self._active_edition_id

    @property
    def active_config_hash(self) -> str:
        return self._active_config_hash

    @property
    def cache_size(self) -> int:
        return len(self._window_cache)

    def invalidate_edition(
        self,
        edition_id: str,
        config_hash: str,
        raw_windows: list[dict[str, Any]] | None = None,
    ) -> None:
        """Drop stale window indices and rebuild index for the newly published dictionary edition."""
        self._window_cache.clear()
        self._active_edition_id = edition_id
        self._active_config_hash = config_hash
        if raw_windows is not None:
            self._window_cache[config_hash] = compile_zone_windows(raw_windows)

    def is_suspended(
        self,
        zone_id: str,
        candidate_series: str | None,
        timestamp_utc: str | datetime | None = None,
    ) -> bool:
        """Return whether the candidate series is suspended in the zone at the query time.

        Used by the emergency-substitute recommender to reject disallowed branches
        before ranking, applying the same half-open UTC window rules as the gate.
        """
        if self._active_config_hash not in self._window_cache:
            raise RuntimeError(f"Window index cache missing for config_hash {self._active_config_hash}")
        query_dt = (
            datetime.now(timezone.utc)
            if timestamp_utc is None
            else parse_utc_timestamp(timestamp_utc)
        )
        zone_index = self._window_cache[self._active_config_hash].get(zone_id, ())
        return is_series_suspended(zone_index, zone_id, candidate_series, query_dt)

    def suspended_series(
        self,
        zone_id: str,
        timestamp_utc: str | datetime | None = None,
    ) -> frozenset[str]:
        """Return the canonical series names suspended in a zone at the query time."""
        if self._active_config_hash not in self._window_cache:
            raise RuntimeError(f"Window index cache missing for config_hash {self._active_config_hash}")
        query_dt = (
            datetime.now(timezone.utc)
            if timestamp_utc is None
            else parse_utc_timestamp(timestamp_utc)
        )
        zone_index = self._window_cache[self._active_config_hash].get(zone_id, ())
        return suspended_equivalents(zone_index, zone_id, query_dt)

    def evaluate_candidate(
        self,
        zone_id: str,
        candidate_series: str,
        dash: str = "12",
        required_working_mpa: float = 0.0,
        timestamp_utc: str | datetime | None = None,
        enforce_mine_impulse: bool = False,
    ) -> GateDecision:
        if self._active_config_hash not in self._window_cache:
            raise RuntimeError(f"Window index cache missing for config_hash {self._active_config_hash}")

        if timestamp_utc is None:
            query_dt = datetime.now(timezone.utc)
        else:
            query_dt = parse_utc_timestamp(timestamp_utc)

        norm_result = self._pressure_service.normalize(series=candidate_series, dash=dash)
        spec = norm_result.series_spec
        canonical_series = norm_result.canonical_series or candidate_series

        working_mpa = spec.working_mpa if spec else required_working_mpa
        burst_mpa = spec.burst_mpa if spec else (required_working_mpa * self._mandatory_burst_ratio)
        impulse_cycles = spec.min_impulse_cycles if spec else self._min_impulse_cycles

        blocked_reasons: list[str] = []
        zone_index = self._window_cache[self._active_config_hash].get(zone_id, ())
        matches: list[WindowMatch] = find_active_window_matches(
            zone_windows=zone_index,
            zone_id=zone_id,
            target_series=canonical_series,
            query_utc=query_dt,
            working_mpa=working_mpa,
        )
        for match in matches:
            blocked_reasons.append(f"Window {match.window_id} ({match.action}): {match.reason}")

        required_burst = max(working_mpa, required_working_mpa) * self._mandatory_burst_ratio
        if spec is not None:
            if spec.working_mpa + 1e-6 < required_working_mpa:
                blocked_reasons.append(
                    f"Working pressure {spec.working_mpa} MPa < required {required_working_mpa} MPa"
                )
            if spec.burst_mpa + 1e-6 < required_burst:
                blocked_reasons.append(
                    f"Burst pressure {spec.burst_mpa} MPa < 4:1 floor {required_burst} MPa"
                )
            if enforce_mine_impulse and spec.min_impulse_cycles < self._min_impulse_cycles:
                blocked_reasons.append(
                    f"Impulse cycles {spec.min_impulse_cycles} < mining floor {self._min_impulse_cycles}"
                )

        allowed = len(blocked_reasons) == 0
        decision = "ALLOW" if allowed else ("BLOCK_WINDOW" if matches else "BLOCK_BURST_FLOOR")
        return GateDecision(
            allowed=allowed,
            decision=decision,
            zone_id=zone_id,
            evaluated_at_utc=query_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
            edition_id=self._active_edition_id,
            config_hash=self._active_config_hash,
            matched_windows=tuple(matches),
            blocked_reasons=tuple(blocked_reasons),
            burst_floor_mpa=burst_mpa,
            impulse_floor_cycles=impulse_cycles,
            metadata={"candidate_series": canonical_series, "dash": dash},
        )
