"""Half-open UTC interval evaluation and burst/impulse safety floor checks."""

from __future__ import annotations

from datetime import datetime, timezone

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
        if win.target_series != "*" and win.target_series != target_series:
            continue
        if not is_in_half_open_window(query_utc, win.start_utc, win.end_utc):
            continue
        if win.action == "BAN_HIGH_PRESSURE_FACE" and win.max_allowed_mpa is not None:
            if working_mpa < win.max_allowed_mpa and target_series != win.target_series:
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
