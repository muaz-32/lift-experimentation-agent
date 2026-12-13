"""Write site/data.json for the website, from real runs.

    python scripts/build_site_data.py [--agent stores/season-agent] [--checklist stores/season-checklist]

Reads the season folders (the agent's may be unfinished: it's shown as far as it got) and the
LiftBench results. Everything on the site comes from these files; nothing is typed in by hand.
Then `python3 site/build.py` turns it into the static site (Render runs that step on deploy).
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import numpy as np

from lift.bench.runner import summarize
from lift.live.season import Season, counterfactuals, score_season
from lift.live.value import expected_daily_revenue, shipped_effect, with_effects
from lift.sim import StoreConfig

ROOT = Path(__file__).resolve().parent.parent
EVENT = re.compile(r"^day (\d+): (.*)$")


def cumulative(world: StoreConfig, base: StoreConfig, days: range) -> list[int]:
    diff = expected_daily_revenue(world, days) - expected_daily_revenue(base, days)
    return [int(round(x)) for x in np.cumsum(diff)]


def reference_series(season: Season) -> dict[str, list[int]]:
    """Ship-everything and oracle worlds, day by day (same construction as `counterfactuals`)."""
    store, st = season.store, season.state
    base = StoreConfig.from_dict(store.state["scenario"])
    start, end = st["start_day"], season.end_day
    days = range(start, end)
    ideas = [i for i in base.ideas if i.available_day < end]
    ship_all = with_effects(base, [shipped_effect(i, max(i.available_day, start)) for i in ideas])
    good = [shipped_effect(i, max(i.available_day, start)) for i in ideas if i.true_multiplier * i.revenue_multiplier > 1]
    from dataclasses import replace

    from lift.live.store import FIX_DAYS
    fixed = [p if p.multiplier >= 1 or p.start_day >= end else
             replace(p, end_day=max(p.start_day, start) + FIX_DAYS - 1) for p in base.planted]
    oracle = with_effects(replace(base, planted=fixed), good)
    out = {"ship_all": cumulative(ship_all, base, days), "oracle": cumulative(oracle, base, days)}
    ref = counterfactuals(store, start, end)  # cross-check against the scorer
    assert abs(out["oracle"][-1] - ref["oracle"]) < 2 and abs(out["ship_all"][-1] - ref["ship_all"]) < 2
    return out


def season_data(season: Season) -> dict:
    store, st = season.store, season.state
    base = StoreConfig.from_dict(store.state["scenario"])
    start = st["start_day"]
    played = range(start, min(season.end_day, store.day))
    titles = {k: store.idea(e["idea_id"]).title for k, e in store.state["experiments"].items()}
    weeks: dict[int, list[dict]] = {}
    for line in store.state["log"]:
        m = EVENT.match(line)
        if not m:
            continue
        day, text = int(m[1]), m[2]
        week = (day - start) // 7 + 1
        kind = None
        if "launched exp-" in text:
            kind = "launch"
        elif "shipped exp-" in text:
            kind = "ship"
        elif text.startswith("auto-stopped"):
            kind = "autostop"
        elif text.startswith("stopped exp-"):
            kind = "stop"
        elif text.startswith("ticket-"):
            kind = "fix" if "real fault" in text else "false_alarm"
        if kind is None or week < 1:
            continue
        exp = re.search(r"exp-\d+", text)
        subject = titles.get(exp[0], "") if exp else ""
        detail = text.split(": ", 1)[1] if kind in ("stop", "autostop", "fix", "false_alarm") and ": " in text else ""
        if week > st["week"]:
            continue  # the week being played now isn't finished
        weeks.setdefault(week, []).append({"day": day, "kind": kind, "subject": subject, "detail": detail[:160]})
    fate = {e.idea_id: e.status for e in store.experiments()}
    score = score_season(season)
    return {
        "policy": st["policy"], "weeks_done": st["week"], "weeks": st["weeks"],
        "series": cumulative(store.world(), base, played),
        "value": int(round(score["value"])), "problems": score["problems"],
        "false_alarms": score["false_alarms"], "tokens": score["tokens"],
        "fate": fate, "weeks_log": [{"week": w, "events": weeks[w]} for w in sorted(weeks)],
        "notebook": st.get("notebook", ""),
        "corrections": st.get("corrections", []),
    }


def bench_data() -> dict:
    out = {}
    for mode in ("agent", "chat"):
        path = ROOT / "bench" / "results" / f"{mode}__groq__openai__gpt-oss-120b.json"
        if path.exists():
            s = summarize(json.loads(path.read_text()))
            out[mode] = {k: (v if isinstance(v, (int, float, str)) else None) for k, v in s.items()}
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--agent", type=Path, default=ROOT / "stores" / "season-agent")
    ap.add_argument("--checklist", type=Path, default=ROOT / "stores" / "season-checklist")
    ap.add_argument("--out", type=Path, default=ROOT / "site" / "data.json")
    args = ap.parse_args()
    checklist = Season(args.checklist)
    base = StoreConfig.from_dict(checklist.store.state["scenario"])
    data = {
        "store": base.name, "start_day": checklist.state["start_day"], "end_day": checklist.end_day,
        "start_date": base.start_date,
        "baseline_revenue": int(round(expected_daily_revenue(
            base, range(checklist.state["start_day"], checklist.end_day)).sum())),
        "ideas": [{"id": i.id, "title": i.title, "step": i.step, "notes": i.notes, "available_day": i.available_day,
                   "conversion": i.true_multiplier, "order_value": i.revenue_multiplier} for i in base.ideas],
        "bugs": [{"label": p.label, "start_day": p.start_day} for p in base.planted if p.multiplier < 1],
        "reference": reference_series(checklist),
        "checklist": season_data(checklist),
        "agent": season_data(Season(args.agent)) if (args.agent / "season.json").exists() else None,
        "bench": bench_data(),
    }
    data["generated_by"] = "scripts/build_site_data.py, from real runs. Don't edit by hand."
    args.out.write_text(json.dumps(data, indent=1) + "\n")
    a = data["agent"]
    print(f"Wrote {args.out}: checklist ${data['checklist']['value']:,}, "
          f"agent {a['weeks_done'] if a else 0}/10 weeks ${a['value'] if a else 0:,}, "
          f"oracle ${data['reference']['oracle'][-1]:,}")


if __name__ == "__main__":
    main()
