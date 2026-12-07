"""Public data contracts for rewrite audit vouchers and hash-bound journal summaries."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class RewriteAuditRecord:
    """Immutable audit voucher binding rewrite tree, downrate blocks, and config_hash."""

    audit_id: str
    query_id: str
    raw_query: str
    zone_id: str
    edition_id: str
    config_hash: str
    snapshot_hash: str
    final_decision: str
    rewrite_tree: dict[str, Any]
    gate_decision: dict[str, Any]
    score_result: dict[str, Any]
    substitute_result: dict[str, Any]
    pressure_summary: dict[str, Any]
    lexer_summary: dict[str, Any]
    blocked_downrates: tuple[dict[str, Any], ...]
    created_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "audit_id": self.audit_id,
            "query_id": self.query_id,
            "raw_query": self.raw_query,
            "zone_id": self.zone_id,
            "edition_id": self.edition_id,
            "config_hash": self.config_hash,
            "snapshot_hash": self.snapshot_hash,
            "final_decision": self.final_decision,
            "rewrite_tree": dict(self.rewrite_tree),
            "gate_decision": dict(self.gate_decision),
            "score_result": dict(self.score_result),
            "substitute_result": dict(self.substitute_result),
            "pressure_summary": dict(self.pressure_summary),
            "lexer_summary": dict(self.lexer_summary),
            "blocked_downrates": [dict(item) for item in self.blocked_downrates],
            "created_at": self.created_at,
        }


@dataclass(frozen=True)
class JournalSummary:
    """Config-hash-bound aggregate counters over recent rewrite audits."""

    edition_id: str
    config_hash: str
    total_queries: int
    accepted_count: int
    blocked_window_count: int
    blocked_downrate_count: int
    ood_rejected_count: int
    recommended_substitute_count: int
    no_substitute_count: int
    recent_audit_ids: tuple[str, ...]
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "edition_id": self.edition_id,
            "config_hash": self.config_hash,
            "total_queries": self.total_queries,
            "accepted_count": self.accepted_count,
            "blocked_window_count": self.blocked_window_count,
            "blocked_downrate_count": self.blocked_downrate_count,
            "ood_rejected_count": self.ood_rejected_count,
            "recommended_substitute_count": self.recommended_substitute_count,
            "no_substitute_count": self.no_substitute_count,
            "recent_audit_ids": list(self.recent_audit_ids),
            "metadata": dict(self.metadata),
        }
