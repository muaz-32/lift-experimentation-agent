"""Comparing two conversion rates."""

from __future__ import annotations

from dataclasses import dataclass
from math import sqrt

from scipy.stats import norm


@dataclass(frozen=True)
class Arm:
    visitors: int
    conversions: int

    def __post_init__(self) -> None:
        if self.visitors < 0 or not 0 <= self.conversions <= self.visitors:
            raise ValueError(f"invalid arm: {self.conversions} conversions out of {self.visitors} visitors")

    @property
    def rate(self) -> float:
        return self.conversions / self.visitors if self.visitors else 0.0


@dataclass(frozen=True)
class Comparison:
    control_rate: float
    treatment_rate: float
    diff: float                # treatment - control, in absolute terms (0.01 = 1 percentage point)
    relative_lift: float       # diff / control_rate (0.10 = +10%)
    ci_low: float              # confidence interval for `diff`
    ci_high: float
    z: float
    p_value: float             # two-sided


def compare(control: Arm, treatment: Arm, *, alpha: float = 0.05) -> Comparison:
    """Two-proportion z-test (pooled) with a Wald confidence interval for the difference."""
    if control.visitors == 0 or treatment.visitors == 0:
        raise ValueError("both arms need visitors")
    p_a, p_b = control.rate, treatment.rate
    diff = p_b - p_a

    pooled = (control.conversions + treatment.conversions) / (control.visitors + treatment.visitors)
    se_pooled = sqrt(pooled * (1 - pooled) * (1 / control.visitors + 1 / treatment.visitors))
    z = diff / se_pooled if se_pooled > 0 else 0.0
    p_value = 2 * norm.sf(abs(z))

    se = sqrt(p_a * (1 - p_a) / control.visitors + p_b * (1 - p_b) / treatment.visitors)
    margin = norm.ppf(1 - alpha / 2) * se
    return Comparison(
        control_rate=p_a,
        treatment_rate=p_b,
        diff=diff,
        relative_lift=diff / p_a if p_a > 0 else float("inf") if diff > 0 else 0.0,
        ci_low=diff - margin,
        ci_high=diff + margin,
        z=z,
        p_value=p_value,
    )
