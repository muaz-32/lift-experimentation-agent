"""A live store: time moves forward, experiments run, and shipped changes stick.

The store lives in a folder:
    state.json    what Lift and you have done: plans, approval requests, experiments, shipped ideas
    store.duckdb  the data so far (regenerated from the scenario + state whenever time moves)

The scenario's ideas have hidden true effects. Lift only ever sees their titles and the
data their experiments produce.

Rules enforced here, in code, whatever the AI says:
- an experiment only starts after a human approves its launch request;
- a change only ships after a human approves, and only if the stats engine calls it a winner;
- only one experiment per funnel step at a time (tests on the same step would mix);
- an experiment is stopped automatically if the variant is clearly hurting conversion.

Problems Lift reports become engineering tickets (`file_ticket`). A real problem gets fixed
FIX_DAYS later; a false alarm wastes the engineers' time and fixes nothing.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from ..analyst.grading import _compatible
from ..data import connect, experiment_arms, funnel, revenue_per_visitor, save
from ..sim import Effect, Experiment, StoreConfig, simulate
from ..sim.config import step_index
from ..stats import compare, decide, duration_days, sample_size_per_arm

MAX_TRAFFIC_SHARE = 1.0
HARM_P = 0.001          # auto-stop when the variant is worse at this (strict) level
BASELINE_DAYS = 14      # recent window used to plan sample sizes
FIX_DAYS = 2            # a reported real problem is fixed this many days after the report


class LiveError(ValueError):
    """An action the rules don't allow; the message says why."""


@dataclass
class ExperimentView:
    id: str
    idea_id: str
    title: str
    step: str
    start_day: int
    end_day: int | None
    status: str
    planned_per_arm: int


