"""The comparison: the same model without tools, given an analytics export, as in a chat app.

This is how most people use AI with their data today: export a few tables, paste them
in, ask what's wrong. The export has the standard slices a dashboard offers: daily
totals, daily by device, each segment over the whole period, and experiment totals.
It answers with the same structured report, so both are graded the same way.
"""

from __future__ import annotations

import time

from ..analyst.agent import AnalystResult, is_context_limit
from ..analyst.tools import TOOL_SPECS, AnalystTools
from ..data.warehouse import SEGMENT_COLUMNS
from ..llm import ConversationFactory, ToolResult
from ..sim.config import STEPS

SUBMIT = next(t for t in TOOL_SPECS if t.name == "submit_report")

CHAT_SYSTEM = """\
You are an analytics expert. The user pastes their online store's analytics export. Find what \
is hurting sales and judge the running experiments, then call `submit_report` once.

What counts as a problem: a funnel step's rate that dropped at some point in time, for everyone \
or for a segment. A segment that has always done worse is normal behaviour, not a problem. \
Report each root cause once, for the narrowest segment the data supports, with the day it started \
(day 0 is the first date in the export). Steps are named by the step visitors leave: \
'payment' means payment -> purchase.

For each experiment give one verdict: winner, loser, no_effect (enough data, no significant \
difference), too_early (not enough visitors yet to decide; plan on about 10,000 per arm), \
broken_split (the arms' visitor counts are too uneven for the planned 50/50 split), or \
guardrail_fail (conversion went up but revenue per visitor went down significantly).
"""


def _rows(con, sql: str, params=()) -> list[tuple]:
    return con.execute(sql, list(params)).fetchall()


def analytics_export(con) -> str:
    """A compact, dashboard-style export of the store's data, as CSV sections."""
    step_cols = ", ".join(
        f"count(DISTINCT e.session_id) FILTER (WHERE e.step_index = {i}) AS {s}" for i, s in enumerate(STEPS))
    out = []

    out.append("# Daily funnel, all visitors (bots excluded)")
    out.append("date," + ",".join(STEPS))
    for row in _rows(con, f"""SELECT s.date, {step_cols} FROM events e JOIN sessions s USING (session_id)
                               WHERE NOT s.is_bot GROUP BY s.date ORDER BY s.date"""):
        out.append(",".join(str(v) for v in row))

    out.append("\n# Daily funnel by device")
    out.append("date,device," + ",".join(STEPS))
    for row in _rows(con, f"""SELECT s.date, s.device, {step_cols} FROM events e JOIN sessions s USING (session_id)
                               WHERE NOT s.is_bot GROUP BY s.date, s.device ORDER BY s.date, s.device"""):
        out.append(",".join(str(v) for v in row))

    out.append("\n# Funnel by segment, whole period")
    out.append("dimension,value," + ",".join(STEPS))
    for col in SEGMENT_COLUMNS:
        for row in _rows(con, f"""SELECT s.{col}, {step_cols} FROM events e JOIN sessions s USING (session_id)
                                   WHERE NOT s.is_bot GROUP BY s.{col} ORDER BY s.{col}"""):
            out.append(f"{col}," + ",".join(str(v) for v in row))

    out.append("\n# Experiments (visitors who saw the tested page; purchases and revenue from them)")
    out.append("experiment,description,tested_step,start_day,variant,visitors,purchases,revenue")
    for row in _rows(con, """
            SELECT a.experiment_id, x.description, x.step, x.start_day, a.variant, count(*),
                   count(o.session_id), round(coalesce(sum(o.revenue), 0), 2)
            FROM assignments a JOIN experiments x USING (experiment_id)
            JOIN sessions s USING (session_id) LEFT JOIN orders o USING (session_id)
            WHERE NOT s.is_bot GROUP BY ALL ORDER BY 1, 5"""):
        out.append(",".join(str(v) for v in row))
    return "\n".join(out) + "\n"


def run_chat(new_conversation: ConversationFactory, con, *, max_turns: int = 3) -> AnalystResult:
    """One pasted export, one answer (with up to two chances to fix an invalid report)."""
    tools = AnalystTools(con)
    conv = new_conversation(CHAT_SYSTEM, [SUBMIT])
    conv.add_user_message("Here is my store's analytics export:\n\n" + analytics_export(con)
                          + "\nWhat's going wrong, and how did the experiments do?")
    started = time.monotonic()
    tokens_in = tokens_out = turn_no = 0
    status, report, error = "no_tool_calls", None, ""
    trajectory = []
    for turn_no in range(1, max_turns + 1):
        try:
            turn = conv.next_turn()
        except Exception as e:
            status = "context_limit" if is_context_limit(e) else "llm_error"
            error = f"{type(e).__name__}: {e}"
            break
        tokens_in += turn.input_tokens
        tokens_out += turn.output_tokens
        trajectory.append({"step": turn_no, "text": turn.text,
                           "tool_calls": [{"name": c.name, "arguments": c.arguments} for c in turn.tool_calls]})
        calls = [c for c in turn.tool_calls if c.name == "submit_report" and not c.parse_error]
        if not calls:
            if turn.tool_calls:
                conv.add_tool_results([ToolResult(c.id, c.name, "Only submit_report is available.", is_error=True)
                                       for c in turn.tool_calls])
            else:
                conv.add_user_message("Please call submit_report with your findings.")
            continue
        parsed, problem = tools.submit(calls[0])
        results = [ToolResult(c.id, c.name, "Report received." if parsed else problem, is_error=parsed is None)
                   for c in calls[:1]]
        results += [ToolResult(c.id, c.name, "Only one report is needed.") for c in turn.tool_calls[1:]]
        conv.add_tool_results(results)
        if parsed is not None:
            status, report = "submitted", parsed
            break
    return AnalystResult(status, report, turn_no, tokens_in, tokens_out,
                         round(time.monotonic() - started, 1), error, trajectory)
