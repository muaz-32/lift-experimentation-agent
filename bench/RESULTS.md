# LiftBench results

12 simulated stores with planted problems and experiment traps. The **agent** investigates with tools backed by the stats engine; **chat** is the same model given a dashboard-style CSV export in one message. Both are graded against the hidden truth the same way.

| Mode | Model | Stores | Problems found | Exact segment | Right start day | False alarms | Duplicates | Experiment verdicts | Perfect stores | Ran out of room | Median tokens / store |
|---|---|---|---|---|---|---|---|---|---|---|---|
| agent | `groq/openai/gpt-oss-120b` | 12 | 9/9 (100%) | 7/9 (78%) | 9/9 (100%) | 1 | 6 | 16/16 (100%) | 7/12 | 0 | 48,116 |
| chat | `groq/openai/gpt-oss-120b` | 12 | 3/9 (33%) | 1/9 (11%) | 2/9 (22%) | 8 | 0 | 10/16 (62%) | 0/12 | 1 | 7,126 |

## Per store

| Store | agent | chat |
|---|---|---|
| lb-01-segment | ✅ found 1/1, FA 0, dup 0, verdicts 1/1 | ❌ found 0/1, FA 1, dup 0, verdicts 1/1 |
| lb-02-two-segment | ✅ found 1/1, FA 0, dup 0, verdicts 1/1 | ❌ found 1/1, FA 0, dup 0, verdicts 1/1 |
| lb-03-global | ✅ found 1/1, FA 0, dup 0, verdicts 2/2 | ❌ ran out of room |
| lb-04-calm | ❌ found 0/0, FA 1, dup 0, verdicts 1/1 | ❌ found 0/0, FA 0, dup 0, verdicts 0/1 |
| lb-05-segment | ✅ found 1/1, FA 0, dup 0, verdicts 1/1 | ❌ found 0/1, FA 1, dup 0, verdicts 1/1 |
| lb-06-two-segment | ❌ found 1/1, FA 0, dup 0, verdicts 2/2 | ❌ found 0/1, FA 1, dup 0, verdicts 1/2 |
| lb-07-global | ✅ found 1/1, FA 0, dup 0, verdicts 1/1 | ❌ found 1/1, FA 0, dup 0, verdicts 1/1 |
| lb-08-calm | ✅ found 0/0, FA 0, dup 0, verdicts 1/1 | ❌ found 0/0, FA 1, dup 0, verdicts 0/1 |
| lb-09-segment | ❌ found 1/1, FA 0, dup 2, verdicts 2/2 | ❌ found 1/1, FA 1, dup 0, verdicts 2/2 |
| lb-10-two-segment | ❌ found 1/1, FA 0, dup 1, verdicts 1/1 | ❌ found 0/1, FA 1, dup 0, verdicts 0/1 |
| lb-11-global | ❌ found 1/1, FA 0, dup 3, verdicts 1/1 | ❌ found 0/1, FA 1, dup 0, verdicts 1/1 |
| lb-12-calm | ✅ found 0/0, FA 0, dup 0, verdicts 2/2 | ❌ found 0/0, FA 1, dup 0, verdicts 2/2 |

Regenerate with `lift bench report`.
