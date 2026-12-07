"""Unit tests for M4 burst_safety_gate."""

from __future__ import annotations

import unittest

from hydraulic_hose_query.burst_safety_gate import BurstSafetyGateService


class TestBurstSafetyGate(unittest.TestCase):
    def setUp(self) -> None:
        self.windows = [
            {
                "window_id": "WIN-TEST-01",
                "zone_id": "mine-shanxi-01",
                "target_series": "EN853_1SN",
                "action": "SUSPEND_BATCH",
                "reason": "test recall window",
                "start_utc": "2026-12-01T00:00:00Z",
                "end_utc": "2026-12-15T00:00:00Z",
                "max_allowed_mpa": 16.0,
            }
        ]
        self.gate = BurstSafetyGateService(self.windows, edition_id="v1", config_hash="h1")

    def test_half_open_utc_window_boundaries(self) -> None:
        """Half-open UTC interval start <= t < end includes start and excludes end."""
        before_start = self.gate.evaluate_candidate(
            zone_id="mine-shanxi-01",
            candidate_series="EN853_1SN",
            dash="08",
            required_working_mpa=16.0,
            timestamp_utc="2026-11-30T23:59:59Z",
        )
        self.assertTrue(before_start.allowed)

        at_start = self.gate.evaluate_candidate(
            zone_id="mine-shanxi-01",
            candidate_series="EN853_1SN",
            dash="08",
            required_working_mpa=16.0,
            timestamp_utc="2026-12-01T00:00:00Z",
        )
        self.assertFalse(at_start.allowed)
        self.assertEqual(at_start.decision, "BLOCK_WINDOW")

        at_end = self.gate.evaluate_candidate(
            zone_id="mine-shanxi-01",
            candidate_series="EN853_1SN",
            dash="08",
            required_working_mpa=16.0,
            timestamp_utc="2026-12-15T00:00:00Z",
        )
        self.assertTrue(at_end.allowed)

    def test_window_gate_cache_invalidates_on_hash_change(self) -> None:
        """Window cache refreshes immediately on config_hash invalidation."""
        res1 = self.gate.evaluate_candidate(
            zone_id="mine-shanxi-01",
            candidate_series="EN856_4SP",
            dash="12",
            required_working_mpa=35.0,
            timestamp_utc="2026-12-05T10:00:00Z",
        )
        self.assertTrue(res1.allowed)

        new_windows = self.windows + [
            {
                "window_id": "WIN-TEST-02",
                "zone_id": "mine-shanxi-01",
                "target_series": "EN856_4SP",
                "action": "SUSPEND_BATCH",
                "reason": "new recall in v2",
                "start_utc": "2026-12-01T00:00:00Z",
                "end_utc": "2026-12-20T00:00:00Z",
            }
        ]
        self.gate.invalidate_edition("v2", "h2", new_windows)
        self.assertEqual(self.gate.cache_size, 1)
        res2 = self.gate.evaluate_candidate(
            zone_id="mine-shanxi-01",
            candidate_series="EN856_4SP",
            dash="12",
            required_working_mpa=35.0,
            timestamp_utc="2026-12-05T10:00:00Z",
        )
        self.assertFalse(res2.allowed)
        self.assertEqual(res2.config_hash, "h2")

    def test_timezone_offset_normalized_to_utc(self) -> None:
        # 2026-12-15T08:00:00+08:00 == 2026-12-15T00:00:00Z (exact end boundary -> allowed)
        res = self.gate.evaluate_candidate(
            zone_id="mine-shanxi-01",
            candidate_series="EN853_1SN",
            dash="08",
            required_working_mpa=16.0,
            timestamp_utc="2026-12-15T08:00:00+08:00",
        )
        self.assertTrue(res.allowed)
        self.assertEqual(res.evaluated_at_utc, "2026-12-15T00:00:00Z")

    def test_rejects_naive_timestamp_string(self) -> None:
        with self.assertRaises(ValueError):
            self.gate.evaluate_candidate(
                zone_id="mine-shanxi-01",
                candidate_series="EN856_4SH",
                dash="12",
                required_working_mpa=42.0,
                timestamp_utc="2026-12-05T10:00:00",
            )

    def test_blocks_insufficient_mining_impulse_cycles(self) -> None:
        res = self.gate.evaluate_candidate(
            zone_id="mine-other-99",
            candidate_series="EN853_1SN",
            dash="08",
            required_working_mpa=16.0,
            timestamp_utc="2026-12-05T10:00:00Z",
            enforce_mine_impulse=True,
        )
        self.assertFalse(res.allowed)
        self.assertEqual(res.decision, "BLOCK_BURST_FLOOR")

    def test_allows_4sh_high_pressure_when_no_window(self) -> None:
        res = self.gate.evaluate_candidate(
            zone_id="mine-shanxi-01",
            candidate_series="EN856_4SH",
            dash="12",
            required_working_mpa=42.0,
            timestamp_utc="2026-12-05T10:00:00Z",
            enforce_mine_impulse=True,
        )
        self.assertTrue(res.allowed)
        self.assertEqual(res.burst_floor_mpa, 168.0)


if __name__ == "__main__":
    unittest.main()
