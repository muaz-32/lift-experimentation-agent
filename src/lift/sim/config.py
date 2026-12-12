"""What a simulated store looks like: its funnel, its visitors, and the problems planted in it.

The planted problems and the true effect of each experiment are the *hidden truth*:
they shape the data, but they never appear in the data store, so an analyst (or the
agent) has to find them from the numbers, just as with a real store.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

# The checkout funnel. A visitor moves from each step to the next with some probability.
STEPS = ("home", "product", "cart", "checkout", "payment", "purchase")
# Transitions are named by the step being left: "payment" means payment -> purchase.
TRANSITIONS = STEPS[:-1]


def step_index(step: str) -> int:
    if step not in STEPS:
        raise ValueError(f"unknown step {step!r}; steps are {', '.join(STEPS)}")
    return STEPS.index(step)


def transition_index(step: str) -> int:
    if step not in TRANSITIONS:
        raise ValueError(f"no transition out of {step!r}; use one of {', '.join(TRANSITIONS)}")
    return TRANSITIONS.index(step)


@dataclass
class Dimension:
    """A way visitors differ, e.g. device: desktop 45%, mobile 50%, tablet 5%."""
    name: str
    values: list[str]
    weights: list[float]

    def __post_init__(self) -> None:
        if len(self.values) != len(self.weights) or not self.values:
            raise ValueError(f"dimension {self.name}: one weight per value")


def _matches(where: dict, segments: dict[str, np.ndarray], n: int) -> np.ndarray:
    mask = np.ones(n, dtype=bool)
    for dim, wanted in where.items():
        if dim not in segments:
            raise ValueError(f"unknown dimension {dim!r} in filter")
        wanted = [wanted] if isinstance(wanted, str) else list(wanted)
        mask &= np.isin(segments[dim], wanted)
    return mask


@dataclass
class Effect:
    """Multiply the chance of leaving `step` for the next step, for matching visitors.

    Used both for normal behaviour (mobile users browse more and buy less) and for
    planted problems (payment fails on mobile Safari from day 10).
    """
    step: str
    multiplier: float
    where: dict = field(default_factory=dict)
    start_day: int = 0
    end_day: int | None = None
    label: str = ""
    revenue_multiplier: float = 1.0  # effect on order value for matching visitors (e.g. a shipped discount)

    def __post_init__(self) -> None:
        transition_index(self.step)
        if self.multiplier < 0:
            raise ValueError("multiplier can't be negative")

    def active(self, day: int) -> bool:
        return day >= self.start_day and (self.end_day is None or day <= self.end_day)

    def matches(self, segments, n) -> np.ndarray:
        return _matches(self.where, segments, n)


@dataclass
class Experiment:
    """An A/B test running in the store. `true_multiplier` is the variant's real effect
    on leaving `step` (1.0 means it does nothing: an A/A test)."""
    id: str
    step: str
    true_multiplier: float = 1.0
    start_day: int = 0
    end_day: int | None = None
    split: float = 0.5               # share of enrolled visitors who get the variant (B)
    traffic_share: float = 1.0       # share of visitors enrolled at all
    where: dict = field(default_factory=dict)
    revenue_multiplier: float = 1.0  # the variant's real effect on order value
    logging_loss_b: float = 0.0      # share of B exposures never logged: a planted tracking bug
    description: str = ""

    def __post_init__(self) -> None:
        step_index(self.step)
        if not 0 < self.split < 1 or not 0 < self.traffic_share <= 1 or not 0 <= self.logging_loss_b < 1:
            raise ValueError(f"experiment {self.id}: split, traffic_share or logging_loss_b out of range")

    def active(self, day: int) -> bool:
        return day >= self.start_day and (self.end_day is None or day <= self.end_day)


@dataclass
class Idea:
    """A change the team could make, from the store's backlog. Its real effect is hidden:
    the analyst only sees the title and notes, and has to test it to find out."""
    id: str
    title: str
    step: str                      # the step the change affects (visitors leaving it)
    notes: str = ""
    true_multiplier: float = 1.0   # hidden: real effect on moving on from `step`
    revenue_multiplier: float = 1.0  # hidden: real effect on order value
    available_day: int = 0         # the day the idea joins the backlog (new ideas arrive mid-season)

    def __post_init__(self) -> None:
        transition_index(self.step)


def default_dimensions() -> list[Dimension]:
    return [
        Dimension("device", ["desktop", "mobile", "tablet"], [0.45, 0.50, 0.05]),
        Dimension("browser", ["chrome", "safari", "firefox", "edge"], [0.58, 0.30, 0.07, 0.05]),
        Dimension("source", ["organic", "paid_search", "social", "email", "referral"], [0.38, 0.25, 0.20, 0.10, 0.07]),
        Dimension("country", ["BD", "IN", "US", "GB", "DE"], [0.40, 0.20, 0.18, 0.12, 0.10]),
        Dimension("visitor_type", ["new", "returning"], [0.70, 0.30]),
    ]


def default_base_rates() -> dict[str, float]:
    # home->product, product->cart, cart->checkout, checkout->payment, payment->purchase
    return {"home": 0.55, "product": 0.35, "cart": 0.60, "checkout": 0.72, "payment": 0.86}


def default_segment_effects() -> list[Effect]:
    """Normal differences between visitors. Not problems: an analyst shouldn't flag these."""
    return [
        Effect("product", 0.80, {"device": "mobile"}, label="mobile visitors add to cart less"),
        Effect("cart", 1.25, {"visitor_type": "returning"}, label="returning visitors check out more"),
        Effect("product", 1.20, {"source": "email"}, label="email visitors are more ready to buy"),
        Effect("home", 0.85, {"source": "social"}, label="social visitors bounce more"),
    ]


