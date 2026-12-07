"""Unit tests for M7 hose_trace_journal."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from hydraulic_hose_query.burst_safety_gate import BurstSafetyGateService
from hydraulic_hose_query.core import HoseWalDatabase
from hydraulic_hose_query.coupling_match_scorer import CouplingMatchScorerService
from hydraulic_hose_query.crimp_syngraph import CrimpSyngraphService
from hydraulic_hose_query.hose_fitting_lexer import HoseFittingLexerService
from hydraulic_hose_query.hose_trace_journal import HoseTraceJournalService
from hydraulic_hose_query.pressure_class_norm import PressureClassNormService


class TestHoseTraceJournal(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self.db = HoseWalDatabase(self.tmp_dir / "journal.db")
        self.lexer = HoseFittingLexerService()
        self.pressure = PressureClassNormService()
        self.crimp = CrimpSyngraphService(
            [
                {"src": "EN856_4SH", "dst": "EN853_1SN", "relation": "WRONG_SUB", "weight": 0.8, "src_mpa": 42.0, "dst_mpa": 16.0},
                {"src": "SAE100R13", "dst": "EN856_4SH", "relation": "EQUIV", "weight": 0.96, "src_mpa": 34.5, "dst_mpa": 42.0},
            ],
            edition_id="v1",
            config_hash="hash-v1",
        )
        self.gate = BurstSafetyGateService([], edition_id="v1", config_hash="hash-v1")
        self.scorer = CouplingMatchScorerService()
        self.journal = HoseTraceJournalService(self.db, edition_id="v1", config_hash="hash-v1")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _record_sample(self, query_id: str, raw_query: str) -> str:
        lex = self.lexer.tokenize(raw_query)
        norm = self.pressure.normalize(series=lex.detected_series[0] if lex.detected_series else None, dash="12")
        tree = self.crimp.rewrite_from_lexer(lex, required_mpa=42.0 if lex.detected_series else 0.0)
        gate = self.gate.evaluate_candidate("mine-shanxi-01", "EN856_4SH", "12", 42.0, "2026-12-05T10:00:00Z")
        score = self.scorer.score_pipeline_candidates(
            lex,
            tree,
            [{"sku": "HS-4SH-12-JIC106", "series": "EN856_4SH", "thread_spec": "JIC_1-1/16-12", "metric_equiv": "M30x2"}],
        )
        rec = self.journal.record_execution(query_id, "mine-shanxi-01", lex, norm, tree, gate, score)
        return rec.audit_id

    def test_records_audit_with_snapshot_hash_and_downrate_vouchers(self) -> None:
        audit_id = self._record_sample("Q-1", "采煤机 4SH-12 42MPa")
        self.assertTrue(audit_id.startswith("AUD-"))
        recent = self.journal.recent_audits(limit=5)
        self.assertEqual(len(recent), 1)
        self.assertEqual(recent[0]["config_hash"], "hash-v1")
        self.assertEqual(len(recent[0]["payload"]["blocked_downrates"]), 1)

    def test_summary_cache_populated_and_invalidated_on_edition_change(self) -> None:
        self._record_sample("Q-2", "采煤机 4SH-12 42MPa")
        s1 = self.journal.get_summary()
        self.assertEqual(s1.total_queries, 1)
        self.assertEqual(self.journal.cache_size, 1)

        self.journal.invalidate_edition("v2", "hash-v2")
        self.assertEqual(self.journal.cache_size, 0)
        s2 = self.journal.get_summary()
        self.assertEqual(s2.config_hash, "hash-v2")
        self.assertEqual(s2.total_queries, 0)

    def test_atomic_json_snapshot_export_leaves_no_temp_files(self) -> None:
        self._record_sample("Q-3", "采煤机 4SH-12 42MPa")
        out_path = self.tmp_dir / "snapshots" / "audit_snapshot.json"
        written = self.journal.export_atomic_snapshot(out_path)
        self.assertTrue(written.is_file())
        parsed = json.loads(written.read_text(encoding="utf-8"))
        self.assertEqual(parsed["config_hash"], "hash-v1")
        self.assertEqual(parsed["summary"]["total_queries"], 1)
        leftover_tmps = list(written.parent.glob("*.tmp"))
        self.assertEqual(leftover_tmps, [])

    def test_ood_query_counted_in_summary(self) -> None:
        self._record_sample("Q-OOD", "办公室打印纸 A4 70g")
        summary = self.journal.get_summary()
        self.assertEqual(summary.ood_rejected_count, 1)
        self.assertEqual(summary.accepted_count, 0)

    def test_deterministic_snapshot_hash_for_identical_audit(self) -> None:
        a1 = self._record_sample("Q-SAME", "采煤机 4SH-12 42MPa")
        a2 = self._record_sample("Q-SAME", "采煤机 4SH-12 42MPa")
        self.assertEqual(a1, a2)

    def test_recent_audits_respects_limit(self) -> None:
        for idx in range(4):
            self._record_sample(f"Q-LIM-{idx}", "采煤机 4SH-12 42MPa")
        self.assertEqual(len(self.journal.recent_audits(limit=2)), 2)


if __name__ == "__main__":
    unittest.main()
