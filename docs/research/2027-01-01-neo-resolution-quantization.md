# Can we get more accurate clicks at lower cost?

**Protocol recorded 1 January 2027, before the controlled comparisons.** The current Neo grounding run had reached 100 of 1,581 spoken inputs. Its initial sample had both missed turns and off-target clicks. The initial local model probes and all input dimensions were available. The final 256 IDs in the seeded order were reserved for this comparison before inspecting their predictions.

## Hypothesis

Increasing the long edge from 1,280 to 1,920 pixels may improve click accuracy on fine controls. Reducing the decoder experts to INT4 may reduce memory or generation time. The user values accurate, responsive continuous control and low active-hour cost on a Mac. There are no separate project goals or principles documents.

## Measurement

Use the same 256 examples on two isolated two-H100 workers with the same model revision, joint head, hearing encoder, temperature, maximum tokens, JPEG quality and task order. One worker uses the current hybrid experts and one uses the upstream INT4 option. Decline H200 upgrades for both. Alternate which resolution goes first by row. One shared packed hearing pass per recording supplies both displays within each job. Use the complete recording plus the same fixed margin for both. A separate written run uses the upstream GUI adapter. Only the image pixels and expert precision should vary within each pair of matched input conditions.

These are one-click component measurements. The known speech boundary is supplied to remove turn loss as a confounder. Measure predicted click location, timing and memory. Keep the end-to-end live probes separate. If the full runs leave insufficient compute headroom, preserve those evaluations and report the coverage achieved. Do not mix different hardware or fall back to fewer tasks without labeling the subset.

## Decision criteria

A gain of at least five absolute points with no more than 25% added median decode latency merits testing higher resolution in the desktop app. A decrease of at least 15% in median decode time with no more than a two-point accuracy loss merits further INT4 testing. Any action safety regression needs independent assessment. The sample can expose large effects. Paired uncertainty can exceed two points, so these checks cannot certify equivalence. A memory saving alone does not reduce a two-GPU bill.

The 256 examples overlap the public benchmark and must not be added to its denominator. They cannot be used for training or treated as an independent replication. This exploratory study can inform the next implementation. It does not change the app by itself.
