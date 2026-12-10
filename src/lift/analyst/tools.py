"""The analyst's tools. All read-only; every number comes from the data store or the stats engine.

Outputs are deliberately compact: some free models cap a request at ~8,000 tokens,
and every tool result is sent again on each later step.
"""

from __future__ import annotations

from datetime import date, timedelta

from ..data import insights
from ..data.warehouse import SEGMENT_COLUMNS, experiment_arms, funnel, list_experiments, revenue_per_visitor
from ..llm import ToolCall, ToolResult, ToolSpec
from ..sim.config import STEPS, TRANSITIONS
from ..stats import decide, sample_size_per_arm
from ..stats.decision import fmt_p
from .report import parse_report

STEP_DESC = f"The step visitors leave, one of: {', '.join(TRANSITIONS)} (e.g. 'payment' means payment -> purchase)."
WHERE = {
    "type": "object",
    "description": f"Optional segment filter, e.g. {{\"device\": \"mobile\", \"browser\": \"safari\"}}. "
                   f"Keys: {', '.join(SEGMENT_COLUMNS)}.",
    "additionalProperties": {"type": "string"},
}
DAYS = {"type": "array", "items": {"type": "integer"}, "minItems": 2, "maxItems": 2,
        "description": "Optional [first_day, last_day], inclusive. Day 0 is the first day of data."}

TOOL_SPECS = [
    ToolSpec("overview", "The store at a glance: dates, traffic, orders, segments you can use, experiments.",
             {"type": "object", "properties": {}, "required": []}),
    ToolSpec("funnel", "How many visits reached each step, and the share that moved on from the previous step.",
             {"type": "object", "properties": {"where": WHERE, "days": DAYS}, "required": []}),
    ToolSpec("compare_segments",
             "For one step, each segment's rate of moving on vs everyone else, with significance corrected "
             "for comparing many segments. Shows who does unusually well or badly.",
             {"type": "object", "properties": {
                 "step": {"type": "string", "description": STEP_DESC},
                 "by": {"type": "string", "description": f"One of: {', '.join(SEGMENT_COLUMNS)}."},
                 "where": WHERE, "days": DAYS}, "required": ["step", "by"]}),
    ToolSpec("when_did_it_change",
             "Whether a step's rate changed during the period (for everyone or a segment), and on which day. "
             "A real change means something broke or improved; a stable gap is normal behaviour.",
             {"type": "object", "properties": {
                 "step": {"type": "string", "description": STEP_DESC}, "where": WHERE},
              "required": ["step"]}),
    ToolSpec("daily_rates", "A step's rate for each day, to see a trend for yourself.",
             {"type": "object", "properties": {
                 "step": {"type": "string", "description": STEP_DESC}, "where": WHERE},
              "required": ["step"]}),
    ToolSpec("experiment_result",
             "The stats engine's verdict on an experiment (winner, loser, no_effect, too_early, broken_split "
             "or guardrail_fail), with the numbers behind it. Report this verdict as given.",
             {"type": "object", "properties": {
                 "id": {"type": "string"},
                 "min_effect": {"type": "number", "description": "Smallest relative change worth detecting. "
                                "Default 0.10."}}, "required": ["id"]}),
    ToolSpec("submit_report",
             "Finish: submit your findings. Only include problems a tool showed to be real changes.",
             {"type": "object", "properties": {
                 "summary": {"type": "string", "description": "Two or three sentences for the store owner."},
                 "problems": {"type": "array", "items": {"type": "object", "properties": {
                     "step": {"type": "string", "description": STEP_DESC},
                     "where": WHERE,
                     "start_day": {"type": "integer", "description": "Day it started (omit if always there)."},
                     "description": {"type": "string"},
                     "evidence": {"type": "string", "description": "The tool numbers that show it."}},
                     "required": ["step", "description", "evidence"]}},
                 "experiments": {"type": "array", "items": {"type": "object", "properties": {
                     "id": {"type": "string"}, "verdict": {"type": "string"},
                     "recommendation": {"type": "string"}}, "required": ["id", "verdict", "recommendation"]}},
                 "notes": {"type": "array", "items": {"type": "string"},
                           "description": "Normal patterns worth knowing, e.g. stable segment gaps."}},
              "required": ["summary", "problems", "experiments"]}),
]


class ToolError(Exception):
    pass


def judge_experiment(con, experiment_id: str, min_effect: float = 0.10):
    """The stats engine's decision on an experiment (shared by the tool and the grader)."""
    arms = experiment_arms(con, experiment_id)
    a, b = arms["A"], arms["B"]
    if not (0 < a.arm.rate < 1):
        raise ToolError("not enough data in the control arm yet")
    planned = sample_size_per_arm(a.arm.rate, float(min_effect))
    values = revenue_per_visitor(con, experiment_id)
    decision = decide(a.arm, b.arm, planned_per_arm=planned, revenue=(values["A"], values["B"]))
    return decision, arms, planned


def _where_text(where: dict | None) -> str:
    return ", ".join(f"{k}={v}" for k, v in (where or {}).items()) or "all visitors"


