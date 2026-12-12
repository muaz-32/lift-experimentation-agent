"""M5: a season. Lift runs the store week after week on its own, remembering through a notebook.

Each week:
  1. the policy runs its session (the Lift agent, or a fixed checklist with no AI);
  2. problems in the agent's report go to engineering, who fix real ones (`LiveStore.file_ticket`);
  3. an approver answers the launch and ship requests (by default it approves everything the
     code rules allow, so the season is autonomous within those rules);
  4. time moves forward a week.

At the end the season is scored on money: the extra revenue the store really earned (worked
out from the hidden truth) compared with doing nothing. See `score_season`.

A season lives in the live store's folder, next to state.json:
    season.json      progress, the agent's notebook, a record of each session
    sessions/        each week's report and trajectory
Runs resume where they stopped, so a provider's daily limit only pauses a season.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable

from ..analyst import parse_report, run_analyst, to_markdown
from ..analyst.agent import trajectory_json
from ..analyst.tools import ToolError, _where_text
from ..bench.runner import _redact
from ..data import insights
from ..llm import ConversationFactory, ToolSpec
from ..sim import StoreConfig
from ..sim.config import TRANSITIONS
from ..stats.decision import fmt_p
from .operator import SPECS as OPERATOR_SPECS
from .operator import OperatorTools
from .store import FIX_DAYS, LiveError, LiveStore
from .value import expected_daily_revenue, season_value, shipped_effect, with_effects

WEEK = 7
NOTEBOOK_LIMIT = 2000
BRIEFING_LOG_LINES = 25
RETRY_STATUSES = {"llm_error"}  # the provider failed (e.g. a rate limit): retry the week later

SEASON_PROMPT = """\
You run the experimentation programme for an online store over a season of weekly sessions. \
The season is scored on the real extra revenue the store earns before it ends: good changes \
shipped early are worth most, problems fixed early save money, and a change that sells more \
but earns less costs money.

You can read the data, propose tests and stop them. Launching a test and shipping a change need \
a human's approval, which comes right after your session. Problems you report in `submit_report` \
go to engineering: they fix real ones within days, and false alarms waste their time.

The briefing gives you this week's facts: what happened since last session, every running \
test's verdict, the backlog with how long a test of each idea would take, and your notebook.

Each session:
1. Running tests. Winner: `request_ship`. Loser, no_effect, guardrail_fail or broken_split: \
`stop_experiment` with the reason. too_early: leave it running; never decide early.
2. New tests. For each funnel step with no running test, `propose_test` the most promising \
untested idea there. Use what you've learned about which kinds of change work in this store. \
A test holds its step until it ends, so a long test of a weak idea blocks better ones; tests \
run fastest at full traffic. A test that can't finish before the season ends can't pay off.
3. Problems. `health_check` looks for sudden changes at every step. If a step dropped, narrow it \
down with `compare_segments` and `when_did_it_change` for a segment. Problems hiding in one \
segment may not show in the totals, so look at segments now and then. Report a problem only if \
a tool shows a REAL CHANGE, as narrowly as the evidence supports, with the day it started, and \
not if the briefing says engineering already handled it.
4. `update_notebook`: rewrite your notes for next week: lessons, what's running and why, what to \
do next. Under 1,500 characters: it's all you'll remember.
5. `submit_report`, with every running test and the verdict the briefing gave.

