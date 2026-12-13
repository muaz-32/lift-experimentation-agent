<div align="center">

<img src="site/static/apple-touch-icon.png" width="72" alt="Lift logo">

# Lift

**The AI experimentation analyst that can't fudge the math.**

Lift watches an online store's funnel every week, finds what broke, runs A/B tests with correct statistics
and ships only real winners. The AI decides what to look at. Code decides what the numbers mean.

[![Website](https://img.shields.io/badge/website-live-1b63d6?style=flat-square)](https://lift-experimentation-agent.onrender.com)
[![Python](https://img.shields.io/badge/python-3.11%2B-3776ab?style=flat-square&logo=python&logoColor=white)](pyproject.toml)
[![Tests](https://img.shields.io/badge/tests-102%20passing-0a7a55?style=flat-square)](tests)
[![LiftBench](https://img.shields.io/badge/LiftBench-9%2F9%20problems%20found-0b0d12?style=flat-square)](bench/RESULTS.md)
[![Models](https://img.shields.io/badge/models-Groq%20%C2%B7%20Gemini%20%C2%B7%20Claude%20%C2%B7%20Ollama-6b7280?style=flat-square)](#models)

[**Website**](https://lift-experimentation-agent.onrender.com) ·
[How it works](https://lift-experimentation-agent.onrender.com/how-it-works/) ·
[LiftBench](https://lift-experimentation-agent.onrender.com/benchmark/) ·
[Season results](https://lift-experimentation-agent.onrender.com/season/) ·
[Docs](https://lift-experimentation-agent.onrender.com/docs/)

<img src="media/lift-demo.gif" width="880" alt="A tour of the Lift website: a week of Lift's decisions, the benchmark, and the season chart with its hover tooltip, in light and dark mode">

</div>

## Why Lift

Language models are bad at statistics. Ask one about your A/B test and it will call a winner from noise, stop a
test the moment it looks good, or celebrate more orders while revenue falls. So Lift splits the job:

- **The model plans.** It decides which funnel step to investigate, which segment to split by, and which idea to
  test next.
- **Code calculates.** A tested statistics engine computes every sample size, p-value and verdict, and rules in
  code decide what may launch, stop or ship.

Every result below comes from **simulated stores with a hidden truth**: planted bugs and true effects that never
enter the data. That way every decision Lift makes can be graded.

## Results

**LiftBench**: 12 generated stores with planted problems and experiment traps. The same model
(`openai/gpt-oss-120b` on Groq's free tier) is graded two ways:

| | Lift agent (tools + stats engine) | Plain chat with a CSV export |
|---|---|---|
| Planted problems found | **9/9** | 3/9 |
| ...with the exact segment | **7/9** | 1/9 |
| ...with the right start day | **9/9** | 2/9 |
| False alarms | **1** | 8 |
| Experiment verdicts right | **16/16** | 10/16 |
| Perfect stores | **7/12** | 0/12 |
| Median tokens per store | 48k | 7k |

**A 10-week season**: one store, 12 ideas arriving over time, two bugs that start mid-season. Scored in exact
expected revenue above doing nothing:

| Who ran the store | Extra revenue | Share of the best possible |
|---|---|---|
| Ship every idea untested | $127,557 | 28% |
| Checklist, no AI (same stats engine, backlog order, never looks for bugs) | $222,230 | 50% |
| **Lift agent** (`gpt-oss-120b` on Groq's free tier, 219k tokens) | **$294,676** | **66%** |
| Best possible (knows the truth) | $448,536 | 100% |

Where Lift pulled ahead: it reported a Safari payment bug five days after it started, so engineering fixed it, and it
shipped search autocomplete, a real gain the checklist tested but stopped. Where it went wrong: it shipped "buy two,
get 15% off", which sells more but earns less (orders +6%, order value −14%; its test was a winner on cart conversion
and the revenue guardrail didn't find a significant drop, while the checklist stopped the same idea), it never
reported a cart bug for German visitors, and it raised one false alarm.

> **Correction.** After this season I found a bug in the store: it accepted a request to ship a change that was
> already live. Lift asked to ship the bundle discount again on days 63 and 77, and the store applied it three times
> on top of itself. The store now refuses a repeat ship (with a test), and the season's record was corrected to match.
> Uncorrected, it scored $260,658 (58%). Lift's sessions in weeks 9 and 10 saw traffic from the uncorrected store.
Full write-ups are on the [website](https://lift-experimentation-agent.onrender.com/season/).

<table>
<tr>
<td width="50%"><img src="media/shot-season-dark.png" alt="Season chart: extra revenue by day for Lift, the checklist, ship-everything and the best possible"></td>
<td width="50%"><img src="media/shot-benchmark-dark.png" alt="LiftBench results: Lift agent vs plain chat"></td>
</tr>
<tr>
<td><img src="media/shot-home-light.png" alt="Lift home page in light mode"></td>
<td><img src="media/shot-phones.png" alt="The site on a phone: home, a week of Lift's decisions, and the season chart"></td>
</tr>
</table>

## How it works

```mermaid
flowchart LR
    M["Language model<br/><i>plans</i>"] -->|tool calls| T["Tools<br/>health_check · compare_segments<br/>when_did_it_change · propose_test"]
    T --> S["Stats engine<br/>power · z-test · Welch · SRM · BH"]
    T --> D[("Data store<br/>DuckDB")]
    D --- SIM["Simulator<br/>planted bugs, true effects"]
    T -->|requests| R{Rules in code}
    R -->|only winners ship| STORE[The store]
```

Each week Lift reads a **briefing** (what happened since last week, every running test's verdict, the untested
backlog) and its own **notebook**. It runs a health check across the funnel, investigates anything unusual,
stops finished tests, asks to ship winners and proposes new tests. Then it writes a report. Problems in the report
go to engineering as tickets, and a week passes.

**Every verdict runs the same checks, in order:**

1. `broken_split`: the traffic split isn't what it should be (sample-ratio mismatch), so the result can't be trusted.
2. `too_early`: the planned sample size hasn't been reached, however good it looks.
3. `guardrail_fail`: revenue per visitor fell significantly, even if conversion rose.
4. Only then `winner`, `loser` or `no_effect`.

**Rules the model can't talk its way past:** only winners ship · one test per funnel step · tests that hurt
conversion stop themselves · launches and ships can require your approval (`--approve ask`) · every filter is
validated and parameterised before it reaches the database.

## Quickstart

```bash
git clone https://github.com/muaz-32/lift-experimentation-agent
cd lift-experimentation-agent
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest                                    # 102 tests
```

Put a model in `.env` (a free [Groq](https://console.groq.com) key is enough):

```bash
LLM_PROVIDER=groq
LLM_MODEL=openai/gpt-oss-120b
GROQ_API_KEY=your-key
```

Run a season and score it:

```bash
lift season new scenarios/season-shop.json stores/s1      # Lift runs it (add --policy checklist for the no-AI baseline)
lift season run stores/s1                                 # plays the weeks; resumes after a rate limit
lift season score stores/s1                               # extra revenue vs. the reference policies
```

### Models

| `LLM_PROVIDER` | Key | Notes |
|---|---|---|
| `groq` | `GROQ_API_KEY` | Free tier; all published results |
| `gemini` | `GEMINI_API_KEY` | Free tier available |
| `openrouter` | `OPENROUTER_API_KEY` | Many models behind one key |
| `ollama` | none | Local models |
| `anthropic` | `ANTHROPIC_API_KEY` | Claude |
| `openai-compatible` | `LLM_API_KEY` + `LLM_BASE_URL` | Any other compatible endpoint |

`LLM_MAX_TOKENS` sets the reply budget (default 4,096, which fits Groq's free-tier limit of 8,000 tokens per request).

### Commands

| Command | What it does |
|---|---|
| `lift season new / run / score` | A 10-week autonomous season, scored in money |
| `lift live new / session / status / approve / reject / advance / score` | A live store, one weekly session at a time, with your approvals |
| `lift analyze` · `lift grade` | The read-only analyst, and grading its report against the hidden truth |
| `lift bench generate / run / report` | LiftBench: agent vs. plain chat |
| `lift simulate` · `funnel` · `experiments` · `decide` · `sample-size` | The data and stats layers by hand, no AI |

Every command has `--help`. The [docs page](https://lift-experimentation-agent.onrender.com/docs/) has examples.

## Project layout

```
src/lift/
  sim/        traffic simulator: segments, weekday cycles, noise, bots, planted problems, true effects
  data/       DuckDB data store and the queries behind the tools
  stats/      sample size, z-test, Welch's t-test, SRM check, Benjamini-Hochberg, the verdict
  analyst/    the read-only analyst: tools, agent loop, report parsing, grading
  live/       the live store, weekly operator, tickets, seasons, and exact revenue scoring
  bench/      LiftBench: store generator, chat baseline, runner and report
  llm/        provider-neutral model backends (OpenAI-compatible and Anthropic)
scenarios/    example stores with their hidden truth
bench/        LiftBench results
site/         the website (static, built from the real runs)
tests/        102 tests, including statistical properties checked by simulation
```

## How it was built

Lift was built in milestones, each one tested before the next. The details, including what went wrong and what
changed because of it:

<details>
<summary><b>M5: a season, scored in money</b></summary>

A **season** is ten weeks of a live store with Lift in charge. Each week Lift runs its session, problems it reports
go to engineering, an approver answers its requests, and a week passes. By default the approver says yes to
everything, so the season runs **autonomously within the code rules** from M4 (only winners ship, one test per
step, harmful tests auto-stop). `--approve ask` puts you back in the loop.

`season-shop` is built so that judgement pays:

- **12 ideas**, 5 of them arriving mid-season. Six are real gains (friction fixes: simpler checkout, guest
  checkout, bigger photos, autocomplete, wallet pay, address autofill), three do nothing, a countdown timer hurts,
  and **two discounts sell more but earn less**.
- **Two bugs start during the season**: Safari payments fail from day 30, and the cart breaks for German visitors
  from day 52. Engineering fixes a reported real problem 2 days later; a false alarm fixes nothing.
- A test holds its funnel step until it ends, so testing a weak idea first delays the good ones.

**Memory.** Lift doesn't see last week's conversation. It gets a briefing (what happened since its last session,
every running test's verdict, the untested backlog with how long each test would take) and its own **notebook**,
which it rewrites each week with `update_notebook`.

**Scoring is in money, from the hidden truth.** `lift.live.value` works out each day's *expected* revenue exactly
(every visitor segment through the funnel, with the effects, tests and shipped changes active that day), so luck in
the simulated traffic doesn't move the score. It matches the simulator to within 2%. A season's value is the extra
revenue above doing nothing, next to reference points:

| Who ran the store (`season-shop`, 10 weeks) | Extra revenue | Share of best possible | Problems caught |
|---|---|---|---|
| Nobody (do nothing) | $0 | 0% | |
| Ship every idea untested | $127,557 | 28% | 0/2 |
| **Checklist, no AI**: ship winners, stop the rest, test the next idea in backlog order, never look for problems | **$222,230** | **50%** | 0/2 |
| **Lift agent** (10 weeks, corrected as above) | **$294,676** | **66%** | 1/2 |
| Oracle: ships every real gain the day it's suggested, problems fixed as they start | $448,536 | 100% | 2/2 |

The checklist is a strong baseline, because the stats engine already does the hard part. For the AI to earn its
place it has to beat that: pick better ideas first, size tests to the time left, learn that discounts here sell
more but earn less, and catch the bugs.

**Lesson from the first real week:** the agent used 90k tokens in 26 steps. Old tool output is trimmed to fit
Groq's request cap, so it kept calling `list_ideas` again, and it checked each funnel step separately. Now the
briefing carries the status and backlog, `health_check` scans every step in one call, and `propose_test` plans and
asks in one. The same week took 7 steps and 20k tokens. Later weeks need more steps (stopping, shipping, chasing
bugs), so a season should take roughly 200-300k tokens: one to two days of Groq's free tier. The real season took 219k. Runs resume where they
stopped.

```bash
lift season new scenarios/season-shop.json stores/season-agent            # the agent (default)
lift season new scenarios/season-shop.json stores/season-checklist --policy checklist
lift season run stores/season-checklist                                    # no AI: seconds
lift season run stores/season-agent                                        # resumes after a rate limit
lift season score stores/season-checklist stores/season-agent              # the table above
```

</details>

<details>
<summary><b>M4: Lift runs experiments (with your approval)</b></summary>

A **live store** moves through time: it opens with two weeks of history, and each `advance` adds days of traffic.
Each day is generated from its own seed, so launching a test on day 14 never changes days 0 to 13.

The store has a **backlog of ideas** (as a real team does) with **hidden true effects**: in `live-shop`, a simpler
checkout and bigger photos really help, trust badges and a home-page banner do nothing, and a discount pop-up sells
more but earns less. Lift sees only titles and notes; it has to test ideas to learn what works.

Each weekly session, Lift reviews its experiments, stops losers, asks to ship winners, plans new tests from the
backlog (the stats engine sizes them from recent traffic), and asks to launch them. **Rules enforced in code, not
just the prompt:**

- nothing launches and nothing ships until a human approves the request;
- only a test the stats engine calls a **winner** can ship (the pop-up's "+19% orders" is refused: revenue per
  visitor fell 11%);
- one test per funnel step at a time;
- a test whose variant is clearly hurting conversion is stopped automatically.

```bash
lift live new scenarios/live-shop.json stores/shop      # day 14, with history
lift live session stores/shop                           # Lift's weekly session; it may ask for approvals
lift live status stores/shop                            # experiments, verdicts, what's waiting for you
lift live approve stores/shop req-1                     # or: lift live reject stores/shop req-1 --why "..."
lift live advance stores/shop --days 7                  # a week passes
lift live score stores/shop                             # afterwards: the hidden truth, and what shipping earned
```

</details>

<details>
<summary><b>M3: LiftBench, and &quot;why not just ChatGPT?&quot;</b></summary>

`lift bench generate` builds a set of stores (12 by default) with varied planted problems: one segment, two segments
combined, or everyone; at different funnel steps and start days, plus quiet stores where nothing is wrong. Each store
also runs experiment traps, rotated evenly:

| Trap | Correct verdict |
|---|---|
| A real improvement | `winner` |
| Nothing really changed (A/A-like) | `no_effect`: calling a winner is a false positive |
| A tracking bug loses some of the variant's visits | `broken_split`: the result can't be trusted |
| More orders, but much less money per order | `guardrail_fail` |
| Started three days ago | `too_early` |

Every generated store is **checked before it's kept**: each planted problem must be findable with the tools, and
each experiment must get the verdict its trap is designed for. Nothing visible to the analyst hints at the answer
(experiments have neutral names like `exp-1` "New colour scheme").

Two analysts are graded the same way on the same stores, with the same model:

- **agent**: the tool-using analyst from M2;
- **chat**: the model alone, given a dashboard-style CSV export (daily funnel, daily by device, each segment
  over the month, experiment totals) in one message: how most people use AI with their data today.

```bash
lift bench generate --count 12 --seed 1
lift bench run --mode chat
lift bench run --mode agent     # resumes where it stopped; stops cleanly at rate limits
lift bench report               # writes bench/RESULTS.md
```

#### Results (free Groq `gpt-oss-120b`, 12 stores)

| | Agent (tools + stats engine) | Plain chat with a CSV export |
|---|---|---|
| Problems found | **9/9** | 3/9 |
| ...with the exact segment | **7/9** | 1/9 |
| ...with the right start day | **9/9** | 2/9 |
| False alarms | **1** | 8 |
| Experiment verdicts right | **16/16** | 10/16 |
| Perfect stores | **7/12** | 0/12 |
| Median tokens per store | 48k | 7k |

Same model, same stores, same grader. Chat sees a summary and guesses: it misses most problems, invents eight, and
gets 6 of 16 verdicts wrong (3 of them on two stores where it never produced a usable report). The agent costs about
7x the tokens and is right far more often. Its remaining weakness is **duplicates** (6): after finding a bug it also
reports it for a broader segment that only looks worse because it contains the broken one. Per-store results:
[bench/RESULTS.md](bench/RESULTS.md).

**A lesson from the first run:** on Groq's free tier a whole request (the prompt plus room for the reply) is
capped at 8,000 tokens. With an 8,192-token reply budget, 4 of 12 chat requests and 3 of 7 agent runs failed at
8,042-8,362 tokens: the run measured the cap, not the analysts. The reply budget is now 4,096
(`LLM_MAX_TOKENS`), the agent trims old tool output harder, and the report has a "Ran out of room" column. On the
stores that did finish, the early signal was clear: chat found 3 of 8 problems with 6 false alarms and got 5 of
14 experiment verdicts right; the agent found both of its problems and got all 3 verdicts right, with one false
alarm.

</details>

<details>
<summary><b>M2: the AI analyst</b></summary>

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

#### First real run (free Groq `gpt-oss-120b`, `mobile-safari-payment` store)

21 steps, about 4 minutes, 56k tokens. It found the planted problem **exactly** (mobile Safari payments, from day 10), judged the experiment correctly, and correctly filed "mobile always adds less to cart" as a normal pattern. Its one mistake: it also reported the same failure for "all mobile" and "all Safari", two **duplicates**. The grader now separates duplicates from false alarms, and the prompt now says to report each root cause once; measuring that change is part of M3.

```bash
lift analyze data/mobile-safari-payment.duckdb --scenario scenarios/mobile-safari-payment.json
lift grade reports/<run>/report.json scenarios/mobile-safari-payment.json data/mobile-safari-payment.duckdb
```

LLM settings come from `.env` (`LLM_PROVIDER`, `LLM_MODEL` and the provider's key, as in [bugfix-agent](https://github.com/muaz-32/bugfix-agent)); pass `--env-file` to use another file.

</details>

<details>
<summary><b>M1: simulator, data store and statistics</b></summary>

| Part | What it does |
|---|---|
| **Traffic simulator** (`lift.sim`) | Generates a store's visits through a checkout funnel (home → product → cart → checkout → payment → purchase), with visitor segments, weekday cycles, day-to-day noise and bots. **Problems are planted** (e.g. "payment fails on mobile Safari from day 10") and experiments have a **true effect**. That hidden truth never enters the data, so the agent can be graded against it later |
| **Data store** (`lift.data`) | Writes the traffic to DuckDB (visits, funnel events, orders, experiment exposures) and answers the analyst's questions: the funnel, a step broken down by segment, an experiment's arms, revenue per visitor. Filters are validated and parameterised, so they're safe to hand to an AI |
| **Stats engine** (`lift.stats`) | Sample size and duration, the two-proportion z-test with confidence intervals, Welch's t-test for revenue, the sample-ratio-mismatch check, Benjamini-Hochberg correction, and a verdict that applies them in the right order |

#### The verdict, in order

1. **Broken split?** If a 50/50 test didn't get a 50/50 split, something in assignment or tracking is broken and the result can't be trusted (`broken_split`).
2. **Too early?** Before the planned sample size, nothing is decided, however good it looks (`too_early`).
3. **Guardrails:** a variant that significantly lowers revenue per visitor (or another guardrail) is rejected even if conversion went up (`guardrail_fail`).
4. Only then `winner`, `loser` or `no_effect`.

#### Proven by tests (74 passing across M1 and M2)

- Sample sizes match the textbook value (3,841 per arm for 10% → 12%), and simulating thousands of experiments at that size detects the effect 80% of the time, as promised.
- The z-test equals scipy's chi-square test; confidence intervals cover the truth 95% of the time; A/A tests give 5% false positives.
- **Peeking** at an A/A test every day and stopping at the first p < 0.05 gives far more than 5% false winners, which is why `too_early` exists.
- **Fishing through 20 segments** finds a fake winner more than half the time; after correction about 5% of the time.
- Every planted problem shows up in the data, only where it was planted, and the hidden truth never appears in the data store.
- Each example scenario gets the verdict its hidden truth says it should.

</details>

<details>
<summary><b>Example scenarios</b></summary>

| Scenario | Hidden truth | What a good analyst concludes |
|---|---|---|
| `calm-store` | Nothing wrong; an A/A test | No problems, no winner (`no_effect`) |
| `mobile-safari-payment` | Mobile Safari payments fail from day 10; new product photos really help (+12% at that step) | Find the Safari problem and when it started; photos are a `winner` |
| `checkout-broke-day-14` | A release breaks checkout for everyone on day 14 | Find the drop and the day it started |
| `broken-tracking` | The variant loses 6% of its tracking events | Don't trust it: `broken_split`, even though B looks worse |
| `upsell-hurts-revenue` | A discount pop-up: +10% buyers, −18% order value | Not a winner: `guardrail_fail` on revenue per visitor |

</details>

## Website

`site/` is Lift's website: five prerendered pages with structured data, a sitemap, `robots.txt` that welcomes
search and AI crawlers, and `llms.txt` / `llms-full.txt`. Every page is complete HTML; JavaScript only adds the
interactive chart, the theme toggle and the menu. It deploys to Render from `render.yaml` on every push to `main`.

```bash
python scripts/build_site_data.py     # real runs -> site/data.json (needs the season folders in stores/)
python3 site/build.py                 # site/data.json -> site/dist/ (standard library only)
python3 -m http.server 8766 --directory site/dist
node scripts/record_demo.mjs          # with the server running: media/lift-demo.gif and screenshots
```

## Roadmap

- [x] **M1:** simulator, data store, stats engine, with no AI
- [x] **M2:** read-only analyst that diagnoses problems, graded against the hidden truth
- [x] **M3:** LiftBench, plus a "plain chat with a CSV" comparison
- [x] **M4:** experiments: plan, launch with approval, monitor, decide, ship winners only
- [x] **M5:** weekly autonomous loop with memory; a full simulated season, scored in money
- [x] **M6:** the website, generated from the real runs
- [ ] Finish the agent's season and publish the final score
- [ ] Load real store data into the data store

---

<div align="center">

Made by [Muazul Islam](https://github.com/muaz-32) · see also [bugfix-agent](https://github.com/muaz-32/bugfix-agent)

</div>
