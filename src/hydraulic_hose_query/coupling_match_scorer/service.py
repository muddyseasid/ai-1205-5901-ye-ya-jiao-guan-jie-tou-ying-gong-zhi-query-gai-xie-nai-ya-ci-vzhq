"""Public service for hydraulic coupling match scoring and free-energy OOD rejection."""

from __future__ import annotations

from typing import Any, Callable, Sequence

from hydraulic_hose_query.crimp_syngraph.contracts import RewriteTreeResult
from hydraulic_hose_query.hose_fitting_lexer.contracts import LexerSpanResult
from hydraulic_hose_query.pressure_class_norm.pressure_mapper import (
    canonicalize_series_name,
)

from .contracts import (
    CandidateMatchScore,
    CouplingScoreResult,
    ExcludedCandidate,
    SubstituteCandidate,
    SubstituteResult,
)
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

    def recommend_substitutes(
        self,
        lexer_result: LexerSpanResult,
        rewrite_result: RewriteTreeResult,
        catalog_items: Sequence[dict[str, Any]],
        *,
        required_mpa: float = 0.0,
        zone_id: str = "",
        query_utc: str = "",
        is_suspended: Callable[[str], bool] | None = None,
        edition_id: str | None = None,
        config_hash: str | None = None,
        mandatory_burst_ratio: float = 4.0,
        min_impulse_cycles: int | None = None,
        override_logits: Sequence[float] | None = None,
    ) -> SubstituteResult:
        """Rank emergency-repair substitutes that passed suspension and pressure gates.

        Every rewrite branch and every catalog SKU is evaluated against the same
        active-edition suspension window set before it may appear in the ranking.
        Suspended branches are *not* pruned from the tree (their downstream clues
        survive), but they are never used as a scoring basis for a candidate.  Once
        at least one substitute remains, probabilities are the shifted softmax over
        exactly the eligible logits, so they always sum to 1 even at huge spreads.
        """
        edition = edition_id if edition_id is not None else rewrite_result.edition_id
        cfg_hash = config_hash if config_hash is not None else rewrite_result.config_hash

        requested = _unique_terms(
            list(lexer_result.detected_series)
            + list(lexer_result.detected_threads)
            + list(rewrite_result.root_terms)
        )
        suspended_series = tuple(t for t in requested if is_suspended and is_suspended(t))

        if not lexer_result.has_hydraulic_anchor:
            return SubstituteResult(
                decision="REJECT_OOD",
                edition_id=edition,
                config_hash=cfg_hash,
                zone_id=zone_id,
                query_utc=query_utc,
                requested_series=tuple(requested),
                suspended_series=suspended_series,
                required_mpa=required_mpa,
                is_ood=True,
                free_energy=0.0,
                probability_sum_decimal="0",
                decimal_sum_ok=True,
                ood_reason="No hydraulic hose/thread/pressure lexical anchor detected",
                candidates=(),
                excluded=(),
                metadata={"eligible_count": 0, "gate_applied": is_suspended is not None},
            )

        # --- Branch gate: suspended branches may not contribute logit boosts. ---
        downstream_clue_terms: set[str] = set()
        eligible_branch_scores: list[tuple[str, float]] = []
        suspended_branch_terms: set[str] = set()
        for branch in rewrite_result.branches:
            traverses_suspended = bool(
                is_suspended
                and any(is_suspended(node) for node in branch.path[:-1])
            )
            if branch.suspended:
                suspended_branch_terms.add(branch.terminal_node)
                continue
            if traverses_suspended:
                # The endpoint survives as a downstream clue, but the crimp basis
                # inherited from the disabled path must not score any substitute.
                downstream_clue_terms.add(branch.terminal_node)
                continue
            eligible_branch_scores.append((branch.terminal_node, branch.cumulative_score))

        candidate_ids, logits = build_coupling_logits(
            has_hydraulic_anchor=lexer_result.has_hydraulic_anchor,
            detected_series=lexer_result.detected_series,
            detected_threads=lexer_result.detected_threads,
            branch_scores=eligible_branch_scores,
            catalog_items=catalog_items,
        )

        eligible_items: list[tuple[dict[str, Any], float]] = []
        excluded: list[ExcludedCandidate] = []
        for idx, (item, logit) in enumerate(zip(catalog_items, logits)):
            sku = str(item.get("sku", "UNKNOWN"))
            series = str(item.get("series", ""))
            canonical_series = canonicalize_series_name(series) if series else ""
            working_mpa = float(item.get("working_mpa", 0.0) or 0.0)
            burst_mpa = float(item.get("burst_mpa", 0.0) or 0.0)
            impulse = int(item.get("impulse_cycles", 0) or 0)
            if override_logits is not None and idx < len(override_logits):
                logit = float(override_logits[idx])

            reason: str | None = None
            if is_suspended and canonical_series and is_suspended(canonical_series):
                reason = "SUSPENDED_SERIES"
            elif required_mpa > 0.0 and working_mpa + 1e-6 < required_mpa:
                reason = "BELOW_REQUIRED_PRESSURE"
            elif burst_mpa > 0.0 and working_mpa > 0.0 and burst_mpa + 1e-6 < working_mpa * mandatory_burst_ratio:
                reason = "BURST_RATIO_FLOOR"
            elif min_impulse_cycles is not None and impulse and impulse < min_impulse_cycles:
                reason = "IMPULSE_CYCLE_FLOOR"

            if reason is not None:
                excluded.append(
                    ExcludedCandidate(candidate_id=sku, series=canonical_series, reason=reason)
                )
                continue
            eligible_items.append((item, float(logit)))

        if not eligible_items:
            return SubstituteResult(
                decision="NO_ELIGIBLE_SUBSTITUTE",
                edition_id=edition,
                config_hash=cfg_hash,
                zone_id=zone_id,
                query_utc=query_utc,
                requested_series=tuple(requested),
                suspended_series=suspended_series,
                required_mpa=required_mpa,
                is_ood=False,
                free_energy=0.0,
                probability_sum_decimal="0",
                decimal_sum_ok=True,
                ood_reason=None,
                candidates=(),
                excluded=tuple(excluded),
                metadata={
                    "eligible_count": 0,
                    "gate_applied": is_suspended is not None,
                    "suspended_branch_terms": sorted(suspended_branch_terms),
                },
            )

        eligible_logits = [logit for _, logit in eligible_items]
        lse, probs, dec_sum_str, sum_ok = stable_logsumexp_and_softmax(
            eligible_logits,
            temperature=self._temperature,
            tolerance=self._tolerance,
        )
        free_energy, _ = compute_free_energy(eligible_logits, temperature=self._temperature)

        paired = sorted(
            zip(eligible_items, eligible_logits, probs),
            key=lambda entry: (-entry[2], -entry[1], str(entry[0][0].get("sku", ""))),
        )

        candidates: list[SubstituteCandidate] = []
        for rank, ((item, logit), _raw, prob) in enumerate(paired, start=1):
            series = str(item.get("series", ""))
            thread_spec = str(item.get("thread_spec", ""))
            metric_equiv = str(item.get("metric_equiv", ""))
            from_clue = any(
                term in downstream_clue_terms for term in (series, thread_spec, metric_equiv)
            )
            candidates.append(
                SubstituteCandidate(
                    candidate_id=str(item.get("sku", "UNKNOWN")),
                    series=series,
                    thread_spec=thread_spec,
                    metric_equiv=metric_equiv,
                    dash=str(item.get("dash", "")),
                    working_mpa=float(item.get("working_mpa", 0.0) or 0.0),
                    burst_mpa=float(item.get("burst_mpa", 0.0) or 0.0),
                    impulse_cycles=int(item.get("impulse_cycles", 0) or 0),
                    raw_logit=float(logit),
                    probability=float(prob),
                    rank=rank,
                    from_suspended_clue=from_clue,
                    metadata={"equipment_tags": list(item.get("equipment_tags", []))},
                )
            )

        return SubstituteResult(
            decision="RECOMMEND",
            edition_id=edition,
            config_hash=cfg_hash,
            zone_id=zone_id,
            query_utc=query_utc,
            requested_series=tuple(requested),
            suspended_series=suspended_series,
            required_mpa=required_mpa,
            is_ood=False,
            free_energy=free_energy,
            probability_sum_decimal=dec_sum_str,
            decimal_sum_ok=sum_ok,
            ood_reason=None,
            candidates=tuple(candidates),
            excluded=tuple(excluded),
            metadata={
                "eligible_count": len(candidates),
                "gate_applied": is_suspended is not None,
                "suspended_branch_terms": sorted(suspended_branch_terms),
                "downstream_clue_terms": sorted(downstream_clue_terms),
                "logsumexp": round(lse, 6),
            },
        )


def _unique_terms(terms: Sequence[str]) -> list[str]:
    seen: list[str] = []
    for term in terms:
        if term and term not in seen:
            seen.append(term)
    return seen
