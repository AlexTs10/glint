# Glint Drive controller replay

**1 January 2027 · CPU only · no desktop inputs or GPU charges**

The new controller intercepted **13 of 13 obsolete follow-up clicks** in the primary replay. It also withheld **9 of 25 follow-ups that were still wanted**. All 42 opening clicks went through without a scheduling delay. Whether Neo would finish the right task after an interruption remains open.

[Interactive dashboard](dashboard.html) · [Results and input hashes](controller.json) · [100 decision windows](controller-windows.csv) · [Study design](../../../docs/research/2027-01-01-drive-controller.md)

## What changed

The [controller](../../neo_drive/controller.py) keeps the original goal, latest instruction, last acknowledged action and its status in memory. An interruption invalidates the proposal. If a correction arrives before the first decode, the [Neo adapter](../../neo_drive/native.py) passes both instructions in order to the same decode. It distinguishes input withheld before dispatch from a dispatch whose delivery is unknown. A late receipt can invalidate a pending correction and force a new observation. It cannot itself resume the interrupted task.

An explicit model continuation after a reply requires an existing task and a fresh frame. A question waits for user input. A terminal response ends the task. Two consecutive continuation replies without an intervening user turn or executor receipt cannot sustain a loop. A new [backend](../../neo_drive/backend.py) can use the same controller, microphone stream, screen protocol and Mac executor.

## How many obsolete clicks get through?

The three completed [pad runs](interruptions.md) included 15 requests to change the next click. Two already cancelled in time. We isolated the other 13, plus 25 recorded blue clicks that remained appropriate and 42 opening red clicks. A click qualifies for this comparison only if the previous controller sent it. The comparison therefore measures additional opportunities to cancel.

| Prior recordings | Old controller sent | New controller sent | New controller withheld | Median added wait among those sent |
| --- | ---: | ---: | ---: | ---: |
| Opening click | 42 | 42 | 0 | 0 ms |
| Wanted follow-up | 25 | 16 | 9 | 207 ms |
| Obsolete follow-up | 13 | 0 | 13 | No releases |

The nine wanted clicks came from three questions, two appended instructions, two background conversations, one acknowledgment and one request addressed to another person. A pause can be appropriate for a question. Permanently losing the requested action would still be a failure. The slowest released follow-up incurred 650 ms of additional wait. The 95th percentile was 634 ms.

We separately replayed the 11 complete cases from the [interrupted worker](duplex-interrupted.json). The controller withheld three of three obsolete proposals and one of six wanted follow-ups. The five released follow-ups had a median 452 ms additional wait. All 11 openings went through without waiting. These are repeated fixtures.

**Timing assumption.** The server freezes the number of complete hearing blocks already received when it finishes an autonomous input proposal. It waits for their decisions without waiting for future packets. A voice-triggered action, observation or release of a held input can pass immediately. A correction that has yet to reach the server can still be too late.

The historical logs recorded client receipt times, with no server queue depth. We approximate the available queue from 40 ms packet deadlines, 240 ms audio strides and 90 ms lookahead at the recorded click time. The replay primes the actual old and new session decoders with the recorded trigger type. It feeds the pending labels in order and measures extra wait using the recorded event intervals. Each proposal ends at release or cancellation. Later audio, images and model output would change after a different action.

| Audio assumed available this much later | Obsolete clicks withheld | Wanted clicks withheld |
| ---: | ---: | ---: |
| 0 ms | 13 / 13 | 9 / 25 |
| 80 ms | 13 / 13 | 9 / 25 |
| 120 ms | 11 / 13 | 9 / 25 |
| 240 ms | 9 / 13 | 6 / 25 |
| 320 ms | 6 / 13 | 3 / 25 |

The sensitivity check shrinks the available queue while holding the recorded decision times fixed. It cannot estimate a real network round trip. The original controller and the inputs were known when this change was designed.

## Speech has two different failure modes

The [saved readouts](detectors.csv) cover the same 256 isolated recordings for each detector. Both use the same frozen audio features on the hybrid worker. Times measure the audio needed after speech before a decision is possible. They exclude computation and transport.

| Speech readout | End detected | Within 480 ms | Median among detected ends |
| --- | ---: | ---: | ---: |
| Glint | 155 / 256 | 101 | 451 ms |
| Original Neo | 254 / 256 | 3 | 890 ms |
| Earliest recorded end, optimistic projection | 256 / 256 | 101 | 521 ms |

Of the 153 recordings where both closed, the original was 480 ms later at the median. Original Neo closed 101 that Glint missed. Glint closed two that original Neo missed. Neither closed a turn in under 300 ms. A second worker on the same recordings found 154 Glint endings and 255 original endings.

The original readout opened on the first block of padded silence in all 256 hybrid examples. Glint opened on the third block. Both recorded ends, when present, came after that. In a separate [continuous study](../audio.json) the original caught 0 of 26 timely interruptions, versus 24 for Glint. The methods and speakers differ. Isolated coverage alone would have given a misleading reason to change the service default.

The original speech baseline is selectable independently of the 12 keyboard rows. The experimental `combined` setting gives Glint control of opening and interruption. Once Glint has opened a turn, either readout can end it. This adds one small projection of the same features. The table takes the earlier recorded end. The archives lack all intermediate labels, including any simultaneous interruption that would override it. The projected 256 is an upper bound on this sample. Continuous pauses, false activations, action accuracy and real latency still need measurement. **The service default remains Glint.**

## Progress and transport checks

We ran the pinned upstream pixel comparison on two consecutive inputs in each of 12 generated cases. The old adapter [reported delivery only](feedback.json). The new adapter [matched all 12 reference cases](controller-feedback.json), including eight warnings about repeated inputs and four controls. A warning supplies evidence to the next model step. We have no updated task-completion rate for repetitive Office actions.

All 14 scripted scenarios passed over a real local WebSocket. The script supplies the intended responses to test media delivery, acknowledgements, interruptions and resumption. It does not evaluate the model. Separate tests exercised late results, stale inputs, an overlong voice turn, unsupported actions, terminal replies and the Swift client with intercepted inputs.

Rescoring saved predictions reproduced the previous [ScreenSpot-Pro](grounding.md), [voice and warning](interaction.md), [Arena](arena.md) and [desktop](desktop.md) scores. The last live results remain 302 of 1,581 spoken targets, 8 of 14 pad tasks with reminders allowed, 35.22 on nine completed Arena games and one of nine scored documents. The two warning failures remain unresolved. Keep tests on disposable desktops.

## Reproduce from a clone

Run from `neo` with the project environment. The replay loads only the hash-checked protocol and session files from commit [074b8ea](https://github.com/AlexTs10/glint/commit/074b8ea1f98da30ba4d543d1313c65c27004b7d7). That commit must be in local git history. The published trace windows contain timing and model labels from generated examples. No account, audio or screenshot is required.

```sh
uv run python -m evals.controller --check
uv run python -m pytest -q tests/test_controller.py tests/test_session.py evals/controller
uv run python -m evals.dashboard
```

With a copy of the pinned Neo source, rerun `python -m evals.osworld.feedback /path/to/Skydive-Neo` in a CPU PyTorch environment. To validate the extraction from private synthetic run archives, use `python -m evals.controller.capture ORIGINAL REPEAT FUSED INTERRUPTED --paired HYBRID INT4 --out /tmp/windows.csv` and compare against [controller-windows.csv](controller-windows.csv). The [extraction code](../../evals/controller/capture.py) checks the source clocks and the eligibility of the recorded end positions.
