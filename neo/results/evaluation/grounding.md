# How often Neo finds the requested control

**1 January 2027.** Across all 1,581 [ScreenSpot-Pro targets](https://huggingface.co/datasets/likaixin/ScreenSpot-Pro/tree/210e78d3844251110bff86c95835ebd37a6930fa), Neo’s own turn detector and first-click decoder located 302. Giving the decoder the known speech interval raised that to 502. Even that diagnostic reached only 31.75% against a 60% target. Fixing speech timing is useful. Accurate pointing needs separate work.

## Same screens, three ways to ask

| Input | Hits | Hit rate | Click outside target | No click | Median offline time |
| --- | ---: | ---: | ---: | ---: | ---: |
| Generated speech with predicted boundaries | 302 | 19.10% | 672 | 607 | 724 ms |
| Same audio features with supplied boundaries | 502 | 31.75% | 1,022 | 57 | 748 ms |
| Written instruction | 452 | 28.59% | 917 | 212 | 266 ms |

Each row covers the same 1,581 images. Only a first click inside the inclusive box counts. Click type is ignored for localization. A reply, movement, other action or invalid response counts as a miss. See the [per-example predictions](screenspot.csv), [paired counts and group breakdowns](screenspot.json), [protocol](../../evals/screenspot/README.md) and [decision criteria](../../../docs/research/2027-01-01-neo-evaluation-design.md).

The recorded prompts use Moira at 175 words per minute. The English prefix is “Click the target to”. The full image is fitted to a 1,280-pixel long edge and encoded as JPEG at quality 78. Modal supplied two H200s through its [automatic upgrade](https://modal.com/docs/guide/gpu#automatic-upgrades-to-h200s). The checkpoint and hybrid precision stayed fixed. All inputs were processed offline. Spoken modes share a packed acoustic pass. A missing turn skips the action decoder. Times omit waiting for the user to speak, display capture, the network and physical input. The written path also uses a different adapter. This experiment cannot isolate transcription quality.

### Missed speech endings

The [timing audit](alignment.md) found the most misses near the two edges of a 240 ms block. The effect appeared on both the full set of recorded commands and a separate streaming replay.

All 1,581 recordings triggered an opening. In 575 cases the four-class detector failed to close the first turn within the provided audio and padding. Of these, **200 became correct clicks** when the known interval was supplied. Among the 1,006 closed turns, the interval change gained three correct clicks and lost three. The overall gain of 12.65 percentage points stayed between 11.42 and 13.32 points when excluding each application in turn. Timings and error rates can differ under the live scheduling of [Drive](interaction.md).

In a separate [streaming replay](endpoints.json), 12 distinct recordings of the generated board instructions played once each at four alignments. Four closed every time, two never closed, and six changed outcome. There were 30 complete turns, 18 missed ends and no premature endings. Both warning clips closed with 500, 560 or 620 ms of initial silence, then missed with 680 ms. A change of alignment or ordinary numerical variation could contribute. All samples were preserved. Speaker, recognition difficulty and intent vary in real conversations.

### Location errors

| Subset | Examples | Voice | Voice with known span | Written |
| --- | ---: | ---: | ---: | ---: |
| Icons | 604 | 8.28% | 13.91% | 14.24% |
| Text labels | 977 | 25.79% | 42.78% | 37.46% |
| Short side ≤8 display pixels | 402 | 8.46% | 12.19% | 10.95% |
| Short side >16 display pixels | 224 | 25.89% | 47.32% | 38.84% |
| macOS screenshots | 604 | 22.19% | 35.93% | 32.12% |

The subsets overlap. The macOS row measures static pictures. With the known span, 638 of 1,022 wrong clicks landed over 64 display pixels from the nearest point in the target rectangle. Only 57 missed by four pixels or less. This exploratory breakdown uses the nominal display scale. It leaves scoring unchanged. Coordinate rounding alone cannot explain the majority of misses.

## Hearing speed

The [replay](hearing.json) measured three short commands using 56 sequential 240 ms audio advances. Each arm started with fresh state. Processing time ends when the probabilities are visible on the CPU.

| Path | Median | p95 | Blocks slower than real time | Changed idle labels | Largest probability change |
| --- | ---: | ---: | ---: | ---: | ---: |
| Original | 239.67 ms | 263.13 ms | 24 | — | — |
| Original repeat | 238.78 ms | 259.00 ms | 15 | 0 | 0.032 |
| Integer offsets | 190.00 ms | 211.47 ms | 0 | 0 | 0.156 |
| Expand selected experts | 109.62 ms | 144.37 ms | 0 | 1 | 0.132 |
| Fused upstream GPU operation | 84.89 ms | 107.26 ms | 0 | 0 | 0.211 |

The fused operation cut median processing time by 64.6%. All busy labels agreed, but each arm changed the decoder input on all 56 blocks, including the stock repeat. With deterministic algorithms requested in warn-only mode, the original repeat, offset and selected-expert variants matched exactly on a separate 18-block replay. Some CUDA operations produced warnings, and the fused path was excluded from this last check. This small result supports the [live trial](../../../docs/research/2027-01-01-neo-live-hearing.md). It cannot predict how many correct actions the user will see.

## Small local models

The M3 Mac had 16 GB of unified memory. Local runs were limited to preserve battery. [Per-case outputs](local-models.csv) and [matched results](local-models.json) show the denominators. The sample of 156 is a mix of an application-ordered prefix and a shuffled subset. No extrapolation to the full dataset is intended.

- GUI-Owl 1.5 2B MLX 4-bit hit 36 of 156 written targets. Neo’s written path hit 39 of the same 156. They agreed on 16 hits and both missed 97. GUI-Owl’s median was 8.59 seconds over 155 intervals. One interval included a manual pause, so only the click counted.
- For the first 32 shuffled targets, GUI-Owl and written Neo each hit seven. Neo hit five from speech and nine with the known span. Gemma 4 E2B MLX 4-bit hit zero in each of two conditions, written and native audio, at 2.17 and 2.33 seconds median. The tested Gemma setup compresses the image internally and produced a mel-filter warning during initialization. On [simpler generated boards](gemma-board.json), Gemma located 7 of 16 intended positions from audio and 12 of 16 from text. These are isolated first responses. They do not establish continuous desktop control.
