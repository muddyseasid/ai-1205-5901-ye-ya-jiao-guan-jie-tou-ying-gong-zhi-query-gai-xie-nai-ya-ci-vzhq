"""M5: Numerically stable coupling scorer (shifted LogSumExp/Softmax) and free-energy OOD guard."""

from .contracts import CandidateMatchScore, CouplingScoreResult
from .service import CouplingMatchScorerService

__all__ = [
    "CandidateMatchScore",
    "CouplingMatchScorerService",
    "CouplingScoreResult",
]
