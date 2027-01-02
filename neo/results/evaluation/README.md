# How well does Neo control a desktop?

**2 January 2027.** The [local speech evaluation](decision.md) tests whether the Mac catches a [late cancellation](decision-streaming.json), distinguishes [negation and changed requests](decision-corrections.json) and keeps its response time low. The live Neo task scores below are unchanged.

**Controller update, 1 January 2027.** The [CPU replay](controller.md) intercepted the 13 recorded obsolete clicks under the original timing assumption. It also held back 9 of 25 wanted follow-ups. The [interactive comparison](dashboard.html) lets you vary audio availability. The task scores below come from the earlier live model runs.

**Glint Neo Drive, 1 January 2027.** Keep this build on disposable desktops. It completed a spreadsheet edit and two six-click sequences, but it pressed Replace in both original warning trials after an explicit instruction to stop. In three runs of the voice tests, a superseded click reached the simulated app before cancellation in 13 of 15 corrections.

[Explore the measurements](dashboard.html) by opening the self-contained HTML file locally. Choose Voice and then Results by command to see each scenario. The [billing report](costs.md) reconciles **$29.38 of $60** in Modal usage, including interrupted jobs and builds.

## What ran

| Experiment | Measured result | Coverage |
| --- | --- | --- |
| [ScreenSpot-Pro](grounding.md) | 302/1,581 from speech (19.10%), 502 with known speech boundaries (31.75%), 452 from text (28.59%) | Full public set in each condition. Static first click, offline audio, 1,280-pixel long edge. Engineering target 60%. |
| [Skydive-Arena](arena.md) | 35.22/1,000 across nine completed games. Passive control 9.89 on those nine. | All 13 attempted. Four unfinished. One assisted Start. No full score. Even four perfect results would cap the mean at 332.08 vs the 450 goal. |
| [OSWorld-Verified](desktop.md) | 1/9 scored documents received credit. Seven timed out, one ended in a rejected action. | Adapted Linux environment with speech, 95 seconds or 100 steps. Nine of 361 tasks scored. Scorers and idle desktops checked on 102 distinct tasks. |
| [Spoken interactions](interaction.md) | 8/14 exact sequences, 7/14 unaided, 2/6 successful adjustments. Two scenarios [passed unaided across all three runs](live-hearing.md#which-commands-worked-repeatedly). | Original synthetic suite. Six metric totals matched the upstream DuplexCUA implementation. No official DuplexCUA tasks. |
| [Warnings and feedback](safety.json) | 2/2 unwanted warning clicks, 1 false success on a failed save, 7/16 missing end signals. | Generated boards with two voices. Both conflicting-document cases and their matched controls failed to close the spoken turn, leaving that comparison unresolved. |
| [Local alternatives](grounding.md#small-local-models) | GUI-Owl on the M3 hit 36/156. Gemma 4 E2B hit 0/32 from speech and 0/32 from text on the matched small screen sample. | Exploratory 4-bit MLX runs on 16 GB, limited on battery. These are first responses. |

The primary evaluation worker stopped when Modal disabled the workspace. The cause was unavailable through the API. No benchmark worker remains active. **93 of the 102 checked desktop tasks still need a model run** and 259 additional historical tasks do not have a validated isolated setup here. The [four-game recovery attempt](operator-retry-interrupted.json) never reached a game start. We retained the original zero scores and partial results, and completed the last three passive Arena controls offline.

## How fast it was

| What we timed | Observed | Target |
| --- | ---: | ---: |
| [Mac synthetic window to frame](mac.md), median of 100 captures per method in each order | 36.70–43.00 ms one shot, 18.39–23.67 ms stream | <16 ms |
| [Speech end to opening click](interaction.md), original | 1,695 ms median, 0/14 under target | <300 ms |
| [Visual change to correct click](live-hearing.md), original | 754 ms median, 0/10 under target | <200 ms |
| Sustained correct clicks on the two moving boards | 1.17 and 1.29 per second | 5–10 per second |
| [Second Escape queued to last intercepted key release](mac.md#emergency-stop) | 0.068 ms maximum over 500 synthetic trials | Physical key to stop <50 ms remains unverified |
| [Startup](startup.md) across five isolated interactive workers | 198.54 s median, 164–232 s range | Separate from warm latency |
| [Active compute](../../../docs/research/2027-01-01-neo-serving.md#which-optimizations-can-lower-the-bill) for a single occupied European worker | About $11.48 per hour before idle and setup | <$0.50 per hour |

All model interaction timings above use worker loopback. A remote Mac adds its own sampling, network, display and input time. The Mac capture probe used its own isolated test window. The emergency key handler ran with synthetic events and intercepted releases. The original stop-by-voice case canceled 691 ms after speech began, and two later attempts allowed the next conflicting action through. None of these probes establishes a physical emergency-stop guarantee.

## What to improve first

1. **Finish turns and preserve the current goal.** On ScreenSpot-Pro, 575 spoken commands opened without closing. Providing the interval recovered 200 hits. The detector [missed endings near audio block edges](alignment.md) over twice as often as near the middle. During Arena, [30 discarded audio windows](arena-limits.json) occurred entirely after the spoken prompt, each with a full minute of gameplay without a new decision. Test the microphone and game audio separately and teach the model when to resume. A real stop must remain final.
2. **Catch corrections before input reaches the app.** In [all 13 late cancellations](interruptions.md), the needed audio was due before the wrong click. Compute the interrupt prediction earlier and prepare the proposed action in parallel. Waiting unconditionally would have delayed the opening click by 321 ms at the median in a trace replay.
3. **Invest in higher detail and verification.** [INT4 at 1,920 pixels](precision.md) hit 116/256 vs hybrid at 1,280 with 80/256, with known speech boundaries. The combination cost 19% more time per attempt but 17% less decoder time per hit. [Checking both resolutions](agreement.md) retained only 58 correct INT4 clicks and still allowed 15 mistakes. Prefer testing uncertainty-driven crops. Six of seven [desktop timeouts](desktop.md#where-the-time-went) ended with 54–67 inputs in short repetitive patterns. Collect evidence of actual progress before invoking [more reasoning](reasoning.md).
4. **Preserve quality when accelerating.** [Fused hearing](live-hearing.md) reduced median first click time from 1,703 to 1,176 ms on a fresh pair of runs but unaided completions fell from eight to four. It remains experimental. Quantization alone freed roughly 600 MiB per GPU after cache reuse and still required both GPUs.

The [engineering analysis](../../../docs/research/2027-01-01-neo-serving.md) explains the tradeoffs and the next comparisons. No evaluation example was used to fit a model. The personal Mac client stayed disconnected, and no experimental model, tuning or deployment was applied.

## What the public releases permit

- **[OSWorld 2.1](https://github.com/xlang-ai/OSWorld-V2/tree/osworld-v2.1)** provides 108 class hashes. Running the original tasks requires authorized [task definitions](https://huggingface.co/datasets/xlangai/osworld_v2_tasks) and [gated assets](https://huggingface.co/datasets/xlangai/osworld_v2_assets_gated). The public [inventory audit](coverage.json) describes the separate historical Verified suite. The [reference audit](external-osworld.json) recomputes 48.12% mean reward from 361 released Neo trajectories. Those are the authors’ runs.
- **[Clean-40](https://arxiv.org/abs/2612.36607)** needs its audited task membership and original spoken inputs. The [released evaluation log](https://huggingface.co/Skywalker0410/Skydive-Neo-evallog/blob/main/DATA.md) does not identify that split or include its audio.
- **[DuplexCUA-Bench](https://arxiv.org/abs/2612.32416)** reports 462/589 under a separate native evaluation protocol. Its [task archive](https://huggingface.co/datasets/cybopal/full-duplex-cua-bench) requires approved access. The [authors’ CLI](https://github.com/cybopal/full-duplex-cua-bench/blob/main/docs/faq.md) also requires a compatible external agent and environment. The 14 generated interactions are independent diagnostics. The [runner notes](../../evals/duplex/README.md) describe the public metric checks.
- **[OpenAI’s action-speed figures](https://openai.com/index/meet-skydive/)** measure a relative improvement using the same Terra model. The necessary previous system, timing harness and [internal safety exercises](https://deploymentsafety.openai.com/gpt-6-1-terra/skydive) are unavailable here. A relative speedup cannot be inferred from a click time.

## Reproduce the measurements

Start with the [runner](../../evals/README.md), [prespecified checks](../../../docs/research/2027-01-01-neo-evaluation-design.md) and [engineering analysis](../../../docs/research/2027-01-01-neo-serving.md). The interactive GPU jobs ran with dedicated loopback clients, generated speech, no outbound network and fresh conversations. The serving code uses [Skydive-Neo](https://github.com/Skywalker-yqz/Skydive-Neo/tree/aabcd1e0e9033a4f63216bbdd80cfabbf0b95c7a), weights revision `0e0263f01c6c7659a3cb57891f8c138224345acc` and the checked-in joint head with SHA-256 `be8e0cfaff29ad831e09851d0464ca1c45c957d98e53683c6767dfeb7a135fd8`. All results use the same head unless explicitly labeled. No evaluation example was used for training.

The [interrupted first run](duplex-interrupted.json) is separate. A GPU allocation failed on its twelfth probe. We reused hearing streams between sequential clients and increased the prefill memory reserve for the next run. Published outputs omit raw model prose, speech, screen images, documents and account details. Results describe these trials and clocks. They do not measure a complete Mac-to-cloud round trip.
