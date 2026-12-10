"""The analyst loop, its tools, its report checks and the grader, driven by a scripted fake model."""

from __future__ import annotations

from pathlib import Path

import pytest

from lift.analyst import AnalystTools, Report, parse_report, run_analyst, to_markdown
from lift.analyst.grading import grade
from lift.data import connect, save
from lift.llm import Conversation, ModelTurn, ToolCall, ToolResult, ToolSpec
from lift.sim import StoreConfig, simulate

SCENARIOS = Path(__file__).parent.parent / "scenarios"


class Scripted(Conversation):
    model = "scripted"

    def __init__(self, script):
        self.script = list(script)
        self.user_messages: list[str] = []
        self.results: list[list[ToolResult]] = []
        self.compacted = 0

    def add_user_message(self, text):
        self.user_messages.append(text)

    def next_turn(self):
        calls = self.script.pop(0)
        n = len(self.results)
        return ModelTurn("", [ToolCall(f"c{n}_{i}", name, args) for i, (name, args) in enumerate(calls)],
                         "tool_use" if calls else "end")

    def add_tool_results(self, results):
        self.results.append(results)

    def compact(self, keep_last):
        self.compacted += 1


def factory(conv):
    def make(system: str, tools: list[ToolSpec]) -> Conversation:
        assert {t.name for t in tools} >= {"overview", "when_did_it_change", "submit_report"}
        return conv
    return make


@pytest.fixture(scope="module")
def safari(tmp_path_factory):
    config = StoreConfig.load(SCENARIOS / "mobile-safari-payment.json")
    path = save(simulate(config), tmp_path_factory.mktemp("s") / "safari.duckdb", store_name=config.name)
    return config, connect(path)


@pytest.fixture(scope="module")
def calm(tmp_path_factory):
    config = StoreConfig.load(SCENARIOS / "calm-store.json")
    path = save(simulate(config), tmp_path_factory.mktemp("c") / "calm.duckdb", store_name=config.name)
    return config, connect(path)


SAFARI_PROBLEM = {"step": "payment", "where": {"device": "mobile", "browser": "safari"}, "start_day": 10,
                  "description": "Payments fail far more often on mobile Safari.",
                  "evidence": "89.1% -> 46.4% from day 10"}
PHOTOS = {"id": "product-photos", "verdict": "winner", "recommendation": "Ship the bigger photos."}

CAREFUL = [
    [("overview", {}), ("funnel", {})],
    [("compare_segments", {"step": "payment", "by": "device"})],
    [("compare_segments", {"step": "payment", "by": "browser", "where": {"device": "mobile"}})],
    [("when_did_it_change", {"step": "payment", "where": {"device": "mobile", "browser": "safari"}})],
    [("experiment_result", {"id": "product-photos"})],
    [("submit_report", {"summary": "Mobile Safari payments broke on day 10. Bigger photos work.",
                        "problems": [SAFARI_PROBLEM], "experiments": [PHOTOS],
                        "notes": ["Mobile visitors always add to cart less: normal."]})],
]


# -- tools ------------------------------------------------------------------------------------

def test_tools_find_the_planted_problem(safari):
    _, con = safari
    t = AnalystTools(con)
    out = t.execute(ToolCall("1", "when_did_it_change",
                             {"step": "payment", "where": {"device": "mobile", "browser": "safari"}})).content
    assert "REAL CHANGE starting day 10" in out
    normal = t.execute(ToolCall("2", "when_did_it_change", {"step": "product", "where": {"device": "mobile"}})).content
    assert "no meaningful change" in normal
    assert "VERDICT winner" in t.execute(ToolCall("3", "experiment_result", {"id": "product-photos"})).content


@pytest.mark.parametrize("name, args, message", [
    ("compare_segments", {"step": "purchase", "by": "device"}, "no next step"),
    ("compare_segments", {"step": "cart", "by": "colour"}, "can't break down"),
    ("funnel", {"where": {"email": "x"}}, "can't filter"),
    ("funnel", {"days": [5, 99]}, "days must be"),
    ("experiment_result", {"id": "nope"}, "no experiment"),
    ("funnel", {"bogus": 1}, "Bad arguments"),
    ("drop_tables", {}, "Unknown tool"),
])
def test_tool_errors_go_back_to_the_model(safari, name, args, message):
    result = AnalystTools(safari[1]).execute(ToolCall("1", name, args))
    assert result.is_error and message in result.content


# -- report validation ------------------------------------------------------------------------

@pytest.mark.parametrize("args, message", [
    ({"problems": [], "experiments": [PHOTOS]}, "summary"),
    ({"summary": "x", "problems": [{**SAFARI_PROBLEM, "step": "purchase"}], "experiments": [PHOTOS]}, "step"),
    ({"summary": "x", "problems": [{**SAFARI_PROBLEM, "where": {"os": "ios"}}], "experiments": [PHOTOS]}, "unknown keys"),
    ({"summary": "x", "problems": [], "experiments": [{**PHOTOS, "verdict": "great"}]}, "verdict"),
    ({"summary": "x", "problems": [], "experiments": []}, "missing: product-photos"),
])
def test_report_validation(args, message):
    with pytest.raises(ValueError, match=message):
        parse_report(args, {"product-photos"})


