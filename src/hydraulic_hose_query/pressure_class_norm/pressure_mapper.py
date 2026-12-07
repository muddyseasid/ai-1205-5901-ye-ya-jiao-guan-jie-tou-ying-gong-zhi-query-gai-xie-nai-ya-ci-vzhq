"""Pressure unit conversion (MPa/PSI/bar) and EN853/EN856/SAE100R 4:1 burst safety mapping."""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP

import re

from .contracts import PressureEnvelope, SeriesSpec

PSI_TO_MPA = Decimal("0.006894757")
BAR_TO_MPA = Decimal("0.1")
MPA_TO_PSI = Decimal("145.03773773")
MPA_TO_BAR = Decimal("10.0")
DEFAULT_BURST_RATIO = 4.0

STANDARD_ALIAS_MAP = {
    "SAE100R1AT": "EN853_1SN",
    "SAE100R2AT": "EN853_2SN",
    "SAE100R12": "EN856_4SP",
    "SAE100R13": "EN856_4SH",
    "EN853_1SN": "EN853_1SN",
    "EN853_2SN": "EN853_2SN",
    "EN856_4SP": "EN856_4SP",
    "EN856_4SH": "EN856_4SH",
}

# Extra short/imperial spellings used only for *equivalence* checks (recall/ban
# windows), never for canonical pressure lookups.  A suspension rule written as
# an imperial series (e.g. SAE100R1AT) must hit the metric equivalent
# (EN853_1SN) and vice versa.
SERIES_EQUIVALENCE_ALIASES = {
    "1SN": "EN853_1SN",
    "2SN": "EN853_2SN",
    "4SP": "EN856_4SP",
    "4SH": "EN856_4SH",
    "R1AT": "EN853_1SN",
    "R2AT": "EN853_2SN",
    "R12": "EN856_4SP",
    "R13": "EN856_4SH",
    "SAE100R1": "EN853_1SN",
    "SAE100R2": "EN853_2SN",
    "SAE100R12": "EN856_4SP",
    "SAE100R13": "EN856_4SH",
}

SERIES_PRESSURE_TABLE: dict[str, dict[str, object]] = {
    "EN853_1SN": {
        "sae_alias": "SAE100R1AT",
        "min_impulse_cycles": 150000,
        "burst_ratio": 4.0,
        "working_mpa": {"04": 22.5, "06": 18.0, "08": 16.0, "10": 13.0, "12": 10.5, "16": 8.8, "20": 6.3},
    },
    "EN853_2SN": {
        "sae_alias": "SAE100R2AT",
        "min_impulse_cycles": 200000,
        "burst_ratio": 4.0,
        "working_mpa": {"04": 40.0, "06": 33.0, "08": 27.5, "10": 25.0, "12": 21.5, "16": 16.5, "20": 12.5},
    },
    "EN856_4SP": {
        "sae_alias": "SAE100R12",
        "min_impulse_cycles": 400000,
        "burst_ratio": 4.0,
        "working_mpa": {"06": 45.0, "08": 41.5, "10": 35.0, "12": 35.0, "16": 28.0, "20": 21.0},
    },
    "EN856_4SH": {
        "sae_alias": "SAE100R13",
        "min_impulse_cycles": 500000,
        "burst_ratio": 4.0,
        "working_mpa": {"12": 42.0, "16": 38.0, "20": 32.5},
    },
}


def canonicalize_series_name(series: str) -> str:
    cleaned = series.strip().upper().replace("-", "_").replace(" ", "_")
    return STANDARD_ALIAS_MAP.get(cleaned, cleaned)


_EQUIV_SEPARATOR_RE = re.compile(r"[_\-\s]+")


def _equiv_key(value: str) -> str:
    return _EQUIV_SEPARATOR_RE.sub("", value.strip().upper())


_EQUIVALENCE_GROUPS: dict[str, set[str]] = {}
for _canon in ("EN853_1SN", "EN853_2SN", "EN856_4SP", "EN856_4SH"):
    _alias_key = _equiv_key(_canon)
    _members = {_alias_key}
    for _alias, _target in {**STANDARD_ALIAS_MAP, **SERIES_EQUIVALENCE_ALIASES}.items():
        if _target == _canon:
            _members.add(_equiv_key(_alias))
    _EQUIVALENCE_GROUPS[_alias_key] = _members

