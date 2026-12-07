"""Unit tests for M2 pressure_class_norm."""

from __future__ import annotations

import unittest

from hydraulic_hose_query.pressure_class_norm import PressureClassNormService


class TestPressureClassNorm(unittest.TestCase):
    def setUp(self) -> None:
        self.svc = PressureClassNormService()

    def test_psi_to_mpa_and_burst_ratio(self) -> None:
        res = self.svc.normalize(series="SAE100R2AT", dash="08", pressure_value=4000.0, pressure_unit="PSI")
        self.assertEqual(res.canonical_series, "EN853_2SN")
        self.assertIsNotNone(res.envelope)
        assert res.envelope is not None
        self.assertAlmostEqual(res.envelope.working_mpa, 27.579, places=3)
        self.assertAlmostEqual(res.envelope.required_burst_mpa, 27.579 * 4.0, places=2)
        self.assertFalse(res.burst_ratio_ok)  # 27.5 MPa < 27.579 MPa

    def test_bar_to_mpa_exact_conversion(self) -> None:
        res = self.svc.normalize(series="4SP", dash="12", pressure_value=350.0, pressure_unit="bar")
        # Direct short name 4SP resolves to EN856_4SP only when canonicalized; test EN856_4SP
        res2 = self.svc.normalize(series="EN856_4SP", dash="12", pressure_value=350.0, pressure_unit="bar")
        self.assertIsNotNone(res2.envelope)
        assert res2.envelope is not None
        self.assertAlmostEqual(res2.envelope.working_mpa, 35.0, places=4)
        self.assertAlmostEqual(res2.envelope.required_burst_mpa, 140.0, places=4)
        self.assertTrue(res2.burst_ratio_ok)
        self.assertEqual(res.canonical_series, "4SP")

    def test_sae_alias_mapping_to_en_series(self) -> None:
        res = self.svc.normalize(series="SAE100R13", dash="12")
        self.assertEqual(res.canonical_series, "EN856_4SH")
        self.assertIsNotNone(res.series_spec)
        assert res.series_spec is not None
        self.assertEqual(res.series_spec.working_mpa, 42.0)
        self.assertEqual(res.series_spec.burst_mpa, 168.0)

    def test_recommend_compliant_series_filters_low_pressure(self) -> None:
        specs = self.svc.recommend_compliant_series(required_working_mpa=30.0, dash="12")
        series_names = [s.series for s in specs]
        self.assertIn("EN856_4SP", series_names)
        self.assertIn("EN856_4SH", series_names)
        self.assertNotIn("EN853_1SN", series_names)
        self.assertNotIn("EN853_2SN", series_names)

    def test_is_downrate_detection(self) -> None:
        self.assertTrue(self.svc.is_downrate(42.0, 21.5))
        self.assertFalse(self.svc.is_downrate(27.5, 35.0))
        self.assertFalse(self.svc.is_downrate(35.0, 35.0))

    def test_rejects_non_positive_pressure(self) -> None:
        with self.assertRaises(ValueError):
            self.svc.normalize(series="EN856_4SH", dash="12", pressure_value=0.0, pressure_unit="MPa")


if __name__ == "__main__":
    unittest.main()
