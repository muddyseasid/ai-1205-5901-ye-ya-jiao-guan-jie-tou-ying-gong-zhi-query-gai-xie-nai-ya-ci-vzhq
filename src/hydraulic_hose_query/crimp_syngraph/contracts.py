"""Public contracts for crimp compatibility synonym graph and rewrite trees."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class SynonymEdge:
    """Directed hydraulic crimp/thread compatibility edge with pressure ratings."""

    src: str
    dst: str
    relation: str
    weight: float
    src_mpa: float
    dst_mpa: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "src": self.src,
            "dst": self.dst,
            "relation": self.relation,
            "weight": round(self.weight, 4),
            "src_mpa": round(self.src_mpa, 2),
            "dst_mpa": round(self.dst_mpa, 2),
        }


@dataclass(frozen=True)
class CrimpCycleAudit:
    """Audit record describing a strongly connected component broken by Tarjan SCC."""

    scc_nodes: tuple[str, ...]
    representative: str
    broken_edges: tuple[tuple[str, str], ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "scc_nodes": list(self.scc_nodes),
            "representative": self.representative,
            "broken_edges": [list(edge) for edge in self.broken_edges],
        }


@dataclass(frozen=True)
class DownrateBlockReceipt:
    """Safety interception voucher emitted when a rewrite step lowers pressure rating."""

    source_node: str
    target_node: str
    source_mpa: float
    target_mpa: float
    required_mpa: float
    reason: str
    edition_id: str
    config_hash: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "receipt_type": "DOWNRATE_INTERCEPTION",
            "source_node": self.source_node,
            "target_node": self.target_node,
            "source_mpa": round(self.source_mpa, 2),
            "target_mpa": round(self.target_mpa, 2),
            "required_mpa": round(self.required_mpa, 2),
            "reason": self.reason,
            "edition_id": self.edition_id,
            "config_hash": self.config_hash,
        }


@dataclass(frozen=True)
class RewriteBranch:
    """A single pressure-safe rewrite path in the constrained beam search tree."""

    path: tuple[str, ...]
    terminal_node: str
    cumulative_score: float
    min_branch_mpa: float
    relations: tuple[str, ...]
    suspended: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": list(self.path),
            "terminal_node": self.terminal_node,
            "cumulative_score": round(self.cumulative_score, 4),
            "min_branch_mpa": round(self.min_branch_mpa, 2),
            "relations": list(self.relations),
            "suspended": self.suspended,
        }


@dataclass(frozen=True)
class RewriteTreeResult:
    """Compiled rewrite tree output bound to the active dictionary edition and config_hash."""

    edition_id: str
    config_hash: str
    root_terms: tuple[str, ...]
    required_mpa: float
    branches: tuple[RewriteBranch, ...]
    blocked_downrates: tuple[DownrateBlockReceipt, ...]
    broken_cycles: tuple[CrimpCycleAudit, ...]
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "edition_id": self.edition_id,
            "config_hash": self.config_hash,
            "root_terms": list(self.root_terms),
            "required_mpa": round(self.required_mpa, 2),
            "branches": [branch.to_dict() for branch in self.branches],
            "blocked_downrates": [item.to_dict() for item in self.blocked_downrates],
            "broken_cycles": [cyc.to_dict() for cyc in self.broken_cycles],
            "metadata": dict(self.metadata),
        }
