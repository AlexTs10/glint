# How much could selective reasoning save?

**Exploratory study, 1 January 2027.** The released [Neo results](https://huggingface.co/Skywalker0410/Skydive-Neo-evallog/blob/main/RESULTS.md) and our earlier audit already showed 43.15% mean reward on the dedicated 64-task, 100-step OSS run and 54.00% for the same IDs in the 361-task OSS run with more thinking. First server calls were about 546 and 1,862 ms at the median. We have not inspected the per-task paired reward differences or the implied cost of assigning different budgets by task.

## Question

Is long reasoning always better? On which fraction of the common tasks did it actually score more, less or the same? How much server time would an ideal selector consume? How similar are the results of the two lower-budget runs on the same IDs? Does a perfect selector over our own first-click predictions reach the requested 60% grounding target?

## Measurement

Verify the public file checksums and require one row per task per run. Match the 64 IDs to both 100-step runs and the 50-step run. Use the authors' selected attempts, retain fractional rewards and sum post-speech or per-step time for all their numbered calls. Keep calls, attempts and full-session wall time distinct. Report the average score, total selected server seconds, matched wins and losses and sensitivity to omitting any one application domain.

For each matched pair, compute the best recorded reward using the cheaper observed time to break ties. Also consider the strategy of using the faster configuration by default and choosing the high-effort one only on cases where it recorded a strictly higher score. These use the answer key. Neither can be deployed or used as evidence that a learned router will realize those gains. A selection made before the first call costs only one recorded run. Trying both costs the sum. The two configurations differ in more than effort. Time on their infrastructure cannot determine our GPU bill.

The ScreenSpot analysis already established the hit counts across three full passes and eight matched variants. Include the observed overlap as a separate descriptive bound. A perfect selector can only choose among recorded proposals. It cannot propose a fresh target. Keep the 256-example subset and supplied speech endpoints visible.