@dataclass
class StoreConfig:
    name: str
    description: str = ""
    days: int = 28
    start_date: str = "2026-01-05"  # a Monday
    daily_sessions: float = 2000
    weekday_factors: list[float] = field(default_factory=lambda: [1.0, 1.0, 1.0, 0.98, 0.95, 0.78, 0.72])
    daily_noise: float = 0.03       # day-to-day wobble in every step's rate
    base_rates: dict[str, float] = field(default_factory=default_base_rates)
    dimensions: list[Dimension] = field(default_factory=default_dimensions)
    segment_effects: list[Effect] = field(default_factory=default_segment_effects)
    planted: list[Effect] = field(default_factory=list)
    experiments: list[Experiment] = field(default_factory=list)
    ideas: list[Idea] = field(default_factory=list)
    bot_share: float = 0.03         # bots land on the home page and never go further
    order_value_median: float = 35.0
    order_value_sigma: float = 0.6
    seed: int = 1
    # Seed each day separately, so adding a change on day N leaves days before N untouched.
    # Live stores need this; the M1-M3 scenarios keep the original single stream.
    per_day_rng: bool = False

    def __post_init__(self) -> None:
        if set(self.base_rates) != set(TRANSITIONS):
            raise ValueError(f"base_rates needs exactly these steps: {', '.join(TRANSITIONS)}")
        if len(self.weekday_factors) != 7:
            raise ValueError("weekday_factors needs 7 values, Monday first")
        ids = [e.id for e in self.experiments]
        if len(ids) != len(set(ids)):
            raise ValueError("experiment ids must be unique")

    @classmethod
    def from_dict(cls, data: dict) -> "StoreConfig":
        data = dict(data)
        if "dimensions" in data:
            data["dimensions"] = [Dimension(**d) for d in data["dimensions"]]
        for key in ("segment_effects", "planted"):
            if key in data:
                data[key] = [Effect(**e) for e in data[key]]
        if "experiments" in data:
            data["experiments"] = [Experiment(**e) for e in data["experiments"]]
        if "ideas" in data:
            data["ideas"] = [Idea(**i) for i in data["ideas"]]
        if "base_rates" in data:
            data["base_rates"] = {**default_base_rates(), **data["base_rates"]}
        return cls(**data)

    @classmethod
    def load(cls, path: str | Path) -> "StoreConfig":
        return cls.from_dict(json.loads(Path(path).read_text()))

    def truth(self) -> dict:
        """The hidden answers: what's really wrong, and what each experiment really does."""
        return {
            "planted": [asdict(e) for e in self.planted],
            "experiments": {e.id: {"true_multiplier": e.true_multiplier,
                                   "revenue_multiplier": e.revenue_multiplier,
                                   "logging_loss_b": e.logging_loss_b} for e in self.experiments},
        }
