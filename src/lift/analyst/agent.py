"""The read-only analyst: investigates a store with tools and submits a structured report."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from ..llm import ConversationFactory, ToolResult
from .report import Report
from .tools import TOOL_SPECS, AnalystTools

SYSTEM_PROMPT = """\
You are an analytics expert reviewing an online store's data. Find what is hurting sales and \
judge the running experiments, then submit a report. You can only read data; you change nothing.

How to work:
1. Start with `overview` and `funnel`.
2. Look for problems step by step. Use `when_did_it_change` to see if a step's rate changed, and \
`compare_segments` to see which segments do unusually badly at a step. A problem limited to one \
segment can hide in the totals, so when a segment looks bad, check that segment with \
`when_did_it_change` too, and narrow it down (e.g. device, then browser within that device).
3. Judge each experiment with `experiment_result` and report its verdict exactly as given.
4. Call `submit_report`.

What counts as a problem: a rate that dropped at some point (a REAL CHANGE from \
`when_did_it_change`), for everyone or for a segment. A segment that has always done worse \
(for example, mobile visitors adding less to cart all month) is normal behaviour, not a problem: \
put it in notes at most.

Rules:
- Every number in your report must come from a tool result.
- Only report a problem that a tool showed to be a real change.
- Describe each problem's segment as narrowly as the evidence supports, and give the day it started.
- Report each root cause once. If mobile Safari broke, "all mobile" and "all Safari" also look worse,
  but only because they include mobile Safari: mention that as evidence, not as separate problems.
- Be efficient: you have a limited number of steps.
"""

TASK = "Review this store's data and submit your weekly report."
NUDGE = "You replied without calling a tool. Continue with the tools, and finish with `submit_report`."
MAX_IDLE = 3
TRIM_KEEP = 3  # older tool outputs get shortened, to stay within small request limits

CONTEXT_LIMIT_PHRASES = ("request too large", "context_length_exceeded", "maximum context length",
                         "prompt is too long")


def is_context_limit(e: Exception) -> bool:
    if getattr(e, "status_code", None) == 413:
        return True
    return any(p in str(e).lower() for p in CONTEXT_LIMIT_PHRASES)


@dataclass
class AnalystResult:
    status: str  # submitted | max_steps | no_tool_calls | context_limit | llm_error
    report: Report | None
    steps: int
    input_tokens: int
    output_tokens: int
    duration_s: float
    error: str = ""
    trajectory: list[dict[str, Any]] = field(default_factory=list)


def run_analyst(
    new_conversation: ConversationFactory,
    con,
    *,
    max_steps: int = 30,
    on_step: Callable[[int, str, list], None] | None = None,
    tools=None,
    specs=None,
    system: str = SYSTEM_PROMPT,
    task: str = TASK,
) -> AnalystResult:
    """Run the tool loop until the model submits a valid report. The defaults are the M2
    read-only analyst; M4's operator passes its own tools, tool specs, prompt and task."""
    tools = tools or AnalystTools(con)
    conv = new_conversation(system, specs or TOOL_SPECS)
    conv.add_user_message(task)
    started = time.monotonic()
    trajectory: list[dict[str, Any]] = []
    tokens_in = tokens_out = idle = step = 0
    status, report, error = "max_steps", None, ""

    for step in range(1, max_steps + 1):
        try:
            turn = conv.next_turn()
        except Exception as e:  # a provider error that survived the SDK's retries
            status = "context_limit" if is_context_limit(e) else "llm_error"
            error = f"{type(e).__name__}: {e}"
            break
        tokens_in += turn.input_tokens
        tokens_out += turn.output_tokens
        record: dict[str, Any] = {"step": step, "text": turn.text,
                                  "tool_calls": [{"name": c.name, "arguments": c.arguments} for c in turn.tool_calls],
                                  "results": []}
        if on_step:
            on_step(step, turn.text, turn.tool_calls)

        if not turn.tool_calls:
            trajectory.append(record)
            idle += 1
            if idle >= MAX_IDLE:
                status = "no_tool_calls"
                break
            conv.add_user_message(NUDGE)
            continue
        idle = 0

        results = []
        for call in turn.tool_calls:
            if call.name == "submit_report" and not call.parse_error:
                parsed, problem = tools.submit(call)
                if parsed is not None and report is None:
                    report = parsed
                    results.append(ToolResult(call.id, call.name, "Report received."))
                else:
                    results.append(ToolResult(call.id, call.name, problem or "Report already received.",
                                              is_error=parsed is None))
            else:
                results.append(tools.execute(call))
        remaining = max_steps - step
        if report is None and remaining in (3, 1):
            results[-1].content += f"\n\n[{remaining} step(s) left: call submit_report soon.]"
        conv.add_tool_results(results)
        conv.compact(keep_last=TRIM_KEEP)
        record["results"] = [{"name": r.name, "is_error": r.is_error, "content": r.content} for r in results]
        trajectory.append(record)
        if report is not None:
            status = "submitted"
            break

    return AnalystResult(status, report, step, tokens_in, tokens_out,
                         round(time.monotonic() - started, 1), error, trajectory)


def trajectory_json(result: AnalystResult) -> str:
    return json.dumps(result.trajectory, indent=2, ensure_ascii=False, default=str)
