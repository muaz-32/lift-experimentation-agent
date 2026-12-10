"""The store's data, in DuckDB, and the questions an analyst asks of it.

Only what a real store would record goes in here: visits, funnel events, orders and
experiment exposures. The simulator's hidden truth (planted problems, true effects)
never does.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import duckdb

from ..sim.config import STEPS, TRANSITIONS, step_index
from ..sim.simulate import SimResult
from ..stats import Arm

SEGMENT_COLUMNS = ("device", "browser", "source", "country", "visitor_type")


def save(result: SimResult, path: str | Path, *, store_name: str = "", start_date: str = "") -> Path:
    """Write simulated data to a DuckDB file, replacing any existing one."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    for stale in (path, path.with_name(path.name + ".wal")):
        stale.unlink(missing_ok=True)
    con = duckdb.connect(str(path))
    try:
        for name in ("sessions", "events", "orders", "assignments", "experiments"):
            con.register("frame", getattr(result, name))
            con.execute(f"CREATE TABLE {name} AS SELECT * FROM frame")
            con.unregister("frame")
        con.execute("CREATE TABLE store_info (key VARCHAR, value VARCHAR)")
        con.executemany("INSERT INTO store_info VALUES (?, ?)", [("name", store_name), ("start_date", start_date)])
    finally:
        con.close()
    return path


def connect(path: str | Path) -> duckdb.DuckDBPyConnection:
    if not Path(path).exists():
        raise FileNotFoundError(f"no data store at {path}; create one with `lift simulate`")
    return duckdb.connect(str(path), read_only=True)


def _filters(where: dict | None, include_bots: bool, days: tuple[int, int] | None, alias: str = "s"):
    """SQL conditions and parameters for a segment filter. Column names come from a fixed
    list and values are always parameters, so filters are safe to take from the agent."""
    clauses, params = [], []
    if not include_bots:
        clauses.append(f"NOT {alias}.is_bot")
    for column, wanted in (where or {}).items():
        if column not in SEGMENT_COLUMNS:
            raise ValueError(f"can't filter on {column!r}; use one of {', '.join(SEGMENT_COLUMNS)}")
        values = [wanted] if isinstance(wanted, str) else list(wanted)
        clauses.append(f"{alias}.{column} IN ({', '.join('?' * len(values))})")
        params += values
    if days is not None:
        clauses.append(f"{alias}.day BETWEEN ? AND ?")
        params += [int(days[0]), int(days[1])]
    return (" AND ".join(clauses) or "TRUE"), params


@dataclass(frozen=True)
class FunnelStep:
    step: str
    sessions: int
    rate_from_previous: float | None  # share of the previous step's visitors who got here
    rate_from_start: float


def funnel(con, *, where: dict | None = None, include_bots: bool = False,
           days: tuple[int, int] | None = None) -> list[FunnelStep]:
    """How many visits reached each step of the checkout funnel."""
    cond, params = _filters(where, include_bots, days)
    rows = dict(con.execute(
        f"""SELECT e.step_index, count(DISTINCT e.session_id)
            FROM events e JOIN sessions s USING (session_id)
            WHERE {cond} GROUP BY e.step_index""", params).fetchall())
    counts = [int(rows.get(i, 0)) for i in range(len(STEPS))]
    out = []
    for i, step in enumerate(STEPS):
        prev = counts[i - 1] if i else None
        out.append(FunnelStep(
            step=step,
            sessions=counts[i],
            rate_from_previous=(counts[i] / prev if prev else 0.0) if i else None,
            rate_from_start=counts[i] / counts[0] if counts[0] else 0.0,
        ))
    return out


@dataclass(frozen=True)
class SegmentRate:
    segment: str
    entered: int    # visits that reached `from_step`
    continued: int  # of those, visits that went on to the next step
    rate: float


