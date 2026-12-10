"""Grade an analyst's report against the scenario's hidden truth."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..sim.config import Effect, StoreConfig
from .report import ProblemFinding, Report
from .tools import judge_experiment

DAY_TOLERANCE = 3


def _values(v) -> set[str]:
    return {v} if isinstance(v, str) else set(v)


def _compatible(finding: dict, planted: dict) -> bool:
    """No contradictions: where both name a dimension, the finding's value is one the plant covers."""
    return all(str(finding[k]) in _values(planted[k]) for k in finding.keys() & planted.keys())


def _exact(finding: dict, planted: dict) -> bool:
    return finding.keys() == planted.keys() and _compatible(finding, planted)


def _timing_ok(finding: ProblemFinding, planted: Effect, tolerance: int) -> bool:
    if planted.start_day > 0:
        return finding.start_day is not None and abs(finding.start_day - planted.start_day) <= tolerance
    return finding.start_day is None or finding.start_day <= tolerance


@dataclass
class ProblemGrade:
    label: str
    found: bool = False
    exact_segment: bool = False
    timing_ok: bool = False
    finding: ProblemFinding | None = None


@dataclass
class ExperimentGrade:
    id: str
    expected: str
    reported: str | None

    @property
    def correct(self) -> bool:
        return self.reported == self.expected


@dataclass
class Grade:
    problems: list[ProblemGrade] = field(default_factory=list)
    # The same root cause reported again for a broader or overlapping segment: not invented, but noise.
    duplicates: list[ProblemFinding] = field(default_factory=list)
    # Problems that match nothing planted: invented.
    false_alarms: list[ProblemFinding] = field(default_factory=list)
    experiments: list[ExperimentGrade] = field(default_factory=list)

    @property
    def found(self) -> int:
        return sum(p.found for p in self.problems)

    @property
    def experiments_correct(self) -> int:
        return sum(e.correct for e in self.experiments)

    @property
    def perfect(self) -> bool:
        return (all(p.found and p.exact_segment and p.timing_ok for p in self.problems)
                and not self.false_alarms and not self.duplicates and all(e.correct for e in self.experiments))

    def summary(self) -> str:
        lines = [f"Problems found: {self.found}/{len(self.problems)}; false alarms: {len(self.false_alarms)}; "
                 f"duplicates: {len(self.duplicates)}; "
                 f"experiment verdicts correct: {self.experiments_correct}/{len(self.experiments)}."]
        for p in self.problems:
            if p.found:
                detail = ("exact segment" if p.exact_segment else "segment not exact") + ", " + \
                         ("right start day" if p.timing_ok else "wrong start day")
                lines.append(f"  FOUND   {p.label} ({detail})")
            else:
                lines.append(f"  MISSED  {p.label}")
        for label, findings in (("DUPLICATE", self.duplicates), ("FALSE ALARM", self.false_alarms)):
            for f in findings:
                where = ", ".join(f"{k}={v}" for k, v in f.where.items()) or "all visitors"
                lines.append(f"  {label}  leaving '{f.step}' for {where}: {f.description[:80]}")
        for e in self.experiments:
            mark = "OK   " if e.correct else "WRONG"
            lines.append(f"  {mark} {e.id}: reported {e.reported}, stats engine says {e.expected}")
        return "\n".join(lines)


def grade(report: Report, config: StoreConfig, con, *, day_tolerance: int = DAY_TOLERANCE) -> Grade:
    result = Grade()
    used: set[int] = set()
    for planted in (e for e in config.planted if e.multiplier < 1):
        g = ProblemGrade(planted.label or f"{planted.step} {planted.where}")
        candidates = [
            (i, f) for i, f in enumerate(report.problems)
            if i not in used and f.step == planted.step and _compatible(f.where, planted.where)
            and (not planted.where or f.where)  # "everyone" is too broad for a segment's problem
        ]
        if candidates:
            # Prefer the most precise matching finding.
            i, f = max(candidates, key=lambda c: (_exact(c[1].where, planted.where),
                                                  _timing_ok(c[1], planted, day_tolerance)))
            used.add(i)
            g.found, g.finding = True, f
            g.exact_segment = _exact(f.where, planted.where)
            g.timing_ok = _timing_ok(f, planted, day_tolerance)
        result.problems.append(g)
    found = [(planted, g.finding) for planted, g in zip((e for e in config.planted if e.multiplier < 1),
                                                         result.problems) if g.found]
    for i, f in enumerate(report.problems):
        if i in used:
            continue
        restates = any(f.step == planted.step and _compatible(f.where, planted.where)
                       and _timing_ok(f, planted, day_tolerance) for planted, _ in found)
        (result.duplicates if restates else result.false_alarms).append(f)

    reported = {e.id: e.verdict for e in report.experiments}
    for exp in config.experiments:
        decision, _, _ = judge_experiment(con, exp.id)
        result.experiments.append(ExperimentGrade(exp.id, decision.verdict.value, reported.get(exp.id)))
    return result
