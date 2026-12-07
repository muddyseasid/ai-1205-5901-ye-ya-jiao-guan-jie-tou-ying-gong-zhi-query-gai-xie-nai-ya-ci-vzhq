"""Full-width / zero-width sanitizer and regex scanner with UTF-8 byte offset alignment."""

from __future__ import annotations

import re
import unicodedata

from .contracts import FittingToken, OffsetIndexTable

ZERO_WIDTH_CHARS = frozenset({
    "\u200b",  # ZERO WIDTH SPACE
    "\u200c",  # ZERO WIDTH NON-JOINER
    "\u200d",  # ZERO WIDTH JOINER
    "\u2060",  # WORD JOINER
    "\ufeff",  # ZERO WIDTH NO-BREAK SPACE / BOM
    "\u00ad",  # SOFT HYPHEN
    "\u180e",  # MONGOLIAN VOWEL SEPARATOR
})

SYMBOL_FOLDS = {
    "\u3000": " ",
    "\u00a0": " ",
    "\u2013": "-",
    "\u2014": "-",
    "\u2212": "-",
    "\uff0d": "-",
    "\u00d7": "x",
    "\u2715": "x",
    "\uff0a": "x",
    "*": "x",
    "\uff0f": "/",
    "\uff0e": ".",
    "\u3002": ".",
}

JIC_THREAD_TO_DASH = {
    "7/16-20": ("04", 6, "M14x1.5"),
    "1/2-20": ("05", 8, "M16x1.5"),
    "9/16-18": ("06", 10, "M18x1.5"),
    "3/4-16": ("08", 12, "M22x1.5"),
    "7/8-14": ("10", 16, "M26x1.5"),
    "1-1/16-12": ("12", 19, "M30x2"),
    "1-3/16-12": ("14", 22, "M33x2"),
    "1-5/16-12": ("16", 25, "M36x2"),
    "1-5/8-12": ("20", 32, "M42x2"),
}

BSPP_THREAD_TO_DASH = {
    "1/4": ("04", 6, "M14x1.5"),
    "3/8": ("06", 10, "M18x1.5"),
    "1/2": ("08", 12, "M22x1.5"),
    "5/8": ("10", 16, "M26x1.5"),
    "3/4": ("12", 19, "M30x2"),
    "1": ("16", 25, "M36x2"),
    "1-1/4": ("20", 32, "M42x2"),
}

METRIC_TO_DASH = {
    "M14x1.5": ("04", 6),
    "M16x1.5": ("05", 8),
    "M18x1.5": ("06", 10),
    "M22x1.5": ("08", 12),
    "M26x1.5": ("10", 16),
    "M30x2": ("12", 19),
    "M36x2": ("16", 25),
    "M42x2": ("20", 32),
}

DN_TO_DASH = {6: "04", 8: "05", 10: "06", 12: "08", 16: "10", 19: "12", 25: "16", 32: "20"}

HYDRAULIC_KEYWORDS = (
    "采煤机",
    "掘进机",
    "液压支架",
    "乳化液",
    "刮板输送机",
    "千斤顶",
    "液压",
    "胶管",
    "油管",
    "接头",
    "扣压",
    "泵站",
    "回油",
    "进液",
    "先导",
    "高压",
    "低压",
    "中压",
)

SERIES_PATTERNS = (
    (re.compile(r"\b(?:EN\s*856[\s_-]*)?(4SH)\b", re.IGNORECASE), "EN856_4SH"),
    (re.compile(r"\b(?:EN\s*856[\s_-]*)?(4SP)\b", re.IGNORECASE), "EN856_4SP"),
    (re.compile(r"\b(?:EN\s*853[\s_-]*)?(2SN)\b", re.IGNORECASE), "EN853_2SN"),
    (re.compile(r"\b(?:EN\s*853[\s_-]*)?(1SN)\b", re.IGNORECASE), "EN853_1SN"),
    (re.compile(r"\bSAE[\s_-]*100[\s_-]*R13\b", re.IGNORECASE), "SAE100R13"),
    (re.compile(r"\bSAE[\s_-]*100[\s_-]*R12\b", re.IGNORECASE), "SAE100R12"),
    (re.compile(r"\bSAE[\s_-]*100[\s_-]*R2(?:AT)?\b", re.IGNORECASE), "SAE100R2AT"),
    (re.compile(r"\bSAE[\s_-]*100[\s_-]*R1(?:AT)?\b", re.IGNORECASE), "SAE100R1AT"),
)

