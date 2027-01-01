# Does it help to spend more time thinking?

On the same 64 task IDs in the Neo release, the higher-effort 100-step run earned more credit on **10**, less on **four** and the same on **50**. The aggregate improvement was 10.85 percentage points. The higher-effort run also accumulated 16.35 times the server call time. These are historical logs from the authors. Glint’s own [desktop trials](desktop.json) use a different agent configuration.

## The authors’ matched task logs

| Published OSS run | Mean reward | Recorded calls | Sum of call time | Median sum per task |
| --- | ---: | ---: | ---: | ---: |
| Dedicated 64, 50 steps | 44.16% | 1,826 | 1,137 s | 14.3 s |
| Dedicated 64, 100 steps | 43.15% | 2,386 | 1,711 s | 15.3 s |
| Same IDs from 361, 100 steps, higher effort | 54.00% | 2,349 | 27,976 s | 112.6 s |

The comparison uses each task’s selected attempt. We verified the [archive hashes](https://huggingface.co/Skywalker0410/Skydive-Neo-evallog/blob/6dd8fb5b407a11cb9561ce9065ff4ad05b64d587/SHA256SUMS), matched every task and checked all numbered calls against the recorded step counts. The authors’ [data notes](https://huggingface.co/Skywalker0410/Skydive-Neo-evallog/blob/6dd8fb5b407a11cb9561ce9065ff4ad05b64d587/DATA.md) describe their clocks. We summed the server’s post-speech or per-step time, separate from total evaluation elapsed time. The 64-task releases omit the per-call reasoning field. Other conditions can differ, so this cannot isolate the effect of the reasoning setting or predict a Modal bill.

- The two 100-step runs both failed on 26 tasks and both received full credit on 24. Leaving out each application domain in turn put the higher-effort improvement between 8.53 and 13.94 points.
- The higher-effort run recorded 18,708 of its 27,976 call seconds on tasks that received zero credit. A progress check before another expensive attempt could matter more for cost than squeezing a few percent out of a single step.
- The dedicated 50- and 100-step runs each beat the other on seven tasks. Their one-point aggregate difference changed sign when excluding some domains. More allowed steps alone have weak support here.

## Would these runs fit a short deadline?

We checked this after the Glint desktop runs stopped. For each of the authors' selected attempts, we summed the numbered server calls. At a given time budget we counted only complete sequences whose **entire sum of calls** fit. The percentage is the share of the run's eventual credit found in those complete sequences. Partial attempts have no recorded intermediate score.

| Time available for all calls | Standard 100, within 64 | Share of its credit | Extended 100, within 64 | Share of its credit | Extended 100, within 359 | Share of its credit |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 30 s | 45 | 90.53% | 12 | 23.15% | 55 | 26.40% |
| 60 s | 53 | 94.15% | 23 | 46.29% | 95 | 42.46% |
| 95 s | 60 | 100.00% | 29 | 63.65% | 131 | 56.23% |
| 120 s | 64 | 100.00% | 34 | 66.55% | 149 | 60.22% |
| 300 s | 64 | 100.00% | 44 | 75.22% | 207 | 73.25% |
| 600 s | 64 | 100.00% | 48 | 83.90% | 244 | 84.18% |

Two of the 361 release rows had errors and no numbered calls. They remain zero in the full public reference mean of 48.12%. The other 359 selected attempts used **61.57 hours of recorded calls** in total. Tasks that earned zero accounted for **46.51 hours (75.54%)**. These are accumulated model call durations, excluding other attempts and environment time. They are not GPU-hours, an account charge or a wall-clock duration for our run.

Glint's 95-second timeout includes speech, screenshots and input. Only 29 of the 64 recorded higher-effort sequences would fit even if all that overhead were free. Switching the entire session to high effort under a tight deadline is unlikely to reproduce the higher published average. The table cannot tell us what a shorter trajectory would have earned. In particular, some tasks might already have been solved before the agent stopped.

## How much room is there for a decision model?

If a chooser knew the scores in advance, it could pick the higher-effort run only on the ten tasks it won and use the dedicated 100-step run otherwise. It would earn **58.78%** at 4,398 recorded call seconds. Trying both on every task took 29,686 seconds in total. The ideal chooser uses the answer key. Its result illustrates the upper bound on choosing one of these two recorded responses for each task. A trained decision model would face uncertainty and have its own costs.

It is worth testing a small model that sees the current plan, the proposed action and the result of the previous action. It can choose to continue, ask for more reasoning, or stop when the screen contradicts the expected result. The important measure is how many failed tasks gain credit per extra second of computation, including any lost successes. Keep the 64 tasks out of training and require a separate held-out comparison.

## Could better routing alone deliver 60% pointing accuracy?

The same upper-bound calculation on our **own** [first-click predictions](screenspot.csv) shows where routing runs out of options. A target counts once if any candidate hit it.

| Available recorded proposals | Best possible hits by choosing one | Rate |
| --- | ---: | ---: |
| Spoken instruction with predicted boundaries or written instruction | 569 / 1,581 | 35.99% |
| Also allow the known speech interval | 635 / 1,581 | 40.16% |
| All four [resolution and precision variants](precision.csv), known speech interval | 134 / 256 | 52.34% |
| Same four variants with written instructions | 142 / 256 | 55.47% |
| All eight known-interval and written variants | 164 / 256 | 64.06% |

Written instructions here are supplied by the dataset. A real speech system would need to obtain them. The 256 cases are a subset, so rows with different denominators cannot be compared directly. On these 256 examples, even perfect selection across the four audio configurations leaves 122 targets that none of them could hit. A better visual representation, another grounding model or a new observation is needed for those.

[Analysis design](../../../docs/research/2027-01-01-neo-reasoning.md) · [Calculations](reasoning.json) · [Reproduction code](../../evals/reasoning.py) · [Upstream results](https://huggingface.co/Skywalker0410/Skydive-Neo-evallog/blob/6dd8fb5b407a11cb9561ce9065ff4ad05b64d587/RESULTS.md)