class LiveStore:
    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self.state_path = self.folder / "state.json"
        self.db_path = self.folder / "store.duckdb"
        if not self.state_path.exists():
            raise FileNotFoundError(f"no live store in {folder}; create one with `lift live new`")
        self.state = json.loads(self.state_path.read_text())
        self.config = StoreConfig.from_dict(self.state["scenario"])

    # -- creation and persistence -------------------------------------------------------------
    @classmethod
    def create(cls, scenario: Path, folder: Path, start_day: int = 14) -> "LiveStore":
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        data = json.loads(Path(scenario).read_text())
        data["per_day_rng"] = True
        StoreConfig.from_dict(data)  # validate
        state = {"scenario": data, "day": start_day, "plans": {}, "requests": [], "experiments": {},
                 "shipped": [], "log": [f"day {start_day}: store opened with {start_day} days of history"]}
        (folder / "state.json").write_text(json.dumps(state, indent=2))
        store = cls(folder)
        store.rebuild()
        return store

    def save(self) -> None:
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, indent=2))
        tmp.replace(self.state_path)

    @property
    def day(self) -> int:
        return self.state["day"]

    def log(self, text: str) -> None:
        self.state["log"].append(f"day {self.day}: {text}")

    def idea(self, idea_id: str):
        for i in self.config.ideas:
            if i.id == idea_id:
                return i
        raise LiveError(f"no idea {idea_id!r}; ideas: {', '.join(i.id for i in self.available_ideas())}")

    def available_ideas(self):
        """The backlog today: ideas arrive over time."""
        return [i for i in self.config.ideas if i.available_day <= self.day]

    # -- the world -------------------------------------------------------------------------------
    def world(self) -> StoreConfig:
        """The scenario as it really is now: its history, the experiments run, and shipped changes."""
        cfg = StoreConfig.from_dict({**self.state["scenario"], "days": self.day})
        experiments = []
        for exp_id, e in self.state["experiments"].items():
            idea = self.idea(e["idea_id"])
            experiments.append(Experiment(
                id=exp_id, step=idea.step, true_multiplier=idea.true_multiplier,
                revenue_multiplier=idea.revenue_multiplier, start_day=e["start_day"], end_day=e["end_day"],
                traffic_share=e["traffic_share"], description=idea.title))
        shipped = []
        for s in self.state["shipped"]:
            idea = self.idea(s["idea_id"])
            shipped.append(Effect(idea.step, idea.true_multiplier, {}, s["day"], label=f"shipped: {idea.title}",
                                  revenue_multiplier=idea.revenue_multiplier))
        planted = list(cfg.planted)
        for t in self.state.get("tickets", []):
            if t.get("planted") is not None:
                p = planted[t["planted"]]
                planted[t["planted"]] = Effect(p.step, p.multiplier, p.where, p.start_day, t["fixed_day"] - 1,
                                               p.label, p.revenue_multiplier)
        cfg.experiments = cfg.experiments + experiments
        cfg.planted = planted + shipped
        return cfg

    def rebuild(self) -> None:
        cfg = self.world()
        save(simulate(cfg), self.db_path, store_name=cfg.name, start_date=cfg.start_date)

    def connect(self):
        return connect(self.db_path)

    # -- planning ---------------------------------------------------------------------------------
    def estimate(self, idea_id: str, min_effect: float = 0.10, traffic_share: float = 1.0) -> dict:
        """What a test of the idea would need, from recent traffic. Records nothing."""
        idea = self.idea(idea_id)
        if idea.available_day > self.day:
            raise LiveError(f"no idea {idea_id!r}; ideas: {', '.join(i.id for i in self.available_ideas())}")
        if not 0.01 <= min_effect <= 1:
            raise LiveError("min_effect must be between 0.01 and 1")
        if not 0 < traffic_share <= MAX_TRAFFIC_SHARE:
            raise LiveError(f"traffic_share must be in (0, {MAX_TRAFFIC_SHARE}]")
        con = self.connect()
        try:
            window = (max(0, self.day - BASELINE_DAYS), self.day - 1)
            steps = funnel(con, days=window)
            i = step_index(idea.step)
            reached, purchased = steps[i].sessions, steps[-1].sessions
        finally:
            con.close()
        n_days = window[1] - window[0] + 1
        # Visitors are counted in a test once they reach the changed page; the goal is a purchase.
        baseline = purchased / reached if reached else 0.0
        if not 0 < baseline < 1:
            raise LiveError("not enough recent traffic at that step to plan a test")
        per_arm = sample_size_per_arm(baseline, min_effect)
        days = duration_days(per_arm, reached / n_days, traffic_share=traffic_share)
        return {"idea_id": idea_id, "title": idea.title, "step": idea.step,
                "baseline": round(baseline, 4), "min_effect": min_effect, "per_arm": per_arm,
                "days_needed": days, "traffic_share": traffic_share}

    def plan(self, idea_id: str, min_effect: float = 0.10, traffic_share: float = 1.0) -> dict:
        est = self.estimate(idea_id, min_effect, traffic_share)
        plan_id = f"plan-{len(self.state['plans']) + 1}"
        plan = {"id": plan_id, **est, "created_day": self.day}
        idea, per_arm, days = self.idea(idea_id), est["per_arm"], est["days_needed"]
        self.state["plans"][plan_id] = plan
        self.log(f"planned {plan_id}: test '{idea.title}' ({per_arm:,}/arm, about {days} days)")
        self.save()
        return plan

    def _request(self, kind: str, target: str, reason: str) -> dict:
        for r in self.state["requests"]:
            if r["kind"] == kind and r["target"] == target and r["status"] == "pending":
                return r
        req = {"id": f"req-{len(self.state['requests']) + 1}", "kind": kind, "target": target,
               "reason": reason, "status": "pending", "created_day": self.day}
        self.state["requests"].append(req)
        self.log(f"asked to {kind} {target}: {reason}")
        self.save()
        return req

    def _busy_steps(self) -> set[str]:
        return {self.idea(e["idea_id"]).step for e in self.state["experiments"].values() if e["status"] == "running"}

    def request_launch(self, plan_id: str, reason: str) -> dict:
        plan = self.state["plans"].get(plan_id)
        if plan is None:
            raise LiveError(f"no plan {plan_id!r}")
        if plan["step"] in self._busy_steps():
            raise LiveError(f"an experiment is already running on '{plan['step']}'; one test per step at a time")
        return self._request("launch", plan_id, reason)

    def _already_shipped(self, exp_id: str) -> None:
        """Shipping is once per idea: a second ship would stack the same change on itself."""
        idea_id = self.state["experiments"][exp_id]["idea_id"] if exp_id in self.state["experiments"] else None
        for s in self.state["shipped"]:
            if s["idea_id"] == idea_id:
                raise LiveError(f"{exp_id} can't ship: '{idea_id}' already shipped on day {s['day']} "
                                f"(via {s['experiment']}) and is live for everyone")

    def request_ship(self, exp_id: str, reason: str) -> dict:
        self._already_shipped(exp_id)
        verdict = self.verdict(exp_id).verdict.value
        if verdict != "winner":
            raise LiveError(f"{exp_id} can't ship: the stats engine says {verdict}, and only winners ship")
        return self._request("ship", exp_id, reason)

    # -- human decisions --------------------------------------------------------------------------
    def pending(self) -> list[dict]:
        return [r for r in self.state["requests"] if r["status"] == "pending"]

    def approve(self, request_id: str) -> str:
        req = self._find_request(request_id)
        if req["kind"] == "launch":
            plan = self.state["plans"][req["target"]]
            if plan["step"] in self._busy_steps():
                raise LiveError(f"another experiment is now running on '{plan['step']}'")
            exp_id = f"exp-{len(self.state['experiments']) + 1}"
            self.state["experiments"][exp_id] = {
                "idea_id": plan["idea_id"], "plan_id": plan["id"], "start_day": self.day, "end_day": None,
                "traffic_share": plan["traffic_share"], "planned_per_arm": plan["per_arm"], "status": "running"}
            req["status"] = "approved"
            self.log(f"approved {request_id}: launched {exp_id} ('{plan['title']}')")
            outcome = f"Launched {exp_id}. It starts collecting data from day {self.day}."
        else:
            exp_id = req["target"]
            self._already_shipped(exp_id)
            verdict = self.verdict(exp_id).verdict.value
            if verdict != "winner":
                raise LiveError(f"{exp_id} is no longer a winner ({verdict}); not shipping")
            e = self.state["experiments"][exp_id]
            e.update(status="shipped", end_day=e["end_day"] if e["end_day"] is not None else self.day - 1)
            self.state["shipped"].append({"idea_id": e["idea_id"], "day": self.day, "experiment": exp_id})
            req["status"] = "approved"
            self.log(f"approved {request_id}: shipped {exp_id} to everyone")
            outcome = f"Shipped {exp_id} to all visitors from day {self.day}."
        self.save()
        return outcome

    def reject(self, request_id: str, why: str = "") -> None:
        req = self._find_request(request_id)
        req["status"] = "rejected"
        self.log(f"rejected {request_id}{': ' + why if why else ''}")
        self.save()

    def _find_request(self, request_id: str) -> dict:
        for r in self.state["requests"]:
            if r["id"] == request_id:
                if r["status"] != "pending":
                    raise LiveError(f"{request_id} is already {r['status']}")
                return r
        raise LiveError(f"no request {request_id!r}")

    # -- running experiments -------------------------------------------------------------------------
    def stop(self, exp_id: str, reason: str) -> None:
        e = self._experiment(exp_id)
        if e["status"] != "running":
            raise LiveError(f"{exp_id} is {e['status']}, not running")
        e.update(status="stopped", end_day=self.day - 1)
        self.log(f"stopped {exp_id}: {reason}")
        self.save()

    def _experiment(self, exp_id: str) -> dict:
        if exp_id not in self.state["experiments"]:
            raise LiveError(f"no experiment {exp_id!r}")
        return self.state["experiments"][exp_id]

    def experiments(self) -> list[ExperimentView]:
        return [ExperimentView(k, e["idea_id"], self.idea(e["idea_id"]).title, self.idea(e["idea_id"]).step,
                               e["start_day"], e["end_day"], e["status"], e["planned_per_arm"])
                for k, e in self.state["experiments"].items()]

    def verdict(self, exp_id: str):
        e = self._experiment(exp_id)
        if e["start_day"] >= self.day:
            raise LiveError(f"{exp_id} hasn't collected any data yet; move time forward first")
        con = self.connect()
        try:
            arms = experiment_arms(con, exp_id)
            values = revenue_per_visitor(con, exp_id)
        finally:
            con.close()
        a, b = arms["A"].arm, arms["B"].arm
        if a.visitors < 2 or b.visitors < 2:
            raise LiveError(f"{exp_id} has too few visitors so far")
        return decide(a, b, planned_per_arm=e["planned_per_arm"], revenue=(values["A"], values["B"]))

    def advance(self, days: int) -> list[str]:
        """Move time forward, regenerate the data, and apply the harm check to running tests."""
        if days < 1:
            raise LiveError("advance by at least one day")
        self.state["day"] += days
        self.log(f"time moved forward {days} days")
        self.save()
        self.rebuild()
        notes = []
        for exp_id, e in self.state["experiments"].items():
            if e["status"] != "running":
                continue
            con = self.connect()
            try:
                arms = experiment_arms(con, exp_id)
            finally:
                con.close()
            a, b = arms["A"].arm, arms["B"].arm
            if a.visitors and b.visitors:
                c = compare(a, b)
                if c.diff < 0 and c.p_value < HARM_P:
                    e.update(status="stopped", end_day=self.day - 1)
                    note = f"auto-stopped {exp_id}: the variant is clearly hurting conversion ({c.relative_lift:+.1%})"
                    self.log(note)
                    notes.append(note)
        self.save()
        if notes:
            self.rebuild()
        return notes

    # -- problems reported to engineering ------------------------------------------------------------
    def file_ticket(self, step: str, where: dict, description: str) -> str:
        """Engineers investigate a reported problem. If it's real (matches a planted problem that
        has started and isn't fixed), they fix it FIX_DAYS later. Returns what they found."""
        where = {str(k): str(v) for k, v in (where or {}).items()}
        tickets = self.state.setdefault("tickets", [])
        scope = ", ".join(f"{k}={v}" for k, v in where.items()) or "all visitors"
        match = None
        for i, p in enumerate(self.config.planted):
            if (p.multiplier < 1 and p.start_day < self.day and p.step == step
                    and _compatible(where, p.where) and (not p.where or where)):
                match = i
                break
        if match is not None and any(t.get("planted") == match for t in tickets):
            return f"already reported: '{step}' for {scope} (engineering is on it or it's fixed)"
        ticket = {"id": f"ticket-{len(tickets) + 1}", "day": self.day, "step": step, "where": where,
                  "description": description[:300], "planted": match}
        if match is not None:
            ticket["fixed_day"] = self.day + FIX_DAYS
            outcome = (f"engineering found a real fault behind '{step}' for {scope}; "
                       f"fixed from day {ticket['fixed_day']}")
        else:
            outcome = f"engineering looked into '{step}' for {scope} and found nothing broken"
        tickets.append(ticket)
        self.log(f"{ticket['id']}: {outcome}")
        self.save()
        if match is not None:
            self.rebuild()
        return outcome

    # -- the hidden score (for grading, never shown to the analyst) ----------------------------------
    def true_value_multiplier(self) -> float:
        """How much shipped changes really moved revenue per visitor (conversion x order value)."""
        out = 1.0
        for s in self.state["shipped"]:
            idea = self.idea(s["idea_id"])
            out *= idea.true_multiplier * idea.revenue_multiplier
        return out


def ideas_for_display(config: StoreConfig) -> list[dict]:
    """The backlog as the analyst sees it: no true effects."""
    return [{"id": i.id, "title": i.title, "step": i.step, "notes": i.notes} for i in config.ideas]
