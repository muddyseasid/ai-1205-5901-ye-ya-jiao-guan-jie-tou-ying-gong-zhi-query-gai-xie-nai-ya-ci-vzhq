"""Tests for emergency-repair substitute recommendation and suspension equivalence."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from hydraulic_hose_query.burst_safety_gate import BurstSafetyGateService
from hydraulic_hose_query.cli import HoseQueryOrchestrator
from hydraulic_hose_query.coupling_match_scorer import CouplingMatchScorerService
from hydraulic_hose_query.crimp_syngraph import CrimpSyngraphService
from hydraulic_hose_query.hose_fitting_lexer import HoseFittingLexerService
from hydraulic_hose_query.pressure_class_norm.pressure_mapper import (
    series_equivalence_key,
    series_equivalents,
)


class TestSeriesEquivalence(unittest.TestCase):
    def test_imperial_and_metric_series_share_equivalence_key(self) -> None:
        for imperial, metric in (
            ("SAE100R1AT", "EN853_1SN"),
            ("SAE100R2AT", "EN853_2SN"),
            ("SAE100R12", "EN856_4SP"),
            ("SAE100R13", "EN856_4SH"),
            ("4SH", "EN856_4SH"),
            ("2SN", "EN853_2SN"),
        ):
            self.assertEqual(series_equivalence_key(imperial), series_equivalence_key(metric))

    def test_equivalents_cover_both_spellings(self) -> None:
        equiv = series_equivalents("EN853_2SN")
        self.assertIn(series_equivalence_key("SAE100R2AT"), equiv)
        self.assertIn(series_equivalence_key("EN853_2SN"), equiv)

    def test_unknown_series_only_matches_itself(self) -> None:
        self.assertEqual(series_equivalence_key("XYZ_99"), "XYZ99")
        self.assertNotEqual(series_equivalence_key("XYZ_99"), series_equivalence_key("EN853_1SN"))


class TestSubstituteRecommender(unittest.TestCase):
    CATALOG = [
        {"sku": "A-4SH-12", "series": "EN856_4SH", "thread_spec": "JIC_1-1/16-12", "metric_equiv": "M30x2", "dash": "12", "working_mpa": 42.0, "burst_mpa": 168.0, "impulse_cycles": 500000},
        {"sku": "B-4SP-12", "series": "EN856_4SP", "thread_spec": "M30x2", "metric_equiv": "M30x2", "dash": "12", "working_mpa": 35.0, "burst_mpa": 140.0, "impulse_cycles": 400000},
        {"sku": "C-1SN-12", "series": "EN853_1SN", "thread_spec": "BSPP_G3/4", "metric_equiv": "M30x2", "dash": "12", "working_mpa": 10.5, "burst_mpa": 42.0, "impulse_cycles": 150000},
    ]
    EDGES = [
        {"src": "SAE100R2AT", "dst": "EN853_2SN", "relation": "EQUIV", "weight": 0.94, "src_mpa": 27.5, "dst_mpa": 27.5},
        {"src": "EN853_2SN", "dst": "EN856_4SP", "relation": "UPRATE", "weight": 0.9, "src_mpa": 27.5, "dst_mpa": 35.0},
        {"src": "EN856_4SP", "dst": "EN856_4SH", "relation": "UPRATE", "weight": 0.8, "src_mpa": 35.0, "dst_mpa": 42.0},
    ]

    def setUp(self) -> None:
        self.lexer = HoseFittingLexerService()
        self.scorer = CouplingMatchScorerService()

    def _tree(self, query: str, suspended=()):
        lex = self.lexer.tokenize(query)
        crimp = CrimpSyngraphService(self.EDGES, edition_id="v1", config_hash="h1")
        probe = lambda s: s in set(suspended)  # noqa: E731
        tree = crimp.rewrite_from_lexer(lex, required_mpa=0.0, suspension_probe=probe)
        return lex, tree, probe

    def test_disabled_branch_is_kept_but_never_ranks(self) -> None:
        lex, tree, probe = self._tree("采煤机 SAE100R2AT 2SN-12 21.5MPa", suspended=("EN853_2SN",))
        suspended_paths = [b for b in tree.branches if b.suspended]
        self.assertTrue(suspended_paths)
        sub = self.scorer.recommend_substitutes(lex, tree, self.CATALOG, is_suspended=probe)
        ranked_series = {c.series for c in sub.candidates}
        self.assertNotIn("EN853_2SN", ranked_series)
        # Downstream 4SP/4SH reached through the disabled branch survive as clues.
        self.assertIn("EN856_4SP", ranked_series)
        self.assertIn("EN856_4SH", ranked_series)
        clue_candidates = [c for c in sub.candidates if c.from_suspended_clue]
        self.assertTrue(clue_candidates)
        self.assertTrue(sub.decimal_sum_ok)
        self.assertAlmostEqual(float(sub.probability_sum_decimal), 1.0, places=9)

    def test_gate_excludes_suspended_catalog_sku(self) -> None:
        lex = self.lexer.tokenize("采煤机 SAE100R2AT 2SN-12 21.5MPa")
        crimp = CrimpSyngraphService([], edition_id="v1", config_hash="h1")
        tree = crimp.rewrite_from_lexer(lex)
        # Suspension written as imperial must still hit the metric catalog SKU.
        sub = self.scorer.recommend_substitutes(
            lex, tree, self.CATALOG, is_suspended=lambda s: series_equivalence_key(s) == series_equivalence_key("SAE100R1AT")
        )
        excluded_ids = {e.candidate_id for e in sub.excluded}
        self.assertIn("C-1SN-12", excluded_ids)
        self.assertNotIn("C-1SN-12", {c.candidate_id for c in sub.candidates})

    def test_probabilities_sum_to_one_even_with_extreme_spread(self) -> None:
        lex, tree, probe = self._tree("采煤机 4SH-12 42MPa")
        sub = self.scorer.recommend_substitutes(
            lex, tree, self.CATALOG,
            is_suspended=lambda s: False,
            override_logits=[500.0, -500.0, 0.0],
        )
        self.assertEqual(sub.decision, "RECOMMEND")
        self.assertTrue(sub.decimal_sum_ok)
        probabilities = [c.probability for c in sub.candidates]
        self.assertTrue(all(0.0 <= p <= 1.0 for p in probabilities))
        self.assertAlmostEqual(sum(probabilities), 1.0, places=9)


class TestSuspensionWindowEquivalence(unittest.TestCase):
    def test_imperial_written_rule_hits_metric_candidate(self) -> None:
        windows = [{
            "window_id": "W-R1",
            "zone_id": "z1",
            "target_series": "SAE100R1AT",
            "action": "SUSPEND_BATCH",
            "reason": "imperial-written recall",
            "start_utc": "2026-12-01T00:00:00Z",
            "end_utc": "2026-12-31T23:59:59Z",
        }]
        gate = BurstSafetyGateService(windows, edition_id="v1", config_hash="h1")
        self.assertTrue(gate.is_suspended("z1", "EN853_1SN", "2026-12-05T00:00:00Z"))
        self.assertTrue(gate.is_suspended("z1", "SAE100R1AT", "2026-12-05T00:00:00Z"))
        self.assertFalse(gate.is_suspended("z1", "EN856_4SH", "2026-12-05T00:00:00Z"))

    def test_metric_written_rule_hits_imperial_candidate(self) -> None:
        windows = [{
            "window_id": "W-2SN",
            "zone_id": "z1",
            "target_series": "EN853_2SN",
            "action": "BAN_HIGH_PRESSURE_FACE",
            "reason": "metric-written ban",
            "start_utc": "2026-01-01T00:00:00Z",
            "end_utc": "2027-01-01T00:00:00Z",
            "max_allowed_mpa": 21.5,
        }]
        gate = BurstSafetyGateService(windows, edition_id="v1", config_hash="h1")
        self.assertTrue(gate.is_suspended("z1", "SAE100R2AT", "2026-12-05T00:00:00Z"))


class TestSubstituteEditionSwitch(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "subs.db"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_ranking_and_audit_switch_atomically_after_window_revision(self) -> None:
        orch = HoseQueryOrchestrator(db_path=self.db_path)
        pre = orch.process_query("采煤机 4SH-12 42MPa", query_id="PRE", timestamp_utc="2026-12-05T12:00:00Z")
        self.assertEqual(pre["final_decision"], "ACCEPT")
        self.assertIn("HS-4SH-12-JIC106", [c["candidate_id"] for c in pre["substitute_result"]["candidates"]])
        pre_hash = pre["config_hash"]

        orch.deploy_dictionary(
            edition_id="v-ban-4sh",
            extra_windows=[{
                "window_id": "W-4SH-NEW",
                "zone_id": "mine-shanxi-01",
                # Rule written with the imperial alias while the query is metric.
                "target_series": "SAE100R13",
                "action": "SUSPEND_BATCH",
                "reason": "new suspension window",
                "start_utc": "2026-12-01T00:00:00Z",
                "end_utc": "2026-12-31T23:59:59Z",
            }],
        )
        post = orch.process_query("采煤机 4SH-12 42MPa", query_id="POST", timestamp_utc="2026-12-05T12:00:00Z")
        self.assertNotEqual(post["config_hash"], pre_hash)
        self.assertEqual(post["final_decision"], "BLOCK_WINDOW")
        self.assertEqual(post["substitute_result"]["decision"], "NO_ELIGIBLE_SUBSTITUTE")
        self.assertEqual(post["substitute_result"]["candidates"], [])
        # Audit and substitutes are both bound to the new edition in one step.
        self.assertEqual(post["edition_id"], "v-ban-4sh")
        self.assertEqual(post["substitute_result"]["edition_id"], "v-ban-4sh")
        self.assertEqual(post["substitute_result"]["config_hash"], post["config_hash"])

        summary = orch.journal.get_summary().to_dict()
        self.assertEqual(summary["config_hash"], post["config_hash"])
        # The active-hash-bound summary counts only audits from the new edition,
        # so the pre-deploy RECOMMEND record is not carried into the new rules.
        self.assertEqual(summary["recommended_substitute_count"], 0)
        self.assertEqual(summary["no_substitute_count"], 1)


if __name__ == "__main__":
    unittest.main()
