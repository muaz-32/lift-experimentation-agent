"""Command line for M1: build simulated stores and analyse them by hand (no AI yet).

    lift simulate scenarios/mobile-safari-payment.json
    lift funnel data/mobile-safari-payment.duckdb
    lift funnel data/mobile-safari-payment.duckdb --from payment --by browser --where device=mobile
    lift experiments data/mobile-safari-payment.duckdb
    lift decide data/mobile-safari-payment.duckdb product-photos --min-effect 0.10
    lift sample-size --baseline 0.07 --min-effect 0.10 --daily 1500
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import data, stats
from .sim import StoreConfig, simulate


def _where(pairs: list[str]) -> dict:
    out: dict[str, list[str]] = {}
    for pair in pairs:
        key, sep, value = pair.partition("=")
        if not sep:
            raise ValueError(f"--where needs key=value, got {pair!r}")
        out.setdefault(key, []).append(value)
    return out


def cmd_simulate(args) -> int:
    config = StoreConfig.load(args.scenario)
    out = args.out or Path("data") / f"{Path(args.scenario).stem}.duckdb"
    result = simulate(config, seed=args.seed)
    data.save(result, out, store_name=config.name, start_date=config.start_date)
    real = result.sessions[~result.sessions["is_bot"]]
    print(f"Simulated {config.name!r}: {config.days} days, {len(result.sessions):,} visits "
          f"({len(real):,} excluding bots), {len(result.orders):,} orders, "
          f"{result.orders['revenue'].sum():,.0f} in revenue.")
    print(f"Saved to {out}")
    print("The planted problems and true experiment effects are in the scenario file only, not in the data.")
    return 0


def cmd_funnel(args) -> int:
    con = data.connect(args.db)
    where = _where(args.where)
    if args.by:
        if not args.from_step:
            raise ValueError("--by needs --from STEP (the step whose drop-off to compare)")
        rows = data.breakdown(con, args.from_step, args.by, where=where)
        print(f"Leaving '{args.from_step}', by {args.by}" + (f" (where {where})" if where else ""))
        print(f"{args.by:<14}{'entered':>10}{'continued':>11}{'rate':>9}")
        for r in rows:
            print(f"{r.segment:<14}{r.entered:>10,}{r.continued:>11,}{r.rate:>9.1%}")
        return 0
    print("Funnel" + (f" (where {where})" if where else "") + " excluding bots")
    print(f"{'step':<10}{'visits':>10}{'from previous':>15}{'from start':>12}")
    for s in data.funnel(con, where=where):
        prev = "" if s.rate_from_previous is None else f"{s.rate_from_previous:.1%}"
        print(f"{s.step:<10}{s.sessions:>10,}{prev:>15}{s.rate_from_start:>12.1%}")
    return 0


def cmd_experiments(args) -> int:
    con = data.connect(args.db)
    for e in data.list_experiments(con):
        end = "running" if e["end_day"] is None else f"ended day {e['end_day']}"
        print(f"{e['experiment_id']:<24} on '{e['step']}', from day {e['start_day']} ({end}): {e['description']}")
    return 0


def cmd_decide(args) -> int:
    con = data.connect(args.db)
    arms = data.experiment_arms(con, args.experiment, goal_step=args.goal)
    a, b = arms["A"], arms["B"]
    planned = stats.sample_size_per_arm(a.arm.rate, args.min_effect) if 0 < a.arm.rate < 1 else 1
    values = data.revenue_per_visitor(con, args.experiment)
    revenue = (values["A"], values["B"]) if len(values["A"]) > 1 and len(values["B"]) > 1 else None
    decision = stats.decide(a.arm, b.arm, planned_per_arm=planned, revenue=revenue)
    c = decision.comparison
    print(f"Experiment {args.experiment!r}, goal: reach '{args.goal}'")
    print(f"  A: {a.arm.conversions:,}/{a.arm.visitors:,} = {c.control_rate:.2%}   "
          f"revenue/visitor {a.revenue_per_visitor:.2f}")
    print(f"  B: {b.arm.conversions:,}/{b.arm.visitors:,} = {c.treatment_rate:.2%}   "
          f"revenue/visitor {b.revenue_per_visitor:.2f}")
    print(f"  Lift {c.relative_lift:+.1%}, 95% CI for the difference [{c.ci_low:+.2%}, {c.ci_high:+.2%}], "
          f"p = {c.p_value:.4f}")
    print(f"  Planned {planned:,} per arm to detect a {args.min_effect:.0%} change; collected {decision.progress:.0%}.")
    print(f"\nVerdict: {decision.verdict.value.upper()}\n  {decision.reason}")
    return 0


def cmd_sample_size(args) -> int:
    n = stats.sample_size_per_arm(args.baseline, args.min_effect, alpha=args.alpha, power=args.power)
    print(f"{n:,} visitors per arm ({2 * n:,} total) to detect a {args.min_effect:.0%} relative change "
          f"from {args.baseline:.1%}, with alpha {args.alpha} and {args.power:.0%} power.")
    if args.daily:
        days = stats.duration_days(n, args.daily, traffic_share=args.traffic_share)
        print(f"At {args.daily:,.0f} eligible visitors a day ({args.traffic_share:.0%} in the test): about {days} days.")
    return 0


def _short(args: dict) -> str:
    text = ", ".join(f"{k}={v}" for k, v in args.items())
    return text if len(text) <= 90 else text[:90] + "…"


def cmd_analyze(args) -> int:
    import json
    import time

    from dotenv import load_dotenv

    from .analyst import run_analyst, to_markdown
    from .analyst.agent import trajectory_json
    from .analyst.grading import grade
    from .llm import ConfigError, build_conversation_factory

    if args.env_file.exists():
        load_dotenv(args.env_file)
    try:
        factory, model_label = build_conversation_factory(args.provider, args.model)
    except ConfigError as e:
        raise ValueError(f"{e} (looked for settings in {args.env_file})") from None
    con = data.connect(args.db)
    print(f"Analysing {args.db} with {model_label}")

    def on_step(step, text, calls):
        for c in calls:
            print(f"  {step:>2}. {c.name}({_short(c.arguments) if c.name != 'submit_report' else '…'})")

    result = run_analyst(factory, con, max_steps=args.max_steps, on_step=on_step)
    out = args.out / f"{Path(args.db).stem}-{time.strftime('%Y%m%d-%H%M%S')}"
    out.mkdir(parents=True, exist_ok=True)
    (out / "trajectory.json").write_text(trajectory_json(result))
    meta = {"model": model_label, "status": result.status, "steps": result.steps,
            "input_tokens": result.input_tokens, "output_tokens": result.output_tokens,
            "duration_s": result.duration_s, "error": result.error}
    print(f"\nStatus: {result.status} after {result.steps} steps, {result.duration_s}s, "
          f"{result.input_tokens + result.output_tokens:,} tokens.")
    if result.error:
        print(f"Error: {result.error[:300]}")
    if result.report is not None:
        store = data.connect(args.db).execute("SELECT value FROM store_info WHERE key = 'name'").fetchone()[0]
        (out / "report.md").write_text(to_markdown(result.report, store))
        (out / "report.json").write_text(result.report.to_json())
        print("\n" + to_markdown(result.report, store))
        if args.scenario:
            g = grade(result.report, StoreConfig.load(args.scenario), con)
            meta["grade"] = {"found": g.found, "planted": len(g.problems), "false_alarms": len(g.false_alarms),
                             "experiments_correct": g.experiments_correct, "experiments": len(g.experiments),
                             "perfect": g.perfect}
            (out / "grade.txt").write_text(g.summary() + "\n")
            print("Grade against the hidden truth:\n" + g.summary())
    (out / "run.json").write_text(json.dumps(meta, indent=2))
    print(f"\nSaved to {out}")
    return 0 if result.report is not None else 1


def cmd_grade(args) -> int:
    from .analyst import Report
    from .analyst.grading import grade

    import json
    report = Report.from_dict(json.loads(Path(args.report).read_text()))
    print(grade(report, StoreConfig.load(args.scenario), data.connect(args.db)).summary())
    return 0


def cmd_bench(args) -> int:
    from .bench import generate as gen
    from .bench.runner import run_bench, summarize, write_report

    folder = args.scenarios
    if args.bench_command == "generate":
        paths = gen.write(gen.generate(args.count, args.seed), folder)
        print(f"Wrote {len(paths)} stores to {folder} (each checked: problems findable, traps give their verdict).")
        return 0
    scenarios = sorted(folder.glob("*.json"))
    if args.only:
        wanted = set(args.only.split(","))
        scenarios = [s for s in scenarios if s.stem in wanted]
    if not scenarios:
        raise ValueError(f"no scenarios in {folder}; run `lift bench generate` first")
    if args.bench_command == "report":
        print(write_report(args.results_dir, scenarios, args.out))
        return 0

    from dotenv import load_dotenv

    from .llm import ConfigError, build_conversation_factory
    if args.env_file.exists():
        load_dotenv(args.env_file)
    try:
        factory, model_label = build_conversation_factory(args.provider, args.model)
    except ConfigError as e:
        raise ValueError(f"{e} (looked for settings in {args.env_file})") from None
    print(f"LiftBench: {len(scenarios)} stores, mode {args.mode}, model {model_label}")
    path = run_bench(scenarios, mode=args.mode, factory=factory, model_label=model_label,
                     results_dir=args.results_dir, data_dir=args.data_dir, runs_dir=args.runs_dir,
                     max_steps=args.max_steps, rerun=args.rerun)
    import json
    s = summarize(json.loads(path.read_text()), [x.stem for x in scenarios])
    print(f"\nFound {s['found']}/{s['planted']} problems, {s['false_alarms']} false alarms, {s['duplicates']} "
          f"duplicates, {s['experiments_correct']}/{s['experiments']} verdicts right, "
          f"{s['perfect']}/{s['stores']} perfect stores. Results: {path}")
    return 0


def cmd_live(args) -> int:
    from .live import LiveStore

    if args.live_command == "new":
        store = LiveStore.create(args.scenario, args.dir, start_day=args.start_day)
        print(f"Live store {store.config.name!r} opened in {args.dir} at day {store.day} "
              f"({store.day} days of history). Next: `lift live session {args.dir}`.")
        return 0
    store = LiveStore(args.dir)
    if args.live_command == "status":
        print(f"{store.config.name}: day {store.day}")
        for e in store.experiments():
            line = f"  {e.id} '{e.title}' on '{e.step}' from day {e.start_day}: {e.status}"
            if e.start_day < store.day:
                try:
                    d = store.verdict(e.id)
                    line += f", stats engine: {d.verdict.value} ({d.comparison.relative_lift:+.1%}, {d.progress:.0%} of plan)"
                except ValueError as err:
                    line += f" ({err})"
            print(line)
        pending = store.pending()
        print("Waiting for your approval:" if pending else "Nothing waiting for approval.")
        for r in pending:
            print(f"  {r['id']}: {r['kind']} {r['target']}: {r['reason']}")
        print("Recent activity:\n  " + "\n  ".join(store.state["log"][-6:]))
        return 0
    if args.live_command == "approve":
        print(store.approve(args.request))
        return 0
    if args.live_command == "reject":
        store.reject(args.request, args.why or "")
        print(f"Rejected {args.request}.")
        return 0
    if args.live_command == "advance":
        notes = store.advance(args.days)
        print(f"Now day {store.day}.")
        for n in notes:
            print("  " + n)
        return 0
    if args.live_command == "score":
        print(f"Hidden truth for {store.config.name} (Lift never sees this):")
        tested = {e.idea_id: e for e in store.experiments()}
        for i in store.config.ideas:
            e = tested.get(i.id)
            fate = f"{e.status} ({e.id})" if e else "not tested"
            print(f"  {i.id:<18} real effect x{i.true_multiplier:.2f} conversion, x{i.revenue_multiplier:.2f} "
                  f"order value: {fate}")
        print(f"Shipped changes moved revenue per visitor by x{store.true_value_multiplier():.3f}.")
        return 0

    # session: run Lift's weekly operator session
    import time

    from dotenv import load_dotenv

    from .analyst import to_markdown
    from .live import run_session
    from .llm import ConfigError, build_conversation_factory
    if args.env_file.exists():
        load_dotenv(args.env_file)
    try:
        factory, model_label = build_conversation_factory(args.provider, args.model)
    except ConfigError as e:
        raise ValueError(f"{e} (looked for settings in {args.env_file})") from None
    print(f"Weekly session for {store.config.name}, day {store.day}, with {model_label}")

    def on_step(step, text, calls):
        for c in calls:
            print(f"  {step:>2}. {c.name}({_short(c.arguments) if c.name != 'submit_report' else '…'})")

    result = run_session(factory, store, max_steps=args.max_steps, on_step=on_step)
    print(f"\nStatus: {result.status} after {result.steps} steps, {result.input_tokens + result.output_tokens:,} tokens.")
    if result.error:
        print(f"Error: {result.error[:300]}")
    if result.report is not None:
        out = args.dir / "sessions"
        out.mkdir(exist_ok=True)
        md = to_markdown(result.report, f"{store.config.name}, day {store.day}")
        (out / f"day-{store.day:03d}-{time.strftime('%H%M%S')}.md").write_text(md)
        print("\n" + md)
        for p in result.report.problems:
            print("Reported to engineering: " + store.file_ticket(p.step, p.where, p.description))
    pending = LiveStore(args.dir).pending()
    if pending:
        print("Waiting for your approval (lift live approve DIR REQ / lift live reject DIR REQ):")
        for r in pending:
            print(f"  {r['id']}: {r['kind']} {r['target']}: {r['reason']}")
    return 0 if result.report is not None else 1


def _ask(store, request) -> tuple[bool, str]:
    answer = input(f"  {request['id']}: {request['kind']} {request['target']}: {request['reason']}\n"
                   f"  Approve? [y/N] ").strip().lower()
    return answer in ("y", "yes"), "" if answer in ("y", "yes") else "rejected by the human"


def cmd_season(args) -> int:
    from .live.season import ChecklistPolicy, Season, approve_all, money, score_markdown, score_season

    if args.season_command == "new":
        season = Season.create(args.scenario, args.dir, weeks=args.weeks, policy=args.policy,
                               start_day=args.start_day)
        print(f"Season of {args.weeks} weeks for {season.store.config.name!r} in {args.dir}, run by the "
              f"{args.policy}. Next: `lift season run {args.dir}`.")
        return 0
    if args.season_command == "score":
        scores = [score_season(Season(d)) for d in args.dirs]
        md = score_markdown(scores)
        print(md)
        for s in scores:
            print(f"{s['policy']}: {money(s['value'])} extra revenue, {s['share_of_oracle']:.0%} of the best possible.")
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(md)
            print(f"Wrote {args.out}")
        return 0

    season = Season(args.dir)
    if season.state["policy"] == "agent":
        from dotenv import load_dotenv

        from .live.season import AgentPolicy
        from .llm import ConfigError, build_conversation_factory
        if args.env_file.exists():
            load_dotenv(args.env_file)
        try:
            factory, model_label = build_conversation_factory(args.provider, args.model)
        except ConfigError as e:
            raise ValueError(f"{e} (looked for settings in {args.env_file})") from None

        def on_step(step, text, calls):
            for c in calls:
                print(f"    {step:>2}. {c.name}({_short(c.arguments) if c.name not in ('submit_report', 'update_notebook') else '…'})")
        policy = AgentPolicy(factory, max_steps=args.max_steps, on_step=on_step)
        print(f"Season {season.store.config.name}, run by Lift with {model_label}")
    else:
        policy = ChecklistPolicy()
        print(f"Season {season.store.config.name}, run by the no-AI checklist")
    approver = _ask if args.approve == "ask" else approve_all
    played = 0
    while not season.done and (args.weeks is None or played < args.weeks):
        print(f"\nWeek {season.state['week'] + 1}/{season.state['weeks']} (day {season.store.day})")
        result = season.run_week(policy, approver)
        if result.status == "llm_error":
            print(f"  The provider failed: {result.notes[-1] if result.notes else ''}\n"
                  f"  Nothing was recorded for this week. Run the same command again later to resume.")
            return 1
        played += 1
        line = f"  {result.status}"
        if result.tokens:
            line += f", {result.steps} steps, {result.tokens:,} tokens"
        print(line)
        for n in result.notes:
            print(f"  - {n}")
    if season.done:
        s = score_season(season)
        print(f"\nSeason over. Extra revenue: {money(s['value'])} ({s['share_of_oracle']:.0%} of the best possible). "
              f"`lift season score {args.dir}` for the full table.")
    return 0


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="lift", description="Lift: an AI experimentation analyst (M1: data and stats).")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("simulate", help="Generate a store's traffic from a scenario file.")
    s.add_argument("scenario", type=Path)
    s.add_argument("--out", type=Path)
    s.add_argument("--seed", type=int)
    s.set_defaults(fn=cmd_simulate)

    f = sub.add_parser("funnel", help="The checkout funnel, or one step broken down by a segment.")
    f.add_argument("db", type=Path)
    f.add_argument("--from", dest="from_step", help="Step whose drop-off to compare across segments.")
    f.add_argument("--by", help="Segment to compare: device, browser, source, country, visitor_type.")
    f.add_argument("--where", action="append", default=[], metavar="KEY=VALUE", help="Filter, e.g. device=mobile.")
    f.set_defaults(fn=cmd_funnel)

    e = sub.add_parser("experiments", help="List the store's experiments.")
    e.add_argument("db", type=Path)
    e.set_defaults(fn=cmd_experiments)

    d = sub.add_parser("decide", help="The stats engine's verdict on an experiment.")
    d.add_argument("db", type=Path)
    d.add_argument("experiment")
    d.add_argument("--goal", default="purchase", help="Step that counts as converting (default: purchase).")
    d.add_argument("--min-effect", type=float, default=0.10, help="Smallest relative change worth detecting.")
    d.set_defaults(fn=cmd_decide)

    n = sub.add_parser("sample-size", help="How many visitors an experiment needs.")
    n.add_argument("--baseline", type=float, required=True, help="Current conversion rate, e.g. 0.07.")
    n.add_argument("--min-effect", type=float, required=True, help="Smallest relative change, e.g. 0.10.")
    n.add_argument("--alpha", type=float, default=0.05)
    n.add_argument("--power", type=float, default=0.8)
    n.add_argument("--daily", type=float, help="Eligible visitors per day, to estimate duration.")
    n.add_argument("--traffic-share", type=float, default=1.0)
    n.set_defaults(fn=cmd_sample_size)

    a = sub.add_parser("analyze", help="Run the AI analyst on a store and write its report.")
    a.add_argument("db", type=Path)
    a.add_argument("--scenario", type=Path, help="Scenario file, to grade the report against its hidden truth.")
    a.add_argument("--provider", help="Overrides LLM_PROVIDER.")
    a.add_argument("--model", help="Overrides LLM_MODEL.")
    a.add_argument("--max-steps", type=int, default=30)
    a.add_argument("--env-file", type=Path, default=Path(".env"), help="Where LLM settings and keys are.")
    a.add_argument("--out", type=Path, default=Path("reports"))
    a.set_defaults(fn=cmd_analyze)

    g = sub.add_parser("grade", help="Grade a saved report against a scenario's hidden truth.")
    g.add_argument("report", type=Path, help="A report.json written by `lift analyze`.")
    g.add_argument("scenario", type=Path)
    g.add_argument("db", type=Path)
    g.set_defaults(fn=cmd_grade)

    b = sub.add_parser("bench", help="LiftBench: generate stores, run analysts on them, compare.")
    bsub = b.add_subparsers(dest="bench_command", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--scenarios", type=Path, default=Path("bench/scenarios"))
    common.add_argument("--only", help="Comma-separated store names.")
    common.add_argument("--results-dir", type=Path, default=Path("bench/results"))
    bg = bsub.add_parser("generate", parents=[common], help="Generate benchmark stores.")
    bg.add_argument("--count", type=int, default=12)
    bg.add_argument("--seed", type=int, default=1)
    br = bsub.add_parser("run", parents=[common], help="Run an analyst on every store (resumes if stopped).")
    br.add_argument("--mode", choices=["agent", "chat"], default="agent")
    br.add_argument("--provider")
    br.add_argument("--model")
    br.add_argument("--max-steps", type=int, default=30)
    br.add_argument("--rerun", action="store_true")
    br.add_argument("--env-file", type=Path, default=Path(".env"))
    br.add_argument("--data-dir", type=Path, default=Path("data/bench"))
    br.add_argument("--runs-dir", type=Path, default=Path("reports/bench"))
    bp = bsub.add_parser("report", parents=[common], help="Write the results table.")
    bp.add_argument("--out", type=Path, default=Path("bench/RESULTS.md"))
    b.set_defaults(fn=cmd_bench)

    lv = sub.add_parser("live", help="M4: a live store where Lift runs experiments with your approval.")
    lsub = lv.add_subparsers(dest="live_command", required=True)
    ln = lsub.add_parser("new", help="Open a live store from a scenario with an idea backlog.")
    ln.add_argument("scenario", type=Path)
    ln.add_argument("dir", type=Path)
    ln.add_argument("--start-day", type=int, default=14, help="Days of history before Lift starts.")
    for name, text in (("status", "Experiments, verdicts and what's waiting for you."),
                       ("score", "Reveal the hidden truth: which ideas really worked.")):
        lsub.add_parser(name, help=text).add_argument("dir", type=Path)
    la = lsub.add_parser("approve", help="Approve a launch or ship request.")
    la.add_argument("dir", type=Path)
    la.add_argument("request")
    lr = lsub.add_parser("reject", help="Reject a request.")
    lr.add_argument("dir", type=Path)
    lr.add_argument("request")
    lr.add_argument("--why")
    lad = lsub.add_parser("advance", help="Move time forward.")
    lad.add_argument("dir", type=Path)
    lad.add_argument("--days", type=int, default=7)
    ls = lsub.add_parser("session", help="Run Lift's weekly session (it may ask for approvals).")
    ls.add_argument("dir", type=Path)
    ls.add_argument("--provider")
    ls.add_argument("--model")
    ls.add_argument("--max-steps", type=int, default=30)
    ls.add_argument("--env-file", type=Path, default=Path(".env"))
    lv.set_defaults(fn=cmd_live)

    se = sub.add_parser("season", help="M5: Lift runs a store week after week on its own, scored on revenue.")
    ssub = se.add_subparsers(dest="season_command", required=True)
    sn = ssub.add_parser("new", help="Start a season in a new folder.")
    sn.add_argument("scenario", type=Path)
    sn.add_argument("dir", type=Path)
    sn.add_argument("--weeks", type=int, default=10)
    sn.add_argument("--policy", choices=["agent", "checklist"], default="agent",
                    help="Who runs the weekly session: the Lift agent, or a fixed checklist with no AI.")
    sn.add_argument("--start-day", type=int, default=14)
    sr = ssub.add_parser("run", help="Play the season's weeks (resumes where it stopped).")
    sr.add_argument("dir", type=Path)
    sr.add_argument("--weeks", type=int, help="Play at most this many weeks now.")
    sr.add_argument("--approve", choices=["auto", "ask"], default="auto",
                    help="auto: approve every request the rules allow. ask: you decide each one.")
    sr.add_argument("--provider")
    sr.add_argument("--model")
    sr.add_argument("--max-steps", type=int, default=30)
    sr.add_argument("--env-file", type=Path, default=Path(".env"))
    sc = ssub.add_parser("score", help="Score seasons on the hidden truth, next to the reference points.")
    sc.add_argument("dirs", type=Path, nargs="+")
    sc.add_argument("--out", type=Path)
    se.set_defaults(fn=cmd_season)
    return p


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return args.fn(args)
    except (ValueError, FileNotFoundError) as e:  # LiveError is a ValueError
        print(f"Error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
