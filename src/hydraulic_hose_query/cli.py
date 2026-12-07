"""Command-line interface and orchestrator pipeline for hydraulic hose query rewriting."""

from __future__ import annotations

import argparse
import json
import os
import tempfile
from pathlib import Path
from typing import Any, Sequence

from hydraulic_hose_query.burst_safety_gate import BurstSafetyGateService
from hydraulic_hose_query.core import HoseWalDatabase, RevisionConflictError
from hydraulic_hose_query.coupling_match_scorer import CouplingMatchScorerService
from hydraulic_hose_query.crimp_syngraph import CrimpSyngraphService
from hydraulic_hose_query.hose_dict_deploy import HoseDictDeployService
from hydraulic_hose_query.hose_fitting_lexer import HoseFittingLexerService
from hydraulic_hose_query.hose_trace_journal import HoseTraceJournalService
from hydraulic_hose_query.pressure_class_norm import PressureClassNormService


def default_project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def load_json_file(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


class HoseQueryOrchestrator:
    """Wires M1..M7 into an end-to-end query rewrite and dictionary deployment runtime."""

    def __init__(
        self,
        db_path: str | Path | None = None,
        config_dir: str | Path | None = None,
        sample_dir: str | Path | None = None,
        extra_synonym_edges: list[dict[str, Any]] | None = None,
    ) -> None:
        root = default_project_root()
        self.config_dir = Path(config_dir or os.environ.get("HOSE_CONFIG_DIR") or (root / "configs"))
        self.sample_dir = Path(sample_dir or os.environ.get("HOSE_SAMPLE_DIR") or (root / "sample_data"))

        defaults = load_json_file(self.config_dir / "hose_query_defaults.json")
        policies = load_json_file(self.config_dir / "hose_safety_policies.json")
        catalog_doc = load_json_file(self.sample_dir / "hose_fitting_catalog.json")

        resolved_db = db_path or os.environ.get("HOSE_DB_PATH")
        if not resolved_db:
            resolved_db = str(Path(tempfile.gettempdir()) / "hydraulic_hose_query_cli.db")
        self.db = HoseWalDatabase(resolved_db)

        seed_edges = list(catalog_doc.get("synonym_edges", []))
        if extra_synonym_edges:
            seed_edges.extend(extra_synonym_edges)

        seed_payload = {
            "edition_id": str(defaults.get("default_edition_id", "v2026.12.01-base")),
            "synonym_edges": seed_edges,
            "mining_zone_windows": list(policies.get("mining_zone_windows", [])),
            "catalog_items": list(catalog_doc.get("catalog_items", [])),
            "policies": policies,
        }

        self.deploy_service = HoseDictDeployService(db=self.db)
        state = self.deploy_service.seed_if_empty(
            edition_id=seed_payload["edition_id"],
            raw_payload=seed_payload,
        )
        active_payload = self.deploy_service.get_active_payload()
        self._catalog_items: list[dict[str, Any]] = list(active_payload.get("catalog_items", []))

        self.lexer = HoseFittingLexerService()
        self.pressure = PressureClassNormService()
        beam_cfg = defaults.get("beam_search", {})
        self.crimp_graph = CrimpSyngraphService(
            synonym_edges=list(active_payload.get("synonym_edges", [])),
            edition_id=state.active_edition_id,
            config_hash=state.config_hash,
            pressure_service=self.pressure,
            beam_width=int(beam_cfg.get("beam_width", 6)),
            max_depth=int(beam_cfg.get("max_depth", 3)),
        )
        self.safety_gate = BurstSafetyGateService(
            raw_windows=list(active_payload.get("mining_zone_windows", [])),
            edition_id=state.active_edition_id,
            config_hash=state.config_hash,
            mandatory_burst_ratio=float(policies.get("mandatory_burst_ratio", 4.0)),
            min_coal_mine_impulse_cycles=int(policies.get("min_coal_mine_impulse_cycles", 200000)),
            pressure_service=self.pressure,
        )
        score_cfg = defaults.get("scoring", {})
        self.scorer = CouplingMatchScorerService(
            temperature=float(score_cfg.get("temperature", 1.0)),
            ood_energy_threshold=float(score_cfg.get("ood_energy_threshold", -1.8)),
            probability_sum_tolerance=str(score_cfg.get("probability_sum_tolerance", "1e-9")),
        )
        self.journal = HoseTraceJournalService(
            db=self.db,
            edition_id=state.active_edition_id,
            config_hash=state.config_hash,
        )
        self.deploy_service.attach_subscribers(
            crimp_service=self.crimp_graph,
            gate_service=self.safety_gate,
            journal_service=self.journal,
        )
        self.deploy_service.register_hook("catalog_cache", self._refresh_catalog)

    def _refresh_catalog(self, _edition_id: str, _config_hash: str, payload: dict[str, Any]) -> None:
        self._catalog_items = list(payload.get("catalog_items", []))

    def _suspension_probe(self, zone_id: str, timestamp_utc: str | None):
        return lambda series: self.safety_gate.is_suspended(
            zone_id=zone_id,
            candidate_series=series,
            timestamp_utc=timestamp_utc,
        )

    def _query_utc_str(self, timestamp_utc: str | None) -> str:
        from hydraulic_hose_query.burst_safety_gate.burst_guard import parse_utc_timestamp

        if timestamp_utc is None:
            from datetime import datetime, timezone

            return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        return parse_utc_timestamp(timestamp_utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def process_query(
        self,
        raw_query: str,
        zone_id: str = "mine-shanxi-01",
        query_id: str = "Q-ADHOC",
        timestamp_utc: str | None = "2026-12-05T12:00:00Z",
        override_logits: Sequence[float] | None = None,
    ) -> dict[str, Any]:
        lex = self.lexer.tokenize(raw_query)
        primary_series = lex.detected_series[0] if lex.detected_series else None
        p_val: float | None = None
        p_unit: str | None = None
        for tok in lex.tokens:
            if tok.kind == "PRESSURE":
                p_val = float(tok.metadata["value"])
                p_unit = str(tok.metadata["unit"])
                break

        norm = self.pressure.normalize(
            series=primary_series,
            dash=lex.detected_dash,
            pressure_value=p_val,
            pressure_unit=p_unit,
        )
        req_mpa = norm.envelope.working_mpa if norm.envelope else 0.0
        if norm.series_spec is not None:
            req_mpa = max(req_mpa, norm.series_spec.working_mpa)

        probe = self._suspension_probe(zone_id, timestamp_utc)
        tree = self.crimp_graph.rewrite_from_lexer(
            lex, required_mpa=req_mpa, suspension_probe=probe
        )
        candidate_series = primary_series or (
            tree.branches[0].terminal_node if tree.branches else "UNKNOWN"
        )
        gate = self.safety_gate.evaluate_candidate(
            zone_id=zone_id,
            candidate_series=candidate_series,
            dash=norm.dash or "12",
            required_working_mpa=req_mpa,
            timestamp_utc=timestamp_utc,
            enforce_mine_impulse=True,
        )
        score = self.scorer.score_pipeline_candidates(
            lexer_result=lex,
            rewrite_result=tree,
            catalog_items=self._catalog_items,
            override_logits=override_logits,
        )
        substitutes = self.scorer.recommend_substitutes(
            lexer_result=lex,
            rewrite_result=tree,
            catalog_items=self._catalog_items,
            required_mpa=req_mpa,
            zone_id=zone_id,
            query_utc=self._query_utc_str(timestamp_utc),
            is_suspended=probe,
            edition_id=self.journal.active_edition_id,
            config_hash=self.journal.active_config_hash,
            override_logits=override_logits,
        )
        audit = self.journal.record_execution(
            query_id=query_id,
            zone_id=zone_id,
            lexer_result=lex,
            pressure_result=norm,
            rewrite_tree=tree,
            gate_decision=gate,
            score_result=score,
            substitute_result=substitutes,
        )
        return audit.to_dict()

    def deploy_dictionary(
        self,
        edition_id: str,
        operator: str = "cli-operator",
        expected_revision: int | None = None,
        extra_edges: list[dict[str, Any]] | None = None,
        extra_windows: list[dict[str, Any]] | None = None,
        reason: str = "dictionary edition publish",
    ) -> dict[str, Any]:
        state = self.deploy_service.current_state()
        rev = state.revision if expected_revision is None else expected_revision
        payload = self.deploy_service.get_active_payload()
        if extra_edges:
            payload["synonym_edges"] = list(payload["synonym_edges"]) + list(extra_edges)
        if extra_windows:
            payload["mining_zone_windows"] = list(payload["mining_zone_windows"]) + list(extra_windows)
        broadcast = self.deploy_service.deploy_edition(
            edition_id=edition_id,
            raw_payload=payload,
            expected_revision=rev,
            operator=operator,
            reason=reason,
        )
        return broadcast.to_dict()

    def rollback_dictionary(
        self,
        target_edition_id: str,
        operator: str = "cli-operator",
        expected_revision: int | None = None,
        reason: str = "dictionary rollback",
    ) -> dict[str, Any]:
        state = self.deploy_service.current_state()
        rev = state.revision if expected_revision is None else expected_revision
        broadcast = self.deploy_service.rollback_to_edition(
            target_edition_id=target_edition_id,
            expected_revision=rev,
            operator=operator,
            reason=reason,
        )
        return broadcast.to_dict()


def run_demo_scenario(db_path: str | Path | None = None) -> dict[str, Any]:
    orch = HoseQueryOrchestrator(db_path=db_path)
    queries = load_json_file(orch.sample_dir / "mining_queries.json")
    results = [
        orch.process_query(
            raw_query=item["raw_query"],
            zone_id=item["zone_id"],
            query_id=item["query_id"],
            timestamp_utc=item["timestamp_utc"],
        )
        for item in queries
    ]
    deploy_out = orch.deploy_dictionary(
        edition_id="v2026.12.02-mine-update",
        operator="demo-lead",
        extra_edges=[
            {
                "src": "M30x2",
                "dst": "JIC_1-1/16-12",
                "relation": "METRIC_TO_JIC",
                "weight": 0.91,
                "src_mpa": 42.0,
                "dst_mpa": 42.0,
            }
        ],
    )
    summary = orch.journal.get_summary().to_dict()
    return {
        "mode": "demo",
        "active_state": orch.deploy_service.current_state().to_dict(),
        "edition_broadcast": deploy_out,
        "processed_queries": len(results),
        "decisions": [
            {
                "query_id": r["query_id"],
                "final_decision": r["final_decision"],
                "edition_id": r["edition_id"],
                "config_hash": r["config_hash"],
            }
            for r in results
        ],
        "post_deploy_summary": summary,
    }


def run_degraded_scenario(db_path: str | Path | None = None) -> dict[str, Any]:
    root = default_project_root()
    sample_dir = Path(os.environ.get("HOSE_SAMPLE_DIR") or (root / "sample_data"))
    dirty = load_json_file(sample_dir / "dirty_hose_edges.json")
    orch = HoseQueryOrchestrator(
        db_path=db_path,
        extra_synonym_edges=list(dirty["cyclic_edges"]) + list(dirty["downrate_edges"]),
    )
    cycle_count = len(orch.crimp_graph.expand_terms(["SAE100R2AT"], 27.5).broken_cycles)
    downrate_audit = orch.process_query(
        raw_query="采煤机 4SH-12 42MPa",
        zone_id="mine-shanxi-01",
        query_id="DEG-DOWNRATE-01",
        timestamp_utc="2026-12-05T12:00:00Z",
    )
    boundary_results = []
    for item in dirty["boundary_queries"]:
        boundary_results.append(
            orch.process_query(
                raw_query=item["raw_query"],
                zone_id=item["zone_id"],
                query_id=item["query_id"],
                timestamp_utc=item["timestamp_utc"],
                override_logits=item.get("logits"),
            )
        )
    conflict_caught = False
    try:
        orch.deploy_dictionary(edition_id="v-stale", expected_revision=999)
    except RevisionConflictError:
        conflict_caught = True

    return {
        "mode": "degraded",
        "broken_scc_cycles": cycle_count,
        "downrate_blocked_count": len(downrate_audit["blocked_downrates"]),
        "downrate_vouchers": downrate_audit["blocked_downrates"],
        "optimistic_lock_conflict_caught": conflict_caught,
        "boundary_checks": [
            {
                "query_id": rec["query_id"],
                "final_decision": rec["final_decision"],
                "decimal_sum_ok": rec["score_result"]["decimal_sum_ok"],
            }
            for rec in boundary_results
        ],
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="hydraulic_hose_query.cli")
    parser.add_argument("--db-path", default=None, help="SQLite WAL database path")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("demo", help="Run normal mining hydraulic query rewrite and dictionary update demo")
    sub.add_parser("degraded", help="Run degraded edge cases (cycles, downrates, boundary windows, +/-500 logits)")

    rw = sub.add_parser("rewrite", help="Rewrite a single raw hydraulic query")
    rw.add_argument("--query", required=True, help="Raw mixed imperial/metric query string")
    rw.add_argument("--zone", default="mine-shanxi-01", help="Mining zone identifier")
    rw.add_argument("--timestamp-utc", default="2026-12-05T12:00:00Z", help="UTC timestamp")

    sub_parser = sub.add_parser(
        "substitutes",
        help="List gate-approved emergency-repair substitutes for a raw query",
    )
    sub_parser.add_argument("--query", required=True, help="Raw mixed imperial/metric query string")
    sub_parser.add_argument("--zone", default="mine-shanxi-01", help="Mining zone identifier")
    sub_parser.add_argument(
        "--timestamp-utc", default="2026-12-05T12:00:00Z", help="UTC timestamp"
    )

    dp = sub.add_parser("deploy-dict", help="Publish a new dictionary edition with optimistic locking")
    dp.add_argument("--edition", required=True, help="New dictionary edition ID")
    dp.add_argument("--operator", default="cli-operator", help="Operator identity")
    dp.add_argument("--expected-revision", type=int, default=None, help="Expected WAL revision")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "demo":
        with tempfile.TemporaryDirectory() as tmpdir:
            db = args.db_path or str(Path(tmpdir) / "demo.db")
            print(json.dumps(run_demo_scenario(db_path=db), ensure_ascii=False, indent=2))
        return 0
    if args.command == "degraded":
        with tempfile.TemporaryDirectory() as tmpdir:
            db = args.db_path or str(Path(tmpdir) / "degraded.db")
            print(json.dumps(run_degraded_scenario(db_path=db), ensure_ascii=False, indent=2))
        return 0
    if args.command == "rewrite":
        orch = HoseQueryOrchestrator(db_path=args.db_path)
        result = orch.process_query(
            raw_query=args.query,
            zone_id=args.zone,
            timestamp_utc=args.timestamp_utc,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    if args.command == "substitutes":
        orch = HoseQueryOrchestrator(db_path=args.db_path)
        result = orch.process_query(
            raw_query=args.query,
            zone_id=args.zone,
            timestamp_utc=args.timestamp_utc,
        )
        print(json.dumps(result["substitute_result"], ensure_ascii=False, indent=2))
        return 0
    if args.command == "deploy-dict":
        orch = HoseQueryOrchestrator(db_path=args.db_path)
        result = orch.deploy_dictionary(
            edition_id=args.edition,
            operator=args.operator,
            expected_revision=args.expected_revision,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