def test_markdown():
    report = parse_report({"summary": "All good.", "problems": [SAFARI_PROBLEM], "experiments": [PHOTOS]},
                          {"product-photos"})
    md = to_markdown(report, "shop")
    assert "# Weekly analysis: shop" in md and "device=mobile, browser=safari, since day 10" in md
    assert Report.from_dict(report.to_dict()) == report


# -- the loop and the grade ------------------------------------------------------------------------

def test_careful_analyst_gets_a_perfect_grade(safari):
    config, con = safari
    conv = Scripted(CAREFUL)
    result = run_analyst(factory(conv), con)
    assert result.status == "submitted" and result.steps == len(CAREFUL)
    assert conv.compacted == len(CAREFUL)  # old outputs trimmed every step
    g = grade(result.report, config, con)
    assert g.found == 1 and g.problems[0].exact_segment and g.problems[0].timing_ok
    assert not g.false_alarms and g.experiments_correct == 1 and g.perfect


def test_sloppy_analyst_is_graded_down(safari):
    config, con = safari
    sloppy = {"summary": "Several problems.", "experiments": [{**PHOTOS, "verdict": "no_effect"}], "problems": [
        {**SAFARI_PROBLEM, "where": {"browser": "safari"}, "start_day": 2},           # too broad, wrong day
        {"step": "product", "where": {"device": "mobile"}, "description": "Mobile adds to cart less",
         "evidence": "-21%"},                                                           # normal gap, not a problem
    ]}
    result = run_analyst(factory(Scripted([[("submit_report", sloppy)]])), con)
    g = grade(result.report, config, con)
    p = g.problems[0]
    assert p.found and not p.exact_segment and not p.timing_ok
    assert len(g.false_alarms) == 1 and g.false_alarms[0].step == "product"
    assert g.experiments_correct == 0 and not g.perfect
    assert "FALSE ALARM" in g.summary() and "WRONG" in g.summary()


def test_too_broad_a_segment_does_not_count(safari):
    config, con = safari
    everyone = {"summary": "x", "experiments": [PHOTOS], "problems": [{**SAFARI_PROBLEM, "where": {}}]}
    g = grade(run_analyst(factory(Scripted([[("submit_report", everyone)]])), con).report, config, con)
    assert g.found == 0 and len(g.false_alarms) == 1


def test_calm_store_quiet_report_is_perfect(calm):
    config, con = calm
    quiet = {"summary": "Nothing wrong.", "problems": [],
             "experiments": [{"id": "aa-check", "verdict": "no_effect", "recommendation": "Fine."}]}
    g = grade(run_analyst(factory(Scripted([[("submit_report", quiet)]])), con).report, config, con)
    assert g.perfect and not g.problems


def test_invalid_report_is_sent_back(safari):
    _, con = safari
    conv = Scripted([
        [("submit_report", {"summary": "x", "problems": [], "experiments": []})],
        [("submit_report", {"summary": "x", "problems": [], "experiments": [PHOTOS]})],
    ])
    result = run_analyst(factory(conv), con)
    assert conv.results[0][0].is_error and "missing: product-photos" in conv.results[0][0].content
    assert result.status == "submitted" and result.steps == 2


def test_idle_and_step_limits(safari):
    _, con = safari
    assert run_analyst(factory(Scripted([[], [], []])), con).status == "no_tool_calls"
    conv = Scripted([[("overview", {})]] * 4)
    result = run_analyst(factory(conv), con, max_steps=4)
    assert result.status == "max_steps" and result.report is None
    assert "call submit_report soon" in conv.results[0][-1].content  # 3 steps left


def test_request_too_large_is_reported(safari):
    class TooBig(Exception):
        status_code = 413

    class Overflow(Scripted):
        def next_turn(self):
            raise TooBig("Request too large")

    assert run_analyst(factory(Overflow([])), safari[1]).status == "context_limit"


def test_restating_a_root_cause_is_a_duplicate_not_a_false_alarm(safari):
    config, con = safari
    restated = {"summary": "x", "experiments": [PHOTOS], "problems": [
        SAFARI_PROBLEM,
        {**SAFARI_PROBLEM, "where": {"device": "mobile"}},    # broader view of the same failure
        {**SAFARI_PROBLEM, "where": {"browser": "safari"}},
        {"step": "cart", "where": {"device": "tablet"}, "start_day": 5, "description": "made up", "evidence": "-"},
    ]}
    g = grade(run_analyst(factory(Scripted([[("submit_report", restated)]])), con).report, config, con)
    assert g.found == 1 and g.problems[0].exact_segment
    assert len(g.duplicates) == 2 and len(g.false_alarms) == 1 and not g.perfect
    assert "DUPLICATE" in g.summary() and "FALSE ALARM" in g.summary()
