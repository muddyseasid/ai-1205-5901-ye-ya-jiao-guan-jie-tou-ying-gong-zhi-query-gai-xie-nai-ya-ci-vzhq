"""Tarjan SCC condensation and pressure-guarded constrained beam search over synonym edges."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from .contracts import (
    CrimpCycleAudit,
    DownrateBlockReceipt,
    RewriteBranch,
    SynonymEdge,
)


@dataclass(frozen=True)
class CompiledSynonymDag:
    """Cycle-free adjacency graph produced after Tarjan SCC condensation."""

    edition_id: str
    config_hash: str
    adjacency: dict[str, tuple[SynonymEdge, ...]]
    broken_cycles: tuple[CrimpCycleAudit, ...]
    node_to_rep: dict[str, str]


def tarjan_scc(nodes: list[str], adjacency: dict[str, list[SynonymEdge]]) -> list[list[str]]:
    """Compute strongly connected components using iterative-safe Tarjan DFS."""
    index_counter = 0
    indices: dict[str, int] = {}
    lowlink: dict[str, int] = {}
    stack: list[str] = []
    on_stack: set[str] = set()
    components: list[list[str]] = []

    def strongconnect(node: str) -> None:
        nonlocal index_counter
        indices[node] = index_counter
        lowlink[node] = index_counter
        index_counter += 1
        stack.append(node)
        on_stack.add(node)

        for edge in adjacency.get(node, []):
            nxt = edge.dst
            if nxt not in indices:
                strongconnect(nxt)
                lowlink[node] = min(lowlink[node], lowlink[nxt])
            elif nxt in on_stack:
                lowlink[node] = min(lowlink[node], indices[nxt])

        if lowlink[node] == indices[node]:
            scc: list[str] = []
            while True:
                member = stack.pop()
                on_stack.remove(member)
                scc.append(member)
                if member == node:
                    break
            components.append(sorted(scc))

    for node in sorted(nodes):
        if node not in indices:
            strongconnect(node)
    return components


def compile_cycle_free_dag(
    edges: list[SynonymEdge],
    edition_id: str,
    config_hash: str,
) -> CompiledSynonymDag:
    """Break synonym cycles via Tarjan SCC while preserving pressure monotonicity."""
    node_set: set[str] = set()
    raw_adj: dict[str, list[SynonymEdge]] = {}
    for edge in edges:
        node_set.add(edge.src)
        node_set.add(edge.dst)
        raw_adj.setdefault(edge.src, []).append(edge)

    sccs = tarjan_scc(sorted(node_set), raw_adj)
    node_to_rep: dict[str, str] = {}
    broken_cycles: list[CrimpCycleAudit] = []

    for scc in sccs:
        rep = sorted(scc, key=lambda name: (0 if name.startswith("EN85") else 1, name))[0]
        for member in scc:
            node_to_rep[member] = rep

        scc_set = set(scc)
        self_loops = [
            (e.src, e.dst)
            for src in scc
            for e in raw_adj.get(src, [])
            if e.dst in scc_set and (len(scc) > 1 or e.src == e.dst)
        ]
        if len(scc) > 1 or self_loops:
            broken_cycles.append(
                CrimpCycleAudit(
                    scc_nodes=tuple(scc),
                    representative=rep,
                    broken_edges=tuple(sorted(set(self_loops))),
                )
            )

    dag_adj_mut: dict[str, list[SynonymEdge]] = {}
    seen_pairs: set[tuple[str, str, str]] = set()
    for edge in edges:
        # Preserve peer links inside an SCC only as non-cyclic forward aliases from non-rep to rep,
        # and eliminate rep-originated back-edges inside the same SCC.
        src_rep = node_to_rep[edge.src]
        dst_rep = node_to_rep[edge.dst]
        if src_rep == dst_rep:
            if edge.src != dst_rep and edge.dst == dst_rep:
                key = (edge.src, dst_rep, edge.relation)
                if key not in seen_pairs:
                    seen_pairs.add(key)
                    dag_adj_mut.setdefault(edge.src, []).append(edge)
            continue
        key = (edge.src, edge.dst, edge.relation)
        if key not in seen_pairs:
            seen_pairs.add(key)
            dag_adj_mut.setdefault(edge.src, []).append(edge)

    frozen_adj: dict[str, tuple[SynonymEdge, ...]] = {}
    for src, out_edges in dag_adj_mut.items():
        out_edges.sort(key=lambda e: (-e.weight, e.dst, e.relation))
        frozen_adj[src] = tuple(out_edges)

    return CompiledSynonymDag(
        edition_id=edition_id,
        config_hash=config_hash,
        adjacency=frozen_adj,
        broken_cycles=tuple(broken_cycles),
        node_to_rep=node_to_rep,
    )


def constrained_beam_rewrite(
    dag: CompiledSynonymDag,
    root_terms: list[str],
    required_mpa: float,
    beam_width: int = 6,
    max_depth: int = 3,
    suspension_probe: Callable[[str], bool] | None = None,
) -> tuple[tuple[RewriteBranch, ...], tuple[DownrateBlockReceipt, ...]]:
    """Expand root terms using bounded beam search while blocking high-to-low downrates.

    ``suspension_probe`` marks a branch's terminal node as ``suspended`` when the
    zone rule set disallows it.  Such branches are *kept* (never pruned) so that
    downstream clues reachable only through the suspended branch are not lost;
    eligibility filtering happens later, after the full tree is available.
    """
    if beam_width <= 0 or max_depth <= 0:
        raise ValueError("beam_width and max_depth must be positive")

    blocked: list[DownrateBlockReceipt] = []
    blocked_keys: set[tuple[str, str]] = set()
    finished: list[RewriteBranch] = []

    frontier: list[tuple[tuple[str, ...], float, float, tuple[str, ...]]] = []
    for root in root_terms:
        if root:
            frontier.append(((root,), 1.0, required_mpa, ()))

    for _depth in range(max_depth):
        if not frontier:
            break
        next_frontier: list[tuple[tuple[str, ...], float, float, tuple[str, ...]]] = []
        for path, score, cur_mpa, rels in frontier:
            head = path[-1]
            candidates = list(dag.adjacency.get(head, ()))
            rep = dag.node_to_rep.get(head)
            if rep and rep != head:
                candidates.extend(dag.adjacency.get(rep, ()))

            for edge in candidates:
                if edge.dst in path:
                    continue
                floor_mpa = max(required_mpa, edge.src_mpa, cur_mpa)
                if edge.dst_mpa + 1e-6 < edge.src_mpa or edge.dst_mpa + 1e-6 < required_mpa:
                    pair = (edge.src, edge.dst)
                    if pair not in blocked_keys:
                        blocked_keys.add(pair)
                        blocked.append(
                            DownrateBlockReceipt(
                                source_node=edge.src,
                                target_node=edge.dst,
                                source_mpa=edge.src_mpa,
                                target_mpa=edge.dst_mpa,
                                required_mpa=floor_mpa,
                                reason=(
                                    f"Blocked high-to-low pressure downrate: {edge.src}({edge.src_mpa}MPa) "
                                    f"-> {edge.dst}({edge.dst_mpa}MPa) below floor {floor_mpa}MPa"
                                ),
                                edition_id=dag.edition_id,
                                config_hash=dag.config_hash,
                            )
                        )
                    continue

                is_suspended = bool(suspension_probe and suspension_probe(edge.dst))
                new_score = score * edge.weight
                new_path = path + (edge.dst,)
                new_rels = rels + (edge.relation,)
                min_mpa = min(cur_mpa, edge.dst_mpa) if cur_mpa > 0 else edge.dst_mpa
                branch = RewriteBranch(
                    path=new_path,
                    terminal_node=edge.dst,
                    cumulative_score=new_score,
                    min_branch_mpa=min_mpa,
                    relations=new_rels,
                    suspended=is_suspended,
                )
                finished.append(branch)
                next_frontier.append((new_path, new_score, edge.dst_mpa, new_rels))

        next_frontier.sort(key=lambda item: (-item[1], item[0]))
        frontier = next_frontier[:beam_width]

    dedup_branches: dict[tuple[str, ...], RewriteBranch] = {}
    for br in finished:
        existing = dedup_branches.get(br.path)
        if existing is None or br.cumulative_score > existing.cumulative_score:
            dedup_branches[br.path] = br

    sorted_branches = sorted(
        dedup_branches.values(),
        key=lambda b: (-b.cumulative_score, len(b.path), b.path),
    )[:beam_width]
    return tuple(sorted_branches), tuple(blocked)
