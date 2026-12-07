"""Shifted LogSumExp/Softmax over extreme logits and Helmholtz free-energy OOD detection."""

from __future__ import annotations

import math
from decimal import Decimal
from typing import Sequence


def stable_logsumexp_and_softmax(
    logits: Sequence[float],
    temperature: float = 1.0,
    tolerance: str = "1e-9",
) -> tuple[float, list[float], str, bool]:
    """Compute shifted LogSumExp and Softmax safe across +/-500 logits with Decimal conservation."""
    if not logits:
        raise ValueError("logits sequence must not be empty")
    if temperature <= 0.0 or not math.isfinite(temperature):
        raise ValueError(f"temperature must be finite and positive, got {temperature}")

    scaled: list[float] = []
    for idx, val in enumerate(logits):
        fval = float(val)
        if not math.isfinite(fval):
            raise ValueError(f"Non-finite logit at index {idx}: {val!r}")
        scaled.append(fval / temperature)

    max_scaled = max(scaled)
    shifted_exps = [math.exp(x - max_scaled) for x in scaled]
    sum_exp = sum(shifted_exps)
    lse = max_scaled + math.log(sum_exp)
    probs = [math.exp(x - lse) for x in scaled]

    # Exact Decimal sum check for probability conservation
    dec_sum = sum((Decimal(repr(p)) for p in probs), Decimal("0"))
    tol = Decimal(tolerance)
    sum_ok = abs(dec_sum - Decimal("1")) <= tol
    return lse, probs, str(dec_sum), sum_ok


def compute_free_energy(logits: Sequence[float], temperature: float = 1.0) -> tuple[float, float]:
    """Return Helmholtz free energy F(x) = -T * LogSumExp(logits / T) and logsumexp."""
    lse, _, _, _ = stable_logsumexp_and_softmax(logits, temperature=temperature)
    return -temperature * lse, lse


def build_coupling_logits(
    has_hydraulic_anchor: bool,
    detected_series: Sequence[str],
    detected_threads: Sequence[str],
    branch_scores: Sequence[tuple[str, float]],
    catalog_items: Sequence[dict[str, object]],
) -> tuple[list[str], list[float]]:
    """Compute unnormalized hydraulic coupling match logits from lexer and rewrite features."""
    candidate_ids: list[str] = []
    logits: list[float] = []

    branch_map: dict[str, float] = {}
    for node, score in branch_scores:
        branch_map[node] = max(branch_map.get(node, 0.0), score)

    series_set = set(detected_series)
    thread_set = set(detected_threads)

    for item in catalog_items:
        sku = str(item["sku"])
        item_series = str(item["series"])
        item_thread = str(item.get("thread_spec", ""))
        item_metric = str(item.get("metric_equiv", ""))

        base = -2.6 if not has_hydraulic_anchor else -0.4
        if item_series in series_set:
            base += 4.2
        elif item_series in branch_map:
            base += 3.1 * branch_map[item_series]

        if item_thread in thread_set or item_metric in thread_set:
            base += 2.4
        elif item_thread in branch_map or item_metric in branch_map:
            base += 1.5 * max(branch_map.get(item_thread, 0.0), branch_map.get(item_metric, 0.0))

        candidate_ids.append(sku)
        logits.append(round(base, 6))

    return candidate_ids, logits
