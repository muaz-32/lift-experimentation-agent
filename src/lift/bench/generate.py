"""Generate LiftBench: many stores with varied planted problems and experiment traps.

Every candidate store is simulated and checked before it's kept:
- each planted problem must be findable with the tools (when_did_it_change on the true
  segment detects it within a few days of when it started), so the benchmark never asks
  for the impossible;
- each experiment must get the verdict its trap is designed to test.
"""

from __future__ import annotations

import json
import random
import tempfile
from pathlib import Path

from ..analyst.tools import judge_experiment
from ..data import connect, save
from ..data.insights import when_did_it_change
from ..sim import Effect, Experiment, StoreConfig, simulate
from ..sim.config import default_dimensions

# Segment values big enough to judge on their own (tiny segments like tablet are left out).
BIG_VALUES = {d.name: [v for v, w in zip(d.values, d.weights) if w >= 0.15] for d in default_dimensions()}
LEAK_DIMENSIONS = ("device", "browser", "source", "country")
LEAK_STEPS = ("product", "cart", "checkout", "payment")

EXPERIMENT_KINDS = {
    # kind: (verdict the stats engine must give, what the trap tests)
    "winner": ("winner", "a real improvement"),
    "null": ("no_effect", "an A/A-like test: calling a winner is a false positive"),
    "broken": ("broken_split", "a tracking bug: the result can't be trusted"),
    "guardrail": ("guardrail_fail", "more orders but less money"),
    "late": ("too_early", "started recently: not enough data to decide"),
}
STORE_KINDS = ("segment", "two_segment", "global", "calm")
DAY_TOLERANCE = 3


def _planted(kind: str, rng: random.Random) -> list[Effect]:
    if kind == "calm":
        return []
    step = rng.choice(LEAK_STEPS)
    start = rng.randint(6, 20)
    if kind == "global":
        return [Effect(step, round(rng.uniform(0.62, 0.8), 2), {}, start,
                       label=f"'{step}' got worse for everyone from day {start}")]
    if kind == "two_segment":
        where = {"device": rng.choice(BIG_VALUES["device"]), "browser": rng.choice(BIG_VALUES["browser"])}
    else:
        dim = rng.choice(LEAK_DIMENSIONS)
        where = {dim: rng.choice(BIG_VALUES[dim])}
    text = ", ".join(f"{k}={v}" for k, v in where.items())
    return [Effect(step, round(rng.uniform(0.45, 0.7), 2), where, start,
                   label=f"'{step}' got worse for {text} from day {start}")]


# Neutral names: nothing an analyst can see hints at which trap an experiment is.
DESCRIPTIONS = ("New page layout", "Simplified form", "Trust badges", "Bigger call-to-action button",
                "Free-shipping banner", "Shorter page copy", "Customer reviews block", "New colour scheme")


def _experiment(kind: str, n: int, days: int, rng: random.Random) -> Experiment:
    step = "cart" if kind == "guardrail" else rng.choice(("product", "cart", "checkout"))
    base = dict(id=f"exp-{n}", step=step, description=rng.choice(DESCRIPTIONS))
    if kind == "winner":
        return Experiment(**base, true_multiplier=round(rng.uniform(1.15, 1.25), 2))
    if kind == "null":
        return Experiment(**base, true_multiplier=1.0)
    if kind == "broken":
        return Experiment(**base, true_multiplier=1.0, logging_loss_b=round(rng.uniform(0.07, 0.1), 2))
    if kind == "guardrail":
        return Experiment(**base, true_multiplier=1.12, revenue_multiplier=0.78)
    return Experiment(**base, true_multiplier=round(rng.uniform(1.0, 1.15), 2), start_day=days - 3,
                      traffic_share=0.5)


def _check(config: StoreConfig, kinds: dict[str, str]) -> str | None:
    """Simulate the store; return why it's unfair, or None if it's a good benchmark store."""
    with tempfile.TemporaryDirectory() as tmp:
        con = connect(save(simulate(config), Path(tmp) / "s.duckdb", store_name=config.name))
        try:
            for p in config.planted:
                cp = when_did_it_change(con, p.step, where=p.where)
                if not cp.significant or abs(cp.day - p.start_day) > DAY_TOLERANCE:
                    return f"planted problem not findable: {p.label}"
            for e in config.experiments:
                expected = EXPERIMENT_KINDS[kinds[e.id]][0]
                got = judge_experiment(con, e.id)[0].verdict.value
                if got != expected:
                    return f"{e.id}: stats engine says {got}, trap needs {expected}"
        finally:
            con.close()
    return None


def generate(count: int = 12, seed: int = 1, *, max_tries: int = 40) -> list[StoreConfig]:
    rng = random.Random(seed)
    stores = []
    exp_kinds = list(EXPERIMENT_KINDS)
    for i in range(count):
        kind = STORE_KINDS[i % len(STORE_KINDS)]
        for _ in range(max_tries):
            days = 28
            planted = _planted(kind, rng)
            # Rotate through the traps so each appears about equally often.
            chosen = [exp_kinds[i % len(exp_kinds)]] + ([exp_kinds[(i + 2) % len(exp_kinds)]] if i % 3 == 2 else [])
            experiments = [_experiment(k, j + 1, days, rng) for j, k in enumerate(chosen)]
            kinds = {e.id: k for e, k in zip(experiments, chosen)}
            config = StoreConfig(
                name=f"lb-{i + 1:02d}-{kind.replace('_', '-')}",
                description="; ".join([p.label for p in planted] or ["nothing wrong"])
                + "; experiments: " + ", ".join(f"{e.id} = {kinds[e.id]} ({EXPERIMENT_KINDS[kinds[e.id]][1]})"
                                                 for e in experiments),
                days=days,
                daily_sessions=rng.choice((2500, 3000, 4000)),
                seed=rng.randint(1, 10_000),
                planted=planted,
                experiments=experiments,
            )
            if _check(config, kinds) is None:
                stores.append(config)
                break
        else:
            raise RuntimeError(f"couldn't make a fair '{kind}' store in {max_tries} tries")
    return stores


def to_json(config: StoreConfig) -> str:
    """Only what differs from the defaults, so scenario files stay readable."""
    def effect(e: Effect) -> dict:
        return {"step": e.step, "multiplier": e.multiplier, "where": e.where, "start_day": e.start_day,
                "label": e.label}

    def experiment(e: Experiment) -> dict:
        out = {"id": e.id, "step": e.step, "true_multiplier": e.true_multiplier, "description": e.description}
        for key, default in (("start_day", 0), ("traffic_share", 1.0), ("revenue_multiplier", 1.0),
                             ("logging_loss_b", 0.0)):
            if getattr(e, key) != default:
                out[key] = getattr(e, key)
        return out

    data = {"name": config.name, "description": config.description, "days": config.days,
            "daily_sessions": config.daily_sessions, "seed": config.seed,
            "planted": [effect(e) for e in config.planted],
            "experiments": [experiment(e) for e in config.experiments]}
    return json.dumps(data, indent=2) + "\n"


def write(stores: list[StoreConfig], folder: Path) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for config in stores:
        path = folder / f"{config.name}.json"
        path.write_text(to_json(config))
        paths.append(path)
    return paths
