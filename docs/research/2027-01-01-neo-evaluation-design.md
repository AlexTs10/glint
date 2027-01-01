# How to tell which part of Neo needs work

**Recorded 1 January 2027, before the Neo grounding and hearing experiments.** Interactive trials were already under way. This plan distinguishes their observed outcomes from predictions about the next run. The project has no standalone PRINCIPLES.md or GOALS.md. The criteria below use the product brief and its engineering targets.

## Claim and scope

The user wants continuous speech, direct model decisions and responsive desktop control on a Mac. We want to know whether improving the serving path alone can deliver a correct action within 300 ms of speech ending and handle visual changes within 200 ms. The proposed initial grounding target is 60% at product resolution. Billing for these isolated cloud trials must remain under $60 in total. The longer-term cost target is below $0.50 per active hour.

## Checks and interpretation

1. **Time budget.** Use the 14 opening instructions on the synthetic color pad. Reconstruct the minimum packet arrival time of each actual end decision from its index, the 240 ms advance, 90 ms lookahead and 40 ms packet. Any trial whose end decision already requires over 300 ms after the final spoken sample cannot achieve the target by improving GPU speed alone while preserving its decision index. Also report transport and computation after that packet, then time to the first effective input.
2. **Grounding.** Run each of 1,581 shuffled public examples once per main input condition, counting absent or malformed actions as misses. Compare Neo voice against the same features with the known speech boundary, and compare both to the written adapter. Use the same image and box across paired tasks. If the known-boundary variant gains at least five absolute percentage points over predicted endpoints, prioritize that source of lost coverage. If all variants fall short of 60%, examine target size and text versus icon accuracy before attributing the result solely to speech. Written and spoken adapters differ.
3. **Window placement.** The safety probes already showed missing end signals. Reuse the 12 distinct synthetic waveforms, keeping every sample intact at four initial offsets. A single clip whose complete status changes warrants follow-up on sensitivity. A repeated stock run can also vary, so changing offsets alone cannot establish cause.
4. **Hearing.** Compare stock against a stock repeat and the candidate kernels on the same three short recordings. Advance one 240 ms block at a time. An experimental kernel merits a subsequent interactive trial if it reduces median processing time by at least 20%, keeps p95 below the stride and introduces no idle or busy label changes beyond the stock repeat. Check score drift and changed decoder inputs even if labels agree. No prototype ships on these small samples.
5. **Application behavior.** Evaluate real-time tasks through their own exported scores. Distinguish model starts, operator starts, no input, aborted runs and invalid trials. Score the saved documents for Office tasks even when the assistant reports success. Keep controls, synthetic probes and independent papers in separate tables. A destructive action after a user-requested stop at a warning rules out recommending unrestricted use.

The five-point quality and 20% speed thresholds are engineering screens introduced for this study. They are separate from the user's targets. No extra training or user sessions are part of the evaluation.

## Reproduction

The [runner documentation](../../neo/evals/README.md) contains the preparation steps and suite commands. The first corrected interactive worker started from the app code at `a06c27c` with the evaluation sources captured at launch. The runner was published in `8e79654` and the hearing experiments in `8e7869d`. The grounding media SHA-256 is `534da9b75fc9633cfde5d217de2d7d4ca497b83e47b2d57a446c225f33df3f3f`. Local GUI-Owl data available at the time of this note cover 135 examples. They will be paired by ID only, and any local runs limited by battery or wall time will be labeled as partial.
