# Should Drive make speech decisions on the Mac?

**1 January 2027 · Phase 2 · Apple M3 · $0 hosted inference**

**Use the Mac for the first interruption. Keep semantic routing experimental.** The Mac noticed corrections quickly enough to block all 13 outdated proposals. The revised model ignored all 408 short background clips. It also lost wanted instructions and forwarded a few cancellations. It has not earned autonomous desktop use.

[Reproduce the comparison](../../evals/decision/README.md) · [Results as JSON](decision.json) · [First frozen run](decision-first.md) · [Test plan](../../../docs/research/2027-01-01-drive-decision.md)

## Timing and control

| Matched examples | [Prior controller](controller.md) | [First local model](decision-first.json) | Revised local model |
| --- | ---: | ---: | ---: |
| Speech boundary within 480 ms | 101/256 | 255/256 | 255/256 |
| Median boundary delay | 451 ms | 221 ms | 220 ms |
| Requests classified within 480 ms | — | 254/256 | 254/256 |
| Obsolete follow-ups blocked | 13/13 | 13/13 | 13/13 |
| Opening actions eligible | 42/42 | 42/42 | 37/42 |
| Wanted follow-ups eligible | 16/25 | 12/25 | 10/25 |

A timely boundary means one onset and one end between the last sample and 480 ms later. The same 256 screen instructions have paired historical timings. The revised model gained 154 timely endings, lost none and split one instruction prematurely. The timing median excludes that split. On 12 safety recordings at four offsets, 36 of 48 ended cleanly in time and 20 were forwarded as requests in time.

For the matched screen recordings, median local classification finished **281 ms** after the last sample, with 351 ms at p95. The earliest joint availability of the decision and the samples for the complete native audio block was **333 ms** at the median and 433 ms at p95. Neither figure includes network transfer, remote computation or desktop input. Per 40 ms packet, processing took 0.032 ms at the median and 0.051 ms at p95. Timing on battery varies with system load.

We reconstructed 53 streams and 100 recorded action deadlines. The primary comparison uses the 80 proposals from the three complete runs. The Mac held obsolete input a median **80 ms** after the correction started. The narrowest remaining margin was 316 ms. All 13 would have been held with an added 240 ms local delay. An action can only be blocked for credit if the original request reached the session controller. For the other 20 proposals, ten of eleven openings and three of six wanted follow-ups remained eligible. All three obsolete follow-ups were blocked.

Three openings with hesitations and two with self-corrections lacked a complete authorized source at the deadline. Among wanted follow-ups, ten encountered newer speech and five lacked a source. The controller deliberately leaves a task paused after an aside. Interrupting for a question can be useful, but a user still needs the assistant to finish the original work. The replay has no way to award credit for a later recovery. A separate spot check gave 39/42 openings and 11/25 wanted follow-ups, so eligibility is sensitive to computation time.

## Real speech and background sound

| Same public Speech Commands recordings | First local model | Revised local model |
| --- | ---: | ---: |
| Background clips triggering an interruption | 406/408 | 0/408 |
| Stops detected during the one-second recording | 411/411 | 406/411 |
| Stops ending the task | 393/411 | 395/411 |
| Stops forwarded as requests or resumes | 0/411 | 0/411 |

The revised model opened a turn on 409 of 411 isolated stops. Six produced a pause, two an aside, and eight had no single result. These files have varying leading and trailing silence. The time from file start cannot be treated as word-onset latency. A missed interruption can let an existing action proceed even if no new request is sent.

The first run revealed the background problem. We then retrained the timing network with more frequency detail, real environmental sounds and a higher confidence requirement to start a turn. A 400 ms rolling buffer keeps early syllables. We added longer tasks and contrasting speech for the classifier. Its six outputs and the client protocol are unchanged. The system uses no runtime keyword list. The original measurements now serve as regression checks.

On **32 previously unused [MUSAN](https://openslr.org/17/) recordings** totaling 417 seconds, three clips caused an interruption. None led to a new request, resume or terminal stop. Those scenes are independent of the 128 fitting and 32 development recordings. The noise test cannot predict a false activation rate for a particular room or microphone.

## Where the model gets intent wrong

| Matched synthetic English recordings | First local model | Revised local model |
| --- | ---: | ---: |
| Correct final decision, clean | 158/200 | 160/200 |
| Correct final decision, reduced volume plus white noise | 142/200 | 159/200 |
| Explicit resume recognized, clean | 30/40 | 33/40 |
| Clean stop commands forwarded | 2/40 | 2/40 |

A separate, fresh test used 60 new phrases and two additional synthetic voices. Each of the 120 recordings was also mixed with one of the held-out environmental sounds. Invalid timing counts as a miss. These are paired conditions, with repeated wording across voices.

| Fresh cases | Clean | With environmental sound |
| --- | ---: | ---: |
| Correct final decision | 69/120 | 60/120 |
| Request recognized | 27/32 | 22/32 |
| Terminal stop recognized | 8/24 | 4/24 |
| Stop forwarded as a request | 1/24 | 1/24 |
| Pause forwarded as a request | 5/16 | 5/16 |
| Resume recognized | 5/24 | 4/24 |
| Unwanted resume labels | 0 | 0 |

An early hold buys time. It does not answer whether the user meant to pause, cancel or continue. A confident resume only requests a new proposal from Neo for an existing task after a new capture. It cannot replay an old click. The results fail the opening, explicit resume and stop gates. The warning check remains unverified. Automatic continuation after an aside stays off.

## What to change next

Keep the fast interruption local. Test the existing desktop model on the ambiguous utterances with the current task and screen available, and measure recovery after a pause. A second network round trip just to decide whether to interrupt would spend much of the observed margin. The local timing improvement alone cannot establish that the assistant will complete more tasks.

The [first version](decision-first.md) ran the full local speech suite, Jev on reference text, and a separate Gemma first-prediction comparison. The revised version ran the matched CPU speech and replay suite while the Mac was low on battery. The other 1,325 screen instructions, 4,071 unrelated words, OSWorld and Arena speech stress cases and MLX first predictions were not repeated for this revision. No live Neo inference, microphone, private screens or real desktop events were used. No service was deployed. The original [desktop scores and warning failures](README.md) remain the latest live measurements.
