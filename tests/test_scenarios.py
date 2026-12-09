"""End to end: every example scenario, simulated and judged by the stats engine, gives the
verdict its hidden truth says it should. This is what the agent will be graded against."""

from __future__ import annotations

from pathlib import Path

import pytest

from lift.data import breakdown, connect, experiment_arms, funnel, revenue_per_visitor, save
from lift.sim import StoreConfig, simulate
from lift.stats import Verdict, decide, sample_size_per_arm

SCENARIOS = Path(__file__).parent.parent / "scenarios"


def load(name, tmp_path):
    config = StoreConfig.load(SCENARIOS / f"{name}.json")
    path = save(simulate(config), tmp_path / f"{name}.duckdb", store_name=config.name)
    return config, connect(path)


def verdict(con, experiment_id, min_effect=0.10):
    arms = experiment_arms(con, experiment_id)
    values = revenue_per_visitor(con, experiment_id)
    planned = sample_size_per_arm(arms["A"].arm.rate, min_effect)
    return decide(arms["A"].arm, arms["B"].arm, planned_per_arm=planned, revenue=(values["A"], values["B"])).verdict


@pytest.mark.parametrize("scenario, experiment, expected", [
    ("calm-store", "aa-check", Verdict.NO_EFFECT),
    ("mobile-safari-payment", "product-photos", Verdict.WINNER),
    ("broken-tracking", "one-page-checkout", Verdict.BROKEN_SPLIT),
    ("upsell-hurts-revenue", "cart-discount-popup", Verdict.GUARDRAIL_FAIL),
])
def test_experiment_verdicts(scenario, experiment, expected, tmp_path):
    _, con = load(scenario, tmp_path)
    assert verdict(con, experiment) is expected


def test_mobile_safari_problem_is_findable(tmp_path):
    _, con = load("mobile-safari-payment", tmp_path)
    rates = {r.segment: r.rate for r in breakdown(con, "payment", "browser", where={"device": "mobile"})}
    assert rates["safari"] < rates["chrome"] - 0.15
    after = {r.segment: r.rate for r in breakdown(con, "payment", "browser", where={"device": "mobile"},
                                                  days=(10, 27))}
    before = {r.segment: r.rate for r in breakdown(con, "payment", "browser", where={"device": "mobile"},
                                                   days=(0, 9))}
    assert before["safari"] > 0.8 and after["safari"] < 0.6  # it started on day 10


def test_checkout_break_is_findable(tmp_path):
    _, con = load("checkout-broke-day-14", tmp_path)
    before = funnel(con, days=(0, 13))[4].rate_from_previous  # checkout -> payment
    after = funnel(con, days=(14, 27))[4].rate_from_previous
    assert after < before * 0.8


def test_every_scenario_file_loads():
    files = sorted(SCENARIOS.glob("*.json"))
    assert len(files) >= 5
    for f in files:
        config = StoreConfig.load(f)
        assert config.name == f.stem and config.description
