"""Unit tests for M6 hose_dict_deploy."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from hydraulic_hose_query.burst_safety_gate import BurstSafetyGateService
from hydraulic_hose_query.core import HoseWalDatabase, RevisionConflictError
from hydraulic_hose_query.crimp_syngraph import CrimpSyngraphService
from hydraulic_hose_query.hose_dict_deploy import HoseDictDeployService
from hydraulic_hose_query.hose_trace_journal import HoseTraceJournalService


class TestHoseDictDeploy(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmp.name) / "deploy_test.db"
        self.db = HoseWalDatabase(self.db_path)
        self.base_payload = {
            "edition_id": "v1",
            "synonym_edges": [
                {"src": "SAE100R12", "dst": "EN856_4SP", "relation": "EQUIV", "weight": 0.95, "src_mpa": 28.0, "dst_mpa": 35.0}
            ],
            "mining_zone_windows": [],
            "catalog_items": [{"sku": "HS-4SP-12-M30", "series": "EN856_4SP"}],
            "policies": {"mandatory_burst_ratio": 4.0},
        }
        self.deploy = HoseDictDeployService(self.db)
        self.seed_state = self.deploy.seed_if_empty("v1", self.base_payload)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_sqlite_wal_optimistic_lock_conflict(self) -> None:
        """SQLite WAL BEGIN IMMEDIATE optimistic lock rejects stale revision updates."""
        conn = self.db.connect()
        try:
            mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
            self.assertEqual(str(mode).lower(), "wal")
        finally:
            conn.close()

        v2_payload = dict(self.base_payload)
        v2_payload["edition_id"] = "v2"
        self.deploy.deploy_edition("v2", v2_payload, expected_revision=1, operator="eng-a")

        v3_payload = dict(self.base_payload)
        v3_payload["edition_id"] = "v3"
        with self.assertRaises(RevisionConflictError):
            self.deploy.deploy_edition("v3", v3_payload, expected_revision=1, operator="eng-b")

        state = self.deploy.current_state()
        self.assertEqual(state.revision, 2)
        self.assertEqual(state.active_edition_id, "v2")

    def test_deploy_and_rollback_broadcasts_config_hash(self) -> None:
        """Deploy and rollback compute config_hash and broadcast invalidation to subscribers."""
        crimp = CrimpSyngraphService(
            self.base_payload["synonym_edges"],
            edition_id=self.seed_state.active_edition_id,
            config_hash=self.seed_state.config_hash,
        )
        gate = BurstSafetyGateService(
            self.base_payload["mining_zone_windows"],
            edition_id=self.seed_state.active_edition_id,
            config_hash=self.seed_state.config_hash,
        )
        journal = HoseTraceJournalService(
            self.db,
            edition_id=self.seed_state.active_edition_id,
            config_hash=self.seed_state.config_hash,
        )
        self.deploy.attach_subscribers(crimp_service=crimp, gate_service=gate, journal_service=journal)

        v2_payload = dict(self.base_payload)
        v2_payload["edition_id"] = "v2"
        v2_payload["synonym_edges"] = self.base_payload["synonym_edges"] + [
            {"src": "SAE100R13", "dst": "EN856_4SH", "relation": "EQUIV", "weight": 0.96, "src_mpa": 34.5, "dst_mpa": 42.0}
        ]
        b1 = self.deploy.deploy_edition("v2", v2_payload, expected_revision=1, operator="lead")
        self.assertEqual(set(b1.notified_modules), {"crimp_syngraph", "burst_safety_gate", "hose_trace_journal"})
        self.assertEqual(crimp.active_config_hash, b1.config_hash)
        self.assertEqual(gate.active_config_hash, b1.config_hash)
        self.assertEqual(journal.active_config_hash, b1.config_hash)

        b2 = self.deploy.rollback_to_edition("v1", expected_revision=2, operator="oncall")
        self.assertEqual(b2.action, "ROLLBACK")
        self.assertEqual(b2.config_hash, self.seed_state.config_hash)
        self.assertEqual(crimp.active_config_hash, self.seed_state.config_hash)
        self.assertEqual(gate.active_config_hash, self.seed_state.config_hash)
        self.assertEqual(journal.active_config_hash, self.seed_state.config_hash)

    def test_seed_if_empty_is_idempotent(self) -> None:
        second = self.deploy.seed_if_empty("v-other", self.base_payload)
        self.assertEqual(second.revision, 1)
        self.assertEqual(second.active_edition_id, "v1")

    def test_rollback_unknown_edition_raises_key_error(self) -> None:
        with self.assertRaises(KeyError):
            self.deploy.rollback_to_edition("non-existent", expected_revision=1)

    def test_deploy_history_records_seed_and_deploy_events(self) -> None:
        v2 = dict(self.base_payload)
        v2["edition_id"] = "v2"
        self.deploy.deploy_edition("v2", v2, expected_revision=1, operator="auditor")
        history = self.deploy.deploy_history(limit=10)
        self.assertEqual(len(history), 2)
        self.assertEqual(history[0]["action"], "DEPLOY")
        self.assertEqual(history[1]["action"], "SEED")

    def test_validates_malformed_payload(self) -> None:
        with self.assertRaises(ValueError):
            self.deploy.deploy_edition("bad", {"synonym_edges": "not-a-list"}, expected_revision=1)


if __name__ == "__main__":
    unittest.main()
