"""Public service for optimistic-lock SQLite WAL dictionary deploy, rollback, and invalidation."""

from __future__ import annotations

from typing import Any, Callable

from hydraulic_hose_query.burst_safety_gate.service import BurstSafetyGateService
from hydraulic_hose_query.core import HoseWalDatabase
from hydraulic_hose_query.crimp_syngraph.service import CrimpSyngraphService
from hydraulic_hose_query.hose_trace_journal.service import HoseTraceJournalService

from .contracts import EditionBroadcast, EditionStateSnapshot
from .edition_registry import (
    build_state_snapshot,
    fanout_invalidation,
    validate_edition_payload,
)


class HoseDictDeployService:
    """Manages dictionary edition lifecycle with BEGIN IMMEDIATE CAS and cache invalidation."""

    def __init__(
        self,
        db: HoseWalDatabase,
        crimp_service: CrimpSyngraphService | None = None,
        gate_service: BurstSafetyGateService | None = None,
        journal_service: HoseTraceJournalService | None = None,
    ) -> None:
        self._db = db
        self._crimp_service = crimp_service
        self._gate_service = gate_service
        self._journal_service = journal_service
        self._extra_hooks: list[tuple[str, Callable[[str, str, dict[str, Any]], None]]] = []

    def attach_subscribers(
        self,
        crimp_service: CrimpSyngraphService | None = None,
        gate_service: BurstSafetyGateService | None = None,
        journal_service: HoseTraceJournalService | None = None,
    ) -> None:
        if crimp_service is not None:
            self._crimp_service = crimp_service
        if gate_service is not None:
            self._gate_service = gate_service
        if journal_service is not None:
            self._journal_service = journal_service

    def register_hook(
        self,
        name: str,
        callback: Callable[[str, str, dict[str, Any]], None],
    ) -> None:
        self._extra_hooks.append((name, callback))

    def current_state(self) -> EditionStateSnapshot:
        row = self._db.fetch_active_state()
        if row is None:
            raise RuntimeError("No active dictionary edition seeded in database")
        return build_state_snapshot(row)

    def get_active_payload(self) -> dict[str, Any]:
        state = self.current_state()
        record = self._db.fetch_edition(state.active_edition_id)
        if record is None:
            raise RuntimeError(f"Missing payload for active edition {state.active_edition_id}")
        return dict(record["payload"])

    def seed_if_empty(
        self,
        edition_id: str,
        raw_payload: dict[str, Any],
        operator: str = "system-seed",
    ) -> EditionStateSnapshot:
        validated = validate_edition_payload(raw_payload, edition_id=edition_id)
        row = self._db.seed_initial_edition(
            edition_id=edition_id,
            payload=validated.to_canonical_dict(),
            operator=operator,
        )
        return build_state_snapshot(row)

    def deploy_edition(
        self,
        edition_id: str,
        raw_payload: dict[str, Any],
        expected_revision: int,
        operator: str = "release-bot",
        reason: str = "dictionary edition publish",
    ) -> EditionBroadcast:
        validated = validate_edition_payload(raw_payload, edition_id=edition_id)
        canonical = validated.to_canonical_dict()
        updated = self._db.commit_edition_cas(
            expected_revision=expected_revision,
            edition_id=edition_id,
            payload=canonical,
            operator=operator,
            action="DEPLOY",
            reason=reason,
        )
        config_hash = str(updated["config_hash"])
        notified = fanout_invalidation(
            edition_id=edition_id,
            config_hash=config_hash,
            payload=canonical,
            crimp_service=self._crimp_service,
            gate_service=self._gate_service,
            journal_service=self._journal_service,
            extra_hooks=self._extra_hooks,
        )
        return EditionBroadcast(
            action="DEPLOY",
            edition_id=edition_id,
            from_revision=expected_revision,
            to_revision=int(updated["revision"]),
            config_hash=config_hash,
            notified_modules=notified,
            operator=operator,
            reason=reason,
        )

    def rollback_to_edition(
        self,
        target_edition_id: str,
        expected_revision: int,
        operator: str = "oncall-eng",
        reason: str = "dictionary edition rollback",
    ) -> EditionBroadcast:
        target = self._db.fetch_edition(target_edition_id)
        if target is None:
            raise KeyError(f"Unknown target edition for rollback: {target_edition_id}")
        canonical = dict(target["payload"])
        updated = self._db.commit_edition_cas(
            expected_revision=expected_revision,
            edition_id=target_edition_id,
            payload=canonical,
            operator=operator,
            action="ROLLBACK",
            reason=reason,
        )
        config_hash = str(updated["config_hash"])
        notified = fanout_invalidation(
            edition_id=target_edition_id,
            config_hash=config_hash,
            payload=canonical,
            crimp_service=self._crimp_service,
            gate_service=self._gate_service,
            journal_service=self._journal_service,
            extra_hooks=self._extra_hooks,
        )
        return EditionBroadcast(
            action="ROLLBACK",
            edition_id=target_edition_id,
            from_revision=expected_revision,
            to_revision=int(updated["revision"]),
            config_hash=config_hash,
            notified_modules=notified,
            operator=operator,
            reason=reason,
        )

    def deploy_history(self, limit: int = 20) -> list[dict[str, Any]]:
        return self._db.fetch_deploy_history(limit=limit)
