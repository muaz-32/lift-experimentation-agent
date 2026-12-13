"""M4: the live store's rules hold whatever the AI does, and time behaves like time."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from lift.data import funnel
from lift.live import LiveError, LiveStore, run_session
from lift.live.operator import SPECS

from test_analyst import Scripted

SCENARIO = Path(__file__).parent.parent / "scenarios" / "live-shop.json"


def add_idea(tmp_path, **idea):
    data = json.loads(SCENARIO.read_text())
    data["ideas"].append({"title": "x", "notes": "", **idea})
    path = tmp_path / "scenario.json"
    path.write_text(json.dumps(data))
    return path


@pytest.fixture
def store(tmp_path):
    return LiveStore.create(SCENARIO, tmp_path / "shop", start_day=14)


def launch(store, idea_id, **kw):
    plan = store.plan(idea_id, **kw)
    req = store.request_launch(plan["id"], "test it")
    store.approve(req["id"])
    return f"exp-{len(store.state['experiments'])}"


def daily_counts(store, days):
    con = store.connect()
    try:
        return con.execute("SELECT day, count(*) FROM sessions WHERE day < ? GROUP BY day ORDER BY day",
                           [days]).fetchall()
    finally:
        con.close()


def test_the_past_does_not_change(store):
    before = daily_counts(store, 14)
    launch(store, "simple-checkout")
    store.advance(7)
    assert daily_counts(store, 14) == before
    assert store.day == 21


def test_nothing_launches_without_approval(store):
    plan = store.plan("simple-checkout")
    req = store.request_launch(plan["id"], "biggest drop-off")
    assert store.request_launch(plan["id"], "again")["id"] == req["id"]  # no duplicate requests
    assert store.experiments() == []
    store.advance(3)
    assert store.experiments() == []
    store.approve(req["id"])
    assert [e.status for e in store.experiments()] == ["running"]
    with pytest.raises(LiveError, match="already approved"):
        store.approve(req["id"])


def test_one_test_per_step(store):
    launch(store, "simple-checkout")
    data = json.loads(SCENARIO.read_text())
    assert any(i["step"] == "checkout" for i in data["ideas"])
    plan = store.plan("simple-checkout")
    with pytest.raises(LiveError, match="already running on 'checkout'"):
        store.request_launch(plan["id"], "again")


def test_only_winners_ship_and_shipping_lasts(store):
    checkout = launch(store, "simple-checkout")
    popup = launch(store, "discount-popup")
    store.advance(10)
    assert store.verdict(checkout).verdict.value == "winner"
    assert store.verdict(popup).verdict.value == "guardrail_fail"
    with pytest.raises(LiveError, match="only winners ship"):
        store.request_ship(popup, "more orders")
    store.approve(store.request_ship(checkout, "clear winner")["id"])
    shipped_day = store.day
    store.advance(14)
    con = store.connect()
    try:
        before = funnel(con, days=(0, 13))[4].rate_from_previous      # checkout -> payment, untouched
        after = funnel(con, days=(shipped_day, store.day - 1))[4].rate_from_previous
    finally:
        con.close()
    assert after / before == pytest.approx(1.15, abs=0.05)
    assert store.true_value_multiplier() == pytest.approx(1.15)


def test_a_change_ships_only_once(store):
    checkout = launch(store, "simple-checkout")
    store.advance(10)
    store.approve(store.request_ship(checkout, "clear winner")["id"])
    with pytest.raises(LiveError, match="already shipped on day"):
        store.request_ship(checkout, "ship it again")
    assert len(store.state["shipped"]) == 1
    assert store.true_value_multiplier() == pytest.approx(1.15)


def test_harmful_variant_is_stopped_automatically(tmp_path):
    scenario = add_idea(tmp_path, id="bad-idea", step="checkout", true_multiplier=0.6)
    store = LiveStore.create(scenario, tmp_path / "shop")
    exp = launch(store, "bad-idea")
    notes = store.advance(7)
    assert notes and "auto-stopped" in notes[0]
    assert {e.id: e.status for e in store.experiments()}[exp] == "stopped"


def test_reject_and_stop(store):
    plan = store.plan("trust-badges")
    req = store.request_launch(plan["id"], "cheap to try")
    store.reject(req["id"], "not now")
    assert store.pending() == [] and store.experiments() == []
    exp = launch(store, "trust-badges")
    store.advance(2)
    store.stop(exp, "changed our mind")
    with pytest.raises(LiveError, match="not running"):
        store.stop(exp, "again")


def test_state_survives_reopening(store):
    launch(store, "bigger-photos")
    again = LiveStore(store.folder)
    assert again.day == store.day and [e.id for e in again.experiments()] == ["exp-1"]


def test_operator_session_asks_and_never_acts_alone(store):
    script = [
        [("experiments_status", {}), ("list_ideas", {})],
        [("plan_experiment", {"idea_id": "simple-checkout"}), ("plan_experiment", {"idea_id": "bigger-photos"})],
        [("request_launch", {"plan_id": "plan-1", "reason": "checkout loses a third of visitors"}),
         ("request_launch", {"plan_id": "plan-2", "reason": "photos are a common request"})],
        [("submit_report", {"summary": "Proposed two tests.", "problems": [], "experiments": []})],
    ]
    conv = Scripted(script)
    result = run_session(lambda system, specs: conv, store)
    assert result.status == "submitted"
    assert [r["kind"] for r in store.pending()] == ["launch", "launch"]
    assert store.experiments() == []  # nothing started without a human
    assert {s.name for s in SPECS} >= {"request_launch", "request_ship", "stop_experiment", "funnel"}
    assert "experiment_result" not in {s.name for s in SPECS}


def test_operator_cannot_ship_a_loser_through_tools(store):
    popup = launch(store, "discount-popup")
    store.advance(10)
    conv = Scripted([
        [("request_ship", {"id": popup, "reason": "orders went up!"})],
        [("submit_report", {"summary": "x", "problems": [],
                            "experiments": [{"id": popup, "verdict": "guardrail_fail", "recommendation": "stop"}]})],
    ])
    run_session(lambda system, specs: conv, store)
    refused = conv.results[0][0]
    assert refused.is_error and "only winners ship" in refused.content
    assert store.pending() == []
