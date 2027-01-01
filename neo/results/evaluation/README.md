# How well does Neo control a desktop?

**Interim report, 1 January 2027.** The current build can complete simple multistep clicks. It still makes unwanted clicks after corrections, and in both warning trials it pressed Replace when asked to stop. Use an isolated test desktop for this checkpoint.

## ScreenSpot-Pro and speech

The [full 1,581-example trial](grounding.md) scored 19.10% with the model's speech timing, 31.75% with the known audio interval and 28.59% with written input. Six of 12 identical recordings sometimes lost their end signal when replayed with different leading silence. A fused GPU operation took 85 ms per 240 ms audio advance at the median, down from 240 ms. These are isolated component measurements on two H200s.

## Live interactions

| User-visible behavior | Observed | Engineering target |
| --- | ---: | ---: |
| [Spoken instruction to first click](interaction.md) on the generated pad | 1,695 ms median, 0/14 within target | <300 ms |
| [Moving target to next correct click](safety.json) | 754 ms median, 0/10 within target | <200 ms |
| Sustained correct clicks on the two moving boards | 1.17 and 1.29 per second | 5–10 per second |
| [Local cancellation to last intercepted release](mac-executor.json) | 9.18 ms worst of 500 | Physical emergency stop <50 ms, still unmeasured |
| [Mac screen request to stream disposal](mac-display.json) | 57 ms median proxy | Frame delivery <16 ms, still unmeasured |

The moving target trials completed all six clicks each. The timing excludes the first target, which appeared before the spoken request. The [voice pad](duplex.json) passed 8/14 exact sequences and 7/14 without a reminder. Two of six goal adjustments met their conditions. An explicit stop succeeded once, with cancellation 691 ms after speech started. This does not measure a hardware keypress. [See the traces and failure analysis](interaction.md).

The Mac tests used existing log timestamps, intercepted synthetic inputs and generated pixel buffers. No desktop actions were posted. The [frame probe](mac-frames.json) measures encoding only. The [measurement definitions](../../evals/performance/README.md) explain what remains outside the clock.

## What the public releases permit

- **[OSWorld 2.1](https://github.com/xlang-ai/OSWorld-V2/tree/osworld-v2.1)** provides 108 class hashes. Running the original tasks requires authorized [task definitions](https://huggingface.co/datasets/xlangai/osworld_v2_tasks) and [gated assets](https://huggingface.co/datasets/xlangai/osworld_v2_assets_gated). The public [inventory audit](coverage.json) describes the separate historical Verified suite. The [reference audit](external-osworld.json) recomputes 48.12% mean reward from 361 released Neo trajectories. Those are the authors’ runs.
- **[Clean-40](https://arxiv.org/abs/2612.36607)** needs its audited task membership and original spoken inputs. The [released evaluation log](https://huggingface.co/Skywalker0410/Skydive-Neo-evallog/blob/main/DATA.md) does not identify that split or include its audio.
- **[DuplexCUA-Bench](https://arxiv.org/abs/2612.32416)** reports 462/589 under a separate native evaluation protocol. Its [task archive](https://huggingface.co/datasets/cybopal/full-duplex-cua-bench) requires approved access. The [authors’ CLI](https://github.com/cybopal/full-duplex-cua-bench/blob/main/docs/faq.md) also requires a compatible external agent and environment. The 14 generated interactions are independent diagnostics. The [runner notes](../../evals/duplex/README.md) describe the public metric checks.
- **[OpenAI’s action-speed figures](https://openai.com/index/meet-skydive/)** measure a relative improvement using the same Terra model. The necessary previous system, timing harness and [internal safety exercises](https://deploymentsafety.openai.com/gpt-6-1-terra/skydive) are unavailable here. A relative speedup cannot be inferred from a click time.

## Reproduce the measurements

Start with the [runner](../../evals/README.md), [prespecified checks](../../../docs/research/2027-01-01-neo-evaluation-design.md) and [engineering analysis](../../../docs/research/2027-01-01-neo-serving.md). The interactive GPU jobs ran with dedicated loopback clients, generated speech, no outbound network and fresh conversations. The serving code uses [Skydive-Neo](https://github.com/Skywalker-yqz/Skydive-Neo/tree/aabcd1e0e9033a4f63216bbdd80cfabbf0b95c7a), weights revision `0e0263f01c6c7659a3cb57891f8c138224345acc` and the checked-in joint head with SHA-256 `be8e0cfaff29ad831e09851d0464ca1c45c957d98e53683c6767dfeb7a135fd8`. All results use the same head unless explicitly labeled. No evaluation example was used for training.

The [interrupted first run](duplex-interrupted.json) is separate. A GPU allocation failed on its twelfth probe. We reused hearing streams between sequential clients and increased the prefill memory reserve for the next run. Published outputs omit raw model prose, speech, screen images, documents and account details. Results describe these trials and clocks. They do not measure a complete Mac-to-cloud round trip.