JIC_RE = re.compile(
    r"\bJIC[\s_-]*(\d+(?:-\d+/\d+|/\d+)?-\d+)\b",
    re.IGNORECASE,
)
BSPP_RE = re.compile(
    r"\b(?:BSPP|BSP)[\s_-]*G?\s*(\d+(?:-\d+/\d+|/\d+)?)\b|\bG\s*(1-1/4|3/4|1/2|3/8|1/4|5/8|1)\b",
    re.IGNORECASE,
)
METRIC_RE = re.compile(
    r"\b(M\d{2})\s*[xX]\s*(\d+(?:\.\d+)?)\b",
)
PRESSURE_RE = re.compile(
    r"(?<![A-Za-z0-9.])(\d+(?:\.\d+)?)\s*(MPa|PSI|bar)\b",
    re.IGNORECASE,
)
DASH_RE = re.compile(
    r"(?:(?:4SH|4SP|2SN|1SN|R13|R12|R2AT|R1AT|JIC|BSPP)\s*-|(?<!\d)-)(\d{2})\b",
    re.IGNORECASE,
)
DN_RE = re.compile(r"\bDN\s*(\d{1,2})\b", re.IGNORECASE)


def build_offset_index(raw_query: str) -> OffsetIndexTable:
    """Clean full-width/zero-width noise while preserving raw char and UTF-8 byte offsets."""
    char_to_byte = [0]
    running_bytes = 0
    for ch in raw_query:
        running_bytes += len(ch.encode("utf-8"))
        char_to_byte.append(running_bytes)

    norm_chars: list[str] = []
    norm_starts: list[int] = []
    norm_ends: list[int] = []
    stripped_zw = 0
    fullwidth_folded = 0

    for idx, ch in enumerate(raw_query):
        if ch in ZERO_WIDTH_CHARS or unicodedata.category(ch) == "Cf":
            stripped_zw += 1
            continue
        if ch in SYMBOL_FOLDS:
            mapped = SYMBOL_FOLDS[ch]
            if mapped != ch:
                fullwidth_folded += 1
        elif "\uff01" <= ch <= "\uff5e":
            mapped = unicodedata.normalize("NFKC", ch)
            fullwidth_folded += 1
        else:
            mapped = ch
        for out_ch in mapped:
            norm_chars.append(out_ch)
            norm_starts.append(idx)
            norm_ends.append(idx + 1)

    return OffsetIndexTable(
        raw_text=raw_query,
        normalized_text="".join(norm_chars),
        char_to_byte=tuple(char_to_byte),
        norm_to_raw_char_start=tuple(norm_starts),
        norm_to_raw_char_end=tuple(norm_ends),
        stripped_zero_width_count=stripped_zw,
        fullwidth_folded_count=fullwidth_folded,
    )


def _emit_token(
    offsets: OffsetIndexTable,
    kind: str,
    canonical: str,
    norm_start: int,
    norm_end: int,
    metadata: dict[str, object] | None = None,
) -> FittingToken:
    c_start, c_end, b_start, b_end = offsets.raw_span_for_norm(norm_start, norm_end)
    surface = offsets.normalized_text[norm_start:norm_end]
    raw_slice = offsets.raw_text[c_start:c_end]
    return FittingToken(
        kind=kind,
        canonical=canonical,
        surface=surface,
        raw_slice=raw_slice,
        norm_start=norm_start,
        norm_end=norm_end,
        raw_char_start=c_start,
        raw_char_end=c_end,
        raw_byte_start=b_start,
        raw_byte_end=b_end,
        metadata=metadata or {},
    )