Every number must come from a tool or the briefing. Be efficient: you have a limited number of \
steps, and you can call several tools in one step.
"""

ID = {"type": "string"}
REASON = {"type": "string", "description": "One or two sentences for the human who approves it."}
WHERE = {"type": "object", "description": "Segment filter, e.g. {\"device\": \"mobile\"}; omit for everyone.",
         "additionalProperties": {"type": "string"}}
SINCE = {"type": "integer", "description": "Only look at days from this one on (default: the last 28 days)."}

SEASON_TOOL_SPECS = [
    ToolSpec("propose_test",
             "Plan an A/B test of an idea from the backlog and ask the human to launch it. The stats engine "
             "works out the visitors needed and the duration.",
             {"type": "object", "properties": {
                 "idea_id": ID, "reason": REASON,
                 "min_effect": {"type": "number", "description": "Smallest relative change worth detecting "
                                "(default 0.10). Smaller means a longer test."},
                 "traffic_share": {"type": "number", "description": "Share of visitors in the test, 0-1 "
                                   "(default 1)."}}, "required": ["idea_id", "reason"]}),
    ToolSpec("health_check",
             "Look for a sudden change at every funnel step at once, for everyone or one segment.",
             {"type": "object", "properties": {"where": WHERE, "since_day": SINCE}, "required": []}),
    ToolSpec("update_notebook",
             "Replace your notebook with new text. Next week you'll see only the notebook and a briefing, "
             "not this conversation.",
             {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}),
]

# The analyst's read-only tools and the operator's actions. Planning and launching are one step
# here, and the briefing replaces the status and backlog tools: every spec is re-sent each step.
DROPPED = {"plan_experiment", "request_launch", "daily_rates", "overview", "list_ideas", "experiments_status"}


def _with_since(spec: ToolSpec) -> ToolSpec:
    """Season change checks can look at recent days only."""
    if spec.name != "when_did_it_change":
        return spec
    params = {**spec.parameters, "properties": {**spec.parameters["properties"], "since_day": SINCE}}
    return ToolSpec(spec.name, spec.description, params)


SPECS = [_with_since(s) for s in OPERATOR_SPECS if s.name not in DROPPED] + SEASON_TOOL_SPECS
RECENT_DAYS = 28


class SeasonTools(OperatorTools):
    def __init__(self, store: LiveStore, con, notebook: str):
        super().__init__(store, con)
        self.notebook = notebook

    def _running(self) -> list:
        return [e for e in self.store.experiments() if e.status == "running" and e.start_day < self.store.day]

    def _tool_experiments_status(self) -> str:
        """Verdicts for running tests only; finished ones get one line each, to keep requests small."""
        lines = []
        for e in self.store.experiments():
            if e.status == "running":
                continue
            ended = f" (ran days {e.start_day}-{e.end_day})" if e.end_day is not None else ""
            lines.append(f"- {e.id} '{e.idea_id}' on '{e.step}': {e.status}{ended}")
        finished = ("Finished:\n" + "\n".join(lines)) if lines else "Finished: none."
        running = [e for e in self.store.experiments() if e.status == "running"]
        if not running:
            return "Running: none.\n" + finished
        return "Running:\n" + self._status_lines(running) + "\n" + finished

    def backlog(self) -> str:
        """Untested ideas, with how long a test would take at the defaults."""
        tried = {e.idea_id for e in self.store.experiments()}
        busy = self.store._busy_steps()
        lines = []
        for i in self.store.available_ideas():
            if i.id in tried:
                continue
            try:
                est = self.store.estimate(i.id)
                length = f"about {est['days_needed']} days to detect a 10% change at full traffic"
            except LiveError as e:
                length = str(e)
            new = " NEW" if i.available_day > 0 and i.available_day > self.store.day - 7 else ""
            lines.append(f"- {i.id}{new} (on '{i.step}'{', step busy' if i.step in busy else ''}): {i.title}. "
                         f"{i.notes} [{length}]")
        return "Untested ideas:\n" + ("\n".join(lines) if lines else "none")

    def _tool_propose_test(self, idea_id: str, reason: str, min_effect: float = 0.10,
                           traffic_share: float = 1.0) -> str:
        if idea_id in {e.idea_id for e in self.store.experiments()}:
            raise ToolError(f"'{idea_id}' was already tested")
        plan_text = self._tool_plan_experiment(idea_id, min_effect, traffic_share)
        plan_id = plan_text.split(":", 1)[0]
        return plan_text + " " + self._tool_request_launch(plan_id, reason)

    def _change_line(self, step: str, where: dict | None, since_day: int | None) -> str:
        since = max(0, self.store.day - RECENT_DAYS) if since_day is None else int(since_day)
        cp = insights.when_did_it_change(self.con, step, where=where, since_day=since)
        if cp.significant:
            kind = "DROP" if cp.relative_change < 0 else "RISE"
            return (f"'{step}': REAL CHANGE ({kind}) starting {self.day_label(cp.day)}: {cp.before_rate:.1%} -> "
                    f"{cp.after_rate:.1%} ({cp.relative_change:+.1%}), {fmt_p(cp.p_value)}")
        return f"'{step}': no real change (largest shift {cp.relative_change:+.1%})"

    def _tool_health_check(self, where: dict | None = None, since_day: int | None = None) -> str:
        since = max(0, self.store.day - RECENT_DAYS) if since_day is None else int(since_day)
        head = f"Changes since day {since} for {_where_text(where)}:"
        return head + "\n" + "\n".join(self._change_line(s, where, since_day) for s in TRANSITIONS)

    def _tool_when_did_it_change(self, step: str, where: dict | None = None, since_day: int | None = None) -> str:
        return f"Leaving {self._change_line(step, where, since_day)} (for {_where_text(where)})"

    def submit(self, call):
        try:
            return parse_report(call.arguments, self.experiment_ids, {e.id for e in self._running()}), None
        except (ValueError, TypeError) as e:
            return None, f"Report not accepted: {e}. Fix it and call submit_report again."

    def _tool_update_notebook(self, text: str) -> str:
        text = str(text).strip()
        self.notebook = text[:NOTEBOOK_LIMIT]
        if len(text) > NOTEBOOK_LIMIT:
            return f"Saved, cut to the first {NOTEBOOK_LIMIT} characters. Keep it shorter next time."
        return f"Notebook saved ({len(text)} characters)."


# -- policies: who runs the weekly session ---------------------------------------------------------
@dataclass
class WeekResult:
    status: str
    steps: int = 0
    tokens: int = 0
    notes: list[str] = field(default_factory=list)
    report_md: str = ""
    trajectory: str = ""


class ChecklistPolicy:
    """No AI: the same procedure every week. Ship winners, stop the rest, and test the next
    untested idea on each free step, in backlog order, at the default min_effect. Never looks
    for problems."""
    name = "checklist"

    def week(self, season: "Season") -> WeekResult:
        store = season.store
        done = []
        for e in store.experiments():
            if e.status != "running" or e.start_day >= store.day:
                continue
            try:
                verdict = store.verdict(e.id).verdict.value
            except LiveError:
                continue
            if verdict == "winner":
                store.request_ship(e.id, "the stats engine calls it a winner")
                done.append(f"asked to ship {e.id}")
            elif verdict != "too_early":
                store.stop(e.id, f"stats engine verdict: {verdict}")
                done.append(f"stopped {e.id} ({verdict})")
        tried = {e.idea_id for e in store.experiments()}
        busy = set(store._busy_steps())
        for idea in store.available_ideas():
            if idea.id in tried or idea.step in busy:
                continue
            try:
                plan = store.plan(idea.id)
                store.request_launch(plan["id"], "next untested idea on a free step")
            except LiveError:
                continue
            busy.add(idea.step)
            done.append(f"asked to launch '{idea.id}'")
        return WeekResult("done", notes=done)


class AgentPolicy:
    """The Lift agent, with a notebook carried from week to week."""
    name = "agent"

    def __init__(self, new_conversation: ConversationFactory, *, max_steps: int = 30, on_step=None):
        self.new_conversation = new_conversation
        self.max_steps = max_steps
        self.on_step = on_step

    def week(self, season: "Season") -> WeekResult:
        store = season.store
        con = store.connect()
        try:
            tools = SeasonTools(store, con, season.state["notebook"])
            result = run_analyst(self.new_conversation, con, max_steps=self.max_steps, on_step=self.on_step,
                                 tools=tools, specs=SPECS, system=SEASON_PROMPT, task=season.briefing(tools))
        finally:
            con.close()
        week = WeekResult(result.status, result.steps, result.input_tokens + result.output_tokens,
                          trajectory=trajectory_json(result))
        if result.error:
            week.notes.append(f"error: {_redact(result.error)[:300]}")
        if result.status in RETRY_STATUSES:
            return week
        season.state["notebook"] = tools.notebook
        if result.report is not None:
            week.report_md = to_markdown(result.report, f"{store.config.name}, day {store.day}")
            for p in result.report.problems:
                week.notes.append(store.file_ticket(p.step, p.where, p.description))
        return week


# -- approvers: the human in the loop -----------------------------------------------------------------
Approver = Callable[[LiveStore, dict], tuple[bool, str]]


def approve_all(store: LiveStore, request: dict) -> tuple[bool, str]:
    """Autonomous mode: approve everything; the code rules still refuse what isn't allowed."""
    return True, ""


