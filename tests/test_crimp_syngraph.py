"""Unit tests for M3 crimp_syngraph."""

from __future__ import annotations

import unittest

from hydraulic_hose_query.crimp_syngraph import CrimpSyngraphService, StaleEditionError
from hydraulic_hose_query.hose_fitting_lexer import HoseFittingLexerService


class TestCrimpSyngraph(unittest.TestCase):
    def test_tarjan_scc_breaks_synonym_cycles(self) -> None:
        """Tarjan SCC condenses cyclic synonym graphs into a cycle-free DAG."""
        cyclic_edges = [
            {"src": "SAE100R2AT", "dst": "EN853_2SN", "relation": "EQUIV", "weight": 0.95, "src_mpa": 27.5, "dst_mpa": 27.5},
            {"src": "EN853_2SN", "dst": "2SN_ALIAS", "relation": "ALIAS", "weight": 0.90, "src_mpa": 27.5, "dst_mpa": 27.5},
            {"src": "2SN_ALIAS", "dst": "SAE100R2AT", "relation": "ALIAS", "weight": 0.89, "src_mpa": 27.5, "dst_mpa": 27.5},
            {"src": "EN853_2SN", "dst": "EN856_4SP", "relation": "UPRATE", "weight": 0.88, "src_mpa": 27.5, "dst_mpa": 35.0},
        ]
        svc = CrimpSyngraphService(cyclic_edges, edition_id="ed-cyc", config_hash="hash-cyc")
        tree = svc.expand_terms(["SAE100R2AT"], required_mpa=27.5)
        self.assertGreaterEqual(len(tree.broken_cycles), 1)
        self.assertEqual(set(tree.broken_cycles[0].scc_nodes), {"2SN_ALIAS", "EN853_2SN", "SAE100R2AT"})
        self.assertTrue(any(br.terminal_node == "EN856_4SP" for br in tree.branches))

    def test_blocks_high_to_low_pressure_downrate(self) -> None:
        """Blocks high-pressure to low-pressure substitution and emits interception receipt."""
        edges = [
            {"src": "EN856_4SH", "dst": "EN853_1SN", "relation": "WRONG_SUB", "weight": 0.85, "src_mpa": 42.0, "dst_mpa": 16.0},
            {"src": "EN856_4SH", "dst": "SAE100R13", "relation": "EQUIV", "weight": 0.96, "src_mpa": 42.0, "dst_mpa": 42.0},
        ]
        svc = CrimpSyngraphService(edges, edition_id="ed-down", config_hash="hash-down")
        tree = svc.expand_terms(["EN856_4SH"], required_mpa=42.0)
        terminals = {br.terminal_node for br in tree.branches}
        self.assertNotIn("EN853_1SN", terminals)
        self.assertIn("SAE100R13", terminals)
        self.assertEqual(len(tree.blocked_downrates), 1)
        self.assertEqual(tree.blocked_downrates[0].target_node, "EN853_1SN")

    def test_crimp_graph_cache_invalidates_on_hash_change(self) -> None:
        """Edition invalidation replaces compiled graph cache and rejects stale config_hash."""
        edges_v1 = [{"src": "SAE100R12", "dst": "EN856_4SP", "relation": "EQUIV", "weight": 0.95, "src_mpa": 28.0, "dst_mpa": 35.0}]
        edges_v2 = [{"src": "SAE100R12", "dst": "EN856_4SH", "relation": "UPRATE", "weight": 0.97, "src_mpa": 28.0, "dst_mpa": 42.0}]
        svc = CrimpSyngraphService(edges_v1, edition_id="v1", config_hash="h1")
        tree1 = svc.expand_terms(["SAE100R12"], required_mpa=28.0, expected_config_hash="h1")
        self.assertEqual(tree1.branches[0].terminal_node, "EN856_4SP")

        svc.invalidate_edition("v2", "h2", edges_v2)
        self.assertEqual(svc.cache_size, 1)
        with self.assertRaises(StaleEditionError):
            svc.expand_terms(["SAE100R12"], required_mpa=28.0, expected_config_hash="h1")
        tree2 = svc.expand_terms(["SAE100R12"], required_mpa=28.0, expected_config_hash="h2")
        self.assertEqual(tree2.branches[0].terminal_node, "EN856_4SH")

    def test_rewrite_from_lexer_integration(self) -> None:
        edges = [
            {"src": "JIC_3/4-16", "dst": "M22x1.5", "relation": "METRIC_ADAPTER", "weight": 0.9, "src_mpa": 41.5, "dst_mpa": 41.5},
        ]
        lexer = HoseFittingLexerService()
        lex = lexer.tokenize("ＪＩＣ　３／４－１６ 4SP-08")
        svc = CrimpSyngraphService(edges, edition_id="v1", config_hash="h1")
        tree = svc.rewrite_from_lexer(lex, required_mpa=41.5)
        self.assertTrue(any(br.terminal_node == "M22x1.5" for br in tree.branches))

    def test_beam_width_bounds_output_branches(self) -> None:
        edges = [
            {"src": "ROOT", "dst": f"N{i}", "relation": "SYN", "weight": 0.9 - i * 0.01, "src_mpa": 20.0, "dst_mpa": 25.0}
            for i in range(8)
        ]
        svc = CrimpSyngraphService(edges, edition_id="v1", config_hash="h1", beam_width=3, max_depth=1)
        tree = svc.expand_terms(["ROOT"], required_mpa=20.0)
        self.assertEqual(len(tree.branches), 3)

    def test_rejects_invalid_beam_params(self) -> None:
        with self.assertRaises(ValueError):
            svc = CrimpSyngraphService([], edition_id="v1", config_hash="h1", beam_width=0)
            svc.expand_terms(["EN856_4SH"], required_mpa=40.0)


if __name__ == "__main__":
    unittest.main()
