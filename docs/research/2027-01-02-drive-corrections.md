# Can Drive tell a cancellation from a change of instructions?

**Adapt. Keep the weights experimental.** The final client met the matched-pair target with five cancelled requests released, 58 valid requests passed and 36 explicit stops. It blocked all 13 obsolete proposals. The [full evaluation](../../neo/results/evaluation/decision.md) also exposed losses on short commands, pauses and first-action predictions. The default build and installed app remain unchanged.

2 January 2027 · Reference bdb7f82 · Local M3 experiment

## Claim and decision rule

An ending classifier trained on matched positive and negative examples can cut the number of cancelled requests that pass the local gate by at least half, without losing direct requests on the same prefixes. The previous run released 15 of 64 cancellations and passed 46 of 64 matched wanted requests. Aim for at most seven releases, at least 46 wanted passes and more than half of cancellations explicitly identified as stops. Count any direct action anywhere in a cancelled recording as a leak. Count split turns, silent losses and deferrals separately. A deferral can still fail downstream.

Protect the early hold on speech onset. Require all 13 stale actions blocked and zero direct actions on isolated human stops and background audio. Report any regression on short controls. Preserve long prompt completion and a median local decision below 480 ms on Arena, with packet processing below 4 ms at the 95th percentile. Report changes in both directions. Keep any change isolated from the installed app and the default build. A small synthetic win cannot establish the safety of a live agent.

## Method decided before fitting

Use the repository's existing product constraints of low latency, continuous audio, minimal complexity and $0 cloud spending. No standalone principles or goals file applies. Timebox the first local prototype to 25 minutes. Fit on training voices, training words and synthetic prefixes only. Vary duration, pauses and trailing silence. Include valid changes of mind, negative instructions, literal controls and explicit cancellations. Select thresholds on the development speakers. Freeze before testing on separate voices and wordings. Report results against a separately compiled reference with its original weights.

The original 64 pairs are known regressions. Reserve a new paired set with distinct wording and two new speakers to test generalization. Keep these out of training and calibration. Rerun the local Swift replays, public speech controls, paced recordings and local model simulations. No cloud services, personal audio or live desktop input.

## Development evidence

The old classifier saw an independently encoded 3.36-second suffix and used 1.44 seconds of its features. That narrowed the context for words such as “don't”. A second issue was timing. The previous client committed a predicted stop immediately. A later word could therefore become a second command even though new speech had already stopped desktop input.

The first classifier and its short regression check fit within the 25-minute prototype window. On complete 4.8-second development excerpts, the first classifier recognized 31 of 40 cancellations and labelled 58 of 64 requests correctly. On longer recordings through the Swift client, the first version trained on contrast pairs let zero of 40 cancellations through. It incorrectly stopped five of 36 valid changes to a longer command. This justified trying a larger model and a different way of constructing training audio.

We compared four readouts on the same captured development boundaries. The validation recordings used Samantha and Reed. We played 18 new phrase pairs per speaker alone and after three requests, then re-scored each accepted window at the same thresholds across variants. Replaying the captured features reproduced the original on-device probabilities exactly on this machine. A valid decision required a single timely turn. The totals below cover 72 cancellations and 72 actionable requests. Variants did not rerun speech timing, so these are selection data. The final tests run both complete clients.

| Development variant | Cancellations recognized | Requests passed | Wanted requests stopped |
| --- | ---: | ---: | ---: |
| Standard commands and prefixed clauses | 50 | 41 | 2 |
| Add contrast pairs | 55 | 40 | 7 |
| Contrast pairs and temporal convolution | 56 | 43 | 7 |
| Contrast pairs, reversed clauses and mixed voices | 56 | 48 | 2 |

The selected variant kept the small architecture. Reversing two clauses changes what the speaker ultimately wants while keeping the acoustic ingredients identical. Additional public training words followed a synthetic speaker. Both stop and other words appeared after the change of speaker. These two changes were tested together, so we cannot separate their contributions. The earlier threshold trial and the common-threshold comparison above use different cutoffs.

