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
