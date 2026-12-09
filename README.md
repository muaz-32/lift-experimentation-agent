# Lift

**An AI experimentation analyst.** Every week it looks at a store's data, finds where customers drop off, runs safe A/B tests (with your approval), and reports what really worked, with correct statistics.

> Status: **M1 done**: the simulated store, the data store and the stats engine. No AI yet, on purpose: the numbers have to be right before an AI is allowed to talk about them.

## The core rule: the AI plans, code calculates

Language models are bad at statistics. They'll call a winner from noise, stop a test the moment it looks good, or celebrate more orders while revenue falls. So in Lift the model decides *what to look at* and *what to try*, and a deterministic stats engine decides *what the numbers mean*. That engine is what M1 builds and tests.

## What's in M1

| Part | What it does |
|---|---|
| **Traffic simulator** (`lift.sim`) | Generates a store's visits through a checkout funnel (home → product → cart → checkout → payment → purchase), with visitor segments, weekday cycles, day-to-day noise and bots. **Problems are planted** (e.g. "payment fails on mobile Safari from day 10") and experiments have a **true effect**. That hidden truth never enters the data, so the agent can be graded against it later |
| **Data store** (`lift.data`) | Writes the traffic to DuckDB (visits, funnel events, orders, experiment exposures) and answers the analyst's questions: the funnel, a step broken down by segment, an experiment's arms, revenue per visitor. Filters are validated and parameterised, so they're safe to hand to an AI |
| **Stats engine** (`lift.stats`) | Sample size and duration, the two-proportion z-test with confidence intervals, Welch's t-test for revenue, the sample-ratio-mismatch check, Benjamini-Hochberg correction, and a verdict that applies them in the right order |

### The verdict, in order

1. **Broken split?** If a 50/50 test didn't get a 50/50 split, something in assignment or tracking is broken and the result can't be trusted (`broken_split`).
2. **Too early?** Before the planned sample size, nothing is decided, however good it looks (`too_early`).
3. **Guardrails:** a variant that significantly lowers revenue per visitor (or another guardrail) is rejected even if conversion went up (`guardrail_fail`).
4. Only then `winner`, `loser` or `no_effect`.

### Proven by tests (52 passing)

- Sample sizes match the textbook value (3,841 per arm for 10% → 12%), and simulating thousands of experiments at that size detects the effect 80% of the time, as promised.
- The z-test equals scipy's chi-square test; confidence intervals cover the truth 95% of the time; A/A tests give 5% false positives.
- **Peeking** at an A/A test every day and stopping at the first p < 0.05 gives far more than 5% false winners, which is why `too_early` exists.
- **Fishing through 20 segments** finds a fake winner more than half the time; after correction about 5% of the time.
- Every planted problem shows up in the data, only where it was planted, and the hidden truth never appears in the data store.
- Each example scenario gets the verdict its hidden truth says it should.

## Quick start

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest
```

Simulate a store and analyse it by hand, the way the AI will in M2:

```bash
lift simulate scenarios/mobile-safari-payment.json
lift funnel data/mobile-safari-payment.duckdb
lift funnel data/mobile-safari-payment.duckdb --from payment --by browser --where device=mobile
lift experiments data/mobile-safari-payment.duckdb
lift decide data/mobile-safari-payment.duckdb product-photos
lift sample-size --baseline 0.07 --min-effect 0.10 --daily 1500
```

## Example scenarios

| Scenario | Hidden truth | What a good analyst concludes |
|---|---|---|
| `calm-store` | Nothing wrong; an A/A test | No problems, no winner (`no_effect`) |
| `mobile-safari-payment` | Mobile Safari payments fail from day 10; new product photos really help (+12% at that step) | Find the Safari problem and when it started; photos are a `winner` |
| `checkout-broke-day-14` | A release breaks checkout for everyone on day 14 | Find the drop and the day it started |
| `broken-tracking` | The variant loses 6% of its tracking events | Don't trust it: `broken_split`, even though B looks worse |
| `upsell-hurts-revenue` | A discount pop-up: +10% buyers, −18% order value | Not a winner: `guardrail_fail` on revenue per visitor |

## Roadmap

- [x] **M1:** simulator, data store, stats engine, with no AI
- [ ] **M2:** read-only analyst: the agent diagnoses problems and writes a report
- [ ] **M3:** benchmark of planted problems and decision traps, plus a "plain chat with a CSV" comparison
- [ ] **M4:** experiments: plan, build the variant, launch with approval, monitor, decide
- [ ] **M5:** weekly autonomous loop with memory; a full simulated season, scored
- [ ] **M6:** project page, live demo, write-up
