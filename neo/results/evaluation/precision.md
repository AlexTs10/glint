# What higher resolution and INT4 change

**1 January 2027.** If the goal is a correct click on a crowded screen, showing Neo more detail mattered more than reducing decoder precision. The tradeoff was a slower first attempt and twice as many image bytes. All measurements used two H100s per worker. No change was made to the running app.

## 256 matched requests

We reserved the last 256 examples in the shuffled [ScreenSpot-Pro study](grounding.md) for a [paired experiment](../../../docs/research/2027-01-01-neo-resolution-quantization.md). For audio, both decoders received the correct speech interval. The text test used a separate written adapter. The time column starts after the audio features and JPEG are available. It includes every attempt, including misses. The last column divides total decoder time by correct clicks. It is an efficiency measure for the batch, without any retry or user wait time.

| Input | Experts | Long edge | Hits | Hit rate | Median / p95 | Time per hit |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Audio | Hybrid | 1,280 | 80 | 31.25% | 548 / 610 ms | 1.785 s |
| Audio | INT4 | 1,280 | 83 | 32.42% | 477 / 533 ms | 1.491 s |
| Audio | Hybrid | 1,920 | 109 | 42.58% | 736 / 826 ms | 1.780 s |
| Audio | INT4 | 1,920 | 116 | 45.31% | 650 / 724 ms | 1.478 s |
| Written | Hybrid | 1,280 | 75 | 29.30% | 295 / 608 ms | 1.094 s |
| Written | INT4 | 1,280 | 75 | 29.30% | 283 / 339 ms | 1.004 s |
| Written | Hybrid | 1,920 | 101 | 39.45% | 454 / 554 ms | 1.143 s |
| Written | INT4 | 1,920 | 98 | 38.28% | 436 / 498 ms | 1.120 s |

Each comparison uses the same IDs and JPEG settings. We alternated which resolution came first. The two workers had dedicated hardware of the same type. Each precision ran once, so a difference can also reflect host variation. The full benchmark and this subset overlap. The denominators cannot be added.

### Prespecified decisions

- **Resolution alone.** At hybrid precision the audio gain was 11.33 percentage points. Median latency increased 34.47%, beyond the 25% limit. At INT4 the gain was 12.89 points and the penalty was 36.32%. The mean transmitted JPEG size would increase from 105,123 to 210,238 bytes. Actual network time was outside the experiment.
- **Quantization alone.** INT4 reduced median audio decoding time by 12.88% at 1,280 and 11.68% at 1,920. Both fell short of the 15% criterion. At 1,280 it gained 17 targets and lost 14. This is insufficient to establish equal accuracy. Post-run allocation fell by 597 and 603 MiB on the two devices. The billable GPU count stayed at two.

The [default already uses INT4 for some experts](https://github.com/Skywalker-yqz/Skydive-Neo/blob/aabcd1e0e9033a4f63216bbdd80cfabbf0b95c7a/oss/engine/tp_qwen4_mtp_engine.py#L1503-L1514). The engine [spends spare memory on prefill](https://github.com/Skywalker-yqz/Skydive-Neo/blob/aabcd1e0e9033a4f63216bbdd80cfabbf0b95c7a/oss/engine/tp_qwen4_mtp_engine.py#L1718-L1759). The workers reported 33 of 40 layers cached at BF16 for hybrid and 37 for INT4. Those four additional layers occupy about 3 GiB per GPU at tensor parallelism two. The 600 MiB change measures net residency after this reuse. Timings reflect both expert format and the resulting cache sizes. To isolate format alone, fix the number of cached layers in both workers.

### A combination worth testing live

Comparing the current hybrid 1,280 configuration to INT4 at 1,920 was an extra analysis after seeing the audio results. It gained **45** clicks and lost **nine**. Accuracy rose by 14.06 points. The larger image helped both icons (12 to 25 out of 104) and labels (68 to 91 out of 152). Median attempt time increased 18.77%, while decoder time per hit fell 17.18%. Of 256 attempts, 140 still failed, even with the true speech interval supplied. For text this combination gained 8.98 points but took 47.67% longer. The next comparison should include live turn decisions, screen upload, mistaken actions and time to recovery on new tasks.

Results improved in 16 applications, declined in one and tied in nine for this audio comparison. To test sensitivity to the application mix, we drew 26 applications with replacement 10,000 times, preserving all paired targets from each selected application. The middle 95% of the differences ranged from +8.05 to +19.64 points. For INT4 alone at 1,280 the range was −4.21 to +6.70. This exploratory resampling describes variation across these applications. It cannot predict a new user's task mix.

## What the original speech layer would have done

The [speech study](../../../docs/research/2027-01-01-neo-turn-readouts.md) reads multiple model outputs from each identical hearing state. None determines which actions the decoder took here. All 256 recordings started and none of these detectors stopped early. Timing is a lower bound from required audio samples, excluding computation.

| Detector on hybrid worker | Closed within 480 ms | Closed later | Never closed | Median delay when closed |
| --- | ---: | ---: | ---: | ---: |
| Original four-class layer | 3 | 251 | 2 | 890 ms |
| Current Glint four-class layer | 101 | 54 | 101 | 451 ms |
| Native binary end after Glint start | 2 | 252 | 2 | 891 ms |

The current detector was quicker when it fired, but lost 101 endings. The original closed 254, and the two agreed on 153 closures. The second worker found 255 and 154 closures respectively. No timely end arrived in under 300 ms on either worker. A simple reversion trades away most of the speed gain. Evaluate the original output during streaming, then train or calibrate on independent material to reward a correct end across a short interval, including the cost of silence that never closes. Keep busy-user corrections and actual stop requests distinct.

[Per-request predictions](precision.csv) · [Paired analysis and runtime identity](precision.json) · [Detector outcomes](detectors.csv) · [Scoring code](../../evals/screenspot/analyze.py)
