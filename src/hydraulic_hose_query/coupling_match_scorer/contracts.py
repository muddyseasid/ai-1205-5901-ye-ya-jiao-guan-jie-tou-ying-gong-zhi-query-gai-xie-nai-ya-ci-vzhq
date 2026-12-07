"""Public contracts for numerically stable coupling scoring and OOD rejection."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class CandidateMatchScore:
    """Scored candidate hydraulic coupling/hose match with calibrated probability."""

    candidate_id: str
    raw_logit: float
    probability: float
    rank: int
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "candidate_id": self.candidate_id,
            "raw_logit": round(self.raw_logit, 4),
            "probability": round(self.probability, 8),
            "rank": self.rank,
            "metadata": dict(self.metadata),
        }


@dataclass(frozen=True)
class CouplingScoreResult:
    """Output of shifted LogSumExp/Softmax scoring and Helmholtz free-energy OOD check."""

    decision: str
    is_ood: bool
    free_energy: float
    logsumexp: float
    max_logit: float
    probability_sum_decimal: str
    decimal_sum_ok: bool
    ood_reason: str | None
    candidates: tuple[CandidateMatchScore, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "decision": self.decision,
            "is_ood": self.is_ood,
            "free_energy": round(self.free_energy, 6),
            "logsumexp": round(self.logsumexp, 6),
            "max_logit": round(self.max_logit, 4),
            "probability_sum_decimal": self.probability_sum_decimal,
            "decimal_sum_ok": self.decimal_sum_ok,
            "ood_reason": self.ood_reason,
            "candidates": [item.to_dict() for item in self.candidates],
        }


@dataclass(frozen=True)
class SubstituteCandidate:
    """An eligible catalog SKU offered to the emergency repair crew."""

    candidate_id: str
    series: str
    thread_spec: str
    metric_equiv: str
    dash: str
    working_mpa: float
    burst_mpa: float
    impulse_cycles: int
    raw_logit: float
    probability: float
    rank: int
    from_suspended_clue: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "candidate_id": self.candidate_id,
            "series": self.series,
            "thread_spec": self.thread_spec,
            "metric_equiv": self.metric_equiv,
            "dash": self.dash,
            "working_mpa": round(self.working_mpa, 2),
            "burst_mpa": round(self.burst_mpa, 2),
            "impulse_cycles": self.impulse_cycles,
            "raw_logit": round(self.raw_logit, 4),
            "probability": round(self.probability, 8),
            "rank": self.rank,
            "from_suspended_clue": self.from_suspended_clue,
            "metadata": dict(self.metadata),
        }


@dataclass(frozen=True)
class ExcludedCandidate:
    """A catalog/rewrite item rejected by the suspension or pressure gate."""

    candidate_id: str
    series: str
    reason: str
    window_ids: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "candidate_id": self.candidate_id,
            "series": self.series,
            "reason": self.reason,
            "window_ids": list(self.window_ids),
        }


@dataclass(frozen=True)
class SubstituteResult:
    """Gate-filtered emergency substitutes with renormalized probabilities.

    ``candidates`` only ever contains items that passed the *active* dictionary
    edition's suspension windows and 4:1 burst floors.  Whenever at least one
    substitute is listed, its probabilities are shifted-softmax over exactly
    those eligible logits, so they sum to 1 regardless of logit spread.
    """

    decision: str
    edition_id: str
    config_hash: str
    zone_id: str
    query_utc: str
    requested_series: tuple[str, ...]
    suspended_series: tuple[str, ...]
    required_mpa: float
    is_ood: bool
    free_energy: float
    probability_sum_decimal: str
    decimal_sum_ok: bool
    ood_reason: str | None
    candidates: tuple[SubstituteCandidate, ...]
    excluded: tuple[ExcludedCandidate, ...]
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "decision": self.decision,
            "edition_id": self.edition_id,
            "config_hash": self.config_hash,
            "zone_id": self.zone_id,
            "query_utc": self.query_utc,
            "requested_series": list(self.requested_series),
            "suspended_series": list(self.suspended_series),
            "required_mpa": round(self.required_mpa, 2),
            "is_ood": self.is_ood,
            "free_energy": round(self.free_energy, 6),
            "probability_sum_decimal": self.probability_sum_decimal,
            "decimal_sum_ok": self.decimal_sum_ok,
            "ood_reason": self.ood_reason,
            "candidates": [item.to_dict() for item in self.candidates],
            "excluded": [item.to_dict() for item in self.excluded],
            "metadata": dict(self.metadata),
        }
