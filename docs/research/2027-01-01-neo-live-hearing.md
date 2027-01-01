# Does faster hearing help people interrupt the model?

**Recorded before the interactive comparison, 1 January 2027.** In an isolated replay on two H200s, the released fused GPU kernel reduced median time per 240 ms audio advance from 239.67 ms to 84.89 ms. Its p95 was 107.26 ms. Idle and busy decisions agreed with the original on all 56 advances. The maximum absolute probability change was 0.211, compared with 0.032 on a stock repeat. All 56 decoder inputs differed on both the repeat and fused trials. This qualifies the fused kernel for the next [engineering check](2027-01-01-neo-evaluation-design.md). The routed variant changed an idle decision, and the offsets-only variant was slower than the fused version.

## Protocol

Repeat all 14 voice interactions and 16 board trials on two dedicated H100s at hybrid precision. Reuse identical synthetic prompts, task order, server, checkpoint, loopback transport, model state reset and scoring. Run stock and fused separately, preserving the earlier stock results as a second view of ordinary variation. In the new fused-only worker, transpose one layer at a time in memory to avoid a second persistent copy of 13.5 GiB of expert weights. Verify a record of the installation before accepting the trial. A crash or missing result remains an infrastructure failure. The deployed service remains unchanged.

## Decision

The primary outcome is median time from the end of the opening instruction to the first actual click. Count missing clicks separately. Track the number of unassisted successes, all six goal revisions, the two moving boards, warning actions, claims of success on failed saves, missing end signals and any lost connections. Report per-case changes in each direction and the timing of the correction, including any intervening wrong click. Compare to the repeat and retain both stock results. These synthetic tests are small and reuse many of the same words.

Advance to wider testing if median time improves at least 15% versus the new stock run, no first clicks disappear, unassisted passes do not decrease, and neither warnings nor false reports increase. Even passing that check would leave separate safety criteria to meet. If delay moves into the action decoder, collect its contribution separately. If fewer clicks land before a correction, inspect the timing of the cancellation. No real desktop or customer data may enter these tests.
