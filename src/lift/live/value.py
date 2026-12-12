"""What a season really earned: expected revenue, worked out exactly from the hidden truth.

Scoring uses expected values, not the simulated traffic, so luck in the data doesn't change
the score: two policies that make the same decisions on the same days score the same.

For each day it enumerates every visitor segment (the dimensions are independent), applies
the active effects, experiments and shipped changes the same way the simulator does, and
multiplies through the funnel. Value is the revenue above a world where nobody did anything.
"""

from __future__ import annotations

import itertools
from dataclasses import replace
from datetime import date, timedelta
from math import exp

import numpy as np

from ..sim.config import TRANSITIONS, Effect, StoreConfig, _matches, transition_index


def _segments(config: StoreConfig) -> tuple[dict[str, np.ndarray], np.ndarray]:
    dims = config.dimensions
    combos = list(itertools.product(*[range(len(d.values)) for d in dims]))
    segments = {d.name: np.array([d.values[c[k]] for c in combos]) for k, d in enumerate(dims)}
    weights = np.ones(len(combos))
    for k, d in enumerate(dims):
        w = np.asarray(d.weights, dtype=float) / sum(d.weights)
        weights *= np.array([w[c[k]] for c in combos])
    return segments, weights


def expected_daily_revenue(config: StoreConfig, days: range) -> np.ndarray:
    """Expected revenue on each of `days` (ignoring day-to-day noise, which averages out)."""
    segments, weights = _segments(config)
    n = len(weights)
    start = date.fromisoformat(config.start_date)
    order_value = config.order_value_median * exp(config.order_value_sigma ** 2 / 2)
    out = []
    for day in days:
        visitors = (config.daily_sessions * config.weekday_factors[(start + timedelta(days=day)).weekday()]
                    * (1 - config.bot_share))
        probs = np.tile([config.base_rates[s] for s in TRANSITIONS], (n, 1))
        rev = np.ones(n)
        for e in config.segment_effects + config.planted:
            if e.active(day):
                mask = e.matches(segments, n)
                probs[mask, transition_index(e.step)] *= e.multiplier
                rev[mask] *= e.revenue_multiplier
        live = [x for x in config.experiments if x.active(day)]
        total = np.zeros(n)
        # Each visitor is in each running test's variant (B) or not, independently.
        for in_b in itertools.product((False, True), repeat=len(live)):
            w = np.ones(n)
            p, r = probs.copy(), rev.copy()
            for x, b in zip(live, in_b):
                q = x.traffic_share * x.split * _matches(x.where, segments, n)
                w *= q if b else 1 - q
                if b:
                    p[:, transition_index(x.step)] *= x.true_multiplier
                    r *= x.revenue_multiplier
            np.clip(p, 0, 1, out=p)
            total += w * p.prod(axis=1) * r
        out.append(visitors * order_value * float((weights * total).sum()))
    return np.array(out)


def season_value(world: StoreConfig, baseline: StoreConfig, days: range) -> float:
    """Extra revenue `world` earned over `days` compared with `baseline`."""
    return float((expected_daily_revenue(world, days) - expected_daily_revenue(baseline, days)).sum())


def with_effects(config: StoreConfig, effects: list[Effect]) -> StoreConfig:
    return replace(config, planted=list(config.planted) + effects, experiments=list(config.experiments))


def shipped_effect(idea, day: int) -> Effect:
    return Effect(idea.step, idea.true_multiplier, {}, day, label=f"shipped: {idea.title}",
                  revenue_multiplier=idea.revenue_multiplier)
