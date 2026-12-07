"""M5: Numerically stable coupling scorer (shifted LogSumExp/Softmax) and free-energy OOD guard."""

from .contracts import (
    CandidateMatchScore,
    CouplingScoreResult,
    ExcludedCandidate,
    SubstituteCandidate,
    SubstituteResult,
)
from .service import CouplingMatchScorerService

__all__ = [
    "CandidateMatchScore",
    "CouplingMatchScorerService",
    "CouplingScoreResult",
    "ExcludedCandidate",
    "SubstituteCandidate",
    "SubstituteResult",
]