# -- the season ------------------------------------------------------------------------------------------
class Season:
    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self.path = self.folder / "season.json"
        if not self.path.exists():
            raise FileNotFoundError(f"no season in {folder}; start one with `lift season new`")
        self.state = json.loads(self.path.read_text())
        self.store = LiveStore(self.folder)

    @classmethod
    def create(cls, scenario: Path, folder: Path, *, weeks: int, policy: str, start_day: int = 14) -> "Season":
        if weeks < 1:
            raise ValueError("a season needs at least one week")
        if policy not in ("agent", "checklist"):
            raise ValueError("policy must be 'agent' or 'checklist'")
        if (Path(folder) / "state.json").exists():
            raise ValueError(f"{folder} already holds a store; pick a new folder")
        LiveStore.create(scenario, folder, start_day=start_day)
        state = {"weeks": weeks, "policy": policy, "start_day": start_day, "week": 0, "notebook": "",
                 "log_seen": 0, "sessions": []}
        (Path(folder) / "season.json").write_text(json.dumps(state, indent=2))
        return cls(folder)

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, indent=2))
        tmp.replace(self.path)

    @property
    def done(self) -> bool:
        return self.state["week"] >= self.state["weeks"]

    @property
    def end_day(self) -> int:
        return self.state["start_day"] + WEEK * self.state["weeks"]

    def briefing(self, tools: SeasonTools) -> str:
        week, weeks, day = self.state["week"] + 1, self.state["weeks"], self.store.day
        log = self.store.state["log"][self.state["log_seen"]:]
        if len(log) > BRIEFING_LOG_LINES:
            log = [f"(… {len(log) - BRIEFING_LOG_LINES} earlier entries)"] + log[-BRIEFING_LOG_LINES:]
        notebook = self.state["notebook"] or "(empty: this is your first week)"
        return (f"Week {week} of {weeks}, day {day} (data up to day {day - 1}). The season ends on day "
                f"{self.end_day}, so a change shipped now earns for {self.end_day - day} more days.\n\n"
                f"Since your last session:\n" + "\n".join(f"- {line}" for line in log) +
                f"\n\nTests:\n{tools._tool_experiments_status()}\n\n{tools.backlog()}"
                f"\n\nYour notebook:\n{notebook}\n\nRun this week's session.")

    def run_week(self, policy, approver: Approver = approve_all) -> WeekResult:
        if self.done:
            raise ValueError("the season is over; score it with `lift season score`")
        store = self.store
        log_before = len(store.state["log"])
        result = policy.week(self)
        if result.status in RETRY_STATUSES:
            return result  # nothing recorded: the week reruns next time
        week = self.state["week"] + 1
        for req in list(store.pending()):
            ok, why = approver(store, req)
            try:
                if ok:
                    store.approve(req["id"])
                else:
                    store.reject(req["id"], why)
            except LiveError as e:
                store.reject(req["id"], str(e))
        result.notes += store.advance(WEEK)
        out = self.folder / "sessions"
        out.mkdir(exist_ok=True)
        if result.report_md:
            (out / f"week-{week:02d}.md").write_text(result.report_md)
        if result.trajectory:
            (out / f"week-{week:02d}.json").write_text(result.trajectory)
        # The next briefing starts from this week's own actions, so the agent sees what it did and what happened.
        self.state["log_seen"] = log_before
        self.state["sessions"].append({"week": week, "day": store.day - WEEK, "status": result.status,
                                       "steps": result.steps, "tokens": result.tokens, "notes": result.notes})
        self.state["week"] = week
        self.save()
        return result


