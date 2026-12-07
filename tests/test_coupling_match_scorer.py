"""Unit tests for M5 coupling_match_scorer."""

from __future__ import annotations

import math
import unittest
from decimal import Decimal

from hydraulic_hose_query.coupling_match_scorer import CouplingMatchScorerService
from hydraulic_hose_query.crimp_syngraph import CrimpSyngraphService
from hydraulic_hose_query.hose_fitting_lexer import HoseFittingLexerService


class TestCouplingMatchScorer(unittest.TestCase):
    def setUp(self) -> None:
        self.scorer = CouplingMatchScorerService(temperature=1.0, ood_energy_threshold=-1.8)

    def test_shifted_logsumexp_extreme_logits_and_decimal_check(self) -> None:
        """Shifted LogSumExp/Softmax handles +/-500 logits without overflow/NaN and preserves Decimal sum=1."""
        res_pos = self.scorer.score_raw_logits(
            candidate_ids=["C1", "C2", "C3"],
            logits=[500.0, 498.0, -500.0],
            has_hydraulic_anchor=True,
        )
        self.assertEqual(res_pos.decision, "ACCEPT")
        self.assertTrue(res_pos.decimal_sum_ok)
        self.assertTrue(math.isfinite(res_pos.logsumexp))
        self.assertAlmostEqual(float(Decimal(res_pos.probability_sum_decimal)), 1.0, places=9)

        res_neg = self.scorer.score_raw_logits(
            candidate_ids=["C1", "C2"],
            logits=[-500.0, -502.0],
            has_hydraulic_anchor=True,
            ood_energy_threshold=1000.0,
        )
        self.assertTrue(res_neg.decimal_sum_ok)
        self.assertTrue(math.isfinite(res_neg.logsumexp))
        self.assertGreater(res_neg.candidates[0].probability, 0.85)

    def test_free_energy_ood_rejects_non_hydraulic_query(self) -> None:
        """Free-energy OOD rejects non-hydraulic query instead of forcing Softmax top-1."""
        lexer = HoseFittingLexerService()
        lex = lexer.tokenize("矿区办公区 A4 打印纸 70g 五百张")
        crimp = CrimpSyngraphService([], edition_id="v1", config_hash="h1")
        tree = crimp.rewrite_from_lexer(lex)
        catalog = [
            {"sku": "HS-4SH-12-JIC106", "series": "EN856_4SH", "thread_spec": "JIC_1-1/16-12", "metric_equiv": "M30x2"},
            {"sku": "HS-2SN-08-BSPP050", "series": "EN853_2SN", "thread_spec": "BSPP_G1/2", "metric_equiv": "M22x1.5"},
        ]
        res = self.scorer.score_pipeline_candidates(lex, tree, catalog)
        self.assertTrue(res.is_ood)
        self.assertEqual(res.decision, "REJECT_OOD")
        self.assertEqual(res.candidates, ())
        self.assertIsNotNone(res.ood_reason)

    def test_in_domain_hydraulic_query_ranks_matching_sku_first(self) -> None:
        lexer = HoseFittingLexerService()
        lex = lexer.tokenize("采煤机 4SH-12 JIC 1-1/16-12 42MPa")
        crimp = CrimpSyngraphService([], edition_id="v1", config_hash="h1")
        tree = crimp.rewrite_from_lexer(lex)
        catalog = [
            {"sku": "HS-4SH-12-JIC106", "series": "EN856_4SH", "thread_spec": "JIC_1-1/16-12", "metric_equiv": "M30x2"},
            {"sku": "HS-2SN-08-BSPP050", "series": "EN853_2SN", "thread_spec": "BSPP_G1/2", "metric_equiv": "M22x1.5"},
        ]
        res = self.scorer.score_pipeline_candidates(lex, tree, catalog)
        self.assertFalse(res.is_ood)
        self.assertEqual(res.decision, "ACCEPT")
        self.assertEqual(res.candidates[0].candidate_id, "HS-4SH-12-JIC106")
        self.assertEqual(res.candidates[0].rank, 1)

    def test_high_free_energy_triggers_ood_even_with_anchor(self) -> None:
        res = self.scorer.score_raw_logits(
            candidate_ids=["A", "B"],
            logits=[0.1, 0.2],
            has_hydraulic_anchor=True,
            ood_energy_threshold=-1.8,
        )
        self.assertTrue(res.is_ood)
        self.assertEqual(res.decision, "REJECT_OOD")

    def test_rejects_non_finite_logits(self) -> None:
        with self.assertRaises(ValueError):
            self.scorer.score_raw_logits(["A", "B"], [1.0, float("nan")])
        with self.assertRaises(ValueError):
            self.scorer.score_raw_logits(["A", "B"], [float("inf"), 1.0])

    def test_rejects_mismatched_lengths(self) -> None:
        with self.assertRaises(ValueError):
            self.scorer.score_raw_logits(["A", "B"], [1.0])


if __name__ == "__main__":
    unittest.main()
