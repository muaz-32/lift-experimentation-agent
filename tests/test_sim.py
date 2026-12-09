"""The simulator and data store: planted truth shows up in the data, and nothing else leaks in."""

from __future__ import annotations

from datetime import date

import pytest

from lift.data import breakdown, connect, daily_sessions, experiment_arms, funnel, list_experiments, save
from lift.sim import STEPS, Effect, Experiment, StoreConfig, simulate
from lift.stats import Verdict, decide, sample_size_per_arm


def build(tmp_path, **kwargs):
    defaults = dict(name="test", daily_noise=0.0, segment_effects=[])
    config = StoreConfig(**{**defaults, **kwargs})
    path = save(simulate(config), tmp_path / f"{config.name}.duckdb", store_name=config.name)
    return config, connect(path)


def test_same_seed_same_data():
    config = StoreConfig(name="a", days=5)
    first, second = simulate(config), simulate(config)
    assert first.sessions.equals(second.sessions) and first.events.equals(second.events)
    assert not simulate(config, seed=99).sessions.equals(first.sessions)


def test_funnel_matches_the_configured_rates(tmp_path):
    config, con = build(tmp_path, days=14, daily_sessions=6000)
    steps = funnel(con)
    assert [s.step for s in steps] == list(STEPS)
    for s, step in zip(steps[1:], STEPS[:-1]):
        assert s.rate_from_previous == pytest.approx(config.base_rates[step], abs=0.015)


def test_weekends_are_quieter(tmp_path):
    _, con = build(tmp_path, days=28, daily_sessions=3000)
    by_weekday = {}
    for day, n in daily_sessions(con):
        by_weekday.setdefault(date.fromisoformat(day).weekday(), []).append(n)
    weekday = sum(sum(by_weekday[d]) for d in range(5)) / 20
    weekend = sum(sum(by_weekday[d]) for d in (5, 6)) / 8
    assert weekend < 0.85 * weekday


def test_planted_leak_is_visible_only_where_planted(tmp_path):
    leak = Effect("payment", 0.6, {"device": "mobile", "browser": "safari"}, label="mobile Safari payments fail")
    config, con = build(tmp_path, days=28, daily_sessions=5000, planted=[leak])
    mobile = {r.segment: r.rate for r in breakdown(con, "payment", "browser", where={"device": "mobile"})}
    desktop = {r.segment: r.rate for r in breakdown(con, "payment", "browser", where={"device": "desktop"})}
    base = config.base_rates["payment"]
    assert mobile["safari"] == pytest.approx(base * 0.6, abs=0.03)
    assert mobile["chrome"] == pytest.approx(base, abs=0.02)
    assert desktop["safari"] == pytest.approx(base, abs=0.02)


def test_leak_that_starts_later(tmp_path):
    leak = Effect("checkout", 0.5, start_day=14, label="checkout broke on day 14")
    config, con = build(tmp_path, days=28, daily_sessions=4000, planted=[leak])
    before = funnel(con, days=(0, 13))[step_index("payment")].rate_from_previous
    after = funnel(con, days=(14, 27))[step_index("payment")].rate_from_previous
    assert before == pytest.approx(config.base_rates["checkout"], abs=0.02)
    assert after == pytest.approx(config.base_rates["checkout"] * 0.5, abs=0.02)


def step_index(step):
    return STEPS.index(step)


def test_bots_never_go_past_home_and_are_excluded_by_default(tmp_path):
    _, con = build(tmp_path, days=7, bot_share=0.2)
    with_bots = funnel(con, include_bots=True)
    without = funnel(con)
    assert with_bots[0].sessions > without[0].sessions
    assert with_bots[1].sessions == without[1].sessions


