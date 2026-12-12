"""Lift as an operator: the weekly session that reviews experiments and proposes new ones.

It can plan tests, ask to launch them, stop them, and ask to ship winners. It can't
launch or ship anything itself: those become requests that a human approves.
"""

from __future__ import annotations

from ..analyst import run_analyst
from ..analyst.agent import AnalystResult
from ..analyst.tools import TOOL_SPECS as ANALYST_SPECS
from ..analyst.tools import AnalystTools, ToolError
from ..llm import ConversationFactory, ToolSpec
from ..stats.decision import fmt_p
from .store import LiveError, LiveStore

ID = {"type": "string"}
REASON = {"type": "string", "description": "One or two sentences for the human who approves it."}

OPERATOR_SPECS = [
    ToolSpec("list_ideas", "The team's backlog of changes that could be tested, and which were tried already.",
             {"type": "object", "properties": {}, "required": []}),
    ToolSpec("plan_experiment",
             "Plan an A/B test of an idea: the stats engine works out visitors needed per arm and duration "
             "from recent traffic. Returns a plan id.",
             {"type": "object", "properties": {
                 "idea_id": ID,
                 "min_effect": {"type": "number", "description": "Smallest relative change worth detecting "
                                "(default 0.10). Smaller means a longer test."},
                 "traffic_share": {"type": "number", "description": "Share of visitors in the test, 0-1 "
                                   "(default 1)."}}, "required": ["idea_id"]}),
    ToolSpec("request_launch", "Ask a human to approve launching a planned test. Nothing starts until they do.",
             {"type": "object", "properties": {"plan_id": ID, "reason": REASON},
              "required": ["plan_id", "reason"]}),
    ToolSpec("experiments_status",
             "Every experiment you've run: progress and the stats engine's current verdict.",
             {"type": "object", "properties": {}, "required": []}),
    ToolSpec("stop_experiment", "Stop a running test (e.g. a loser, no effect, broken split or guardrail fail).",
             {"type": "object", "properties": {"id": ID, "reason": REASON}, "required": ["id", "reason"]}),
    ToolSpec("request_ship",
             "Ask a human to approve shipping a winning test's change to everyone. Only winners can ship.",
             {"type": "object", "properties": {"id": ID, "reason": REASON}, "required": ["id", "reason"]}),
]

# The operator keeps the analyst's read-only tools (minus the per-experiment one, which
# experiments_status replaces with the planned sample size) and its report.
SPECS = [s for s in ANALYST_SPECS if s.name != "experiment_result"] + OPERATOR_SPECS

OPERATOR_PROMPT = """\
You run the experimentation programme for an online store, one weekly session at a time. You \
can read the data, plan tests and stop them, but launching a test and shipping a change both \
need a human's approval: you ask, they decide.

Each session:
1. Call `experiments_status`. For each experiment:
   - winner: `request_ship` (only winners can ship);
   - loser, no_effect, guardrail_fail or broken_split: `stop_experiment` with the reason;
   - too_early: leave it running. Never decide early, however good it looks.
2. Call `list_ideas`. For untested ideas on funnel steps with no running test, `plan_experiment` \
then `request_launch`, with a short reason. Prefer ideas likely to matter; one test per step.
3. Optionally check the data for sudden problems (`when_did_it_change`).
4. Call `submit_report`: summarise what you did and what needs approval. Include every \
experiment that has collected data, with the verdict `experiments_status` gave.

Every number must come from a tool. Be efficient: you have a limited number of steps.
"""

OPERATOR_TASK = "Run this week's experimentation session."


class OperatorTools(AnalystTools):
    def __init__(self, store: LiveStore, con):
        super().__init__(con)
        self.store = store

    def _guard(self, fn, *args):
        try:
            return fn(*args)
        except LiveError as e:
            raise ToolError(str(e)) from None

    def _tool_experiment_result(self, id: str, min_effect: float = 0.10) -> str:
        raise ToolError("use experiments_status")

    def _tool_list_ideas(self) -> str:
        tried = {}
        for e in self.store.experiments():
            tried[e.idea_id] = f"{e.status} as {e.id}"
        lines = [f"- {i.id} (on '{i.step}'): {i.title}. {i.notes}".rstrip() + f" [{tried.get(i.id, 'untested')}]"
                 for i in self.store.available_ideas()]
        busy = sorted(self.store._busy_steps())
        return "Backlog:\n" + "\n".join(lines) + f"\nSteps with a running test: {', '.join(busy) or 'none'}."

    def _tool_plan_experiment(self, idea_id: str, min_effect: float = 0.10, traffic_share: float = 1.0) -> str:
        p = self._guard(self.store.plan, idea_id, float(min_effect), float(traffic_share))
        return (f"{p['id']}: test '{p['title']}' on '{p['step']}'. Baseline purchase rate after that step "
                f"{p['baseline']:.1%}; to detect a {p['min_effect']:.0%} change: {p['per_arm']:,} visitors per arm, "
                f"about {p['days_needed']} days at {p['traffic_share']:.0%} of traffic.")

    def _tool_request_launch(self, plan_id: str, reason: str) -> str:
        r = self._guard(self.store.request_launch, plan_id, reason)
        return f"Request {r['id']} to launch {plan_id} is waiting for human approval."

    def _tool_experiments_status(self) -> str:
        views = self.store.experiments()
        if not views:
            return "No experiments yet."
        return self._status_lines(views)

    def _status_lines(self, views) -> str:
        lines = []
        for e in views:
            head = f"- {e.id} '{e.title}' on '{e.step}', started day {e.start_day}, {e.status}"
            if e.start_day >= self.store.day:
                lines.append(head + ": no data yet.")
                continue
            try:
                d = self.store.verdict(e.id)
            except LiveError as err:
                lines.append(head + f": {err}")
                continue
            c = d.comparison
            lines.append(head + f": VERDICT {d.verdict.value}. {c.relative_lift:+.1%} ({fmt_p(c.p_value)}), "
                         f"{d.progress:.0%} of planned {e.planned_per_arm:,}/arm. {d.reason}")
        pending = self.store.pending()
        if pending:
            lines.append("Waiting for approval: " + ", ".join(f"{r['id']} ({r['kind']} {r['target']})" for r in pending))
        return "\n".join(lines)

    def _tool_stop_experiment(self, id: str, reason: str) -> str:
        self._guard(self.store.stop, id, reason)
        return f"Stopped {id}."

    def _tool_request_ship(self, id: str, reason: str) -> str:
        r = self._guard(self.store.request_ship, id, reason)
        return f"Request {r['id']} to ship {id} is waiting for human approval."


def run_session(new_conversation: ConversationFactory, store: LiveStore, *, max_steps: int = 30,
                on_step=None) -> AnalystResult:
    con = store.connect()
    try:
        tools = OperatorTools(store, con)
        return run_analyst(new_conversation, con, max_steps=max_steps, on_step=on_step, tools=tools,
                           specs=SPECS, system=OPERATOR_PROMPT, task=OPERATOR_TASK)
    finally:
        con.close()