def breakdown(con, from_step: str, by: str, *, where: dict | None = None, include_bots: bool = False,
              days: tuple[int, int] | None = None) -> list[SegmentRate]:
    """For each value of `by`, the share of visits that moved on from `from_step`."""
    if from_step not in TRANSITIONS:
        raise ValueError(f"no next step after {from_step!r}; use one of {', '.join(TRANSITIONS)}")
    if by not in SEGMENT_COLUMNS:
        raise ValueError(f"can't break down by {by!r}; use one of {', '.join(SEGMENT_COLUMNS)}")
    i = step_index(from_step)
    cond, params = _filters(where, include_bots, days)
    rows = con.execute(
        f"""SELECT s.{by},
                   count(DISTINCT e.session_id) FILTER (WHERE e.step_index = ?) AS entered,
                   count(DISTINCT e.session_id) FILTER (WHERE e.step_index = ?) AS continued
            FROM events e JOIN sessions s USING (session_id)
            WHERE {cond} GROUP BY s.{by} ORDER BY entered DESC""", [i, i + 1, *params]).fetchall()
    return [SegmentRate(str(seg), int(a), int(b), b / a if a else 0.0) for seg, a, b in rows]


@dataclass(frozen=True)
class ArmData:
    arm: Arm             # exposed visitors and how many reached the goal
    revenue: float       # total revenue from those visitors
    orders: int

    @property
    def revenue_per_visitor(self) -> float:
        return self.revenue / self.arm.visitors if self.arm.visitors else 0.0


def experiment_arms(con, experiment_id: str, *, goal_step: str = "purchase",
                    include_bots: bool = False) -> dict[str, ArmData]:
    """Exposed visitors per variant, how many reached `goal_step`, and their revenue."""
    if not con.execute("SELECT count(*) FROM experiments WHERE experiment_id = ?", [experiment_id]).fetchone()[0]:
        raise ValueError(f"no experiment called {experiment_id!r}")
    goal = step_index(goal_step)
    cond, params = _filters(None, include_bots, None)
    rows = con.execute(
        f"""SELECT a.variant,
                   count(*) AS visitors,
                   count(*) FILTER (WHERE (SELECT max(step_index) FROM events e
                                           WHERE e.session_id = a.session_id) >= ?) AS conversions,
                   coalesce(sum(o.revenue), 0) AS revenue,
                   count(o.session_id) AS orders
            FROM assignments a
            JOIN sessions s USING (session_id)
            LEFT JOIN orders o USING (session_id)
            WHERE a.experiment_id = ? AND {cond}
            GROUP BY a.variant ORDER BY a.variant""", [goal, experiment_id, *params]).fetchall()
    out = {v: ArmData(Arm(int(n), int(c)), float(r), int(k)) for v, n, c, r, k in rows}
    for variant in ("A", "B"):
        out.setdefault(variant, ArmData(Arm(0, 0), 0.0, 0))
    return out


def revenue_per_visitor(con, experiment_id: str, *, include_bots: bool = False) -> dict[str, list[float]]:
    """Revenue for every exposed visitor in each variant (0 for visitors who didn't buy)."""
    cond, params = _filters(None, include_bots, None)
    rows = con.execute(
        f"""SELECT a.variant, coalesce(o.revenue, 0)
            FROM assignments a JOIN sessions s USING (session_id) LEFT JOIN orders o USING (session_id)
            WHERE a.experiment_id = ? AND {cond}""", [experiment_id, *params]).fetchall()
    out: dict[str, list[float]] = {"A": [], "B": []}
    for variant, value in rows:
        out.setdefault(variant, []).append(float(value))
    return out


def daily_sessions(con, *, include_bots: bool = False) -> list[tuple[str, int]]:
    cond, params = _filters(None, include_bots, None)
    rows = con.execute(f"SELECT s.date, count(*) FROM sessions s WHERE {cond} GROUP BY s.date ORDER BY s.date",
                       params).fetchall()
    return [(str(d), int(n)) for d, n in rows]


def list_experiments(con) -> list[dict]:
    cur = con.execute("SELECT * FROM experiments ORDER BY start_day, experiment_id")
    names = [c[0] for c in cur.description]
    return [dict(zip(names, row)) for row in cur.fetchall()]
