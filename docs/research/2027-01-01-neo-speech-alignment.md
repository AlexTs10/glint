# How often does a spoken command finish at different positions within a block?

We already know that Neo missed 575 ends on 1,581 recorded prompts. Six of 12 different recordings in a separate live replay changed status with leading silence. This secondary analysis tests how the missed ends vary with timing on the full collection. Each of the 1,581 prompts was run at only one position, so wording and duration can also differ across groups.

Use the synthesized PCM length, with its existing trim and padding. No new recognition or speech filtering. Each recording begins after two 240 ms strides. Define the offset as time from the recording end to the next stride boundary, using zero if it ends exactly on one. Bin the offset into four equal ranges of 60 ms. Check that the calculated reference boundary matches the original execution. Count missed and closed turns, correct first clicks and known-span recoveries. For closed turns use the actual final predicted block plus the original 90 ms lookahead to obtain a minimum delay to the required audio sample. This excludes computation, network and packet rounding.

Show all four bins, the difference between the first and last, and the range of that difference leaving each application out. Look separately at recordings shorter than three seconds, three to five seconds and at least five seconds. Check whether the same pattern appears in the 256 known-interval study by reading both the original and the current detector. Those recordings overlap the full set. This comparison checks consistency without supplying a new independent test set.

Use these results to inform which timing variations to include in a future experiment. No cutoff or branch in production will depend on these groups. No benchmark example enters training.
