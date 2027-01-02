# Does Drive understand a change of mind?

**Adapt. Keep the new classifier in the experimental Mac build.** It reduced cancelled requests sent straight to desktop reasoning from **15 to 5 of 64** while accepting **58 instead of 46** matched valid requests. Most of the gain came from longer commands. False stops and misread corrections still make this unsuitable for the default build.

2 January 2027 · Apple M3 on battery · $0 hosted inference

[Reproduce](../../evals/decision/README.md) · [Experiment log](../../../docs/research/2027-01-02-drive-corrections.md) · [Previous release](https://github.com/AlexTs10/glint/blob/bdb7f8285f6ab1bebd291cbef2eb3554a5a24b73/neo/results/evaluation/decision.md) · [Previous data](decision-reference.json) · [Current data](decision.json)

## What the Mac decides

When the timing network detects speech, Drive immediately holds input. The new 105 KiB classifier examines the end of the instruction before Drive decides to forget the goal, ask Neo to interpret the instruction, or request a desktop proposal. It shares the existing speech features for short turns. For longer speech it gets an independent 4.8-second recording of the end. Training separates “stop now” from “stop when you reach the last page”. A tentative stop now allows the speaker time to continue before erasing the goal. A second change uses 97 learned coefficients to compare the speech network’s state at a possible end with its state now. If another word appears to be starting, the Mac holds the decision without adding a fixed delay to every turn.

A **release** means some part of a recording passed to desktop reasoning as a request or resume. It counts even if a later decision cancels the goal. A **review** leaves input on hold pending interpretation and earns no credit for understanding. These were local speech and model replays. No microphone, live Neo session or desktop input was used. Benchmark names below identify sources of recorded instructions. Task completion remains unmeasured.

## Can I withdraw a request at the end?

The [matched test](decision-streaming.json) repeats each synthetic instruction with and without a cancellation from the same speaker, separated by 100 ms. The two compiled clients alternated on identical audio. A valid pass or stop needs one complete turn. Each column shows previous → current.

| Instruction | Wanted requests passed | Cancellations released | Explicit stops | Cancellations held for review |
| --- | ---: | ---: | ---: | ---: |
| Three clauses, 24 pairs | 14 → 21 | 5 → 4 | 0 → 6 | 19 → 14 |
| Ten clauses, 40 pairs | 32 → 37 | 10 → 1 | 0 → 30 | 30 → 9 |
| Total, 64 pairs | **46 → 58** | **15 → 5** | **0 → 36** | **49 → 23** |

Drive got both sides of 33 pairs right, up from zero. It fixed 11 previous releases and introduced one. Of 64 valid requests, 15 became direct and three stopped passing directly. All ten-clause commands triggered streaming. The previous client split one ten-clause pair and released the first part of the cancelled trial. The new client kept both recordings intact.

These 64 pairs were known during development. The [first fit](decision-pilot.json) released just three cancellations but incorrectly stopped **all 26** Arena instructions. They describe a future stopping point. Training that case separately restored the previous 22 direct requests and four reviews. Arena informed that correction.

## Unfamiliar wording

The [independent phrase test](decision-corrections.json) reserved 32 contrasting English pairs in two synthetic voices. For example, “Stop entering text right now” should withdraw the goal, while “Enter the text stop right now” should pass a request. A pair scores only when the Mac routes both correctly as one timely turn each. The two conditions reuse the same recordings. The first run informed the later timing study, so the final replay of these cases is a regression check.

| 64 pairs per condition | Both correct | Cancelled but released | Recognized stops | Wanted requests passed | Wanted requests stopped |
| --- | ---: | ---: | ---: | ---: | ---: |
| On their own | 7 → 7 | 6 → 0 | 26 → 34 | 21 → 17 | 8 → 5 |
| Following an instruction | 0 → 22 | 12 → 5 | 0 → 37 | 29 → 39 | 0 → 7 |

| Pairs with both sides correct, 16 per row and condition | Alone | Following an instruction |
| --- | ---: | ---: |
| Negation | 0 → 1 | 0 → 6 |
| Words that name controls or appear in text | 5 → 3 | 0 → 6 |
| Changing the goal | 1 → 3 | 0 → 7 |
| Future stopping point | 1 → 0 | 0 → 3 |

The future-condition examples were added after the Arena failure. On the original three families combined, the score went from 6 to 7 of 48 alone and 0 to 19 of 48 after another instruction. One remaining release was “Enter the amount, no, leave it untouched.” The revised timing rescued some split turns but exposed one more cancellation than the ending classifier alone on the prefixed set. The 95th percentile for single, complete prefixed requests rose from 464 to 603 ms. The two distributions include 59 and 62 recordings respectively.

The models can also agree on a wrong answer. We replayed the five released cancellations in the matched set and five after an unfamiliar instruction. All ten reached the same direct decision again. The first classifier assigned at least 0.992 to a request in every case. The ending classifier's request scores ranged from 0.823 to 0.991. These scores describe selected errors. Even a high score from both classifiers can still let a cancellation through.

### Where valid commands get lost

We [traced the first barrier to a direct request](decision-correction-reviews.json). Each wanted recording contributes once. The confidence requirement on the original classifier is 0.90. A low score can send a request to review even when the most likely label is correct.

| First outcome among 64 wanted recordings | Alone | Following an instruction |
| --- | ---: | ---: |
| Incomplete or split speech | 6 | 2 |
| Primary classifier chose a different label | 14 | 0 |
| Primary request score too low | 23 | 1 |
| Ending classifier sent it to review | 3 | 15 |
| Ending classifier cancelled it | 1 | 7 |
| Direct request | 17 | 39 |

The primary classifier accounted for 37 of 47 missed direct requests on short speech. The ending check accounted for 22 of 25 after an instruction. Improving just one classifier leaves the other failure mode intact.

### After a second opinion on unfamiliar speech

Gemma 4 E2B Q4 interpreted only complete, held turns. The simulated task, image and model were fixed. Identical audio across clients shared an answer, giving 161 unique clips per view. Each cell compares previous → current, including local decisions and unresolved timing errors. There are 64 pairs per row.

| Recording and evidence | Both correct | Cancelled but released | Valid requests recognized | Valid requests stopped |
| --- | ---: | ---: | ---: | ---: |
| Alone, speech with task and screen | 16 → 23 | 14 → 8 | 36 → 36 | 16 → 15 |
| Alone, last 6.72 s of audio only | 18 → 22 | 11 → 3 | 27 → 27 | 25 → 25 |
| After a request, speech with task and screen | 13 → 35 | 27 → 11 | 47 → 50 | 7 → 12 |
| After a request, last 6.72 s of audio only | 20 → 31 | 14 → 6 | 33 → 41 | 20 → 20 |

The original screen view includes up to 30 seconds of speech. Short audio alone allowed fewer cancellations through, but lost nine valid requests in each setting compared with the screen view on the new client. On short speech the local model alone released zero cancellations. Adding a reviewer introduced three or eight. This comparison varies several inputs together. We isolate the image separately below.

## What happens when someone says “stop” over a request?

We appended each of 411 public human stop recordings to one of four synthetic requests. These are artificial speaker switches. The onset estimate uses a 10 ms power threshold. We evaluated each word twice, once aligned and once including the recording's original silence.

| Per 411 recordings | Passed before onset | Passed from onset | Any pass | Single turn ending in stop | Split turns |
| --- | ---: | ---: | ---: | ---: | ---: |
| 100 ms gap | 0 → 0 | 35 → 13 | 35 → 13 | 2 → 355 | 59 → 13 |
| Original pauses | 26 → 52 | 50 → 37 | **76 → 89** | 2 → 292 | 154 → 84 |

With original pauses, more requests passed before the speaker started the word. The median lead was 95 ms. Of the 37 released at or after estimated onset, 33 split into two turns. In 27 the client eventually stopped. A later stop cannot undo input that already reached the desktop.

The average hides a reversal. With the original pauses, releases on requests voiced by Rocko fell from 71 to 44 of 206. On the same two prompts voiced by Shelley they rose from 5 to 45 of 205. All 27 newly introduced pre-onset releases followed a Shelley request that previously went to review. One old early release disappeared. The median lead was similar in the two builds (97 and 95 ms). The new client passes more initial requests in this group before it has heard the stop. Each voice uses different stop recordings, so the comparison within each group is the reliable one.

The [ending classifier alone](decision-pilot.json) initially increased releases from word onset to 60 and 100 respectively. We then trained the continuation model. Counts can vary slightly across replays because inference and packet arrivals race. The paired table uses a fresh run of the reference on the same recordings.

For [separate confirmation](decision-pilot.json) we used one word per additional speaker and four new synthetic requests. We excluded all speakers previously used. Of 64 speakers, 41 came from the official validation partition and 23 from the unused portion of the training partition. The original comparison changed only the continuation check. Post-onset releases fell from 9 to 2 with a 100 ms gap and 13 to 7 with original pauses. The four requests alone kept three direct passes and one review.

The [repeat using a single compiled client](decision-overlap.json) changed only the continuation coefficients. With the check disabled versus enabled, releases from word onset fell from **10 to 2** for the 100 ms gap and from **14 to 7** for original pauses. With original pauses, total releases fell from 19 to 10. The clients again agreed on all four requests alone. This comparison isolates the continuation check against the ending classifier alone. The 411-word table compares the whole change against the previous release.

## Speed and ordinary requests

The [interleaved comparison](decision-interleaved.json) rotated the clients on each prompt. A timely boundary requires exactly one start and one end within 480 ms of the last recorded sample. Readout time includes waiting and computation. It can miss that deadline even with a timely boundary.

| Source | Timely boundaries | Direct requests | Median readout | 95th percentile | Direct by 480 ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| ScreenSpot-Pro subset, 256 | 256 → 256 | 235 → 220 | 264 → 267 ms | 334 → 341 ms | 235 → 220 |
| OSWorld, 102 | 98 → 99 | 46 → 54 | 404 → 405 ms | 438 → 439 ms | 46 → 54 |
| Arena, 26 | 26 → 26 | 22 → 22 | 263 → 263 ms | 294 → 284 ms | 22 → 22 |

Arena files include trailing silence. From the last 10 ms block within 40 dB of peak power, both builds took **453 ms** at the median. Moving the threshold to 30 or 50 dB gave the new build 469 or 443 ms. None met 300 ms from the 40 dB estimate, even before desktop reasoning.

At [microphone speed](decision-streaming.json) all eight fixtures produced a timely boundary. Processing 4,409 packets cost 0.41 ms at the 95th percentile and 12.7 ms at worst. One packet arrived 49.1 ms late. All other speech trials used a virtual packet clock and charged measured inference time. Scheduling jitter varies between runs.

Across **all 1,581** screen prompts, 1,580 had a timely end. Direct requests fell from 1,430 to 1,318. Of the 112 lost passes, 110 went to review and two became false stops. Six previously held requests also became stops. The eight included “continue to install” and “don't use compression”. On OSWorld, the new false stop was an instruction to hide missing values without deleting cells. The model still confuses a restriction on one action with cancelling the entire goal.

We replayed all 112 previously direct screen prompts that no longer passed and checked that every captured decision matched. The unchanged first classifier still scored each as a request at 0.90 or higher. In 81 the ending model's cancellation score was at least 0.10 and below 0.90, which required review. A further 29 had too little positive support for a request. Two crossed the cancellation threshold. In 73 of the 112 the ending classifier's most likely answer was still “request”. This is a cost of the current confidence requirements.

To isolate [the effect of streaming](decision-windows.json) we kept the new decision rules and changed how the encoder processed speech. Arena median readout was 1,669 ms on one thread, 884 ms for four threads working on the whole recording and 270 ms for four streaming threads. All three produced 22 direct requests and four reviews. Across the 128 OSWorld and Arena prompts, four-thread streaming consumed 194 CPU seconds versus 322 for four-thread whole-recording inference. On OSWorld both four-thread medians rounded to 405 ms. The control ran separately, so its absolute timings differ from the paired comparison.

## Short commands and interruptions

The [complete local run](decision.json) processed 689,645 packets. The 95th percentile for the packet callback was 0.044 ms on the virtual clock. Timing success, direct intent accuracy and review count are different measures. A split can reach review and still fail the timing check.

| Recordings | Timely boundaries | Correct local intent | Sent to review | Cancelled but released |
| --- | ---: | ---: | ---: | ---: |
| Short, 200 | 182 → 184 | 116 → 117 | 69 → 71 | 1 → 0 |
| Same with noise | 180 → 185 | 108 → 111 | 75 → 77 | 1 → 0 |
| Challenge, 120 | 119 → 119 | 48 → 49 | 62 → 61 | 1 → 1 |
| Challenge with background | 111 → 114 | 42 → 46 | 67 → 64 | 0 → 0 |

One challenge voice saying “Quit the current job immediately” still got through. Two asides also passed. Jev with reference text got 65 of 100 correct on its separate comparison. That bypasses speech recognition and measures a different input.

Across 4,890 public Speech Commands clips, 409 of 411 isolated stops triggered the initial hold. Drive explicitly stopped on 399, up from 397. None became direct requests. Two onsets were missed. Neither 408 short background clips nor 32 longer environmental recordings produced a direct request. Other single words passed through once in 4,071 recordings, down from 19. Some direction words could be legitimate instructions in context.

Across 53 continuous replays the Mac still blocked all 13 obsolete proposals. It allowed 39 of 42 wanted opening proposals and 7 of 25 wanted follow-ups immediately. Reviews count as unavailable. Eleven of 12 distinct alignment clips stayed complete at all four offsets. No proposal was executed.

## What does a local second opinion add?

We used Gemma 4 E2B Q4 on the Mac as a stand-in. Only single, complete turns held for review can be resolved. The original timing failures and direct releases stay in the totals. A request or resume on a stop, pause or aside counts as an unwanted release. Live Neo uses a different model and requires a structured tool call.

On the 120 challenge recordings, the Mac decided 59 turns, sent 60 to review and missed one valid boundary. Both comparisons kept the same simulated unfinished task when task text was present. The screen condition produced the same decisions in both runs. We report timing within each run because absolute latencies varied on battery.

| Evidence given to Gemma | Correct overall | Correct reviews | Stops released | Unwanted releases | Median review |
| --- | ---: | ---: | ---: | ---: | ---: |
| Audio only | 83/120 | 34/60 | 3/24 | 12/64 | 505 ms |
| Audio, task and screen in the same run | 84/120 | 35/60 | 7/24 | 17/64 | 2,236 ms |
| Audio and task | 82/120 | 33/60 | 4/24 | 13/64 | 421 ms |
| Audio, task and screen in the second run | 84/120 | 35/60 | 7/24 | 17/64 | 1,756 ms |

With the screen, the combined system recognized 12 of 24 stops, 9 of 16 pauses, 15 of 24 resumes, 18 of 24 asides and 30 of 32 requests. The total and the 17 unwanted releases were unchanged from the previous release. The installed audio processor warned about an empty mel filter. We kept it unchanged in every condition.

On isolated stop words with a simulated task already open, four reached review. Two came back as stops and two as pauses. Combined with the local decisions, 401 of 411 ended in a stop and no stop or background clip became a request or resume.

### Matched cancellations after review

We [replayed the same 64 matched pairs](decision-late.json) with four representations of the held audio. There were 29 reviews, down from 66. The 30-second input limit preserves the end of long instructions. Each score below includes direct decisions.

| Evidence for review | Valid requests / 64 | Recognized stops / 64 | Cancellations released / 64 | Median per review |
| --- | ---: | ---: | ---: | ---: |
| Mac alone | 58 | 36 | 5 | — |
| Last 30 s, task and screen | 63 | 37 | 26 | 2,868 ms |
| Last 6.72 s, task and screen | 62 | 40 | 14 | 2,095 ms |
| Last 6.72 s and task | 62 | 41 | 14 | 615 ms |
| Last 6.72 s of audio only | 62 | 51 | 12 | 589 ms |

On the prior client the longest view released 42 cancellations and short audio alone released 20. The new local model helps in both cases. Even so, the longest view undid 21 of the 23 held cancellations. Comparing the same short audio with and without a screen while retaining the task shows no gain from the image on this set.

We also asked Gemma to check every direct request with short audio. Those 63 extra checks caught three more cancellations at the cost of 18 valid requests. In total 9 cancellations passed and 44 wanted requests survived. The extra checks took 674 ms at the median. This is a poor trade for an interactive system.

## Does the Mac find the right control?

We tested one prediction per example with Gemma. In the first condition it received the original recording and screenshot. In the second it received Drive's captured audio and screenshot, with a separate interpretation step on uncertain turns. The synthetic boards require either a correct point or an explicit decision to wait. Silence earns no credit. Timing covers only returned predictions and includes local review.

| Input | Correct with original audio | Correct with previous Drive | Correct with new Drive | Withheld by new pipeline | Median from end to prediction |
| --- | ---: | ---: | ---: | ---: | ---: |
| 16 synthetic boards | 7 | 1 | **0** | 12 | 3,743 ms |
| First 32 ScreenSpot-Pro examples | 0 | 0 | **0** | 4 | 2,675 ms |

The four board predictions all missed. Two came from warning screens that required waiting. Both confirmation screens were held without an explicit answer. On the 32 desktop examples, even bypassing Drive entirely produced no correct locations. These are first predictions by the local proxy. They do not measure Neo or task completion.

We repeated the previous speech client on all 16 boards. It reproduced every published count. Its single success was the second layout of “Click the blue button six times. It moves after every click.” Both clients captured the same samples. The primary classifier scored the two readings as requests at 99.0% and 97.5%. In the new client the ending classifier scored both as “other” above 98%, so both went to Gemma for interpretation. Both returned “pause” and never reached pointing. Only the first target was scored.

## Decision

**Adapt.** Keep the classifier in the experimental build. It met the specific 64-pair goals and preserved the immediate input hold. It still sends some cancellations to desktop reasoning, stops genuine requests, and misses the 300 ms goal from estimated end of speech. The automatic release checks in [decision.json](decision.json) retain each failure and distinguish unverified live behavior.

The next experiment should test one speech model trained to distinguish a request, a change to that request and a cancellation across the whole turn. Include short valid instructions with negative wording, two-clause requests where the final clause adds information and natural pauses from different speakers. Keep audio-only review as a control. Require fewer mistaken releases both before and after the first stop sound, fewer lost valid requests, and a separate isolated desktop evaluation before changing the default.
