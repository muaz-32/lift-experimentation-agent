"""Run analysts on LiftBench stores, grade them, and compare.

Two modes, same model, same grading:
- agent: the tool-using analyst (M2)
- chat:  the model alone with a pasted analytics export (bench/chat.py)
"""

from __future__ import annotations

import json
import os
import re
import statistics
import tempfile
import time
from pathlib import Path
from typing import Callable

from ..analyst import run_analyst, to_markdown
from ..analyst.agent import trajectory_json
from ..analyst.grading import grade
from ..data import connect, save
from ..llm import ConversationFactory
from ..sim import StoreConfig, simulate
from .chat import run_chat

MODES = ("agent", "chat")
RETRYABLE = {"llm_error"}


def slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "__", text)


def _redact(text: str) -> str:
    return re.sub(r"org_[A-Za-z0-9]+", "org_…", text or "")


def store_db(scenario: Path, data_dir: Path) -> Path:
    """The store's data, simulated once and reused (rebuilt if the scenario file changes)."""
    path = data_dir / f"{scenario.stem}.duckdb"
    if not path.exists() or path.stat().st_mtime < scenario.stat().st_mtime:
        config = StoreConfig.load(scenario)
        save(simulate(config), path, store_name=config.name, start_date=config.start_date)
    return path


def _load(path: Path) -> dict:
    return json.loads(path.read_text()) if path.exists() else {"stores": {}}


