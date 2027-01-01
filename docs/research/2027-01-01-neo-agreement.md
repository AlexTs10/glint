# Can a second view catch wrong clicks?

This is a secondary analysis of the 256 already scored [paired examples](../../neo/results/evaluation/precision.md). Overall hits and changes with resolution and precision are known. Point-by-point agreement has not been analyzed. The purpose is to decide whether another full-frame decoding pass deserves a live trial. No model is trained and no actions are sent.

[Region Consistency](https://arxiv.org/abs/2508.05615) studies spatial agreement across samples. [GroundCascade](https://arxiv.org/abs/2611.13177) uses multiple models, image scales and local crops. [Trust, Override, or Refine?](https://arxiv.org/abs/2612.48395) separates selecting new candidates from replacing a proposed point. Our saved predictions support a narrower check using the same model at two full-frame resolutions.

## Paired check

Use the known speech interval for both views. Analyze the existing hybrid and INT4 workers separately. For each task, take the 1,920-pixel proposal as the candidate and check it against the 1,280-pixel proposal. Agreement requires two valid click points within ten units on each axis in the model's normalized 0–1,000 coordinates. This is 1% of width and height. Show exact equality and distances of five and twenty as sensitivity checks. No threshold will be selected by observed performance.

Count agreements, correct clicks among agreements, wrong clicks among agreements, abstentions, correct large-view clicks lost and correct clicks per original request. Keep non-clicks as abstentions. Report how many small-view misses a large view corrects, how many correct clicks it loses and how often the two picks both miss. Cross-check totals against the published scores.

Sum both decoder times regardless of agreement. Compare total decoder time per correct click against each single view, leaving image transfer, speech and recovery outside the clock. As a sensitivity calculation, divide extra decoder seconds by wrong clicks prevented relative to the large view. This is the break-even cost of a wrong click under the optimistic assumption that abstaining and losing a correct click are free. It cannot establish an end-to-end speedup. Report any retained mistakes even when conditional accuracy improves. A test-time verifier needs new held-out evaluation before use.