# -- scoring ------------------------------------------------------------------------------------------------
def _base(store: LiveStore) -> StoreConfig:
    return StoreConfig.from_dict(store.state["scenario"])


def counterfactuals(store: LiveStore, start_day: int, end_day: int) -> dict[str, float]:
    """Reference points that need no run: shipping every idea untested, and the oracle that
    knows the truth (ships every real gain the day it's suggested, fixes problems as they start)."""
    base, days = _base(store), range(start_day, end_day)
    ideas = [i for i in base.ideas if i.available_day < end_day]
    ship_all = with_effects(base, [shipped_effect(i, max(i.available_day, start_day)) for i in ideas])
    good = [shipped_effect(i, max(i.available_day, start_day)) for i in ideas
            if i.true_multiplier * i.revenue_multiplier > 1]
    fixed = [p if p.multiplier >= 1 or p.start_day >= end_day else
             replace(p, end_day=max(p.start_day, start_day) + FIX_DAYS - 1) for p in base.planted]
    oracle = with_effects(replace(base, planted=fixed), good)
    return {"ship_all": season_value(ship_all, base, days), "oracle": season_value(oracle, base, days)}


def score_season(season: Season) -> dict:
    store, st = season.store, season.state
    start, end = st["start_day"], season.end_day
    played = min(end, store.day)
    days = range(start, played)
    base = _base(store)
    value = season_value(store.world(), base, days)
    refs = counterfactuals(store, start, played)
    ideas = {i.id: i for i in base.ideas}
    shipped = [{"idea": s["idea_id"], "day": s["day"],
                "true_value": round(ideas[s["idea_id"]].true_multiplier * ideas[s["idea_id"]].revenue_multiplier, 3)}
               for s in store.state["shipped"]]
    shipped_ids = {s["idea"] for s in shipped}
    tested = {e.idea_id: e.status for e in store.experiments()}
    missed = [i.id for i in base.ideas if i.available_day < played and i.true_multiplier * i.revenue_multiplier > 1
              and i.id not in shipped_ids]
    tickets = store.state.get("tickets", [])
    problems = []
    for k, p in enumerate(base.planted):
        if p.multiplier >= 1 or p.start_day >= played:
            continue
        t = next((t for t in tickets if t.get("planted") == k), None)
        problems.append({"label": p.label, "start_day": p.start_day,
                         "reported_day": t["day"] if t else None,
                         "days_to_report": (t["day"] - p.start_day) if t else None})
    return {
        "store": store.config.name, "policy": st["policy"], "weeks_done": st["week"], "weeks": st["weeks"],
        "baseline_revenue": float(expected_daily_revenue(base, days).sum()),
        "value": value, "ship_all": refs["ship_all"], "oracle": refs["oracle"],
        "share_of_oracle": value / refs["oracle"] if refs["oracle"] > 0 else 0.0,
        "shipped": shipped, "harmful_shipped": [s["idea"] for s in shipped if s["true_value"] < 1],
        "missed_gains": missed, "tested": tested,
        "problems": problems, "false_alarms": sum(1 for t in tickets if t.get("planted") is None),
        "failed_weeks": sum(1 for s in st["sessions"] if s["status"] not in ("done", "submitted")),
        "tokens": sum(s["tokens"] for s in st["sessions"]),
    }


