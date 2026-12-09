"""The stats engine, checked against textbook values, scipy, and simulated experiments."""

from __future__ import annotations

import numpy as np
import pytest
from scipy.stats import chi2_contingency, false_discovery_control

from lift.stats import (
    Arm,
    Verdict,
    benjamini_hochberg,
    compare,
    decide,
    duration_days,
    sample_size_per_arm,
    srm_check,
)

RNG = np.random.default_rng(20261209)


# -- sample size ------------------------------------------------------------------------

def test_sample_size_textbook_value():
    # 10% -> 12% (a +20% relative lift), alpha 0.05 two-sided, 80% power:
    # the standard two-proportion (Fleiss) formula gives 3,841 per arm.
    assert sample_size_per_arm(0.10, 0.20) == 3841
    assert sample_size_per_arm(0.10, 0.02, relative=False) == 3841


def test_sample_size_grows_for_smaller_effects_and_more_power():
    assert sample_size_per_arm(0.10, 0.10) > 4 * sample_size_per_arm(0.10, 0.20) * 0.9
    assert sample_size_per_arm(0.10, 0.20, power=0.9) > sample_size_per_arm(0.10, 0.20)


def test_sample_size_has_the_promised_power():
    """Simulate many experiments with a real +20% effect at the recommended size:
    about 80% of them should come out significant."""
    n = sample_size_per_arm(0.10, 0.20)
    runs = 3000
    a = RNG.binomial(n, 0.10, runs)
    b = RNG.binomial(n, 0.12, runs)
    detected = sum(compare(Arm(n, int(x)), Arm(n, int(y))).p_value < 0.05 for x, y in zip(a, b))
    assert 0.77 <= detected / runs <= 0.83


@pytest.mark.parametrize("baseline, effect", [(0, 0.1), (1, 0.1), (0.1, 0), (0.9, 0.2)])
def test_sample_size_rejects_impossible_inputs(baseline, effect):
    with pytest.raises(ValueError):
        sample_size_per_arm(baseline, effect)


def test_duration():
    assert duration_days(3841, daily_visitors=1000) == 8
    assert duration_days(3841, daily_visitors=1000, traffic_share=0.5) == 16


# -- comparing two arms -------------------------------------------------------------------

def test_compare_matches_scipy_chi_square():
    """A pooled two-proportion z-test is the same test as a 2x2 chi-square without correction."""
    control, treatment = Arm(5000, 500), Arm(5000, 560)
    result = compare(control, treatment)
    chi2, p, _, _ = chi2_contingency([[500, 4500], [560, 4440]], correction=False)
    assert result.z ** 2 == pytest.approx(chi2)
    assert result.p_value == pytest.approx(p)
    assert result.diff == pytest.approx(0.012)
    assert result.relative_lift == pytest.approx(0.12)


def test_confidence_interval_covers_the_truth_95_percent_of_the_time():
    n, p_a, p_b, runs = 4000, 0.10, 0.11, 2000
    a = RNG.binomial(n, p_a, runs)
    b = RNG.binomial(n, p_b, runs)
    covered = 0
    for x, y in zip(a, b):
        c = compare(Arm(n, int(x)), Arm(n, int(y)))
        covered += c.ci_low <= p_b - p_a <= c.ci_high
    assert 0.935 <= covered / runs <= 0.965


def test_aa_tests_give_five_percent_false_positives():
    """With no real difference, p < 0.05 should happen about 5% of the time, and no more."""
    n, runs = 4000, 4000
    a = RNG.binomial(n, 0.10, runs)
    b = RNG.binomial(n, 0.10, runs)
    false_wins = sum(compare(Arm(n, int(x)), Arm(n, int(y))).p_value < 0.05 for x, y in zip(a, b))
    assert 0.04 <= false_wins / runs <= 0.06


def test_peeking_inflates_false_winners():
    """Why the decision refuses to call results early: checking an A/A test every day and
    stopping at the first p < 0.05 produces far more than 5% false winners."""
    days, per_day, runs = 20, 200, 1500
    stopped_early = 0
    for _ in range(runs):
        a = RNG.binomial(per_day, 0.10, days).cumsum()
        b = RNG.binomial(per_day, 0.10, days).cumsum()
        n = per_day * np.arange(1, days + 1)
        if any(compare(Arm(int(k), int(x)), Arm(int(k), int(y))).p_value < 0.05 for k, x, y in zip(n, a, b)):
            stopped_early += 1
    assert stopped_early / runs > 0.15


def test_arm_validation():
    with pytest.raises(ValueError):
        Arm(10, 11)
    with pytest.raises(ValueError):
        compare(Arm(0, 0), Arm(10, 1))


# -- sample ratio mismatch -----------------------------------------------------------------

def test_srm_clean_split():
    assert not srm_check((5000, 5000)).mismatch
    assert not srm_check((50_500, 49_500)).mismatch  # p ~ 0.0016: suspicious, not conclusive


def test_srm_broken_split():
    result = srm_check((5000, 4500))
    assert result.mismatch and result.p_value < 1e-6