def _save(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


def run_bench(
    scenarios: list[Path],
    *,
    mode: str,
    factory: ConversationFactory,
    model_label: str,
    results_dir: Path,
    data_dir: Path,
    runs_dir: Path,
    max_steps: int = 30,
    rerun: bool = False,
    log: Callable[[str], None] = print,
) -> Path:
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    path = results_dir / f"{mode}__{slug(model_label)}.json"
    data = _load(path)
    data.update(mode=mode, model=model_label, max_steps=max_steps)
    data.pop("stopped", None)

    for n, scenario in enumerate(scenarios, 1):
        name = scenario.stem
        prev = data["stores"].get(name)
        if prev and not rerun and prev["status"] not in RETRYABLE:
            log(f"{n:>2}/{len(scenarios)} {name}: done, skipping")
            continue
        config = StoreConfig.load(scenario)
        con = connect(store_db(scenario, data_dir))
        try:
            if mode == "agent":
                result = run_analyst(factory, con, max_steps=max_steps)
            else:
                result = run_chat(factory, con)
            record = {"status": result.status, "steps": result.steps,
                      "tokens": result.input_tokens + result.output_tokens, "duration_s": result.duration_s,
                      "error": _redact(result.error) or None, "finished_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
            out = runs_dir / mode / slug(model_label) / name
            out.mkdir(parents=True, exist_ok=True)
            (out / "trajectory.json").write_text(trajectory_json(result))
            if result.report is not None:
                g = grade(result.report, config, con)
                (out / "report.md").write_text(to_markdown(result.report, config.name))
                (out / "report.json").write_text(result.report.to_json())
                (out / "grade.txt").write_text(g.summary() + "\n")
                record.update(
                    planted=len(g.problems), found=g.found,
                    exact_segment=sum(p.exact_segment for p in g.problems),
                    right_day=sum(p.timing_ok for p in g.problems),
                    false_alarms=len(g.false_alarms), duplicates=len(g.duplicates),
                    experiments=len(g.experiments), experiments_correct=g.experiments_correct,
                    perfect=g.perfect,
                )
            else:
                # No report counts as finding nothing and getting no verdict right.
                record.update(planted=sum(e.multiplier < 1 for e in config.planted), found=0, exact_segment=0,
                              right_day=0, false_alarms=0, duplicates=0, experiments=len(config.experiments),
                              experiments_correct=0, perfect=False)
        finally:
            con.close()
        data["stores"][name] = record
        _save(path, data)
        log(f"{n:>2}/{len(scenarios)} {name}: {record['status']}, found {record['found']}/{record['planted']}, "
            f"false alarms {record['false_alarms']}, duplicates {record['duplicates']}, verdicts "
            f"{record['experiments_correct']}/{record['experiments']} ({record['steps']} steps, {record['tokens']:,} tokens)")
        if record["status"] in RETRYABLE and "RateLimitError" in (record["error"] or ""):
            log("Rate limit reached: stopping. Results so far are saved; run the same command later to resume.")
            data["stopped"] = "rate_limit"
            _save(path, data)
            break
    return path


def summarize(data: dict, names: list[str] | None = None) -> dict:
    stores = {k: v for k, v in data["stores"].items() if (names is None or k in names) and v["status"] not in RETRYABLE}
    total = lambda key: sum(v.get(key, 0) for v in stores.values())  # noqa: E731
    return {
        "mode": data.get("mode"), "model": data.get("model"), "stores": len(stores),
        "planted": total("planted"), "found": total("found"), "exact_segment": total("exact_segment"),
        "right_day": total("right_day"), "false_alarms": total("false_alarms"), "duplicates": total("duplicates"),
        "experiments": total("experiments"), "experiments_correct": total("experiments_correct"),
        "perfect": sum(bool(v.get("perfect")) for v in stores.values()),
        "no_report": sum(v["status"] != "submitted" for v in stores.values()),
        "out_of_room": sum(v["status"] == "context_limit" for v in stores.values()),
        "median_tokens": statistics.median([v["tokens"] for v in stores.values()]) if stores else 0,
        "median_steps": statistics.median([v["steps"] for v in stores.values()]) if stores else 0,
    }


def write_report(results_dir: Path, scenarios: list[Path], out: Path) -> str:
    names = [s.stem for s in scenarios]
    runs = [json.loads(p.read_text()) for p in sorted(results_dir.glob("*.json"))]
    pct = lambda a, b: f"{a}/{b} ({a / b:.0%})" if b else "–"  # noqa: E731
    lines = [
        "# LiftBench results", "",
        f"{len(names)} simulated stores with planted problems and experiment traps. The **agent** investigates "
        "with tools backed by the stats engine; **chat** is the same model given a dashboard-style CSV export "
        "in one message. Both are graded against the hidden truth the same way.", "",
        "| Mode | Model | Stores | Problems found | Exact segment | Right start day | False alarms | Duplicates "
        "| Experiment verdicts | Perfect stores | Ran out of room | Median tokens / store |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for data in runs:
        s = summarize(data, names)
        missing = len(names) - s["stores"]
        lines.append(
            f"| {s['mode']} | `{s['model']}` | {s['stores']}{f' ({missing} not run)' if missing else ''} "
            f"| {pct(s['found'], s['planted'])} | {pct(s['exact_segment'], s['planted'])} "
            f"| {pct(s['right_day'], s['planted'])} | {s['false_alarms']} | {s['duplicates']} "
            f"| {pct(s['experiments_correct'], s['experiments'])} | {s['perfect']}/{s['stores']} "
            f"| {s['out_of_room']} | {s['median_tokens']:,.0f} |")
    lines += ["", "## Per store", "", "| Store | " + " | ".join(f"{d.get('mode')}" for d in runs) + " |",
              "|---|" + "---|" * len(runs)]
    for name in names:
        cells = []
        for data in runs:
            r = data["stores"].get(name)
            if not r or r["status"] in RETRYABLE:
                cells.append("–")
            else:
                mark = "✅" if r.get("perfect") else "❌"
                if r["status"] == "context_limit":
                    cells.append("❌ ran out of room")
                    continue
                cells.append(f"{mark} found {r['found']}/{r['planted']}, FA {r['false_alarms']}, "
                             f"dup {r['duplicates']}, verdicts {r['experiments_correct']}/{r['experiments']}")
        lines.append(f"| {name} | " + " | ".join(cells) + " |")
    lines += ["", "Regenerate with `lift bench report`.", ""]
    text = "\n".join(lines)
    out.write_text(text)
    return text