_EQUIV_KEY_TO_CANON: dict[str, str] = {
    member: canon
    for canon, members in _EQUIVALENCE_GROUPS.items()
    for member in members
}


def series_equivalence_key(series: str | None) -> str | None:
    """Map imperial/metric/hose-series spellings to one equivalence key.

    A ban/suspension rule expressed as an imperial equivalent (e.g.
    ``SAE100R1AT``) and a candle written as the metric series (``EN853_1SN``)
    resolve to the same key so both hit the same gate window.  Unknown series
    fall back to a normalized spelling and therefore only match themselves.
    """
    if not series:
        return None
    canon = canonicalize_series_name(series)
    canon_key = _equiv_key(canon)
    return _EQUIV_KEY_TO_CANON.get(canon_key, canon_key)


def series_equivalents(series: str | None) -> frozenset[str]:
    """Return every known spelling equivalent to ``series`` (canonical names + aliases)."""
    key = series_equivalence_key(series)
    if key is None:
        return frozenset()
    group = _EQUIVALENCE_GROUPS.get(key)
    if group is None:
        return frozenset({key})
    names = {key}
    for alias, target in {**STANDARD_ALIAS_MAP, **SERIES_EQUIVALENCE_ALIASES}.items():
        if _equiv_key(target) == key or _equiv_key(alias) == key:
            names.add(alias)
            names.add(target)
    return frozenset(names)


def convert_to_envelope(value: float, unit: str, burst_ratio: float = DEFAULT_BURST_RATIO) -> PressureEnvelope:
    """Convert MPa, PSI, or bar to a unified PressureEnvelope with 4:1 burst safety floor."""
    if value <= 0:
        raise ValueError(f"Pressure must be positive, got {value}")
    if burst_ratio < 4.0:
        raise ValueError(f"Burst safety ratio must be >= 4.0, got {burst_ratio}")

    dec_val = Decimal(str(value))
    norm_unit = unit.strip().upper()
    if norm_unit == "MPA":
        mpa = dec_val
        canon_unit = "MPa"
    elif norm_unit == "PSI":
        mpa = dec_val * PSI_TO_MPA
        canon_unit = "PSI"
    elif norm_unit == "BAR":
        mpa = dec_val * BAR_TO_MPA
        canon_unit = "bar"
    else:
        raise ValueError(f"Unsupported pressure unit: {unit}")

    mpa_q = float(mpa.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP))
    bar_q = float((mpa * MPA_TO_BAR).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    psi_q = float((mpa * MPA_TO_PSI).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))
    burst_q = float((mpa * Decimal(str(burst_ratio))).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP))

    return PressureEnvelope(
        working_mpa=mpa_q,
        working_bar=bar_q,
        working_psi=psi_q,
        required_burst_mpa=burst_q,
        source_unit=canon_unit,
        source_value=value,
    )


def lookup_series_spec(
    series: str,
    dash: str = "12",
    overrides: dict[str, dict[str, object]] | None = None,
) -> SeriesSpec | None:
    canon = canonicalize_series_name(series)
    table = overrides if overrides else SERIES_PRESSURE_TABLE
    entry = table.get(canon)
    if entry is None:
        return None
    dash_key = dash.strip().lstrip("-").zfill(2)
    mpa_map = entry.get("working_mpa", {})
    if not isinstance(mpa_map, dict) or dash_key not in mpa_map:
        return None
    working_mpa = float(mpa_map[dash_key])
    ratio = float(entry.get("burst_ratio", DEFAULT_BURST_RATIO))
    cycles = int(entry.get("min_impulse_cycles", 200000))
    sae_alias = str(entry.get("sae_alias", canon))
    return SeriesSpec(
        series=canon,
        dash=dash_key,
        working_mpa=working_mpa,
        burst_mpa=round(working_mpa * ratio, 4),
        burst_ratio=ratio,
        min_impulse_cycles=cycles,
        sae_alias=sae_alias,
    )


def infer_min_compliant_series(required_working_mpa: float, dash: str = "12") -> list[SeriesSpec]:
    """Return all standard series at the given dash size that satisfy working_mpa >= required."""
    matches: list[SeriesSpec] = []
    for series_name in SERIES_PRESSURE_TABLE:
        spec = lookup_series_spec(series_name, dash=dash)
        if spec is not None and spec.working_mpa >= required_working_mpa:
            matches.append(spec)
    matches.sort(key=lambda item: (item.working_mpa, item.min_impulse_cycles))
    return matches
