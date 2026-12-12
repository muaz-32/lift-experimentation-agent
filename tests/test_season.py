"""M5: seasons run week after week, remember through the notebook, and are scored on real money."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from lift.data import funnel
from lift.live import LiveError, LiveStore
from lift.live.season import (NOTEBOOK_LIMIT, AgentPolicy, ChecklistPolicy, Season, WeekResult,
                              score_markdown, score_season)
from lift.live.store import FIX_DAYS
from lift.live.value import expected_daily_revenue
from lift.sim import StoreConfig, simulate

from test_analyst import Scripted

SCENARIO = Path(__file__).parent.parent / "scenarios" / "season-shop.json"


class Idle:
    """A policy that does nothing at all."""
    name = "idle"

    def week(self, season):
        return WeekResult("done")


def test_expected_revenue_matches_the_simulator():
    cfg = StoreConfig.load(SCENARIO)
    cfg.per_day_rng = True
    sim = simulate(cfg)
    orders = sim.orders.merge(sim.sessions[["session_id", "day"]])
    actual = orders.revenue.sum()
    expected = expected_daily_revenue(cfg, range(cfg.days)).sum()
    assert actual / expected == pytest.approx(1.0, abs=0.02)


def test_doing_nothing_is_worth_nothing(tmp_path):
    season = Season.create(SCENARIO, tmp_path / "s", weeks=3, policy="checklist")
    for _ in range(3):
        season.run_week(Idle())
    s = score_season(season)
    assert season.done and s["value"] == pytest.approx(0, abs=1e-6)
    assert s["oracle"] > s["ship_all"] > 0
    with pytest.raises(ValueError, match="season is over"):
        season.run_week(Idle())


def test_checklist_season_ships_only_real_gains(tmp_path):
    season = Season.create(SCENARIO, tmp_path / "s", weeks=10, policy="checklist")
    while not season.done:
        season.run_week(ChecklistPolicy())
    s = score_season(season)
    assert s["harmful_shipped"] == [] and s["shipped"]
    assert s["ship_all"] < s["value"] < s["oracle"]
    assert all(p["reported_day"] is None for p in s["problems"])  # it never looks for problems
    table = score_markdown([s])
    assert "Checklist, no AI" in table and "Oracle" in table


def test_ideas_arrive_over_time(tmp_path):
    store = LiveStore.create(SCENARIO, tmp_path / "shop", start_day=14)
    assert "wallet-pay" not in {i.id for i in store.available_ideas()}
    with pytest.raises(LiveError, match="no idea 'wallet-pay'"):
        store.plan("wallet-pay")
    store.advance(14)
    assert "wallet-pay" in {i.id for i in store.available_ideas()}
    store.plan("wallet-pay")


def test_real_problems_get_fixed_and_false_alarms_dont(tmp_path):
    store = LiveStore.create(SCENARIO, tmp_path / "shop", start_day=14)
    assert "nothing broken" in store.file_ticket("payment", {"browser": "safari"}, "too early: not broken yet")
    store.advance(26)  # day 40: payment has been broken for Safari since day 30
    con = store.connect()
    try:
        broken = funnel(con, days=(31, 39), where={"browser": ["safari"]})[5].rate_from_previous
    finally:
        con.close()
    before = [list(r) for r in store.connect().execute("SELECT day, count(*) FROM sessions GROUP BY day ORDER BY day").fetchall()]
    out = store.file_ticket("payment", {"browser": "safari", "device": "mobile"}, "safari payments fail")
    assert "real fault" in out and f"day {40 + FIX_DAYS}" in out
    assert "already reported" in store.file_ticket("payment", {"browser": "safari"}, "again")
    store.advance(10)
    con = store.connect()
    try:
        fixed = funnel(con, days=(40 + FIX_DAYS, 49), where={"browser": ["safari"]})[5].rate_from_previous
        after = [list(r) for r in con.execute("SELECT day, count(*) FROM sessions WHERE day < 40 GROUP BY day ORDER BY day").fetchall()]
    finally:
        con.close()
    assert fixed / broken == pytest.approx(1 / 0.55, rel=0.1)
    assert after == before  # fixing it didn't rewrite the past
    assert [t["planted"] for t in store.state["tickets"]] == [None, 0]


def submit(problems=(), experiments=()):
    return ("submit_report", {"summary": "week done", "problems": list(problems),
                              "experiments": [{"id": e, "verdict": "too_early", "recommendation": "wait"}
                                              for e in experiments]})


def test_agent_season_remembers_and_reports(tmp_path):
    season = Season.create(SCENARIO, tmp_path / "s", weeks=3, policy="agent")
    week1 = Scripted([
        [("health_check", {}), ("propose_test", {"idea_id": "simple-checkout",
                                                 "reason": "checkout recordings show drop-offs"})],
        [("update_notebook", {"text": "Testing simple-checkout (exp-1). Next: guest-checkout on cart."}),
         submit([{"step": "cart", "where": {"device": "tablet"}, "start_day": 10,
                  "description": "made up", "evidence": "none"}])],
    ])
    result = season.run_week(AgentPolicy(lambda system, specs: week1))
    assert result.status == "submitted" and "nothing broken" in result.notes[0]
    assert [e.status for e in season.store.experiments()] == ["running"]  # approved automatically
    assert (season.folder / "sessions" / "week-01.md").exists()

    season = Season(season.folder)  # resumes from disk
    week2 = Scripted([[submit(experiments=["exp-1"])]])
    season.run_week(AgentPolicy(lambda system, specs: week2))
    briefing = week2.user_messages[0]
    assert "Week 2 of 3, day 21" in briefing
    assert "exp-1 'Simplify the checkout form'" in briefing and "VERDICT" in briefing  # status in the briefing
    assert "guest-checkout" in briefing and "days to detect" in briefing        # and the backlog
    assert "simple-checkout (on" not in briefing                                 # tested ideas leave it
    assert "Testing simple-checkout (exp-1)" in briefing        # the notebook carried over
    assert "found nothing broken" in briefing                    # and what engineering said
    assert "launched exp-1" in briefing
    assert season.state["notebook"].startswith("Testing simple-checkout")  # kept when not rewritten

    s = score_season(season)
    assert s["false_alarms"] == 1 and s["weeks_done"] == 2


class Failing(Scripted):
    def next_turn(self):
        raise RuntimeError("rate limit: try again tomorrow")


def test_provider_failure_pauses_the_week(tmp_path):
    season = Season.create(SCENARIO, tmp_path / "s", weeks=2, policy="agent")
    result = season.run_week(AgentPolicy(lambda system, specs: Failing([])))
    assert result.status == "llm_error"
    again = Season(season.folder)
    assert again.state["week"] == 0 and again.store.day == 14 and again.state["sessions"] == []


def test_notebook_is_capped(tmp_path):
    season = Season.create(SCENARIO, tmp_path / "s", weeks=1, policy="agent")
    conv = Scripted([[("update_notebook", {"text": "x" * (NOTEBOOK_LIMIT + 50)})], [submit()]])
    season.run_week(AgentPolicy(lambda system, specs: conv))
    assert "cut to the first" in conv.results[0][0].content
    assert len(season.state["notebook"]) == NOTEBOOK_LIMIT


def test_season_refuses_a_used_folder(tmp_path):
    Season.create(SCENARIO, tmp_path / "s", weeks=1, policy="checklist")
    with pytest.raises(ValueError, match="already holds a store"):
        Season.create(SCENARIO, tmp_path / "s", weeks=1, policy="checklist")
    data = json.loads((tmp_path / "s" / "season.json").read_text())
    assert data["weeks"] == 1


def test_season_status_and_report_cover_only_running_tests(tmp_path):
    season = Season.create(SCENARIO, tmp_path / "s", weeks=3, policy="checklist")
    season.run_week(ChecklistPolicy())   # launches one test per step
    season.run_week(ChecklistPolicy())   # trust-badges is stopped (no effect), checkout ships
    from lift.live.season import SeasonTools
    con = season.store.connect()
    try:
        tools = SeasonTools(season.store, con, "")
        status = tools._tool_experiments_status()
        running = {e.id for e in tools._running()}
        report, err = tools.submit(type("C", (), {"arguments": {
            "summary": "x", "problems": [],
            "experiments": [{"id": e, "verdict": "too_early", "recommendation": "wait"} for e in running]}})())
    finally:
        con.close()
    assert "Running:" in status and "Finished:" in status and "VERDICT" in status
    finished_part = status.split("Finished:")[1]
    assert "VERDICT" not in finished_part and "exp-1" in finished_part
    assert err is None and report is not None


def test_season_tools_propose_and_check_health(tmp_path):
    season = Season.create(SCENARIO, tmp_path / "s", weeks=10, policy="agent")
    season.store.advance(26)  # day 40: Safari payments broke on day 30
    from lift.live.season import SPECS, SeasonTools
    con = season.store.connect()
    try:
        tools = SeasonTools(season.store, con, "")
        health = tools._tool_health_check()
        safari = tools._tool_health_check(where={"browser": "safari"})
        proposed = tools._tool_propose_test("simple-checkout", "drop-offs at the address form")
    finally:
        con.close()
    assert "'payment': REAL CHANGE (DROP) starting day 30" in safari
    assert "'home': no real change" in health
    assert "waiting for human approval" in proposed and season.store.pending()
    names = {s.name for s in SPECS}
    assert {"propose_test", "health_check", "update_notebook", "request_ship"} <= names
    assert not {"plan_experiment", "request_launch", "list_ideas"} & names
    when = next(s for s in SPECS if s.name == "when_did_it_change")
    assert "since_day" in when.parameters["properties"]
    from lift.analyst.tools import TOOL_SPECS
    assert "since_day" not in next(s for s in TOOL_SPECS if s.name == "when_did_it_change").parameters["properties"]