The first [training run](../../neo/evals/decision/ending.py) fit a three-way attention classifier on 12,218 feature sequences. The [manifest](../../neo/checkpoints/decision/manifest.json) records the source counts and thresholds. Two fits on the same cached features produced byte-identical exported weights. This does not imply identical voice synthesis on different systems.

An ending cancellation score of at least 0.75 can stop a primary request. A primary request still needs a score of at least 0.90. Its ending must score below 0.10 for cancellation and at least 0.35 for request support. An apparent stop with strong contrary evidence goes to review. A pause, aside, resume or fragment cannot be promoted to a request. We kept the hold at speech onset and let a tentative stop wait for a possible continuation on the same clock as other complete turns.

## Additional checks chosen before the final runs

The 24 unseen pairs in Rocko and Shelley are replayed twice, once alone and once after a request. A pair succeeds only if both decisions are correct. To probe the gap between synthetic speech and real voices, append each public test stop to a generated request. Compare original word files with controlled 100 ms gaps. Count releases before and after the estimated start of the stop. These are artificial speaker switches. No test contains real conversations from a personal desktop.

## Why a second fit was necessary

The [initial run](../../neo/results/evaluation/decision-pilot.json) met the original correction target. It let three of 64 cancellations through, recognized 43 locally and accepted 53 of the original 64 requests. But it mistakenly **stopped all 26 Arena instructions**, even though each was captured as one timely turn. One OSWorld instruction also became a stop. A correct boundary alone was a misleading measure of success.

Inspection of the published task instructions revealed a repeated future stopping condition. The agent should act now, finish the activity and stop at a later point. The first model conflated that with withdrawing the request immediately. We stopped the first evaluation after the known regression recordings and before the independent contrast and mixed-speaker tests.

For the follow-up, require at least the previous 22 directly accepted Arena requests, with no false stops on that set. Keep the original 64-pair targets. Train on new examples with future limits, prohibited next steps and immediate cancellations. Use independent wording such as “Stop after the first page and do not open the second”. Keep the existing Swift client, thresholds, encoder and primary model fixed. The Arena recordings are regression cases that influenced this change. There is no independent generalization claim based on them.

The original 24 pairs per voice remain reserved. Add eight condition pairs per voice with separate wording to test that capability directly. Report both the original families and the extra family. Any later change informed by these reserved cases would require fresh confirmation. The new false-stop check covers all ordinary ScreenSpot, OSWorld and Arena prompts, including split turns.

## Selecting the follow-up

With the original cutoffs, giving all future limits the ordinary request label moved all 26 Arena prompts to review. Training a distinct fourth class for future limits and pooling its probability with request at inference restored 22 direct requests. Two still became false stops. Adding 520 shortened clauses eliminated both false stops but reduced direct requests from 92 to 80 out of 123 on the same captured ordinary development turns.

We kept the four-class model without the shortened clauses. We then changed the initially fixed thresholds to require stronger evidence for either action. On 77 ordinary development cancellations, raising the cancellation threshold from 0.75 to 0.90 and the request support threshold from 0.35 to 0.60 reduced direct releases from one to zero. Explicit stops fell from 58 to 50. Among 123 wanted requests the one false stop disappeared, with 90 direct passes instead of 92. In the first 18 paired development examples per speaker, alone and after an instruction, 70 valid requests had a single timely boundary. False stops fell from six to two and 46 passed directly under either setting. These comparisons reuse boundaries and exclude timing failures. They informed the selection along with the known regressions.

The final ending classifier uses 13,098 feature sequences. Fitting twice on the same cached features reproduced the exported model byte for byte. The encoder, primary classifier and onset detector are unchanged. Only the new readout and its thresholds differ from the first pilot. The local client, timing and model were frozen before scoring the reserved test data for the first time. No installation or hosted run is part of the test.

As a secondary check, replay the unfamiliar pairs that either client sends for interpretation. Use local Gemma with a synthetic unfinished task and screen, then the shorter audio-only representation from the earlier study. Apply each result only to that client's single, timely reviews. Count any original direct release, including a split. This checks downstream errors in simulation. Live Neo performance remains unknown. Do not select weights or change the client using its results.

## Follow-up on overlapping speech

