"""Public service for audit persistence, hash-bound summary cache, and atomic JSON export."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from hydraulic_hose_query.burst_safety_gate.contracts import GateDecision
from hydraulic_hose_query.core import HoseWalDatabase, atomic_write_json
from hydraulic_hose_query.coupling_match_scorer.contracts import (
    CouplingScoreResult,
    SubstituteResult,
)
from hydraulic_hose_query.crimp_syngraph.contracts import RewriteTreeResult
from hydraulic_hose_query.hose_fitting_lexer.contracts import LexerSpanResult
from hydraulic_hose_query.pressure_class_norm.contracts import PressureNormalizationResult

from .contracts import JournalSummary, RewriteAuditRecord
from .trace_ledger import build_audit_record, compute_journal_summary


class HoseTraceJournalService:
    """Persists rewrite audit vouchers in SQLite WAL and exports atomic JSON snapshots."""

    def __init__(
        self,
        db: HoseWalDatabase,
        edition_id: str,
        config_hash: str,
    ) -> None:
        self._db = db
        self._active_edition_id = edition_id
        self._active_config_hash = config_hash
        self._summary_cache: dict[str, JournalSummary] = {}

    @property
    def active_edition_id(self) -> str:
        return self._active_edition_id

    @property
    def active_config_hash(self) -> str:
        return self._active_config_hash

    @property
    def cache_size(self) -> int:
        return len(self._summary_cache)

    def invalidate_edition(self, edition_id: str, config_hash: str, *_args: Any) -> None:
        """Clear summary cache on dictionary publish/rollback so stale totals are never served."""
        self._summary_cache.clear()
        self._active_edition_id = edition_id
        self._active_config_hash = config_hash

    def record_execution(
        self,
        query_id: str,
        zone_id: str,
        lexer_result: LexerSpanResult,
        pressure_result: PressureNormalizationResult,
        rewrite_tree: RewriteTreeResult,
        gate_decision: GateDecision,
        score_result: CouplingScoreResult,
        substitute_result: SubstituteResult | None = None,
    ) -> RewriteAuditRecord:
        record = build_audit_record(
            query_id=query_id,
            zone_id=zone_id,
            edition_id=self._active_edition_id,
            config_hash=self._active_config_hash,
            lexer_result=lexer_result,
            pressure_result=pressure_result,
            rewrite_tree=rewrite_tree,
            gate_decision=gate_decision,
            score_result=score_result,
            substitute_result=substitute_result,
        )
        self._db.insert_audit_record(
            audit_id=record.audit_id,
            query_id=record.query_id,
            raw_query=record.raw_query,
            zone_id=record.zone_id,
            edition_id=record.edition_id,
            config_hash=record.config_hash,
            decision=record.final_decision,
            payload=record.to_dict(),
        )
        self._summary_cache.pop(self._active_config_hash, None)
        return record

    def get_summary(self, limit: int = 50) -> JournalSummary:
        cached = self._summary_cache.get(self._active_config_hash)
        if cached is not None:
            return cached
        rows = self._db.fetch_recent_audits(limit=limit)
        summary = compute_journal_summary(
            records=rows,
            edition_id=self._active_edition_id,
            config_hash=self._active_config_hash,
        )
        self._summary_cache[self._active_config_hash] = summary
        return summary

    def recent_audits(self, limit: int = 20) -> list[dict[str, Any]]:
        return self._db.fetch_recent_audits(limit=limit)

    def export_atomic_snapshot(self, output_path: str | Path, limit: int = 20) -> Path:
        summary = self.get_summary(limit=limit)
        rows = self.recent_audits(limit=limit)
        snapshot = {
            "edition_id": self._active_edition_id,
            "config_hash": self._active_config_hash,
            "summary": summary.to_dict(),
            "recent_audits": rows,
        }
        return atomic_write_json(output_path, snapshot)
