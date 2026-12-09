"""The verdict on an experiment. This code, not the AI, decides what the numbers mean."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from .abtest import Arm, Comparison, compare
from .checks import SRMResult, srm_check
from .revenue import MeanComparison, compare_means


def fmt_p(p: float) -> str:
    """p-values are never exactly 0; below 0.001 the exact digits don't matter."""
    return "p < 0.001" if p < 0.001 else f"p = {p:.3f}"


class Verdict(str, Enum):
    BROKEN_SPLIT = "broken_split"      # traffic didn't split as planned: results can't be trusted
    TOO_EARLY = "too_early"            # planned sample not reached: don't decide yet, even if it looks good
    GUARDRAIL_FAIL = "guardrail_fail"  # the variant hurts a metric that must not get worse
    WINNER = "winner"
    LOSER = "loser"
    NO_EFFECT = "no_effect"            # reached the planned size without a significant difference


@dataclass(frozen=True)
class GuardrailResult:
    name: str
    comparison: Comparison | MeanComparison
    failed: bool


@dataclass(frozen=True)
class Decision:
    verdict: Verdict
    reason: str
    comparison: Comparison
    srm: SRMResult
    progress: float  # share of the planned sample collected (smallest arm)
    guardrails: list[GuardrailResult] = field(default_factory=list)


def decide(
    control: Arm,
    treatment: Arm,
    *,
    planned_per_arm: int,
    alpha: float = 0.05,
    expected_split: tuple[float, float] = (0.5, 0.5),
    guardrails: dict[str, tuple[Arm, Arm]] | None = None,
    revenue: tuple | None = None,
) -> Decision:
    """Decide what an experiment's numbers allow us to say.

    The order matters:
      1. A broken split invalidates everything, so it's checked first, at any time.
      2. Before the planned sample size, nothing is decided. Stopping as soon as the
         result looks significant ("peeking") multiplies false winners.
      3. A variant that significantly hurts a guardrail metric is rejected even if
         the main metric improved. `guardrails` are yes/no metrics (e.g. orders kept);
         `revenue` is (control values, treatment values) per visitor, 0 for non-buyers.
         More orders at lower prices can mean less money: that's a failure too.
      4. Only then: winner, loser, or no detectable effect.
    """
    if planned_per_arm <= 0:
        raise ValueError("planned_per_arm must be positive")
    comparison = compare(control, treatment, alpha=alpha)
    srm = srm_check((control.visitors, treatment.visitors), expected_split)
    progress = min(control.visitors, treatment.visitors) / planned_per_arm

    def result(verdict: Verdict, reason: str, guards=()) -> Decision:
        return Decision(verdict, reason, comparison, srm, progress, list(guards))

    if srm.mismatch:
        a, b = srm.counts
        return result(Verdict.BROKEN_SPLIT,
                      f"The arms got {a:,} and {b:,} visitors, which is very unlikely under the planned "
                      f"{expected_split[0]:.0%}/{expected_split[1]:.0%} split (p = {srm.p_value:.1e}). "
                      "Something in assignment or tracking is broken; don't trust this result.")
    if progress < 1:
        return result(Verdict.TOO_EARLY,
                      f"Only {progress:.0%} of the planned {planned_per_arm:,} visitors per arm so far. "
                      "Deciding now would inflate the chance of a false winner.")

    checked = []
    for name, (g_control, g_treatment) in (guardrails or {}).items():
        g = compare(g_control, g_treatment, alpha=alpha)
        checked.append(GuardrailResult(name, g, failed=g.p_value < alpha and g.diff < 0))
    if revenue is not None:
        r = compare_means(*revenue, alpha=alpha)
        checked.append(GuardrailResult("revenue per visitor", r, failed=r.p_value < alpha and r.diff < 0))
    failed = [g for g in checked if g.failed]
    if failed:
        def change(g: GuardrailResult) -> str:
            c = g.comparison
            rel = c.relative_change if isinstance(c, MeanComparison) else c.relative_lift
            return f"{g.name} ({rel:+.1%}, {fmt_p(c.p_value)})"
        names = ", ".join(change(g) for g in failed)
        return result(Verdict.GUARDRAIL_FAIL,
                      f"The variant significantly hurt {names}, so it shouldn't ship whatever the main "
                      f"result (conversion {comparison.relative_lift:+.1%}).", checked)

    lift = f"{comparison.relative_lift:+.1%} ({fmt_p(comparison.p_value)})"
    if comparison.p_value < alpha:
        if comparison.diff > 0:
            return result(Verdict.WINNER, f"The variant converted better: {lift}.", checked)
        return result(Verdict.LOSER, f"The variant converted worse: {lift}.", checked)
    return result(Verdict.NO_EFFECT,
                  f"No significant difference at the planned sample size: {lift}. Any real effect is "
                  "probably smaller than the test was designed to detect.", checked)
