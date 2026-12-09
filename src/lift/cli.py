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
    return p


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return args.fn(args)
    except (ValueError, FileNotFoundError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
