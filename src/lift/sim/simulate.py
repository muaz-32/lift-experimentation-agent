"""Generate a store's traffic: sessions, funnel events, orders and experiment exposures."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from math import log

import numpy as np
import pandas as pd

from .config import STEPS, TRANSITIONS, StoreConfig, _matches, step_index, transition_index


@dataclass
class SimResult:
    sessions: pd.DataFrame     # one row per visit, with who the visitor is
    events: pd.DataFrame       # one row per funnel step a visit reached
    orders: pd.DataFrame       # one row per purchase
    assignments: pd.DataFrame  # one row per logged experiment exposure (A or B)
    experiments: pd.DataFrame  # what's running: public facts only, never the true effect


def simulate(config: StoreConfig, seed: int | None = None) -> SimResult:
    rng = np.random.default_rng(config.seed if seed is None else seed)
    start = date.fromisoformat(config.start_date)
    effects = config.segment_effects + config.planted
    sessions, events, orders, assignments = [], [], [], []
    next_id = 1

    for day in range(config.days):
        if config.per_day_rng:
            rng = np.random.default_rng([config.seed if seed is None else seed, day])
        today = start + timedelta(days=day)
        n = int(rng.poisson(config.daily_sessions * config.weekday_factors[today.weekday()]))
        if n == 0:
            continue
        ids = np.arange(next_id, next_id + n)
        next_id += n

        segments = {
            dim.name: rng.choice(dim.values, size=n, p=np.asarray(dim.weights) / sum(dim.weights))
            for dim in config.dimensions
        }
        is_bot = rng.random(n) < config.bot_share

        # Chance of moving on from each step, for each visitor.
        noise = np.clip(rng.normal(1.0, config.daily_noise, len(TRANSITIONS)), 0.5, 1.5)
        probs = np.tile([config.base_rates[s] * noise[i] for i, s in enumerate(TRANSITIONS)], (n, 1))
        revenue_factor = np.ones(n)
        for effect in effects:
            if effect.active(day):
                mask = effect.matches(segments, n)
                probs[mask, transition_index(effect.step)] *= effect.multiplier
                revenue_factor[mask] *= effect.revenue_multiplier
        arms = {}
        for exp in config.experiments:
            if not exp.active(day):
                continue
            enrolled = (rng.random(n) < exp.traffic_share) & _matches(exp.where, segments, n)
            is_b = enrolled & (rng.random(n) < exp.split)
            if exp.step in TRANSITIONS:
                probs[is_b, transition_index(exp.step)] *= exp.true_multiplier
            revenue_factor[is_b] *= exp.revenue_multiplier
            arms[exp.id] = (exp, enrolled, is_b)

        probs[is_bot] = 0.0
        np.clip(probs, 0.0, 1.0, out=probs)

        # Walk each visitor down the funnel.
        furthest = np.zeros(n, dtype=np.int64)
        alive = np.ones(n, dtype=bool)
        for i in range(len(TRANSITIONS)):
            alive &= rng.random(n) < probs[:, i]
            furthest[alive] = i + 1

        midnight = datetime.combine(today, datetime.min.time())
        seconds = np.sort(rng.integers(0, 86_400, n))
        sessions.append(pd.DataFrame({
            "session_id": ids,
            "day": day,
            "date": today,
            "started_at": pd.to_datetime(midnight) + pd.to_timedelta(seconds, unit="s"),
            **segments,
            "is_bot": is_bot,
        }))

        counts = furthest + 1
        offsets = np.repeat(np.cumsum(counts) - counts, counts)
        step_idx = np.arange(counts.sum()) - offsets
        events.append(pd.DataFrame({
            "session_id": np.repeat(ids, counts),
            "step_index": step_idx,
            "step": np.asarray(STEPS)[step_idx],
        }))

        bought = furthest == len(STEPS) - 1
        if bought.any():
            values = rng.lognormal(log(config.order_value_median), config.order_value_sigma, bought.sum())
            orders.append(pd.DataFrame({
                "session_id": ids[bought],
                "revenue": np.round(values * revenue_factor[bought], 2),
            }))

        for exp_id, (exp, enrolled, is_b) in arms.items():
            # Visitors are only counted in a test once they actually see the changed page.
            exposed = enrolled & (furthest >= step_index(exp.step))
            lost = is_b & (rng.random(n) < exp.logging_loss_b)  # planted tracking bug
            logged = exposed & ~lost
            assignments.append(pd.DataFrame({
                "experiment_id": exp_id,
                "session_id": ids[logged],
                "variant": np.where(is_b[logged], "B", "A"),
            }))

    def concat(frames, columns):
        return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=columns)

    experiments = pd.DataFrame([{
        "experiment_id": e.id,
        "step": e.step,
        "description": e.description,
        "start_day": e.start_day,
        "end_day": e.end_day,
        "split": e.split,
        "traffic_share": e.traffic_share,
    } for e in config.experiments], columns=["experiment_id", "step", "description", "start_day", "end_day",
                                               "split", "traffic_share"])

    return SimResult(
        sessions=concat(sessions, ["session_id", "day", "date", "started_at",
                                   *(d.name for d in config.dimensions), "is_bot"]),
        events=concat(events, ["session_id", "step_index", "step"]),
        orders=concat(orders, ["session_id", "revenue"]),
        assignments=concat(assignments, ["experiment_id", "session_id", "variant"]),
        experiments=experiments,
    )
