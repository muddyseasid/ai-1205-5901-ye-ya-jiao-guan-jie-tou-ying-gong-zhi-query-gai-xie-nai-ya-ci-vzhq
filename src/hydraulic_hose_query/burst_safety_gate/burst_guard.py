"""Half-open UTC interval evaluation and burst/impulse safety floor checks."""

from __future__ import annotations

from datetime import datetime, timezone

from hydraulic_hose_query.pressure_class_norm.pressure_mapper import (
    series_equivalence_key,
    series_equivalents,
)

from .contracts import MiningZoneWindow, WindowMatch


def parse_utc_timestamp(ts: str | datetime) -> datetime:
    """Parse an ISO-8601 timestamp into timezone-aware UTC, rejecting naive strings."""
    if isinstance(ts, datetime):
        if ts.tzinfo is None or ts.utcoffset() is None:
            raise ValueError("Naive datetime without timezone offset is forbidden in safety windows")
        return ts.astimezone(timezone.utc)

    raw = ts.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    parsed = datetime.fromisoformat(raw)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"Timestamp must include explicit UTC/timezone offset: {ts!r}")
    return parsed.astimezone(timezone.utc)


def is_in_half_open_window(query_utc: datetime, start_utc: datetime, end_utc: datetime) -> bool:
    """Evaluate strict half-open interval start_utc <= query_utc < end_utc."""
    if end_utc <= start_utc:
        raise ValueError(f"Window end {end_utc.isoformat()} must be strictly after start {start_utc.isoformat()}")
    return start_utc <= query_utc < end_utc


def compile_zone_windows(raw_windows: list[dict[str, object]]) -> dict[str, tuple[MiningZoneWindow, ...]]:
    """Parse and index safety windows by zone_id for fast lookup."""
    by_zone: dict[str, list[MiningZoneWindow]] = {}
    for entry in raw_windows:
        start_dt = parse_utc_timestamp(str(entry["start_utc"]))
        end_dt = parse_utc_timestamp(str(entry["end_utc"]))
        if end_dt <= start_dt:
            raise ValueError(f"Invalid window {entry.get('window_id')}: end_utc <= start_utc")
        max_mpa_raw = entry.get("max_allowed_mpa")
        max_mpa = float(max_mpa_raw) if max_mpa_raw is not None else None
        win = MiningZoneWindow(
            window_id=str(entry["window_id"]),
            zone_id=str(entry["zone_id"]),
            target_series=str(entry["target_series"]),
            action=str(entry["action"]),
            reason=str(entry["reason"]),
            start_utc=start_dt,
            end_utc=end_dt,
            max_allowed_mpa=max_mpa,
        )
        by_zone.setdefault(win.zone_id, []).append(win)

    return {
        zone: tuple(sorted(items, key=lambda w: (w.start_utc, w.window_id)))
        for zone, items in by_zone.items()
    }


def window_matches_series(win_target_series: str, candidate_series: str | None) -> bool:
    """Return True when a suspension window rule applies to the candidate series.

    Imperial and metric equivalent series spellings (``SAE100R1AT`` vs
    ``EN853_1SN``) must produce the identical hit, so both sides are resolved
    through the shared pressure-standard equivalence map.  ``*`` matches all.
    """
    if win_target_series == "*":
        return True
    if not candidate_series:
        return False
    win_key = series_equivalence_key(win_target_series)
    cand_key = series_equivalence_key(candidate_series)
    if win_key is None or cand_key is None:
        return False
    return win_key == cand_key


def find_active_window_matches(
    zone_windows: tuple[MiningZoneWindow, ...],
    zone_id: str,
    target_series: str,
    query_utc: datetime,
    working_mpa: float,
) -> list[WindowMatch]:
    """Find all half-open active recall/suspension windows matching the candidate series."""
    matches: list[WindowMatch] = []
    q_iso = query_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    for win in zone_windows:
        if win.zone_id != zone_id:
            continue
        if not window_matches_series(win.target_series, target_series):
            continue
        if not is_in_half_open_window(query_utc, win.start_utc, win.end_utc):
            continue
        if win.action == "BAN_HIGH_PRESSURE_FACE" and win.max_allowed_mpa is not None:
            # Pressure-based face ban only applies to the equivalent series family.
            if working_mpa < win.max_allowed_mpa and not window_matches_series(
                win.target_series, target_series
            ):
                continue
        interval_repr = (
            f"[{win.start_utc.strftime('%Y-%m-%dT%H:%M:%SZ')}, "
            f"{win.end_utc.strftime('%Y-%m-%dT%H:%M:%SZ')})"
        )
        matches.append(
            WindowMatch(
                window_id=win.window_id,
                zone_id=win.zone_id,
                target_series=win.target_series,
                action=win.action,
                reason=win.reason,
                query_utc=q_iso,
                interval_repr=interval_repr,
            )
        )
    return matches


def is_series_suspended(
    zone_windows: tuple[MiningZoneWindow, ...],
    zone_id: str,
    candidate_series: str | None,
    query_utc: datetime,
) -> bool:
    """Side-effect-free suspension probe used to decide branch eligibility.

    Unlike :func:`find_active_window_matches` this ignores pressure thresholds:
    a *suspended* series is any series named (directly or through an imperial/
    metric equivalent) by an active recall/suspension/ban window in the zone.
    """
    if not candidate_series:
        return False
    for win in zone_windows:
        if win.zone_id != zone_id:
            continue
        if not window_matches_series(win.target_series, candidate_series):
            continue
        if not is_in_half_open_window(query_utc, win.start_utc, win.end_utc):
            continue
        if win.action.startswith(("SUSPEND", "BAN", "RECALL")):
            return True
    return False


def suspended_equivalents(
    zone_windows: tuple[MiningZoneWindow, ...],
    zone_id: str,
    query_utc: datetime,
) -> frozenset[str]:
    """All canonical series names covered by active suspension windows in a zone."""
    suspended: set[str] = set()
    for win in zone_windows:
        if win.zone_id != zone_id:
            continue
        if not is_in_half_open_window(query_utc, win.start_utc, win.end_utc):
            continue
        if win.action.startswith(("SUSPEND", "BAN", "RECALL")):
            suspended.update(series_equivalents(win.target_series))
    return frozenset(suspended)
