"""LiftBench: generated stores are fair and hide their answers; chat mode and the runner work."""

from __future__ import annotations

import json

import pytest

from lift.bench import generate as gen
from lift.bench.chat import analytics_export, run_chat
from lift.bench.runner import run_bench, store_db, summarize, write_report
from lift.data import connect
from lift.sim import StoreConfig

from test_analyst import Scripted


@pytest.fixture(scope="module")
def bench_dir(tmp_path_factory):
    folder = tmp_path_factory.mktemp("bench")
    gen.write(gen.generate(4, seed=3), folder / "scenarios")
    return folder


def scenarios(bench_dir):
    return sorted((bench_dir / "scenarios").glob("*.json"))


def test_generation_is_deterministic_and_balanced():
    a = [gen.to_json(c) for c in gen.generate(4, seed=5)]
    b = [gen.to_json(c) for c in gen.generate(4, seed=5)]
    assert a == b
    kinds = [c.name.split("-", 2)[2] for c in gen.generate(4, seed=5)]
    assert kinds == ["segment", "two-segment", "global", "calm"]


def test_generated_stores_are_fair(bench_dir):
    for path in scenarios(bench_dir):
        config = StoreConfig.load(path)
        kinds = {e.id: config.description.split(f"{e.id} = ")[1].split(" ")[0] for e in config.experiments}
        assert gen._check(config, kinds) is None


def test_answers_are_not_visible_to_the_analyst(bench_dir):
    for path in scenarios(bench_dir):
        config = StoreConfig.load(path)
        con = connect(store_db(path, bench_dir / "data"))
        visible = str(con.execute("SELECT * FROM experiments").fetchall()) + str(
            con.execute("SELECT * FROM store_info").fetchall())
        for word in gen.EXPERIMENT_KINDS:
            assert word not in visible.lower()
        assert "got worse" not in visible
        con.close()


def test_export_fits_a_small_request(bench_dir):
    con = connect(store_db(scenarios(bench_dir)[0], bench_dir / "data"))
    text = analytics_export(con)
    assert "# Daily funnel by device" in text and "# Experiments" in text
    assert len(text) < 12_000  # well under an 8,000-token request with prompt and tools


def answer_for(path):
    """A correct report written from the hidden truth (what a perfect analyst would submit)."""
    config = StoreConfig.load(path)
    con = connect(store_db(path, path.parent.parent / "data"))
    from lift.analyst.tools import judge_experiment
    report = {
        "summary": "Done.",
        "problems": [{"step": p.step, "where": p.where, "start_day": p.start_day,
                      "description": p.label, "evidence": "tool"} for p in config.planted],
        "experiments": [{"id": e.id, "verdict": judge_experiment(con, e.id)[0].verdict.value,
                         "recommendation": "-"} for e in config.experiments],
    }
    con.close()
    return report


def perfect_factory(paths):
    queue = [Scripted([[("submit_report", answer_for(p))]]) for p in paths]
    return lambda system, tools: queue.pop(0)


def test_chat_mode_one_shot(bench_dir):
    path = scenarios(bench_dir)[0]
    con = connect(store_db(path, bench_dir / "data"))
    conv = Scripted([[("submit_report", {"summary": "x", "problems": [], "experiments": []})],
                     [("submit_report", answer_for(path))]])
    result = run_chat(lambda s, t: conv, con)
    assert result.status == "submitted" and result.steps == 2
    assert "Here is my store's analytics export" in conv.user_messages[0]
    assert conv.results[0][0].is_error


@pytest.mark.parametrize("mode", ["agent", "chat"])
def test_runner_grades_resumes_and_reports(bench_dir, tmp_path, mode):
    paths = scenarios(bench_dir)
    kwargs = dict(mode=mode, model_label="scripted/model", results_dir=tmp_path / "results",
                  data_dir=bench_dir / "data", runs_dir=tmp_path / "runs", log=lambda m: None)
    out = run_bench(paths, factory=perfect_factory(paths), **kwargs)
    s = summarize(json.loads(out.read_text()))
    assert s["stores"] == 4 and s["found"] == s["planted"] == 3
    assert s["false_alarms"] == 0 and s["experiments_correct"] == s["experiments"] and s["perfect"] == 4
    run_bench(paths, factory=lambda s, t: Scripted([]), **kwargs)  # resume: nothing left, no model calls
    text = write_report(tmp_path / "results", paths, tmp_path / "RESULTS.md")
    assert f"| {mode} | `scripted/model` | 4 | 3/3 (100%)" in text


def test_runner_stops_at_rate_limit(bench_dir, tmp_path):
    class Limited(Scripted):
        def next_turn(self):
            raise RuntimeError("RateLimitError: tokens per day in organization `org_secret1`")

    calls = []

    def factory(system, tools):
        calls.append(1)
        return Limited([])

    out = run_bench(scenarios(bench_dir), mode="agent", factory=factory, model_label="m",
                    results_dir=tmp_path, data_dir=bench_dir / "data", runs_dir=tmp_path / "runs",
                    log=lambda m: None)
    data = json.loads(out.read_text())
    assert len(calls) == 1 and data["stopped"] == "rate_limit"
    assert "org_secret1" not in out.read_text()
    assert summarize(data)["stores"] == 0  # retried next time, not counted as a failure
