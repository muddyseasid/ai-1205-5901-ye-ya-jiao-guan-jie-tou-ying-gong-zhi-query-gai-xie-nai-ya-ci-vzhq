"""Public service API for hydraulic pressure normalization and 4:1 burst verification."""

from __future__ import annotations

from .contracts import PressureEnvelope, PressureNormalizationResult, SeriesSpec
from .pressure_mapper import (
    DEFAULT_BURST_RATIO,
    SERIES_PRESSURE_TABLE,
    canonicalize_series_name,
    convert_to_envelope,
    infer_min_compliant_series,
    lookup_series_spec,
)


class PressureClassNormService:
    """Normalizes working pressure units and resolves EN/SAE 4:1 burst pressure envelopes."""

    def __init__(self, pressure_overrides: dict[str, dict[str, object]] | None = None) -> None:
        self._overrides = pressure_overrides

    def normalize(
        self,
        series: str | None = None,
        dash: str | None = None,
        pressure_value: float | None = None,
        pressure_unit: str | None = None,
    ) -> PressureNormalizationResult:
        warnings: list[str] = []
        canon_series = canonicalize_series_name(series) if series else None
        resolved_dash = dash.strip().lstrip("-").zfill(2) if dash else "12"
        spec = lookup_series_spec(canon_series, resolved_dash, self._overrides) if canon_series else None

        envelope: PressureEnvelope | None = None
        if pressure_value is not None and pressure_unit is not None:
            envelope = convert_to_envelope(pressure_value, pressure_unit, DEFAULT_BURST_RATIO)
        elif spec is not None:
            envelope = convert_to_envelope(spec.working_mpa, "MPa", spec.burst_ratio)

        burst_ratio_ok = True
        if spec is not None and envelope is not None:
            if spec.working_mpa + 1e-6 < envelope.working_mpa:
                burst_ratio_ok = False
                warnings.append(
                    f"Series {spec.series}-{spec.dash} rated {spec.working_mpa} MPa "
                    f"is below requested {envelope.working_mpa} MPa"
                )
            if spec.burst_mpa + 1e-6 < spec.working_mpa * 4.0:
                burst_ratio_ok = False
                warnings.append(f"Series {spec.series}-{spec.dash} violates 4:1 burst ratio")
        elif canon_series and spec is None:
            warnings.append(f"No pressure table entry for {canon_series} dash -{resolved_dash}")

        return PressureNormalizationResult(
            requested_series=series,
            canonical_series=canon_series,
            dash=resolved_dash,
            envelope=envelope,
            series_spec=spec,
            burst_ratio_ok=burst_ratio_ok,
            warnings=tuple(warnings),
        )

    def resolve_series_mpa(self, series: str, dash: str = "12") -> float | None:
        spec = lookup_series_spec(series, dash, self._overrides)
        if spec is not None:
            return spec.working_mpa
        canon = canonicalize_series_name(series)
        entry = (self._overrides or SERIES_PRESSURE_TABLE).get(canon)
        if not entry:
            return None
        mpa_map = entry.get("working_mpa", {})
        if isinstance(mpa_map, dict) and mpa_map:
            return max(float(v) for v in mpa_map.values())
        return None

    def recommend_compliant_series(self, required_working_mpa: float, dash: str = "12") -> list[SeriesSpec]:
        return infer_min_compliant_series(required_working_mpa, dash=dash)

    @staticmethod
    def is_downrate(source_mpa: float, target_mpa: float, tolerance: float = 1e-6) -> bool:
        return target_mpa + tolerance < source_mpa
