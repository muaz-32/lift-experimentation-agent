"""Answers to the two questions that separate real problems from noise.

1. Is this segment really worse than everyone else at this step?
2. Did this rate change at some point, and when?

Both are deterministic: the AI asks, this code answers. A stable gap (mobile visitors
always buy less) is normal; a gap that appeared on a certain day is a problem.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..sim.config import TRANSITIONS, step_index
from ..stats import Arm, benjamini_hochberg, compare
from .warehouse import _filters, breakdown


@dataclass(frozen=True)
class SegmentGap:
    segment: str
    entered: int
    rate: float
    others_rate: float     # the same step for everyone outside this segment
    relative: float        # rate vs others, e.g. -0.30 = 30% worse
    p_value: float         # BH-adjusted across the segments compared
    significant: bool


def compare_segments(con, from_step: str, by: str, *, where: dict | None = None,
                     days: tuple[int, int] | None = None, min_entered: int = 100,
                     q: float = 0.05) -> tuple[list[SegmentGap], list[str]]:
    """Each segment's rate at `from_step` vs everyone else, corrected for comparing many.
    Returns (gaps sorted worst first, segments too small to judge)."""
    rows = breakdown(con, from_step, by, where=where, days=days)
    total_in = sum(r.entered for r in rows)
    total_out = sum(r.continued for r in rows)
    judged, small = [], []
    for r in rows:
        others_in, others_out = total_in - r.entered, total_out - r.continued
        if r.entered < min_entered or others_in < min_entered:
            small.append(r.segment)
            continue
        c = compare(Arm(others_in, others_out), Arm(r.entered, r.continued))
        judged.append((r, c))
    significant, adjusted = benjamini_hochberg([c.p_value for _, c in judged], q=q)
    gaps = [
        SegmentGap(r.segment, r.entered, r.rate, c.control_rate, c.relative_lift, float(p), sig)
        for (r, c), sig, p in zip(judged, significant, adjusted)
    ]
    return sorted(gaps, key=lambda g: g.relative), small


@dataclass(frozen=True)
class DailyRate:
    day: int
    date: str
    entered: int
    continued: int

    @property
    def rate(self) -> float:
        return self.continued / self.entered if self.entered else 0.0


def daily_rates(con, from_step: str, *, where: dict | None = None) -> list[DailyRate]:
    if from_step not in TRANSITIONS:
        raise ValueError(f"no next step after {from_step!r}; use one of {', '.join(TRANSITIONS)}")
    i = step_index(from_step)
    cond, params = _filters(where, False, None)
    rows = con.execute(
        f"""SELECT s.day, s.date,
                   count(DISTINCT e.session_id) FILTER (WHERE e.step_index = ?),
                   count(DISTINCT e.session_id) FILTER (WHERE e.step_index = ?)
            FROM events e JOIN sessions s USING (session_id)
            WHERE {cond} GROUP BY s.day, s.date ORDER BY s.day""", [i, i + 1, *params]).fetchall()
    return [DailyRate(int(d), str(dt), int(a), int(b)) for d, dt, a, b in rows]


@dataclass(frozen=True)
class ChangePoint:
    day: int | None          # first day of the "after" period; None if no real change
    before_rate: float
    after_rate: float
    relative_change: float
    p_value: float           # Bonferroni-adjusted for trying every possible day
    significant: bool        # statistically real AND big enough to matter
    days_checked: int


# Day-to-day wobble makes tiny shifts "significant" in big stores. A change also has to
# be at least this large (relative) before it counts.
MIN_MEANINGFUL_CHANGE = 0.10


def when_did_it_change(con, from_step: str, *, where: dict | None = None, min_days_each_side: int = 3,
                       alpha: float = 0.05, min_change: float = MIN_MEANINGFUL_CHANGE,
                       since_day: int | None = None) -> ChangePoint:
    """Find the day this step's rate shifted the most, and whether that shift is real.

    Tries every split day (leaving `min_days_each_side` days on each side), compares the
    rate before vs after, and keeps the strongest split. `since_day` looks only at recent days.
    """
    days = daily_rates(con, from_step, where=where)
    if since_day is not None:
        days = [d for d in days if d.day >= since_day]
    candidates = range(min_days_each_side, len(days) - min_days_each_side + 1)
    best = None
    for split in candidates:
        before = Arm(sum(d.entered for d in days[:split]), sum(d.continued for d in days[:split]))
        after = Arm(sum(d.entered for d in days[split:]), sum(d.continued for d in days[split:]))
        if not before.visitors or not after.visitors:
            continue
        c = compare(before, after)
        if best is None or abs(c.z) > abs(best[1].z):
            best = (days[split].day, c)
    if best is None:
        overall = sum(d.continued for d in days) / max(1, sum(d.entered for d in days))
        return ChangePoint(None, overall, overall, 0.0, 1.0, False, 0)
    day, c = best
    p_adj = float(min(1.0, c.p_value * len(candidates)))
    meaningful = abs(c.relative_lift) >= min_change
    significant = p_adj < alpha and meaningful
    return ChangePoint(day if significant else None, c.control_rate, c.treatment_rate, c.relative_lift,
                       p_adj, significant, len(candidates))
