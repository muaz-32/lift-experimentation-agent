# Lift

**An AI experimentation analyst.** Every week it looks at a store's data, finds where customers drop off, runs safe A/B tests (with your approval), and reports what really worked, with correct statistics.

> Status: **M2 done**: a read-only AI analyst investigates a store with tools and writes a report, graded against the scenario's hidden truth. M1 built the simulated store, the data store and the stats engine it relies on.

## The core rule: the AI plans, code calculates

Language models are bad at statistics. They'll call a winner from noise, stop a test the moment it looks good, or celebrate more orders while revenue falls. So in Lift the model decides *what to look at* and *what to try*, and a deterministic stats engine decides *what the numbers mean*. That engine is what M1 builds and tests.

## M2: the AI analyst

The analyst gets read-only tools and a weekly task: find what's hurting sales and judge the experiments. It can't change anything, and it can't compute a statistic itself: every number comes from a tool.

| Tool | Answers |
|---|---|
| `overview` | Dates, traffic, orders, segments, experiments |
| `funnel` | Visits reaching each step, for everyone or a segment and date range |
| `compare_segments` | Which segments do unusually badly at a step (corrected for comparing many) |
| `when_did_it_change` | Whether a step's rate really changed, and on which day |
| `daily_rates` | The day-by-day rate, to see a trend |
| `experiment_result` | The stats engine's verdict on an experiment |
| `submit_report` | Structured findings: step, segment, start day, evidence; plus experiment verdicts |

**The key judgement:** a problem is something that *changed*. A segment that has always done worse (mobile visitors add less to cart all month) is normal behaviour; a rate that fell on day 10 is a problem. `when_did_it_change` tells them apart, and the prompt tells the analyst to use it.

**Grading** compares the report with the hidden truth: was each planted problem found, with the exact segment and the right start day? Which reported problems were **duplicates** (the same root cause restated for a broader segment) and which were **false alarms** (invented)? Does each experiment verdict match the stats engine?

### First real run (free Groq `gpt-oss-120b`, `mobile-safari-payment` store)

21 steps, about 4 minutes, 56k tokens. It found the planted problem **exactly** (mobile Safari payments, from day 10), judged the experiment correctly, and correctly filed "mobile always adds less to cart" as a normal pattern. Its one mistake: it also reported the same failure for "all mobile" and "all Safari", two **duplicates**. The grader now separates duplicates from false alarms, and the prompt now says to report each root cause once; measuring that change is part of M3.

```bash
lift analyze data/mobile-safari-payment.duckdb --scenario scenarios/mobile-safari-payment.json
lift grade reports/<run>/report.json scenarios/mobile-safari-payment.json data/mobile-safari-payment.duckdb
```

LLM settings come from `.env` (`LLM_PROVIDER`, `LLM_MODEL` and the provider's key, as in [bugfix-agent](https://github.com/muaz-32/bugfix-agent)); pass `--env-file` to use another file.

## M1: data and statistics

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

### Proven by tests (74 passing across M1 and M2)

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
- [x] **M2:** read-only analyst: the agent diagnoses problems and writes a report, graded against the hidden truth
- [ ] **M3:** benchmark of planted problems and decision traps, plus a "plain chat with a CSV" comparison
- [ ] **M4:** experiments: plan, build the variant, launch with approval, monitor, decide
- [ ] **M5:** weekly autonomous loop with memory; a full simulated season, scored
- [ ] **M6:** project page, live demo, write-up