def money(x: float) -> str:
    return f"{'-' if x < 0 else ''}${abs(x):,.0f}"


def score_markdown(scores: list[dict]) -> str:
    """One table for one or more seasons of the same scenario, with the reference points."""
    s0 = scores[0]
    best = s0["oracle"]

    def share(x: float) -> str:
        return f"{x / best:.0%}" if best > 0 else "n/a"

    lines = [f"# Season results: {s0['store']}", "",
             f"Extra revenue is what the store really earned (worked out from the hidden truth) above doing "
             f"nothing, which would have earned {money(s0['baseline_revenue'])} over the same days.", "",
             "| Who ran the store | Weeks | Extra revenue | Share of best possible | Shipped | Harmful shipped "
             "| Real gains missed | Problems caught | False alarms | Tokens |",
             "|---|---|---|---|---|---|---|---|---|---|",
             f"| Nobody (do nothing) | | {money(0)} | 0% | | | | | | |",
             f"| Ship every idea untested | | {money(s0['ship_all'])} | {share(s0['ship_all'])} | all | | | | | |"]
    for s in scores:
        caught = sum(1 for p in s["problems"] if p["reported_day"] is not None)
        delays = ", ".join(f"{p['days_to_report']}d" for p in s["problems"] if p["days_to_report"] is not None)
        label = "Lift agent" if s["policy"] == "agent" else "Checklist, no AI"
        lines.append(f"| {label} | {s['weeks_done']}/{s['weeks']} | {money(s['value'])} | {share(s['value'])} | "
                     f"{', '.join(x['idea'] for x in s['shipped']) or 'none'} | "
                     f"{', '.join(s['harmful_shipped']) or 'none'} | {', '.join(s['missed_gains']) or 'none'} | "
                     f"{caught}/{len(s['problems'])}{f' ({delays} after it started)' if delays else ''} | "
                     f"{s['false_alarms']} | {s['tokens']:,} |")
    lines += [f"| Oracle (knows the truth) | | {money(best)} | 100% | | | | | | |", "",
              "The oracle ships every real gain the day it's suggested and has problems fixed as they start: "
              "the most any policy could earn.",
              "Seasons of different lengths shouldn't share a table; an unfinished season is scored on the "
              "weeks played so far, with the reference rows for the same days."]
    return "\n".join(lines) + "\n"
