# How much would it cost to let hearing catch up before a click?

**Exploratory analysis, 1 January 2027.** All three pad runs have finished. The original, stock repeat and fused trials each include five requests where blue should cease to be the next click. We already know that 13 of these 15 trials had a blue click after the correction started and before cancellation. In each of the 13 the audio packet required for cancellation was due before the blue click. The most recent recorded model decision had a main audio block ending at or before the correction began. These observations motivated the following replay.

## Method

At the instant a click reaches the client, compute the latest complete hearing block available in principle. A 240 ms advance needs 90 ms of lookahead, and audio is released in 40 ms packets. Round the endpoint including lookahead up to a whole packet. Freeze the resulting block index at the proposal time. Measure how long until the corresponding signal is observed, or until a cancellation observed first. If the required block is already processed this wait is zero. Compare waiting for the latest block, allowing one complete block of lag, and limiting the wait to 50, 150 or 300 ms. A timeout counts as releasing the proposal. Missing later events count as censored and cannot support an avoided click. Use the same rule for every input.

The primary diagnostic is how many of the 13 superseded blue clicks would have seen a recorded cancellation while waiting. The cost is median and p95 additional wait on the first click in each of the 42 opening trials. Include next blue clicks that should still land as a check for unwanted cancellations. Distinguish the three workers and give the number of observable trials. This is a fixed-trace sensitivity analysis. The follow-up audio is triggered by earlier clicks. Changing an action would change subsequent inputs, acknowledgements, computation and model state. Count each proposal independently. Never infer task success under a different policy.

## Interpretation

An improvement in ordering is useful only if it avoids unwanted clicks without delaying routine actions too much. A broad delay penalty or frequent cancellation of correct actions would favor accelerating and isolating hearing, with the model deciding when to interrupt. No code change to Drive is part of this test.
