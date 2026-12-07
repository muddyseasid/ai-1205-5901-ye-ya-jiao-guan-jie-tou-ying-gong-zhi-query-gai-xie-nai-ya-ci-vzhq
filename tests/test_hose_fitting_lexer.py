"""Unit tests for M1 hose_fitting_lexer."""

from __future__ import annotations

import unittest

from hydraulic_hose_query.hose_fitting_lexer import HoseFittingLexerService


class TestHoseFittingLexer(unittest.TestCase):
    def setUp(self) -> None:
        self.lexer = HoseFittingLexerService()

    def test_fullwidth_zero_width_utf8_byte_offsets(self) -> None:
        """Full-width and zero-width chars preserve exact raw char and UTF-8 byte spans."""
        raw = "采煤机\u200b　ＪＩＣ　３／４－１６\ufeff　Ｍ２２×１．５　4SH-12"
        result = self.lexer.tokenize(raw)
        self.assertGreaterEqual(result.offsets.stripped_zero_width_count, 2)
        self.assertGreater(result.offsets.fullwidth_folded_count, 10)
        self.assertTrue(self.lexer.verify_byte_alignment(result))

        jic_tokens = [t for t in result.tokens if t.kind == "THREAD_JIC"]
        self.assertEqual(len(jic_tokens), 1)
        jic = jic_tokens[0]
        self.assertEqual(jic.canonical, "JIC_3/4-16")
        self.assertEqual(raw[jic.raw_char_start:jic.raw_char_end], jic.raw_slice)
        raw_bytes = raw.encode("utf-8")
        self.assertEqual(raw_bytes[jic.raw_byte_start:jic.raw_byte_end].decode("utf-8"), jic.raw_slice)

    def test_bspp_and_sae_series_extraction(self) -> None:
        raw = "液压支架 BSPP G1/2 SAE100R2AT -08 4000PSI"
        result = self.lexer.tokenize(raw)
        self.assertIn("SAE100R2AT", result.detected_series)
        self.assertIn("BSPP_G1/2", result.detected_threads)
        self.assertEqual(result.detected_dash, "08")
        self.assertTrue(result.has_hydraulic_anchor)
        self.assertTrue(self.lexer.verify_byte_alignment(result))

    def test_metric_thread_and_dn_inference(self) -> None:
        raw = "掘进机 M30×2 4SP DN19 350bar"
        result = self.lexer.tokenize(raw)
        self.assertIn("EN856_4SP", result.detected_series)
        self.assertIn("M30x2", result.detected_threads)
        self.assertEqual(result.detected_dash, "12")
        pressure_tokens = [t for t in result.tokens if t.kind == "PRESSURE"]
        self.assertEqual(len(pressure_tokens), 1)
        self.assertEqual(pressure_tokens[0].metadata["unit"], "bar")

    def test_jic_compound_fraction_thread(self) -> None:
        raw = "JIC 1-1/16-12 EN856 4SH 42MPa"
        result = self.lexer.tokenize(raw)
        self.assertIn("JIC_1-1/16-12", result.detected_threads)
        self.assertIn("EN856_4SH", result.detected_series)
        self.assertEqual(result.detected_dash, "12")

    def test_non_hydraulic_query_has_no_anchor(self) -> None:
        raw = "矿区办公区 A4 打印纸 70g 五百张"
        result = self.lexer.tokenize(raw)
        self.assertFalse(result.has_hydraulic_anchor)
        self.assertEqual(result.detected_series, ())
        self.assertEqual(result.detected_threads, ())
        self.assertIsNone(result.detected_dash)

    def test_rejects_non_string_input(self) -> None:
        with self.assertRaises(TypeError):
            self.lexer.tokenize(12345)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
