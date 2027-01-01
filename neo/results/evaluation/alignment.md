# Speech endings depend on where the sound lands in the block

**Neo missed 49.5% of endings close to a 240 ms block boundary and 22.9% farther away.** The same direction appeared on a separate set of streamed recordings played at different starting times. This makes the synthesized training labels and the learned end decision good places to investigate. The measurements do not establish how often this happens to a particular person on a real microphone.

## Same recordings at four positions

We placed 12 generated commands into a continuous audio stream at 500, 560, 620 and 680 ms. This moves the end of each recording through all four quarters of a block without changing any samples. We verified each recording by its digest and checked the detector timestamps against the sample count.

| Distance in time from the recording end to the next block boundary | Missed endings in 12 streamed recordings | Missed endings on ScreenSpot-Pro | Earliest available audio for a successful end, median |
| --- | ---: | ---: | ---: |
| 0 to <60 ms | 7/12 | 192/409 (46.94%) | 368 ms |
| 60 to <120 ms | 2/12 | 97/398 (24.37%) | 422 ms |
| 120 to <180 ms | 4/12 | 82/383 (21.41%) | 479 ms |
| 180 to <240 ms | 5/12 | 204/391 (52.17%) | 529 ms |

The two rightmost columns use the 1,581 offline ScreenSpot-Pro recordings. The first and last groups lie within about 60 ms of a boundary on either side. An end exactly at the boundary belongs to the first group. The middle two groups lie farther away.

In the streaming replay, Neo missed **12/24** placements near boundaries and **6/24** in the middle. Six recordings missed more often near boundaries. The remaining six tied. None did worse in the middle. These are repeated measurements on 12 clips. The comparison combines bins after observing the pattern in ScreenSpot-Pro, and the same model can vary between repeated runs.

## What the larger set reveals

The [initial analysis](../../../docs/research/2027-01-01-neo-speech-alignment.md) asked about the four intervals and the first vs last group. The difference between the two outer groups was −5.23 percentage points. The striking pattern is the improvement between them. The [follow-up](../../../docs/research/2027-01-01-neo-speech-replay-check.md) combined the two outer quarters and checked them against the middle half.

| Recording duration | Near boundary | Middle | Difference in missing ends |
| --- | ---: | ---: | ---: |
| Under 3 s | 313/556 | 147/545 | +29.32 points |
| 3 to <5 s | 78/222 | 31/208 | +20.23 points |
| At least 5 s | 5/22 | 1/28 | +19.16 points |
| All | 396/800 | 179/781 | +26.58 points |

The difference was positive in 25 of 26 applications. Omitting any single application put the combined difference between +25.71 and +27.79 points. Each of these recordings had one placement, so utterance content, duration and the final sound could also influence results. They use Moira at 175 words per minute, trimmed to roughly 20 ms after the final sample above the fixture threshold, and a packed audio pass.

The original model head on the separate hybrid worker missed only 2/256 overlapping recordings. The Glint head missed 68/127 in the outer groups and 33/129 in the middle. The corresponding INT4 worker counts were 72/127 and 30/129. The original model closed later on average. [Readout timing](precision.md#what-the-original-speech-layer-would-have-done) describes the coverage and speed tradeoff.

## Why faster kernels alone cannot deliver a 300 ms click

The [current label generator](../../neo_drive/fixtures.py) marks one end block after a command. An output needs the last sample in its chosen 240 ms stride plus 90 ms of lookahead. For each of the 1,006 commands that actually closed, we subtracted the end of the trimmed clip from that required time. The smallest delay was **317.375 ms** and the median **447.72 ms**, before rounding to 40 ms packets, computing the decision, decoding a click or sending it to the Mac. All 575 remaining commands lacked an end decision. This lower bound applies to these selected blocks. A model that predicted completion earlier could choose a different block.

Vary starting position in new training material and use a loss that rewards a usable end across a short interval. Hold out entire phrases, speakers and recording sessions. Test genuine pauses and user corrections alongside silence. Shifting every input by a fixed delay just moves different commands into the difficult positions. Replaying a second copy of every audio stream would also raise compute cost.

[Audit data](alignment.json) · [Lengths and selected ends](alignment.csv) · [Streaming replay](endpoints.json) · [Code](../../evals/hearing/alignment.py). Run `python -m evals.hearing.alignment` from the Neo directory. The checked-in sample counts and results are sufficient. To rebuild inputs with all fixtures present, append `--source artifacts/evaluation/$RUN_UUID/voice.jsonl`.
