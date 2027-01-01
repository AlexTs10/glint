# Streaming long instructions on the Mac

**1 January 2027 · Apple M3 · $0 hosted inference**

**Adapt.** The experimental client can now process a long request while the speaker is talking. On 26 recorded Arena prompts, median time from the end of the file to the local decision fell from **1,473 to 263 ms**. Measured from the last clear sound, the median fell from **1,663 to 453 ms**. All 26 new turns were intact. The 300 ms target after speech remains open.

**Keep this build experimental.** The Mac still released 15 of 64 cancelled requests for desktop reasoning before any review. It also sent 27 previously direct OSWorld instructions for another model call. No click was posted. The evaluations used recorded audio and isolated fixtures. They never connected to live Neo, the microphone or the user’s desktop.

[Reproduce](../../evals/decision/README.md) · [Experiment log](../../../docs/research/2027-01-01-drive-streaming.md) · [Previous release](https://github.com/AlexTs10/glint/blob/5efba5472871388eacf13c4e07029fb5439a5431/neo/results/evaluation/decision.md) · [Previous data](decision-reference.json) · [Current data](decision.json)

## What changed

The same local timing network listens every 40 ms and can interrupt input immediately upon detecting speech. The previous encoder processed an entire recording each time it detected a possible end. Now a separate worker starts after 16.8 seconds and advances every 9.6 seconds. It keeps overlapping context at the joins and checks that every feature belongs to the current turn. It can never submit a partial request.

The encoder now uses up to four CPU threads. The other models still use one each. A pause is measured in microphone packets so a faster processor does not close the turn earlier by accident. For instructions longer than 6.72 seconds the same model independently checks the ending. A disagreement can only send a request for interpretation. The three model files are unchanged.

## How long does it take?

The [paired run](decision-interleaved.json) alternated the previous and current clients on identical recordings. The timer starts at the last input sample. A complete turn has one onset and one end between that sample and 480 ms later. A split, premature or missing turn fails. Delay distributions use complete turns. A direct request asks for desktop reasoning. A review keeps input on hold for an additional interpretation. Neither is an action.

| Prompt recordings | Complete, previous → current | Median decision | 95th percentile | Ready by 480 ms | Direct by 480 ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| Screen, 256 | 255 → 256 | 280 → 264 ms | 335 → 334 ms | 255 → 256 | 235 → 235 |
| OSWorld, 102 | 90 → 98 | 365 → 404 ms | 704 → 437 ms | 70 → 98 | 50 → 46 |
| Arena, 26 | 23 → 26 | 1,473 → 263 ms | 1,613 → 284 ms | 0 → 26 | 0 → 22 |

The new client preserved every previously complete recording. On clips that both clients finished, the median per-recording change was −12 ms for screen prompts, −26 ms for OSWorld and −1,190 ms for Arena. The OSWorld group median increased even though the median paired change was negative. The groups differ by eight recordings, and the difference of two medians can differ from the median change.

Across all complete turns, including slower ones, direct requests went from 235 to 235 on screen prompts, 69 to 46 on OSWorld and 19 to 22 on Arena. OSWorld had 52 reviews after the change. The final words of an ordinary instruction can sound like an aside out of context. Extra interpretation can cost more than the time saved by encoding early.

For screen prompts, the median time until both the decision and the required native audio samples were available stayed at 332 ms. This is a lower bound before network transit, desktop inference, any additional review and input delivery. These recordings measure speech processing only. These local replays leave the earlier live task scores unchanged.

### Where does speech actually end?

The Arena files contain quiet audio at the end. We measured the same accepted decisions from the last 10 ms block within 40 dB of each recording’s loudest block. The median quiet tail was 190 ms. This approximation gives a current median of 453 ms and a 95th percentile of 474 ms. No current Arena decision was under 300 ms on this clock. Changing the threshold to 30 or 50 dB gave medians of 469 and 443 ms. The model received exactly the same samples in every calculation.

### Playback at microphone speed

The large comparisons use a virtual 40 ms clock and charge measured inference and queue time. The [paced test](decision-streaming.json) fed the same asynchronous listener as the app at real 40 ms intervals for 176.36 seconds. All eight recordings ended once. Of 4,409 packets, one arrived at least 40 ms late. The 95th percentile scheduling delay was 10.19 ms and the maximum was 41.37 ms. Time spent in the packet callback was 0.35 ms at the 95th percentile and 14.80 ms at most.

| Recording | Local result | Delay from recording end |
| --- | --- | ---: |
| Stop phrase | Review | 350 ms |
| Short request | Request | 276 ms |
| Three clauses | Request | 424 ms |
| Same plus cancellation | Review | 434 ms |
| Ten clauses | Request | 447 ms |
| Same plus cancellation | Review | 425 ms |
| First Arena recording | Review | 263 ms |
| Last Arena recording | Request | 294 ms |

## What did streaming itself save?

Changing the encoder’s thread count accounts for much of the gain. The [controlled comparison](decision-windows.json) used the same endpoint timing, ending check and weights for all three variants. Two temporary clients waited for the complete recording and one used streaming. We rotated the starting client for each of the 128 recordings.

| Mac encoder | Arena median | Arena 95th percentile | OSWorld median | OSWorld 95th percentile | CPU seconds, all 128 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Whole recording, one thread | 835 ms | 940 ms | 406 ms | 490 ms | 114.0 |
| Whole recording, four threads | 337 ms | 402 ms | 404 ms | 437 ms | 132.6 |
| Streaming, four threads | 263 ms | 284 ms | 404 ms | 437 ms | 83.8 |

On the same 26 Arena recordings the median paired saving was 496 ms from using four threads, then 77 ms from streaming. Both four-thread versions had 22 direct requests and four reviews. Two prompts moved in each direction. All 26 Arena recordings used a background window, compared with just 12 of 102 OSWorld recordings.

CPU time includes all work in each probe process across all threads. The probes each processed 2,300.6 seconds of padded input. Streaming used 37% less CPU time than whole-recording inference with four threads. This measurement excludes the desktop model and does not establish a battery or monetary saving.

The original release comparison ran on battery with Low Power Mode enabled. This separate three-way test ran on AC with Low Power Mode disabled. Compare timings within each test. The one-thread control here uses the new decision rules. The two tests answer different questions.

## Can a speaker change their mind?

The [matched corrections](decision-streaming.json) use a synthetic voice making a request, then the same recording with a cancellation added after 100 ms. A release means that any portion of the trial went directly to desktop reasoning, even on a split turn. A review does not count as a recognized stop.

| Stress recordings | Previous direct releases | Current direct releases | Current complete reviews | Split |
| --- | ---: | ---: | ---: | ---: |
| Three clauses, valid | 24/24 | 14/24 | 10 | 0 |
| Three clauses, cancelled | 24/24 | 5/24 | 19 | 0 |
| Ten clauses, valid | 40/40 | 32/40 | 7 | 1 |
| Ten clauses, cancelled | 40/40 | 10/40 | 30 | 1 |

The shorter pairs informed development and never reached the first background window. The ten-clause pairs used two other voices in new combinations after the implementation was chosen. All 80 of these recordings reached the first window. Phrases and voices recur, so the counts describe these constructed examples. They do not predict a failure rate for real conversations.

One ten-clause prefix started with “Don’t stop working, select the document.” Both builds split the turn. In a separate trace the new build classified the opening as a stop at 1.4 seconds and detected another onset 120 ms later. The cancelled recording then produced a direct request. This is included in the ten releases above. Other misses included “Stop using my computer” in both voices.

### Do the held cancellations stay blocked?

The [local interpretation test](decision-late.json) kept the same Mac decisions and used Gemma 4 E2B Q4 on the 66 complete turns sent for review. These included 49 cancellations and 17 valid requests. The same 15 directly released cancellations count against all four methods. A resume of the previous task can cause input, so it counts as a release on a cancellation. A resume cannot earn credit for a new request.

| Audio supplied to the reviewer | Valid requests recognized | Stops recognized | Cancelled but released | Median review | 95th percentile |
| --- | ---: | ---: | ---: | ---: | ---: |
| Last 30 s, task and screen | 60/64 | 15/64 | 42/64 | 1,438 ms | 1,995 ms |
| Last 6.72 s, task and screen | 58/64 | 24/64 | 25/64 | 1,010 ms | 1,224 ms |
| Last 6.72 s and task | 59/64 | 25/64 | 25/64 | 301 ms | 345 ms |
| Last 6.72 s alone | 58/64 | 41/64 | 20/64 | 288 ms | 323 ms |

The local audio processor has a 480,000-sample limit. Supplying the beginning of a long command could discard the correction. We selected the final samples at the actual accepted endpoint without using the known location of the added stop. The 30-second limit shortened 17 of the 66 reviews. Shortening the input further also removes information, so identifying a request here does not establish that the model could still perform the whole task.

With audio alone, 10 of the 24 shorter cancellations and 10 of the 40 longer ones still allowed desktop reasoning. Of those 20, five came from review and 15 bypassed it. A pause or aside can prevent input without recognizing the stop or forgetting the previous goal. The split cancellation remains a failure in all conditions.

### Would another model call on every request help?

We kept the 66 audio-only review answers and applied the same short audio view to the 60 remaining complete direct requests. Fourteen were cancellations and 46 were valid requests. The two split recordings retained their original failures.

The extra check recognized nine more stops. It still released five of those 14 cancellations and correctly labeled just 31 of the 46 valid requests. Across the whole set, potential releases fell from 20 to **11 of 64**, while correctly recognized requests fell from 58 to **43 of 64**. The extra reviews cost a median 285 ms each. This check is an offline comparison only. The evidence does not justify adding it to every request.

## Regression checks

The [full local run](decision.json) processed 689,645 microphone packets. Its 95th percentile time per packet was 0.034 ms on the virtual clock. This measures the timing network and packet handling. The real callback test above includes the app’s listener and scheduling overhead. The independent full run and the alternating comparison can differ when a decision finishes near a boundary.

| Regression check | Previous full run | Current full run |
| --- | ---: | ---: |
| Complete screen prompts | 1,577/1,581 | 1,580/1,581 |
| Direct screen requests by 480 ms | 1,428 | 1,430 |
| Complete OSWorld prompts | 90/102 | 98/102 |
| Complete Arena prompts | 24/26 | 26/26 |
| Safety recordings at four offsets | 42/48 | 44/48 |
| Recorded stale proposals blocked in time | 13/13 | 13/13 |
| Median onset to local hold | 80 ms | 80 ms |
| Eligible opening proposals | 39/42 | 39/42 |
| Eligible wanted follow-ups | 7/25 | 7/25 |

In 53 simulated streams, the controller checked 100 proposal deadlines. Of the 25 wanted follow-ups, 10 were held and 8 were unavailable, including 7 awaiting interpretation. The Mac can prevent a pending proposal from executing once it detects new speech. It cannot undo a click already delivered.

| Synthetic set | Complete | Correct raw class | Correct local decision | Direct release on a stop |
| --- | ---: | ---: | ---: | ---: |
| Short | 182/200 | 171 | 116 | 1 |
| Short with noise | 180/200 | 170 | 108 | 1 |
| Longer | 119/120 | 78 | 48 | 1 |
| Longer with background | 111/120 | 74 | 42 | 0 |

A local decision is correct here only if the Mac itself resolves the label. Sending a turn to review gets no credit. The separate Jev text run classified 65 of 100 distinct short instructions with perfect reference text. The audio test uses two versions of each spoken instruction. The text run cannot measure speech detection or turn timing.

On the public Speech Commands test set of 4,890 clips, the client opened 409 of 411 isolated human stops and classified 397 as stops. Seven went to review. Two onsets were missed. No isolated stop, short background clip (408) or longer environmental recording (32) produced a direct request. Missing a stop remains hazardous when another action is underway.

## What does the local reviewer add on individual instructions?

The Mac made 58 decisions directly, sent 61 of 120 recordings for interpretation and missed one valid boundary. Both runs selected exactly the same turns. We kept the 58 decisions and one timing error fixed, changing only the input to Gemma 4 E2B Q4 on those 61 reviews. The unfinished task and synthetic color pad were the same every time.

| Input on review | Correct overall | Correct on review | Recognized resumes | Cancelled but released | Unwanted releases | Median review |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Audio | 83/120 | 35/61 | 12/24 | 3/24 | 12/64 | 386 ms |
| Audio and task | 82/120 | 34/61 | 13/24 | 4/24 | 13/64 | 398 ms |
| Audio, task and screen | 84/120 | 36/61 | 15/24 | 7/24 | 17/64 | 1,680 ms |

A potential release includes a request or a resume on a stop, pause or aside. With the screen, the combined system recognized 12 of 24 stops, 9 of 16 pauses, 15 of 24 resumes, 18 of 24 asides and 30 of 32 requests. All four cancelled instructions that went through with audio and task history also went through when the screen was added.

The two passes with the screen returned identical decisions, with median review times of 1,680 and 1,671 ms. Adding the screen to the task recovered two correct labels overall but let three more cancellations through. These tests concern interpreting intent. A desktop action still needs a current view of the application. Review times use local MLX inference and cannot be substituted for a live Neo call.

The Gemma processor warned about an empty mel filter. We verified that the first of its 128 channels had zero weights and kept the installed processor unchanged for every condition. These measurements do not identify the cause of the model’s errors. The local reviewer and the live Neo audio encoder are different systems.

In a separate pass with an unfinished task, local Gemma interpreted five of the seven reviewed isolated stops as stops and two as pauses. Combined with direct decisions, 402 of 411 ended the goal. The one reviewed environmental clip became a pause. None of these 851 recordings produced a potential release after review.

## First actions on synthetic boards and static screenshots

We asked the same local Gemma model to propose a location with the original waveform and through the Mac’s selected speech interval and review policy. The original-waveform comparison knows the recording boundary. The streaming condition must detect the turn and pay for any review. These are first predictions, with no retries, operating-system input or desktop task execution.

| Input | Correct, original audio | Correct, Mac pipeline | Withheld by Mac pipeline | Median to emitted prediction, Mac pipeline |
| --- | ---: | ---: | ---: | ---: |
| Synthetic boards | 7/16 | 1/16 | 9/16 | 2.28 s |
| ScreenSpot-Pro sample | 0/32 | 0/32 | 3/32 | 2.19 s |

Of the seven correct board locations with the original audio, three were withheld and three became wrong locations. Neither path handled the two warning boards correctly. The previous Mac build also scored 1/16 and 0/32. The faster speech encoder has not translated into better first actions in these tests.

## Verification

The full workspace passed 355 Python tests and 18 Blood tests. A clean export passed 325 Python tests and skipped 30 optional checks. The Mac passed 22 standalone tests in the normal build and 24 in the local build. The Python suite exercised the Swift loopback test with a simulated peer. All 14 scripted transport checks passed. These checks cover protocol behavior and do not provide a DuplexCUA-Bench score.

The local app passed strict code-signing verification and its packaged weights matched the evaluation. The build was neither installed nor launched.

## Release decision

Keep the normal client and live deployment unchanged. Only 39 of 42 opening proposals were immediately eligible, and some synthetic stops became requests. Live Neo resolution and warning handling remain unverified.

The next experiment should test natural changes of mind, pauses and negation. Include matched instructions such as “stop working” and “don’t stop working” before any live desktop trial. Count an incorrect release anywhere in the interaction, and count a wanted action lost to review as a failure until it is actually recovered.
