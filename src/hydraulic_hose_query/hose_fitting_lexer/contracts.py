"""Public data contracts for hydraulic fitting lexical analysis and offset tables."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class OffsetIndexTable:
    """Bidirectional character and UTF-8 byte offset index for raw query strings."""

    raw_text: str
    normalized_text: str
    char_to_byte: tuple[int, ...]
    norm_to_raw_char_start: tuple[int, ...]
    norm_to_raw_char_end: tuple[int, ...]
    stripped_zero_width_count: int
    fullwidth_folded_count: int

    def raw_span_for_norm(self, norm_start: int, norm_end: int) -> tuple[int, int, int, int]:
        """Return (raw_char_start, raw_char_end, raw_byte_start, raw_byte_end) for a normalized slice."""
        if norm_start < 0 or norm_end < norm_start or norm_end > len(self.normalized_text):
            raise ValueError(f"Invalid normalized span [{norm_start}, {norm_end})")
        if norm_start == norm_end:
            if norm_start < len(self.norm_to_raw_char_start):
                c_pos = self.norm_to_raw_char_start[norm_start]
            else:
                c_pos = len(self.raw_text)
            b_pos = self.char_to_byte[c_pos]
            return c_pos, c_pos, b_pos, b_pos
        raw_c_start = self.norm_to_raw_char_start[norm_start]
        raw_c_end = self.norm_to_raw_char_end[norm_end - 1]
        raw_b_start = self.char_to_byte[raw_c_start]
        raw_b_end = self.char_to_byte[raw_c_end]
        return raw_c_start, raw_c_end, raw_b_start, raw_b_end

    def to_dict(self) -> dict[str, Any]:
        return {
            "raw_char_len": len(self.raw_text),
            "raw_utf8_byte_len": self.char_to_byte[-1] if self.char_to_byte else 0,
            "normalized_text": self.normalized_text,
            "stripped_zero_width_count": self.stripped_zero_width_count,
            "fullwidth_folded_count": self.fullwidth_folded_count,
        }


@dataclass(frozen=True)
class FittingToken:
    """Canonical hydraulic fitting or hose token linked to exact raw char and UTF-8 byte spans."""

    kind: str
    canonical: str
    surface: str
    raw_slice: str
    norm_start: int
    norm_end: int
    raw_char_start: int
    raw_char_end: int
    raw_byte_start: int
    raw_byte_end: int
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "canonical": self.canonical,
            "surface": self.surface,
            "raw_slice": self.raw_slice,
            "norm_span": [self.norm_start, self.norm_end],
            "raw_char_span": [self.raw_char_start, self.raw_char_end],
            "raw_byte_span": [self.raw_byte_start, self.raw_byte_end],
            "metadata": dict(self.metadata),
        }


@dataclass(frozen=True)
class LexerSpanResult:
    """Structured lexer output for downstream pressure normalization and rewrite expansion."""

    raw_query: str
    normalized_query: str
    tokens: tuple[FittingToken, ...]
    offsets: OffsetIndexTable
    has_hydraulic_anchor: bool
    detected_series: tuple[str, ...]
    detected_threads: tuple[str, ...]
    detected_dash: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "raw_query": self.raw_query,
            "normalized_query": self.normalized_query,
            "has_hydraulic_anchor": self.has_hydraulic_anchor,
            "detected_series": list(self.detected_series),
            "detected_threads": list(self.detected_threads),
            "detected_dash": self.detected_dash,
            "offsets": self.offsets.to_dict(),
            "tokens": [tok.to_dict() for tok in self.tokens],
        }
