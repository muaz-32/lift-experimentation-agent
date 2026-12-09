"""Comparing averages, such as revenue per visitor.

Conversion is yes/no per visitor; revenue is an amount, mostly zeros with a long tail
of big orders. It needs a test on means: Welch's t-test, which doesn't assume both
arms have the same spread and holds up well at typical experiment sizes.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import stats as sps


@dataclass(frozen=True)
class MeanComparison:
    control_mean: float
    treatment_mean: float
    diff: float
    relative_change: float
    ci_low: float
    ci_high: float
    p_value: float


def compare_means(control, treatment, *, alpha: float = 0.05) -> MeanComparison:
    """Welch's t-test on per-visitor values (non-buyers count as 0)."""
    a = np.asarray(control, dtype=float)
    b = np.asarray(treatment, dtype=float)
    if len(a) < 2 or len(b) < 2:
        raise ValueError("each arm needs at least two visitors")
    result = sps.ttest_ind(b, a, equal_var=False)
    ci = result.confidence_interval(confidence_level=1 - alpha)
    mean_a, mean_b = float(a.mean()), float(b.mean())
    return MeanComparison(
        control_mean=mean_a,
        treatment_mean=mean_b,
        diff=mean_b - mean_a,
        relative_change=(mean_b - mean_a) / mean_a if mean_a else 0.0,
        ci_low=float(ci.low),
        ci_high=float(ci.high),
        p_value=float(result.pvalue),
    )
