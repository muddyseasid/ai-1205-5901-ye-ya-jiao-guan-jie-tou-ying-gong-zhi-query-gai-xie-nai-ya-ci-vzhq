"""Public data contracts for hydraulic hose working/burst pressure normalization."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class SeriesSpec:
    """Standard hose series pressure profile for a given dash size."""

    series: str
    dash: str
    working_mpa: float
    burst_mpa: float
    burst_ratio: float
    min_impulse_cycles: int
    sae_alias: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "series": self.series,
            "dash": self.dash,
            "working_mpa": round(self.working_mpa, 4),
            "burst_mpa": round(self.burst_mpa, 4),
            "burst_ratio": round(self.burst_ratio, 2),
            "min_impulse_cycles": self.min_impulse_cycles,
            "sae_alias": self.sae_alias,
        }


@dataclass(frozen=True)
class PressureEnvelope:
    """Normalized pressure requirement expressed in MPa, bar, PSI and 4:1 burst floor."""

    working_mpa: float
    working_bar: float
    working_psi: float
    required_burst_mpa: float
    source_unit: str
    source_value: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "working_mpa": round(self.working_mpa, 4),
            "working_bar": round(self.working_bar, 2),
            "working_psi": round(self.working_psi, 1),
            "required_burst_mpa": round(self.required_burst_mpa, 4),
            "source_unit": self.source_unit,
            "source_value": self.source_value,
        }


@dataclass(frozen=True)
class PressureNormalizationResult:
    """Normalized pressure envelope and matched standard series profile."""

    requested_series: str | None
    canonical_series: str | None
    dash: str | None
    envelope: PressureEnvelope | None
    series_spec: SeriesSpec | None
    burst_ratio_ok: bool
    warnings: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "requested_series": self.requested_series,
            "canonical_series": self.canonical_series,
            "dash": self.dash,
            "envelope": self.envelope.to_dict() if self.envelope else None,
            "series_spec": self.series_spec.to_dict() if self.series_spec else None,
            "burst_ratio_ok": self.burst_ratio_ok,
            "warnings": list(self.warnings),
        }
