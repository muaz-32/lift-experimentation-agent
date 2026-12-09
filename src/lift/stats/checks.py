"""Checks that catch the classic ways experiment results mislead."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.stats import chisquare

# Industry convention: a sample ratio mismatch is only flagged at p < 0.001, because
# checking every experiment every day would otherwise raise false alarms constantly.
SRM_THRESHOLD = 0.001


@dataclass(frozen=True)
class SRMResult:
    counts: tuple[int, ...]
    expected_shares: tuple[float, ...]
    p_value: float

    @property
    def mismatch(self) -> bool:
        return self.p_value < SRM_THRESHOLD


def srm_check(counts, expected_shares=(0.5, 0.5)) -> SRMResult:
    """Sample ratio mismatch: did the arms get the traffic split they were supposed to?

    A 50/50 test that ends up 52/48 on 20,000 visitors almost always means a bug
    (in assignment, redirects or logging), and then its results can't be trusted.
    """
    counts = tuple(int(c) for c in counts)
    shares = np.asarray(expected_shares, dtype=float)
    if len(counts) != len(shares) or len(counts) < 2:
        raise ValueError("need one expected share per arm, and at least two arms")
    if not np.isclose(shares.sum(), 1.0):
        raise ValueError("expected shares must add up to 1")
    total = sum(counts)
    if total == 0:
        return SRMResult(counts, tuple(shares), 1.0)
    p = chisquare(counts, f_exp=shares * total).pvalue
    return SRMResult(counts, tuple(float(s) for s in shares), float(p))


def benjamini_hochberg(p_values, q: float = 0.05) -> tuple[list[bool], list[float]]:
    """Which results are still significant after testing many things at once.

    Checking 20 segments at p < 0.05 will turn up about one "significant" result by
    luck alone. Benjamini-Hochberg keeps the expected share of false discoveries
    below `q`. Returns (significant?, adjusted p-value) for each input, in order.
    """
    p = np.asarray(p_values, dtype=float)
    m = len(p)
    if m == 0:
        return [], []
    if np.any((p < 0) | (p > 1)):
        raise ValueError("p-values must be between 0 and 1")
    order = np.argsort(p)
    ranked = p[order] * m / np.arange(1, m + 1)
    # Step-up: each adjusted p-value is the smallest ranked value at or after it.
    adjusted_sorted = np.minimum.accumulate(ranked[::-1])[::-1]
    adjusted = np.empty(m)
    adjusted[order] = np.minimum(adjusted_sorted, 1.0)
    return [bool(a <= q) for a in adjusted], [float(a) for a in adjusted]