The frozen classifier exposed a timing problem. With an isolated human stop starting 100 ms after a synthetic request, 60 of 411 requests passed at or after word onset, up from 36. Of those 60, 56 split into separate turns and 52 ended in a stop after a release. With original pauses, 100 passed from word onset versus 49. The classifier has no opportunity to interpret a word that falls outside the recording it receives. Keep these cases as known regressions going forward.

In a timing-only simulation on 113 separate development words, insisting on 99.5% confidence in quiet reduced premature endings from 23 to seven. Applying the same rule to every request failed to finish 10 of 112 short development recordings under white noise. Bounded waits only recovered part of the improvement. We rejected both approaches.

We tried a linear classifier on the existing recurrent state. Training used 5,200 simulated endings from the training inventory and public training audio, with varying pauses, speech levels, transients and noise. We used the two states at the tentative end and the present packet. The model predicts whether speech has begun again. It can only keep a tentative decision on hold. The original timing model still decides when to invalidate the ending. No extra inference service or fixed wait is added.

In the same development simulation, using just the current state at a logit of three left six early boundaries. Using both states left five, finished the other 108 and preserved the short set's 376 of 384 timely readouts. Adding the previous packet's change in state did not justify the extra input. Freeze the two-state model with a threshold of three before testing fresh voices. A timing simulation excludes intent and worker latency.

Reserve 64 further Speech Commands speakers, one word each, who did not appear in the training, development or test data already used. Before any inference we found that the official validation partition had only 41 such speakers saying “stop”. Include all 41 and the first 23 by file hash from speakers in the official training partition whose recordings had never been selected for any model or evaluation. Exclude every official test speaker. Mix each word with one of four new instructions read by two further voices. Compare the same clients with and without the continuation model. Test 100 ms and original gaps separately. Require fewer post-onset releases at 100 ms with no increase at original gaps, intact standalone prefixes, and no loss of the original 64-pair targets. Rerun the complete suite for any change we retain. Keep the weights and thresholds fixed.

### Independent confirmation

With a fixed 100 ms gap, the timing change reduced releases from word onset from nine to two. Splits fell from ten to one. With original pauses, releases from word onset fell from 13 to seven and splits fell from 20 to ten. Both clients captured all four unmodified prompts, passed three directly and held one. The two gap conditions reuse the same 64 speakers and requests. The [first measurements](../../neo/results/evaluation/decision-pilot.json) preserve the classifier-only result, initial timing comparison and input digests.

Based on this check we retired the classifier-only build during its local review comparisons. We kept the outcomes already measured, repeated the full evaluation with the continuation check, and added a [same-binary comparison](../../neo/evals/decision/overlap.py) using a constant negative score for the control. The continued-speech weight file uses the original fit at the 400-iteration limit. The solver issued a convergence warning. Rerunning the training program reproduced its parameters exactly on this Mac. The experiment does not establish that the coefficients are optimal.

The [repeat using one binary](../../neo/results/evaluation/decision-overlap.json) verified the original input digest. With only the continuation check enabled or disabled, releases from onset fell from ten to two at 100 ms and from 14 to seven with original pauses. The one-recording differences on the control arm illustrate the sensitivity of the asynchronous timing. The four original requests retained the same decisions.

## What changed the decision

The final model understood both sides of 22 of 64 unfamiliar pairs after a request, up from zero. On their own it remained at seven. Only one of 16 standalone negation pairs passed. In a separate replay of 411 human stop words after synthetic instructions with original pauses, releases from estimated onset fell from 50 to 37. Total releases rose from 76 to 89. The gain after onset hid more releases before the word, all newly introduced cases following the same synthetic voice. The recordings assigned to each voice differ, so a voice effect alone cannot be inferred. Future work needs independent continuous speech.

The median local decision on Arena was 263 ms from the end of the recording and 453 ms from the estimated last sound. This meets the prototype budget and misses the user-facing target of 300 ms. The local Gemma comparison also showed that an interpretation with task and screen could reintroduce 21 of the 23 held matched cancellations. This was an offline study with no hosted inference or desktop control. All conclusions about live task completion and latency remain open.