def test_srm_uneven_planned_split():
    assert not srm_check((9000, 1000), (0.9, 0.1)).mismatch
    assert srm_check((5000, 5000), (0.9, 0.1)).mismatch


# -- many comparisons at once ----------------------------------------------------------------

@pytest.mark.parametrize("p_values, expected", [
    ([0.01, 0.02, 0.03, 0.2], [True, True, True, False]),
    ([0.005, 0.04, 0.03, 0.01], [True, True, True, True]),
    ([0.04, 0.045, 0.5], [False, False, False]),
])
def test_benjamini_hochberg_decisions(p_values, expected):
    assert benjamini_hochberg(p_values)[0] == expected


def test_benjamini_hochberg_matches_scipy():
    p = RNG.uniform(0, 0.2, 30)
    _, adjusted = benjamini_hochberg(p)
    assert adjusted == pytest.approx(list(false_discovery_control(p, method="bh")))


def test_segment_fishing_is_controlled():
    """Twenty segments with no real effect: raw p < 0.05 finds 'winners' often; after BH, rarely."""
    rng = np.random.default_rng(7)  # its own seed, so other tests can't shift its sample
    runs, raw_hits, adjusted_hits = 2000, 0, 0
    for _ in range(runs):
        a, b = rng.binomial(2000, 0.1, 20), rng.binomial(2000, 0.1, 20)
        p = [compare(Arm(2000, int(x)), Arm(2000, int(y))).p_value for x, y in zip(a, b)]
        raw_hits += any(x < 0.05 for x in p)
        adjusted_hits += any(benjamini_hochberg(p)[0])
    assert raw_hits / runs > 0.5
    # Theory says ~5%; with 2,000 runs the noise is about +/-1 point.
    assert adjusted_hits / runs < 0.07


# -- the verdict ------------------------------------------------------------------------------

def test_verdict_too_early_even_if_it_looks_great():
    d = decide(Arm(500, 50), Arm(500, 80), planned_per_arm=3841)
    assert d.verdict is Verdict.TOO_EARLY and d.comparison.p_value < 0.05
    assert "13%" in d.reason


def test_verdict_broken_split_wins_over_everything():
    d = decide(Arm(5000, 500), Arm(4400, 600), planned_per_arm=1000)
    assert d.verdict is Verdict.BROKEN_SPLIT


def test_verdict_winner_loser_no_effect():
    assert decide(Arm(4000, 400), Arm(4000, 480), planned_per_arm=3841).verdict is Verdict.WINNER
    assert decide(Arm(4000, 480), Arm(4000, 400), planned_per_arm=3841).verdict is Verdict.LOSER
    assert decide(Arm(4000, 400), Arm(4000, 410), planned_per_arm=3841).verdict is Verdict.NO_EFFECT


def test_verdict_guardrail():
    d = decide(
        Arm(4000, 400), Arm(4000, 480), planned_per_arm=3841,
        guardrails={"refund rate": (Arm(400, 20), Arm(480, 20)),  # refunds don't change: fine
                    "orders kept": (Arm(400, 390), Arm(480, 420))},  # far more cancellations: fail
    )
    assert d.verdict is Verdict.GUARDRAIL_FAIL
    assert "orders kept" in d.reason and "refund rate" not in d.reason


# -- revenue per visitor ------------------------------------------------------------------------

from lift.stats import compare_means  # noqa: E402


def revenue_sample(rng, n, buy_rate, median):
    """Realistic revenue per visitor: mostly zeros, then a long tail of order values."""
    bought = rng.random(n) < buy_rate
    return np.where(bought, rng.lognormal(np.log(median), 0.6, n), 0.0)


def test_revenue_test_false_positive_rate():
    rng = np.random.default_rng(3)
    runs = 2000
    hits = sum(compare_means(revenue_sample(rng, 3000, 0.07, 35), revenue_sample(rng, 3000, 0.07, 35)).p_value < 0.05
               for _ in range(runs))
    assert 0.035 <= hits / runs <= 0.065


def test_revenue_test_finds_a_real_drop():
    rng = np.random.default_rng(4)
    r = compare_means(revenue_sample(rng, 20000, 0.07, 35), revenue_sample(rng, 20000, 0.07, 28))
    assert r.p_value < 0.001 and r.relative_change == pytest.approx(-0.2, abs=0.05)


def test_more_orders_but_less_money_is_not_a_winner():
    rng = np.random.default_rng(5)
    control = revenue_sample(rng, 6000, 0.40, 40)
    treatment = revenue_sample(rng, 6000, 0.44, 30)  # +10% buyers, -25% order value
    d = decide(Arm(6000, int((control > 0).sum())), Arm(6000, int((treatment > 0).sum())),
               planned_per_arm=5000, revenue=(control, treatment))
    assert d.comparison.relative_lift > 0 and d.comparison.p_value < 0.05
    assert d.verdict is Verdict.GUARDRAIL_FAIL and "revenue per visitor" in d.reason


def test_p_value_formatting():
    from lift.stats.decision import fmt_p
    assert fmt_p(0.0000001) == "p < 0.001" and fmt_p(0.0123) == "p = 0.012"
