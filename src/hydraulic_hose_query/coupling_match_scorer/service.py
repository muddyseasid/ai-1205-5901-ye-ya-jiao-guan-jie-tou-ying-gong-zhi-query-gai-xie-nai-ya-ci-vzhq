"""Public service for hydraulic coupling match scoring and free-energy OOD rejection."""

from __future__ import annotations

from typing import Any, Sequence

from hydraulic_hose_query.crimp_syngraph.contracts import RewriteTreeResult
from hydraulic_hose_query.hose_fitting_lexer.contracts import LexerSpanResult

from .contracts import CandidateMatchScore, CouplingScoreResult
from .coupling_scorer import (
    build_coupling_logits,
    compute_free_energy,
    stable_logsumexp_and_softmax,
)


class CouplingMatchScorerService:
    """Scores candidate hydraulic fittings via shifted LogSumExp/Softmax with OOD energy guard."""

    def __init__(
        self,
        temperature: float = 1.0,
        ood_energy_threshold: float = -1.8,
        probability_sum_tolerance: str = "1e-9",
    ) -> None:
        self._temperature = temperature
        self._ood_energy_threshold = ood_energy_threshold
        self._tolerance = probability_sum_tolerance

    def score_raw_logits(
        self,
        candidate_ids: Sequence[str],
        logits: Sequence[float],
        has_hydraulic_anchor: bool = True,
        ood_energy_threshold: float | None = None,
    ) -> CouplingScoreResult:
        if len(candidate_ids) != len(logits):
            raise ValueError("candidate_ids and logits must have identical length")
        if not candidate_ids:
            raise ValueError("At least one candidate is required for scoring")

        threshold = self._ood_energy_threshold if ood_energy_threshold is None else ood_energy_threshold
        lse, probs, dec_sum_str, sum_ok = stable_logsumexp_and_softmax(
            logits,
            temperature=self._temperature,
            tolerance=self._tolerance,
        )
        free_energy, _ = compute_free_energy(logits, temperature=self._temperature)
        max_logit = max(float(v) for v in logits)

        ood_reasons: list[str] = []
        if not has_hydraulic_anchor:
            ood_reasons.append("No hydraulic hose/thread/pressure lexical anchor detected")
        if free_energy > threshold:
            ood_reasons.append(
                f"Helmholtz free energy {free_energy:.4f} exceeds OOD threshold {threshold:.4f}"
            )

        is_ood = (not has_hydraulic_anchor) or (free_energy > threshold)
        if is_ood:
            return CouplingScoreResult(
                decision="REJECT_OOD",
                is_ood=True,
                free_energy=free_energy,
                logsumexp=lse,
                max_logit=max_logit,
                probability_sum_decimal=dec_sum_str,
                decimal_sum_ok=sum_ok,
                ood_reason="; ".join(ood_reasons),
                candidates=(),
            )

        paired = sorted(
            zip(candidate_ids, logits, probs),
            key=lambda item: (-item[2], -item[1], item[0]),
        )
        ranked = tuple(
            CandidateMatchScore(
                candidate_id=cid,
                raw_logit=float(logit),
                probability=prob,
                rank=idx + 1,
            )
            for idx, (cid, logit, prob) in enumerate(paired)
        )
        return CouplingScoreResult(
            decision="ACCEPT",
            is_ood=False,
            free_energy=free_energy,
            logsumexp=lse,
            max_logit=max_logit,
            probability_sum_decimal=dec_sum_str,
            decimal_sum_ok=sum_ok,
            ood_reason=None,
            candidates=ranked,
        )

    def score_pipeline_candidates(
        self,
        lexer_result: LexerSpanResult,
        rewrite_result: RewriteTreeResult,
        catalog_items: Sequence[dict[str, Any]],
        override_logits: Sequence[float] | None = None,
    ) -> CouplingScoreResult:
        branch_scores = [
            (branch.terminal_node, branch.cumulative_score)
            for branch in rewrite_result.branches
        ]
        candidate_ids, computed_logits = build_coupling_logits(
            has_hydraulic_anchor=lexer_result.has_hydraulic_anchor,
            detected_series=lexer_result.detected_series,
            detected_threads=lexer_result.detected_threads,
            branch_scores=branch_scores,
            catalog_items=catalog_items,
        )
        if override_logits is not None:
            if len(override_logits) != len(candidate_ids):
                candidate_ids = [f"CAND-{i + 1:02d}" for i in range(len(override_logits))]
            logits_to_use = list(override_logits)
        else:
            logits_to_use = computed_logits

        return self.score_raw_logits(
            candidate_ids=candidate_ids,
            logits=logits_to_use,
            has_hydraulic_anchor=lexer_result.has_hydraulic_anchor,
        )
