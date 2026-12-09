"""How big an experiment has to be."""

from __future__ import annotations

from math import ceil, sqrt

from scipy.stats import norm


def target_rate(baseline: float, min_effect: float, relative: bool = True) -> float:
    """The conversion rate the variant would need, given the smallest change worth detecting."""
    return baseline * (1 + min_effect) if relative else baseline + min_effect


def sample_size_per_arm(
    baseline: float,
    min_effect: float,
    *,
    relative: bool = True,
    alpha: float = 0.05,
    power: float = 0.8,
) -> int:
    """Visitors needed in EACH arm of an A/B test on a conversion rate.

    baseline:    the current conversion rate, e.g. 0.10
    min_effect:  the smallest change worth detecting; relative (0.20 = +20%) or,
                 with relative=False, absolute (0.02 = +2 percentage points)
    alpha:       false-positive rate (two-sided)
    power:       chance of detecting the change if it's real

    Uses the standard two-proportion formula (Fleiss), with equal-sized arms.
    """
    p1 = baseline
    p2 = target_rate(baseline, min_effect, relative)
    if not (0 < p1 < 1 and 0 < p2 < 1):
        raise ValueError("baseline and target rates must be between 0 and 1")
    if p1 == p2:
        raise ValueError("min_effect must not be zero")
    if not (0 < alpha < 1 and 0 < power < 1):
        raise ValueError("alpha and power must be between 0 and 1")

    z_alpha = norm.ppf(1 - alpha / 2)
    z_power = norm.ppf(power)
    p_bar = (p1 + p2) / 2
    numerator = (z_alpha * sqrt(2 * p_bar * (1 - p_bar)) + z_power * sqrt(p1 * (1 - p1) + p2 * (1 - p2))) ** 2
    return ceil(numerator / (p2 - p1) ** 2)


def duration_days(per_arm: int, daily_visitors: float, *, arms: int = 2, traffic_share: float = 1.0) -> int:
    """Days to reach `per_arm` visitors in every arm, given the daily eligible visitors
    and the share of them put into the experiment."""
    if daily_visitors <= 0 or not 0 < traffic_share <= 1:
        raise ValueError("daily_visitors must be positive and traffic_share in (0, 1]")
    return ceil(per_arm * arms / (daily_visitors * traffic_share))