class AnalystTools:
    def __init__(self, con):
        self.con = con
        info = dict(con.execute("SELECT key, value FROM store_info").fetchall())
        self.store_name = info.get("name", "")
        first = con.execute("SELECT min(date), max(day) FROM sessions").fetchone()
        self.start = first[0] if isinstance(first[0], date) else date.fromisoformat(str(first[0]))
        self.last_day = int(first[1])
        self.experiment_ids = {e["experiment_id"] for e in list_experiments(con)}

    def day_label(self, day: int) -> str:
        return f"day {day} ({(self.start + timedelta(days=day)).isoformat()})"

    def execute(self, call: ToolCall) -> ToolResult:
        if call.parse_error:
            return ToolResult(call.id, call.name, call.parse_error, is_error=True)
        handler = getattr(self, f"_tool_{call.name}", None)
        if handler is None or call.name == "submit_report":
            return ToolResult(call.id, call.name, f"Unknown tool: {call.name}", is_error=True)
        try:
            return ToolResult(call.id, call.name, handler(**call.arguments))
        except TypeError as e:
            return ToolResult(call.id, call.name, f"Bad arguments for {call.name}: {e}", is_error=True)
        except (ToolError, ValueError) as e:
            return ToolResult(call.id, call.name, str(e), is_error=True)

    def submit(self, call: ToolCall):
        """Validate a report. Returns (Report, None) or (None, error message)."""
        try:
            return parse_report(call.arguments, self.experiment_ids), None
        except (ValueError, TypeError) as e:
            return None, f"Report not accepted: {e}. Fix it and call submit_report again."

    # -- tools ------------------------------------------------------------------------
    def _tool_overview(self) -> str:
        visits, orders, revenue = self.con.execute(
            """SELECT count(*), count(o.session_id), coalesce(sum(o.revenue), 0)
               FROM sessions s LEFT JOIN orders o USING (session_id) WHERE NOT s.is_bot""").fetchone()
        segs = []
        for col in SEGMENT_COLUMNS:
            values = [r[0] for r in self.con.execute(
                f"SELECT {col} FROM sessions GROUP BY {col} ORDER BY count(*) DESC").fetchall()]
            segs.append(f"{col} ({', '.join(values)})")
        exps = [f"{e['experiment_id']} on '{e['step']}' from day {e['start_day']}: {e['description']}"
                for e in list_experiments(self.con)]
        return "\n".join([
            f"Store: {self.store_name}. {self.last_day + 1} days: {self.day_label(0)} to {self.day_label(self.last_day)}.",
            f"{visits:,} visits (bots excluded), {orders:,} orders, revenue {revenue:,.0f}.",
            f"Funnel: {' -> '.join(STEPS)}.",
            "Segments: " + "; ".join(segs) + ".",
            "Experiments: " + ("; ".join(exps) if exps else "none") + ".",
        ])

    def _days(self, days):
        if days is None:
            return None
        if len(days) != 2 or not 0 <= days[0] <= days[1] <= self.last_day:
            raise ToolError(f"days must be [first, last] within 0..{self.last_day}")
        return (int(days[0]), int(days[1]))

    def _tool_funnel(self, where: dict | None = None, days=None) -> str:
        rows = funnel(self.con, where=where, days=self._days(days))
        parts = [f"{rows[0].step} {rows[0].sessions:,}"]
        parts += [f"{s.step} {s.sessions:,} ({s.rate_from_previous:.1%})" for s in rows[1:]]
        return f"Funnel for {_where_text(where)}: " + " | ".join(parts)

    def _tool_compare_segments(self, step: str, by: str, where: dict | None = None, days=None) -> str:
        gaps, small = insights.compare_segments(self.con, step, by, where=where, days=self._days(days))
        lines = [f"Leaving '{step}' by {by}, within {_where_text(where)}:"]
        for g in gaps:
            flag = "SIGNIFICANT" if g.significant else "not significant"
            lines.append(f"- {g.segment}: {g.rate:.1%} vs others {g.others_rate:.1%} ({g.relative:+.1%}), "
                         f"{fmt_p(g.p_value)}, {flag}, n={g.entered:,}")
        if small:
            lines.append(f"Too few visits to judge: {', '.join(small)}.")
        return "\n".join(lines)

    def _tool_when_did_it_change(self, step: str, where: dict | None = None) -> str:
        cp = insights.when_did_it_change(self.con, step, where=where)
        head = f"Leaving '{step}' for {_where_text(where)}: "
        if cp.significant:
            return (head + f"REAL CHANGE starting {self.day_label(cp.day)}: {cp.before_rate:.1%} before -> "
                    f"{cp.after_rate:.1%} after ({cp.relative_change:+.1%}), {fmt_p(cp.p_value)}.")
        return (head + f"no meaningful change over the period (largest shift {cp.relative_change:+.1%}, "
                f"{fmt_p(cp.p_value)}; a change must be significant and at least "
                f"{insights.MIN_MEANINGFUL_CHANGE:.0%}).")

    def _tool_daily_rates(self, step: str, where: dict | None = None) -> str:
        rows = insights.daily_rates(self.con, step, where=where)
        cells = [f"d{r.day}:{r.rate:.0%}" for r in rows]
        avg = sum(r.entered for r in rows) / max(1, len(rows))
        return (f"Leaving '{step}' for {_where_text(where)}, daily rate (about {avg:,.0f} visits/day reach it): "
                + " ".join(cells))

    def _tool_experiment_result(self, id: str, min_effect: float = 0.10) -> str:
        if id not in self.experiment_ids:
            raise ToolError(f"no experiment {id!r}; experiments: {', '.join(sorted(self.experiment_ids))}")
        d, arms, planned = judge_experiment(self.con, id, min_effect)
        a, b = arms["A"], arms["B"]
        c = d.comparison
        return (f"Experiment {id}: VERDICT {d.verdict.value}. {d.reason}\n"
                f"A {c.control_rate:.2%} of {a.arm.visitors:,} (revenue/visitor {a.revenue_per_visitor:.2f}); "
                f"B {c.treatment_rate:.2%} of {b.arm.visitors:,} (revenue/visitor {b.revenue_per_visitor:.2f}). "
                f"Lift {c.relative_lift:+.1%}, {fmt_p(c.p_value)}, planned {planned:,}/arm, "
                f"collected {d.progress:.0%}.")
