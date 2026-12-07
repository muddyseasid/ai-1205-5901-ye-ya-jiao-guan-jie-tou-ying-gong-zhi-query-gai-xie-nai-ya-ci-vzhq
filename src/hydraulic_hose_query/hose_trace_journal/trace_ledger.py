"""Trace ledger builder, decision synthesizer, and hash-bound summary aggregation."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from hydraulic_hose_query.burst_safety_gate.contracts import GateDecision
from hydraulic_hose_query.core import compute_canonical_hash
from hydraulic_hose_query.coupling_match_scorer.contracts import (
    CouplingScoreResult,
    SubstituteResult,
)
from hydraulic_hose_query.crimp_syngraph.contracts import RewriteTreeResult
from hydraulic_hose_query.hose_fitting_lexer.contracts import LexerSpanResult
from hydraulic_hose_query.pressure_class_norm.contracts import PressureNormalizationResult

from .contracts import JournalSummary, RewriteAuditRecord


def synthesize_final_decision(
    gate_decision: GateDecision,
    score_result: CouplingScoreResult,
    rewrite_tree: RewriteTreeResult,
    substitute_result: SubstituteResult | None = None,
) -> str:
    """Determine final rewrite disposition across OOD, safety window, and downrate guards."""
    if score_result.is_ood:
        return "REJECT_OOD"
    if not gate_decision.allowed:
        return gate_decision.decision
    if rewrite_tree.blocked_downrates and not rewrite_tree.branches:
        return "BLOCK_DOWNRATE_ONLY"
    return "ACCEPT"


def build_audit_record(
    query_id: str,
    zone_id: str,
    edition_id: str,
    config_hash: str,
    lexer_result: LexerSpanResult,
    pressure_result: PressureNormalizationResult,
    rewrite_tree: RewriteTreeResult,
    gate_decision: GateDecision,
    score_result: CouplingScoreResult,
    substitute_result: SubstituteResult | None = None,
) -> RewriteAuditRecord:
    """Create a deterministic, snapshot-hashed audit voucher for a single query execution."""
    final_decision = synthesize_final_decision(
        gate_decision, score_result, rewrite_tree, substitute_result
    )
    created_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    blocked_items = tuple(item.to_dict() for item in rewrite_tree.blocked_downrates)
    if substitute_result is not None:
        substitute_payload = substitute_result.to_dict()
    else:
        substitute_payload = {}

    core_payload: dict[str, Any] = {
        "query_id": query_id,
        "raw_query": lexer_result.raw_query,
        "zone_id": zone_id,
        "edition_id": edition_id,
        "config_hash": config_hash,
        "final_decision": final_decision,
        "rewrite_tree": rewrite_tree.to_dict(),
        "gate_decision": gate_decision.to_dict(),
        "score_result": score_result.to_dict(),
        "substitute_result": substitute_payload,
        "pressure_summary": pressure_result.to_dict(),
        "lexer_summary": lexer_result.to_dict(),
        "blocked_downrates": list(blocked_items),
    }
    snapshot_hash = compute_canonical_hash(core_payload)
    audit_id = f"AUD-{snapshot_hash[:16]}"

    return RewriteAuditRecord(
        audit_id=audit_id,
        query_id=query_id,
        raw_query=lexer_result.raw_query,
        zone_id=zone_id,
        edition_id=edition_id,
        config_hash=config_hash,
        snapshot_hash=snapshot_hash,
        final_decision=final_decision,
        rewrite_tree=core_payload["rewrite_tree"],
        gate_decision=core_payload["gate_decision"],
        score_result=core_payload["score_result"],
        substitute_result=core_payload["substitute_result"],
        pressure_summary=core_payload["pressure_summary"],
        lexer_summary=core_payload["lexer_summary"],
        blocked_downrates=blocked_items,
        created_at=created_at,
    )


def compute_journal_summary(
    records: list[dict[str, Any]],
    edition_id: str,
    config_hash: str,
) -> JournalSummary:
    """Aggregate summary counters strictly filtered to the active config_hash."""
    matching = [rec for rec in records if rec.get("config_hash") == config_hash]
    accepted = sum(1 for rec in matching if rec.get("decision") == "ACCEPT")
    win_blocked = sum(1 for rec in matching if rec.get("decision") == "BLOCK_WINDOW")
    ood_rejected = sum(1 for rec in matching if rec.get("decision") == "REJECT_OOD")
    downrate_count = sum(
        len((rec.get("payload") or {}).get("blocked_downrates", []))
        for rec in matching
    )
    recommended = sum(
        1
        for rec in matching
        if (rec.get("payload") or {}).get("substitute_result", {}).get("decision") == "RECOMMEND"
    )
    no_substitute = sum(
        1
        for rec in matching
        if (rec.get("payload") or {}).get("substitute_result", {}).get("decision")
        == "NO_ELIGIBLE_SUBSTITUTE"
    )
    audit_ids = tuple(str(rec["audit_id"]) for rec in matching[:20])
    return JournalSummary(
        edition_id=edition_id,
        config_hash=config_hash,
        total_queries=len(matching),
        accepted_count=accepted,
        blocked_window_count=win_blocked,
        blocked_downrate_count=downrate_count,
        ood_rejected_count=ood_rejected,
        recommended_substitute_count=recommended,
        no_substitute_count=no_substitute,
        recent_audit_ids=audit_ids,
        metadata={"all_stored_rows": len(records)},
    )
