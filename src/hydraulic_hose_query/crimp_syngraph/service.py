"""Public service for crimp synonym graph compilation, rewrite trees, and cache invalidation."""

from __future__ import annotations

from typing import Any, Callable

from hydraulic_hose_query.hose_fitting_lexer.contracts import LexerSpanResult
from hydraulic_hose_query.pressure_class_norm.service import PressureClassNormService

from .contracts import RewriteTreeResult, SynonymEdge
from .crimp_graph import CompiledSynonymDag, compile_cycle_free_dag, constrained_beam_rewrite


class StaleEditionError(RuntimeError):
    """Raised when a rewrite request encounters an invalidated or mismatched dictionary config_hash."""


class CrimpSyngraphService:
    """Maintains a versioned cycle-free synonym DAG and executes pressure-guarded query rewrites."""

    def __init__(
        self,
        synonym_edges: list[dict[str, Any]] | list[SynonymEdge],
        edition_id: str,
        config_hash: str,
        pressure_service: PressureClassNormService | None = None,
        beam_width: int = 6,
        max_depth: int = 3,
    ) -> None:
        self._pressure_service = pressure_service or PressureClassNormService()
        self._beam_width = beam_width
        self._max_depth = max_depth
        self._compiled_cache: dict[str, CompiledSynonymDag] = {}
        self._active_edition_id = edition_id
        self._active_config_hash = config_hash
        self._compile_and_cache(synonym_edges, edition_id, config_hash)

    @property
    def active_edition_id(self) -> str:
        return self._active_edition_id

    @property
    def active_config_hash(self) -> str:
        return self._active_config_hash

    @property
    def cache_size(self) -> int:
        return len(self._compiled_cache)

    def invalidate_edition(
        self,
        edition_id: str,
        config_hash: str,
        synonym_edges: list[dict[str, Any]] | list[SynonymEdge] | None = None,
    ) -> None:
        """Clear stale compiled graph cache and compile the newly activated dictionary edition."""
        self._compiled_cache.clear()
        self._active_edition_id = edition_id
        self._active_config_hash = config_hash
        if synonym_edges is not None:
            self._compile_and_cache(synonym_edges, edition_id, config_hash)

    def _coerce_edges(self, raw_edges: list[dict[str, Any]] | list[SynonymEdge]) -> list[SynonymEdge]:
        edges: list[SynonymEdge] = []
        for item in raw_edges:
            if isinstance(item, SynonymEdge):
                edges.append(item)
            else:
                src = str(item["src"])
                dst = str(item["dst"])
                src_mpa = float(item.get("src_mpa") or self._pressure_service.resolve_series_mpa(src) or 0.0)
                dst_mpa = float(item.get("dst_mpa") or self._pressure_service.resolve_series_mpa(dst) or 0.0)
                edges.append(
                    SynonymEdge(
                        src=src,
                        dst=dst,
                        relation=str(item.get("relation", "SYNONYM")),
                        weight=float(item.get("weight", 0.9)),
                        src_mpa=src_mpa,
                        dst_mpa=dst_mpa,
                    )
                )
        return edges

    def _compile_and_cache(
        self,
        raw_edges: list[dict[str, Any]] | list[SynonymEdge],
        edition_id: str,
        config_hash: str,
    ) -> CompiledSynonymDag:
        edges = self._coerce_edges(raw_edges)
        dag = compile_cycle_free_dag(edges, edition_id=edition_id, config_hash=config_hash)
        self._compiled_cache[config_hash] = dag
        return dag

    def rewrite_from_lexer(
        self,
        lexer_result: LexerSpanResult,
        required_mpa: float = 0.0,
        expected_config_hash: str | None = None,
        suspension_probe: Callable[[str], bool] | None = None,
    ) -> RewriteTreeResult:
        root_terms = list(lexer_result.detected_series) + list(lexer_result.detected_threads)
        return self.expand_terms(
            root_terms=root_terms,
            required_mpa=required_mpa,
            expected_config_hash=expected_config_hash,
            suspension_probe=suspension_probe,
        )

    def expand_terms(
        self,
        root_terms: list[str] | tuple[str, ...],
        required_mpa: float = 0.0,
        expected_config_hash: str | None = None,
        suspension_probe: Callable[[str], bool] | None = None,
    ) -> RewriteTreeResult:
        if expected_config_hash is not None and expected_config_hash != self._active_config_hash:
            raise StaleEditionError(
                f"Expected config_hash {expected_config_hash} does not match active {self._active_config_hash}"
            )
        dag = self._compiled_cache.get(self._active_config_hash)
        if dag is None:
            raise StaleEditionError(
                f"No compiled synonym DAG cached for active config_hash {self._active_config_hash}"
            )
        inferred_mpa = required_mpa
        if inferred_mpa <= 0.0:
            for term in root_terms:
                term_mpa = self._pressure_service.resolve_series_mpa(term)
                if term_mpa is not None:
                    inferred_mpa = max(inferred_mpa, term_mpa)

        branches, blocked = constrained_beam_rewrite(
            dag=dag,
            root_terms=list(root_terms),
            required_mpa=inferred_mpa,
            beam_width=self._beam_width,
            max_depth=self._max_depth,
            suspension_probe=suspension_probe,
        )
        suspended_terminals = tuple(b.terminal_node for b in branches if b.suspended)
        return RewriteTreeResult(
            edition_id=dag.edition_id,
            config_hash=dag.config_hash,
            root_terms=tuple(root_terms),
            required_mpa=inferred_mpa,
            branches=branches,
            blocked_downrates=blocked,
            broken_cycles=dag.broken_cycles,
            metadata={
                "beam_width": self._beam_width,
                "max_depth": self._max_depth,
                "suspended_terminals": list(dict.fromkeys(suspended_terminals)),
            },
        )
