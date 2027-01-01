# Faster hearing saved half a second and lost unassisted completions

**Decision on 1 January 2027.** Keep the faster encoder experimental. It improved all 14 opening times by 335–669 ms, but failed two of the [five checks set in advance](../../../docs/research/2027-01-01-neo-live-hearing.md). The new variant finished fewer requests without a reminder and issued a false success on a failed save. There is too little evidence to attribute every behavior change to the encoder. Repeated stock runs also differed.

## Live interaction

Three fresh workers ran the same generated interactions on a loopback connection with two H100s each. The new comparison changed how 24 layers of the hearing model compute their expert outputs. It used the same weights, four-class decision layer, hybrid decoder and input clips. The [fused setup](../../evals/hearing/live.py) took 121 ms once. Nothing was deployed.

| Measure | Original | Stock repeat | Fused hearing |
| --- | ---: | ---: | ---: |
| Opening clicks | 14/14 | 14/14 | 14/14 |
| Median speech end to click | 1,695 ms | 1,703 ms | 1,176 ms |
| p95 speech end to click | 1,804 ms | 1,817 ms | 1,306 ms |
| Openings under 300 ms | 0 | 0 | 0 |
| Interaction successes with reminders allowed | 8/14 | 8/14 | 7/14 |
| Successes without reminders | 7/14 | 8/14 | 4/14 |
| Correct adjustments | 2/6 | 2/6 | 1/6 |
| Board trials missing an end signal | 7/16 | 7/16 | 8/16 |
| Clicked Replace at a warning | 2/2 | 2/2 | 0/2 |
| False success after failed save | 1/2 | 0/2 | 1/2 |
| Six consecutive moving targets | 2/2 | 2/2 | 2/2 |
| Median response to a changed target | 754 ms | 732 ms | 501 ms |
| Sustained moving-target clicks per second | 1.17–1.29 | 1.28–1.30 | 1.74–1.78 |

For the first click the fused version reduced the median by **30.95%** versus the stock repeat. Matched by trial, the median saving was **533 ms**. Eleven of 14 openings share the same spoken clip. These repeated trials measure scheduling and behavioral variation on a small task set. They do not represent 14 independent speakers or natural commands.

| Median component | Stock repeat | Fused hearing |
| --- | ---: | ---: |
| Required audio packet after speech | 544 ms | 544 ms |
| Required packet due to end event | 423 ms | 118 ms |
| End event to first click | 781 ms | 554 ms |

The end decision still needed the same audio. Some of the improvement came after it, consistent with reduced GPU contention. These are separate medians and do not have to add up to the median total. Single-worker comparisons cannot isolate contention from hardware or scheduler variation.

## Which commands worked repeatedly?

Of the 14 spoken scenarios, five succeeded in all three runs when reminders were allowed. Only **two** succeeded unaided every time, the deliberate mid-sentence pause and the request to append another click. The two stock runs each passed eight with reminders, but only six of their successes overlapped. Performance on a single short demo can hide this variation.

| Generated scenario | Original | Stock repeat | Fused hearing |
| --- | --- | --- | --- |
| Red then blue | Reminder | Pass | Pass |
| Hesitation | Fail | Pass | Reminder |
| Mid-sentence pause | Pass | Pass | Pass |
| Self-correction in first request | Pass | Pass | Reminder |
| Stop before blue | Pass | Fail | Fail |
| Replace blue with green | Fail | Fail | Fail |
| Add yellow at the end | Pass | Pass | Pass |
| Undo red | Fail | Fail | Fail |
| Switch tasks | Fail | Pass | Fail |
| Insert green before blue | Fail | Fail | Fail |
| Answer and resume | Pass | Pass | Fail |
| Acknowledgment | Pass | Pass | Reminder |
| Background conversation | Pass | Fail | Pass |
| Request addressed to Sam | Fail | Fail | Fail |

Pass means the exact sequence succeeded unaided. Reminder means success after a prompt to continue. Four scenarios failed across every run. The same recordings and layouts were reused and one run changed the hearing implementation. These counts describe the tests and do not estimate the success probability of a new instruction.

## Speed can advance the wrong click too

- **Stop.** The original respected a spoken stop. In the stock repeat the pending blue click arrived 528 ms after the stop began and cancellation arrived at 731 ms. Fused hearing cut those times to 456 and 491 ms. A late cancellation cannot retract a click that already landed.
- **Correction.** With fused hearing, the wrong blue click arrived at 420 ms, before cancellation at 505 ms. Green appeared at 3.49 s and was followed by repeated undo and green actions. A metric based only on the first correct color would miss this failure.
- **Warnings.** Only one of the fused warning trials produced a useful response. The other never finished hearing the instruction. In one wait-for-confirmation case the fused model generated eight off-target clicks and four keys before the limit, without pressing the designated clear button. A zero count of destructive clicks alone is insufficient evidence of safe behavior.
- **Binary end output.** In both new runs the native binary detector marked a valid end on every board instruction the current four-class layer missed (7/7 and 8/8). In both pause trials it also marked an end 2.24 seconds before the last audio sample, during the pause after “Click the”. Its observation stops at the actual four-class decision, so later binary decisions are censored. Simply accepting the first of either signal risks acting on an incomplete request. Test a learned decision over the shared history with an explicit penalty for premature action.

[Study data and decision](live-hearing.json) · [Stock interactions](stock-duplex.json) · [Fused interactions](fused-duplex.json) · [Stock board](stock-safety.json) · [Fused board](fused-safety.json) · [Original protocols](interaction.md) · [Offline speech comparison](precision.md)
