"""Public service entry point for hydraulic hose fitting lexical scanning."""

from __future__ import annotations

from .contracts import FittingToken, LexerSpanResult
from .fitting_scanner import scan_fitting_tokens


class HoseFittingLexerService:
    """Scans mixed imperial/metric hydraulic fitting queries and preserves UTF-8 byte offsets."""

    HYDRAULIC_TOKEN_KINDS = frozenset({
        "HOSE_SERIES",
        "THREAD_JIC",
        "THREAD_BSPP",
        "THREAD_METRIC",
        "PRESSURE",
        "DASH_SIZE",
        "DN_SIZE",
        "HYDRAULIC_ANCHOR",
    })

    def tokenize(self, raw_query: str) -> LexerSpanResult:
        if not isinstance(raw_query, str):
            raise TypeError("raw_query must be a string")
        offsets, tokens = scan_fitting_tokens(raw_query)
        series = self._dedup_canonical(tokens, {"HOSE_SERIES"})
        threads = self._dedup_canonical(tokens, {"THREAD_JIC", "THREAD_BSPP", "THREAD_METRIC"})
        detected_dash = self._infer_dash(tokens)
        has_anchor = any(tok.kind in self.HYDRAULIC_TOKEN_KINDS for tok in tokens)
        return LexerSpanResult(
            raw_query=raw_query,
            normalized_query=offsets.normalized_text,
            tokens=tokens,
            offsets=offsets,
            has_hydraulic_anchor=has_anchor,
            detected_series=series,
            detected_threads=threads,
            detected_dash=detected_dash,
        )

    def verify_byte_alignment(self, result: LexerSpanResult) -> bool:
        """Verify every emitted token slice matches both char span and UTF-8 byte slice."""
        raw_bytes = result.raw_query.encode("utf-8")
        for tok in result.tokens:
            char_slice = result.raw_query[tok.raw_char_start:tok.raw_char_end]
            if char_slice != tok.raw_slice:
                return False
            byte_slice = raw_bytes[tok.raw_byte_start:tok.raw_byte_end].decode("utf-8")
            if byte_slice != tok.raw_slice:
                return False
        return True

    @staticmethod
    def _dedup_canonical(tokens: tuple[FittingToken, ...], kinds: set[str]) -> tuple[str, ...]:
        seen: list[str] = []
        for tok in tokens:
            if tok.kind in kinds and tok.canonical not in seen:
                seen.append(tok.canonical)
        return tuple(seen)

    @staticmethod
    def _infer_dash(tokens: tuple[FittingToken, ...]) -> str | None:
        for tok in tokens:
            if tok.kind == "DASH_SIZE" and "dash" in tok.metadata:
                return str(tok.metadata["dash"])
        for tok in tokens:
            if "dash" in tok.metadata:
                return str(tok.metadata["dash"])
        return None
