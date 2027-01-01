# How much a second view can tell us

**Two similar predictions are a useful sign of confidence, but still too unreliable to authorize a sensitive click.** On the same 256 known-interval audio examples, the large INT4 view found 116 targets. Requiring agreement with the smaller view retained only 58 of those hits and still admitted 15 wrong clicks. This would spend 5.09 seconds of decoder work per correct click, up from 1.48 seconds for the large view alone.

## What counts as agreement

The [analysis plan](../../../docs/research/2027-01-01-neo-agreement.md) fixed a difference of at most 1% on each axis before this comparison. Both predictions must be valid clicks. Use the larger view's point whenever both agree. All other cases count as abstentions, including missing clicks. The same model produced both views at 1,280 and 1,920 pixels. The two proposals share many sources of error.

| Decoder | Hits among accepted clicks | Accepted but wrong | Abstained | Hits per 256 requests | Decoder seconds per hit |
| --- | ---: | ---: | ---: | ---: | ---: |
| Hybrid, large view only | 109/249 | 140 | 7 | 42.58% | 1.78 |
| Hybrid, agreement | 60/83 | 23 | 173 | 23.44% | 5.61 |
| INT4, large view only | 116/250 | 134 | 6 | 45.31% | 1.48 |
| INT4, agreement | 58/73 | 15 | 183 | 22.66% | 5.09 |

With INT4, 79.45% of accepted clicks were correct. That percentage covers only 73 requests. It is not a ScreenSpot-Pro score and does not meet the 60% grounding target. Both views failed on the same 128 requests. A chooser that only picks between those two proposals would top out at 50% on this set.

## Does the tradeoff depend on the cutoff?

| Tolerance on each axis | Hybrid hits / accepted | INT4 hits / accepted |
| --- | ---: | ---: |
| Exact match | 1/1 | 1/1 |
| 0.5% | 42/60 | 40/52 |
| 1% | 60/83 | 58/73 |
| 2% | 72/106 | 75/103 |

At 1% the INT4 comparison spent an additional 1.04 decoder seconds per wrong click avoided. That would be the break-even recovery time only if rejecting 58 correct proposals and resolving the remaining requests were free. Both predictions were already recorded. Summing their times measures compute consumption, without assuming a second worker, a free visual encoder, or a particular network. There was no live intervention, extra inference charge or new training.

The follow-up worth testing is a learned estimate of grounding uncertainty from one pass. Spend extra compute on ambiguous cases by requesting a fresh crop with surrounding context, or a different candidate. Evaluate whether this lowers wrong actions and total time to **correctly completed** tasks. An always-on duplicate prediction would leave too many unresolved commands. [GroundCascade](https://arxiv.org/abs/2611.13177) and [Trust, Override, or Refine?](https://arxiv.org/abs/2612.48395) study selective alternatives in different systems. Their results cannot be transferred directly to Neo.

[Prediction rows](precision.csv) · [Calculation](agreement.json) · [Code](../../evals/screenspot/agreement.py). Reproduce with `python -m evals.screenspot.agreement` from the Neo directory.