def test_hidden_truth_never_reaches_the_data(tmp_path):
    leak = Effect("payment", 0.6, label="SECRET-LEAK")
    exp = Experiment("exp1", "product", true_multiplier=1.2345678, revenue_multiplier=0.8765432,
                     description="New product photos")
    _, con = build(tmp_path, days=3, planted=[leak], experiments=[exp])
    tables = {row[0] for row in con.execute("SHOW TABLES").fetchall()}
    assert tables == {"sessions", "events", "orders", "assignments", "experiments", "store_info"}
    for table in tables:
        dump = str(con.execute(f"SELECT * FROM {table}").fetchall())
        assert "SECRET-LEAK" not in dump and "1.2345678" not in dump and "0.8765432" not in dump
    experiment = list_experiments(con)[0]
    assert experiment["description"] == "New product photos"
    assert not any("multiplier" in key or "loss" in key for key in experiment)


def test_real_effect_is_found_with_enough_traffic(tmp_path):
    exp = Experiment("photos", "product", true_multiplier=1.20)
    _, con = build(tmp_path, days=28, daily_sessions=4000, experiments=[exp])
    arms = experiment_arms(con, "photos")
    a, b = arms["A"].arm, arms["B"].arm
    assert b.rate / a.rate == pytest.approx(1.20, abs=0.06)  # the funnel after product dilutes nothing here
    planned = sample_size_per_arm(a.rate, 0.10)
    assert decide(a, b, planned_per_arm=min(planned, a.visitors)).verdict is Verdict.WINNER


def test_aa_experiment_is_not_a_winner(tmp_path):
    exp = Experiment("aa", "home", true_multiplier=1.0)
    _, con = build(tmp_path, days=14, daily_sessions=3000, experiments=[exp])
    arms = experiment_arms(con, "aa")
    d = decide(arms["A"].arm, arms["B"].arm, planned_per_arm=arms["A"].arm.visitors)
    assert d.verdict in (Verdict.NO_EFFECT, Verdict.TOO_EARLY)


def test_tracking_bug_is_caught_as_broken_split(tmp_path):
    exp = Experiment("buggy", "cart", true_multiplier=1.0, logging_loss_b=0.08)
    _, con = build(tmp_path, days=21, daily_sessions=3000, experiments=[exp])
    arms = experiment_arms(con, "buggy")
    d = decide(arms["A"].arm, arms["B"].arm, planned_per_arm=100)
    assert d.verdict is Verdict.BROKEN_SPLIT


def test_revenue_effect_shows_up(tmp_path):
    exp = Experiment("upsell", "cart", true_multiplier=1.0, revenue_multiplier=1.3)
    _, con = build(tmp_path, days=28, daily_sessions=4000, experiments=[exp])
    arms = experiment_arms(con, "upsell")
    per_order_a = arms["A"].revenue / arms["A"].orders
    per_order_b = arms["B"].revenue / arms["B"].orders
    assert per_order_b / per_order_a == pytest.approx(1.3, abs=0.1)


def test_experiment_only_counts_exposed_visitors(tmp_path):
    exp = Experiment("checkout-copy", "checkout")
    _, con = build(tmp_path, days=7, experiments=[exp])
    exposed = sum(a.arm.visitors for a in experiment_arms(con, "checkout-copy").values())
    reached_checkout = funnel(con)[step_index("checkout")].sessions
    assert exposed == reached_checkout


@pytest.mark.parametrize("kwargs, message", [
    (dict(base_rates={"home": 0.5}), "base_rates"),
    (dict(weekday_factors=[1, 1]), "weekday"),
    (dict(experiments=[Experiment("x", "cart"), Experiment("x", "home")]), "unique"),
])
def test_config_validation(kwargs, message):
    with pytest.raises(ValueError, match=message):
        StoreConfig(name="bad", **kwargs)


def test_filters_are_safe(tmp_path):
    _, con = build(tmp_path, days=2)
    with pytest.raises(ValueError):
        funnel(con, where={"device; DROP TABLE sessions": "x"})
    with pytest.raises(ValueError):
        breakdown(con, "purchase", "device")
    assert funnel(con, where={"device": "it's; DROP TABLE sessions --"})[0].sessions == 0
    assert con.execute("SELECT count(*) FROM sessions").fetchone()[0] > 0
