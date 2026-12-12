"""The analyst's report: structured findings (so they can be graded) plus a readable summary."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field

from ..data.warehouse import SEGMENT_COLUMNS
from ..sim.config import TRANSITIONS
from ..stats import Verdict


@dataclass
class ProblemFinding:
    step: str                       # the step visitors fail to get past, e.g. "payment"
    where: dict[str, str]           # the affected segment; {} means everyone
    start_day: int | None           # day it started, if it started during the period
    description: str
    evidence: str


@dataclass
class ExperimentFinding:
    id: str
    verdict: str
    recommendation: str


@dataclass
class Report:
    summary: str
    problems: list[ProblemFinding] = field(default_factory=list)
    experiments: list[ExperimentFinding] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2, ensure_ascii=False)

    @classmethod
    def from_dict(cls, data: dict) -> "Report":
        return cls(
            summary=data.get("summary", ""),
            problems=[ProblemFinding(**p) for p in data.get("problems", [])],
            experiments=[ExperimentFinding(**e) for e in data.get("experiments", [])],
            notes=list(data.get("notes", [])),
        )


VERDICTS = {v.value for v in Verdict}


def parse_report(args: dict, known_experiments: set[str], required: set[str] | None = None) -> Report:
    """Turn the model's `submit_report` arguments into a Report, or explain what's wrong.
    The report must cover `required` experiments (default: all of them)."""
    summary = str(args.get("summary", "")).strip()
    if not summary:
        raise ValueError("summary is required")
    problems = []
    for i, p in enumerate(args.get("problems") or []):
        step = str(p.get("step", ""))
        if step not in TRANSITIONS:
            raise ValueError(f"problems[{i}].step must be one of {', '.join(TRANSITIONS)} "
                             "(the step visitors fail to get past)")
        where = {str(k): str(v) for k, v in (p.get("where") or {}).items()}
        bad = [k for k in where if k not in SEGMENT_COLUMNS]
        if bad:
            raise ValueError(f"problems[{i}].where has unknown keys {bad}; use {', '.join(SEGMENT_COLUMNS)}")
        start = p.get("start_day")
        problems.append(ProblemFinding(step, where, None if start is None else int(start),
                                       str(p.get("description", "")), str(p.get("evidence", ""))))
    experiments = []
    for i, e in enumerate(args.get("experiments") or []):
        exp_id, verdict = str(e.get("id", "")), str(e.get("verdict", ""))
        if exp_id not in known_experiments:
            raise ValueError(f"experiments[{i}].id {exp_id!r} isn't one of this store's experiments")
        if verdict not in VERDICTS:
            raise ValueError(f"experiments[{i}].verdict must be one of {', '.join(sorted(VERDICTS))}")
        experiments.append(ExperimentFinding(exp_id, verdict, str(e.get("recommendation", ""))))
    missing = (known_experiments if required is None else required) - {e.id for e in experiments}
    if missing:
        raise ValueError(f"the report must cover every experiment; missing: {', '.join(sorted(missing))}")
    return Report(summary, problems, experiments, [str(n) for n in args.get("notes") or []])


def to_markdown(report: Report, store_name: str = "") -> str:
    def segment(where: dict) -> str:
        return ", ".join(f"{k}={v}" for k, v in where.items()) or "all visitors"

    lines = [f"# Weekly analysis{f': {store_name}' if store_name else ''}", "", report.summary, ""]
    lines.append("## Problems")
    if report.problems:
        for p in report.problems:
            since = f", since day {p.start_day}" if p.start_day is not None else ""
            lines += [f"- **Leaving `{p.step}`, {segment(p.where)}{since}.** {p.description}",
                      f"  - Evidence: {p.evidence}"]
    else:
        lines.append("- None found.")
    lines += ["", "## Experiments"]
    for e in report.experiments or []:
        lines.append(f"- **{e.id}: {e.verdict.replace('_', ' ')}.** {e.recommendation}")
    if not report.experiments:
        lines.append("- None running.")
    if report.notes:
        lines += ["", "## Notes", *[f"- {n}" for n in report.notes]]
    return "\n".join(lines) + "\n"