def scan_fitting_tokens(raw_query: str) -> tuple[OffsetIndexTable, tuple[FittingToken, ...]]:
    """Scan hydraulic series, JIC/BSPP/Metric threads, dash/DN sizes, pressure, and anchors."""
    offsets = build_offset_index(raw_query)
    text = offsets.normalized_text
    tokens: list[FittingToken] = []
    occupied_spans: list[tuple[int, int]] = []

    def overlaps(start: int, end: int) -> bool:
        return any(not (end <= s or start >= e) for s, e in occupied_spans)

    for pattern, canonical in SERIES_PATTERNS:
        for match in pattern.finditer(text):
            s, e = match.span()
            if not overlaps(s, e):
                occupied_spans.append((s, e))
                tokens.append(_emit_token(offsets, "HOSE_SERIES", canonical, s, e))

    for match in JIC_RE.finditer(text):
        s, e = match.span()
        spec = match.group(1)
        canonical = f"JIC_{spec}"
        meta = {}
        if spec in JIC_THREAD_TO_DASH:
            dash, dn_mm, metric_equiv = JIC_THREAD_TO_DASH[spec]
            meta = {"dash": dash, "dn_mm": dn_mm, "metric_equiv": metric_equiv}
        occupied_spans.append((s, e))
        tokens.append(_emit_token(offsets, "THREAD_JIC", canonical, s, e, meta))

    for match in BSPP_RE.finditer(text):
        s, e = match.span()
        if overlaps(s, e):
            continue
        size = match.group(1) or match.group(2)
        canonical = f"BSPP_G{size}"
        meta = {}
        if size in BSPP_THREAD_TO_DASH:
            dash, dn_mm, metric_equiv = BSPP_THREAD_TO_DASH[size]
            meta = {"dash": dash, "dn_mm": dn_mm, "metric_equiv": metric_equiv}
        occupied_spans.append((s, e))
        tokens.append(_emit_token(offsets, "THREAD_BSPP", canonical, s, e, meta))

    for match in METRIC_RE.finditer(text):
        s, e = match.span()
        if overlaps(s, e):
            continue
        head = match.group(1).upper()
        pitch = match.group(2)
        if pitch.endswith(".0"):
            pitch = pitch[:-2]
        canonical = f"{head}x{pitch}"
        meta = {}
        if canonical in METRIC_TO_DASH:
            dash, dn_mm = METRIC_TO_DASH[canonical]
            meta = {"dash": dash, "dn_mm": dn_mm}
        occupied_spans.append((s, e))
        tokens.append(_emit_token(offsets, "THREAD_METRIC", canonical, s, e, meta))

    for match in PRESSURE_RE.finditer(text):
        s, e = match.span()
        val = float(match.group(1))
        unit = match.group(2).upper()
        unit = "MPa" if unit == "MPA" else ("bar" if unit == "BAR" else "PSI")
        tokens.append(
            _emit_token(
                offsets,
                "PRESSURE",
                f"{val:g}{unit}",
                s,
                e,
                {"value": val, "unit": unit},
            )
        )

    for match in DASH_RE.finditer(text):
        dash = match.group(1)
        s, e = match.span(1)
        if dash in {"04", "05", "06", "08", "10", "12", "14", "16", "20"}:
            tokens.append(_emit_token(offsets, "DASH_SIZE", f"-{dash}", s, e, {"dash": dash}))

    for match in DN_RE.finditer(text):
        dn = int(match.group(1))
        s, e = match.span()
        meta = {"dn_mm": dn}
        if dn in DN_TO_DASH:
            meta["dash"] = DN_TO_DASH[dn]
        tokens.append(_emit_token(offsets, "DN_SIZE", f"DN{dn}", s, e, meta))

    for kw in HYDRAULIC_KEYWORDS:
        start = 0
        while True:
            idx = text.find(kw, start)
            if idx == -1:
                break
            tokens.append(_emit_token(offsets, "HYDRAULIC_ANCHOR", kw, idx, idx + len(kw)))
            start = idx + len(kw)

    tokens.sort(key=lambda t: (t.raw_char_start, t.raw_char_end, t.kind))
    return offsets, tuple(tokens)
