"""Edition payload validation, SQLite WAL CAS transitions, and module invalidation fan-out."""

from __future__ import annotations

from typing import Any, Callable

from hydraulic_hose_query.burst_safety_gate.service import BurstSafetyGateService
from hydraulic_hose_query.core import HoseWalDatabase, compute_canonical_hash
from hydraulic_hose_query.crimp_syngraph.service import CrimpSyngraphService
from hydraulic_hose_query.hose_trace_journal.service import HoseTraceJournalService

from .contracts import DictionaryEditionPayload, EditionBroadcast, EditionStateSnapshot


def validate_edition_payload(raw_payload: dict[str, Any], edition_id: str) -> DictionaryEditionPayload:
    """Validate required dictionary structure and normalize into canonical immutable bundle."""
    edges = raw_payload.get("synonym_edges")
    windows = raw_payload.get("mining_zone_windows")
    catalog = raw_payload.get("catalog_items")
    if not isinstance(edges, list):
        raise ValueError("Dictionary payload must contain a list of synonym_edges")
    if not isinstance(windows, list):
        raise ValueError("Dictionary payload must contain a list of mining_zone_windows")
    if not isinstance(catalog, list):
        raise ValueError("Dictionary payload must contain a list of catalog_items")
    policies = raw_payload.get("policies", {})
    if not isinstance(policies, dict):
        raise ValueError("Dictionary policies must be a JSON object")

    return DictionaryEditionPayload(
        edition_id=edition_id,
        synonym_edges=tuple(dict(item) for item in edges),
        mining_zone_windows=tuple(dict(item) for item in windows),
        catalog_items=tuple(dict(item) for item in catalog),
        policies=dict(policies),
    )


def fanout_invalidation(
    edition_id: str,
    config_hash: str,
    payload: dict[str, Any],
    crimp_service: CrimpSyngraphService | None,
    gate_service: BurstSafetyGateService | None,
    journal_service: HoseTraceJournalService | None,
    extra_hooks: list[tuple[str, Callable[[str, str, dict[str, Any]], None]]],
) -> tuple[str, ...]:
    """Propagate config_hash invalidation across crimp_syngraph, burst_safety_gate, and journal."""
    notified: list[str] = []
    if crimp_service is not None:
        crimp_service.invalidate_edition(
            edition_id=edition_id,
            config_hash=config_hash,
            synonym_edges=list(payload.get("synonym_edges", [])),
        )
        notified.append("crimp_syngraph")
    if gate_service is not None:
        gate_service.invalidate_edition(
            edition_id=edition_id,
            config_hash=config_hash,
            raw_windows=list(payload.get("mining_zone_windows", [])),
        )
        notified.append("burst_safety_gate")
    if journal_service is not None:
        journal_service.invalidate_edition(edition_id, config_hash)
        notified.append("hose_trace_journal")
    for hook_name, hook_fn in extra_hooks:
        hook_fn(edition_id, config_hash, payload)
        notified.append(hook_name)
    return tuple(notified)


def build_state_snapshot(row: dict[str, Any]) -> EditionStateSnapshot:
    return EditionStateSnapshot(
        revision=int(row["revision"]),
        active_edition_id=str(row["active_edition_id"]),
        config_hash=str(row["config_hash"]),
        updated_at=str(row.get("updated_at", "")),
    )


def preview_config_hash(raw_payload: dict[str, Any], edition_id: str) -> str:
    validated = validate_edition_payload(raw_payload, edition_id=edition_id)
    return compute_canonical_hash(validated.to_canonical_dict())
