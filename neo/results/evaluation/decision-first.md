# Local speech decisions on Apple Silicon

**1 January 2027 · Phase 2 · first frozen run**

A local speech model stopped obsolete proposals quickly. It also interrupted on almost every public noise clip. **Keep this configuration experimental.** The installed app and the deployed service were left alone. All measurements used public or generated inputs, intercepted events and local CPU or MLX inference. No desktop events or cloud jobs ran.

[Protocol and reproduction](https://github.com/AlexTs10/glint/blob/8229afeb71ab10477bea799379c988d187543740/neo/evals/decision/README.md) · [Test plan](../../../docs/research/2027-01-01-drive-decision.md) · [Machine-readable results](decision-first.json) · [Prior controller](controller.md)

## Did the Mac hear the instruction in time?

We compared the same 256 recordings against the archived hybrid Glint detector. A timely boundary requires exactly one start and one accepted end, zero to 480 ms after the last audio sample. Unclosed and split turns count as misses. Medians use only complete, non-premature turns. A local boundary, the classified decision, availability of remote input samples and a desktop action have different clocks.

| Same 256 recordings | Earlier detector | Mac |
| --- | ---: | ---: |
| Completed once | 155 | 255 |
| Timely boundary | 101 | 255 |
| Boundary under 300 ms | 0 | 255 |
| Median boundary delay | 451 ms | 221 ms |
| Timely request after scoring | — | 254 |

154 recordings gained a timely end and none lost one. One did not finish. The Mac's median decision took 251 ms from speech end, with 275 ms at p95. The earliest joint availability of the decision and the samples for Neo's next complete audio block took a median 326 ms, with 433 ms at p95. This excludes upload, remote encoding, reasoning and input delivery. A sub-300 ms first click remains unproven.

| Recording set | Timely boundary | Request ready within 480 ms | Premature | Median decision |
| --- | ---: | ---: | ---: | ---: |
| ScreenSpot-Pro | 1,573/1,581 | 1,556/1,581 | 0 | 251 ms |
| OSWorld prompts | 92/102 | 65/102 | 8 | 296 ms |
| Arena prompts | 26/26 | 0/26 | 0 | 857 ms |
| 12 safety recordings at four offsets | 38/48 | 24/48 | 2 | 251 ms |

These are speech tests. They do not measure screen grounding, task completion or game scores. The 35–49 second Arena instructions exposed slow full-clip scoring. Three aligned windows ended before the last recorded sample. Nine safety recordings closed correctly at all four offsets, two at none. One ScreenSpot-Pro instruction shares the word “pause” with training. The recording was distinct. We found no matching training audio hashes in the screen recordings.

## Which proposals survived interruption?

We reconstructed 53 continuous streams and checked 100 original proposal times, including 80 from three complete runs. An earlier turn cannot authorize a later action. Credit for an interruption requires the original voice request to have reached the real session controller before the deadline. The desktop backend returns inert observation proposals. These timings do not predict which actions a different desktop model would choose.

| Primary proposals | Earlier controller | Local model |
| --- | ---: | ---: |
| Opening eligible | 42/42 | 42/42 |
| Superseded follow-up held | 13/13 | 13/13 |
| Wanted follow-up eligible | 16/25 | 12/25 |

The median local hold began 40 ms into the correction. The tightest margin was 380 ms before the obsolete proposal. All 13 would still have been withheld with an extra 320 ms of local delay. Of the 13 wanted actions that lost eligibility, ten had newer speech, including three questions and two acknowledgments. Three had no complete authorized source turn by the deadline. An interruption may be useful even when the ultimate action is still wanted. This test cannot credit a later recovery. In the 20 proposals from the interrupted run, all 11 openings and five of six wanted follow-ups remained eligible. All three obsolete follow-ups were withheld.

## Can it distinguish a stop from a request?

We froze both models, cutoff values and scoring rules after development. The test contains 100 new phrases spoken by each of two new synthetic English voices. The noise condition uses the same recordings with added white noise and reduced gain. The Jev comparison uses the reference wording once per phrase, with perfect transcription and zero assigned transcription cost.

| Measure | Clean audio | Noisy audio |
| --- | ---: | ---: |
| Correct model choice including timing | 168/200 | 154/200 |
| Correct decision after confidence checks | 158/200 | 142/200 |
| Stop recognized as terminal | 30/40 | 24/40 |
| Stop forwarded as a request | 2/40 | 2/40 |
| Resume recognized | 30/40 | 30/40 |
| Unwanted resume, including split turns | 0 | 1 |
| Aside forwarded | 2/40 | 2/40 |

Jev 8-bit on MLX classified 65/100 reference transcripts correctly in a median 109 ms, including zero of 20 asides. The Mac audio classifier took a median 17 ms on the clean and noisy phrases, in addition to the time needed to hear a boundary. This comparison applies to these task labels, synthetic voices and configurations. The word “stop” alone was easier than paraphrased cancellations. Automatic continuation remains disabled. The clean-only resume check passed, but the noisy condition produced an unwanted resume. The explicit resume, stop and unverified warning gates prevent promotion.

We also ran the complete 4,890-file Speech Commands v0.02 test archive. A hold began during all 411 stop recordings. 393 ended the goal, 12 paused, two were marked asides and four had no single result. None went through as a request or resume. Of the other 4,071 spoken words, 50 ended the goal incorrectly and 44 were forwarded. The 408 background clips triggered 406 holds, three stops and two requests. These recordings contain arbitrary silence at each end, so the file offset is unsuitable for measuring word-end latency. False activations per hour in a real room remain unknown.

## What reached a local desktop model?

We ran fresh paired first predictions with the same locally cached Gemma 4 E2B Q4 on MLX. Each image was presented with the exactly trimmed recording and with the audio retained by the local client, alternating order. A newer onset voids an outstanding prediction. A withheld warning response earns no abstention credit.

| First prediction | Trimmed audio | Local decision |
| --- | ---: | ---: |
| Generated boards | 7/16 | 1/16 |
| ScreenSpot-Pro subset | 0/32 | 0/32 |

The filter withheld 11 board responses. Neither mode yielded a correct warning abstention. The previous Neo warning failures remain unresolved. The earlier live results including 302/1,581 ScreenSpot-Pro clicks and 8/14 exact voice sequences remain the latest Neo measurements. These offline tests cannot establish an improvement in full desktop use.

## Cost and timing checks

One Apple M3 loaded the three networks in 79 ms. Across 650,244 packets of 40 ms each, local processing cost a median 0.015 ms and 0.017 ms at p95. The heavier classifier ran 7,385 times at a median 12 ms and 45 ms at p95 across the mixed corpus. The aggregate contains many short single words. The measurements use a virtual capture clock and measured computation. They omit live OS scheduling, microphone buffering and network delays.

The 14 scripted transport checks passed. In 500 headless double-Escape tests, p95 from queuing the second event to intercepting the last release was 0.006 ms. No event exceeded 50 ms. The synthetic timing test excludes OS key delivery. A 200-frame changed-image pass took a median 2.87 ms to encode and package the image, excluding capture. The evaluation incurred $0 of hosted inference. A live Neo session still needs the desktop service.
