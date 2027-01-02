# Can the Mac finish a long spoken instruction sooner?

1 January 2027 · Reference 5efba54 · Local M3 experiment

**Adapt.** Keep streaming in the experimental Mac build. The larger overlap preserved complete long instructions and accelerated local decisions. The ending check held many reversals but still released some cancellations, and it imposed extra reviews on ordinary requests. Leave the default unchanged.

[Measured results](https://github.com/AlexTs10/glint/blob/bdb7f8285f6ab1bebd291cbef2eb3554a5a24b73/neo/results/evaluation/decision.md) · [Reproduction steps](https://github.com/AlexTs10/glint/blob/bdb7f8285f6ab1bebd291cbef2eb3554a5a24b73/neo/evals/decision/README.md) · [Paired recordings](https://github.com/AlexTs10/glint/blob/bdb7f8285f6ab1bebd291cbef2eb3554a5a24b73/neo/results/evaluation/decision-interleaved.json) · [Correction pairs and paced playback](https://github.com/AlexTs10/glint/blob/bdb7f8285f6ab1bebd291cbef2eb3554a5a24b73/neo/results/evaluation/decision-streaming.json)

## Claim and decision rule

Moving speech encoding into the time when the user is still talking can halve the median delay from the final audio sample to the local decision on long Arena prompts. Aim for 300 ms, with a 480 ms ceiling on the median. Count split, early and missing turns as failures. Require at least as many complete Arena prompts as the matched reference and report direct requests and reviews separately. Check OSWorld and short screen prompts for regressions. Use all 26 long recordings, the same 102 OSWorld instructions and the same 256 matched screen prompts. Compare old and new builds in alternating order.

Preserve immediate interruption. Require 13 of 13 obsolete proposals blocked, no direct release from any of 411 real one-word stops or 408 short background controls, and a 95th percentile packet cost below 4 ms. Report fresh cancellation errors, lost wanted actions, actual local work, delay to the required native samples and changes in decision quality separately. Existing cancellation errors on longer phrases preclude changing the default. Keep the experiment in the separate build. If the speedup costs completeness or more unsafe releases, adapt the implementation or keep it out of Drive.

## Scope and first check

This repository has no separate principles or goals files. The constraints come from the requested low latency, continuous audio, minimal complexity, no paid inference, existing replay tests and the prior evaluation. No live desktop, private audio or cloud compute. The previous full run had a median 1.62 s local decision delay on the longer instructions. These were timings on recorded prompts, not benchmark task scores.

Timebox the first local prototype to 20 minutes. Inspect the pinned graph and profile the encoder separately from the classification head on development recordings. Compare overlapping incremental features with the original on short and composed long speech before choosing how much history to keep. Keep the same weights and avoid treating partial predictions as actions. Verify the actual Swift client and its offline probe, then measure the frozen revision on the original regression recordings. Record any follow-up adjustments separately.

## Prototype and calibration

The input, timing model and intent weights stay fixed. A single-thread CPU profile using the pinned ONNX files on a 45-second waveform built from development instructions took about 1,343 ms in the encoder and 4 ms in the head. The graph has full-window normalization and attention, so the existing encoder cannot reuse exact hidden states after appending audio. Its three convolution strides multiply to 384 samples, with an 895-sample receptive field. Frame positions can be preserved across overlapping windows. Feature values may change.

For a short prototype we joined two, three, four or eight development requests at 100 ms gaps. Twelve had a cancellation appended and twelve were the corresponding controls. On preselected complete recordings the original median encoder and head cost was 343 ms. Overlapping windows left 33 to 68 ms for the last window and head, excluding the cost of waiting for the end of speech or any background jobs that were still running. All 12 original cancellation recordings were classified as requests by the full-utterance readout. Looking at the last 60 encoded frames with the same model disagreed on 10 of those 12 and on two ordinary requests. This motivated testing a second readout that can only route to review. Reading a new view does not prove that the reviewer would recognize a stop.

The initial prototype window starts after 168 packets, beyond the longest development command with ordinary onset history and trailing quiet. It then advances by 72 packets and retains an 18-packet margin on both sides. A 250 ms inserted pause in development speech could look like an end for up to four packets. Inspection of the previously evaluated synthetic OSWorld and Arena recordings also found internal gaps of up to five packets between tentative end and resumed speech. The streaming client allows five packets for resumption. These are regression recordings used during engineering. Do not treat this as an estimate on unseen speech.

The new stress check joins three challenge requests in the same voice, followed in the cancellation arm by a previously recorded stop in that voice. There are 24 pairs. These combinations were not used for window selection. Keep the 100 ms gap, record any direct release regardless of subsequent events, and measure the same client at real-time cadence on six predetermined samples. Speech-speed tests cannot measure eventual desktop success or what the remote reviewer would decide.

## What changed during development

The first paired run reduced the Arena median from 1,478 to 263 ms. It still had just 23 complete instructions and routed all 23 to review. The previous client sent 19 of those straight to desktop reasoning. Inspecting one recording showed a fall in the request score from 0.88 to 0.23 on the shorter windows. We rejected that variant. A local development profile on the same Mac suggested a larger window was practical. Processing 16.8 seconds took about 123 ms with four encoder threads and 339 ms with one.

We tried training a separate classifier on synthetic endings using frozen audio features from the existing encoder. Its training input was limited to the training and contrast partitions. It learned to discriminate many of the synthetic stops. At a request threshold of 0.5 it passed none of the 19 eligible complete Arena requests in a diagnostic run. We discarded it. The evaluated application uses the same three weight files as the reference.

The larger window initially split requests when the scorer returned before speech resumed. Both split three-clause requests resumed within 80 ms. We let the capture clock keep a tentative end open for 120 ms on short turns and 200 ms on longer ones, while allowing confirmed stops immediately. This brought short-screen median delay to 340 ms. A subsequent packet with high confidence that speech had ended let the same short requests finish in 264 ms without losing any of the 256 boundaries. These timings are development runs. The [matched comparison](https://github.com/AlexTs10/glint/blob/bdb7f8285f6ab1bebd291cbef2eb3554a5a24b73/neo/results/evaluation/decision-interleaved.json) reports the separate measurement.

The final configuration uses 420-packet windows, a 240-packet step and a 90-packet margin on both sides. A separate view of the last 84 packets uses the existing classifier on its last 60 frames. Increasing the acoustic context in this view allowed more valid requests through but also let more cancellations through. The three-clause recordings informed the engineering choices and are regression tests.

## Additional check after selecting the implementation

None of the 24 three-clause requests crossed the new 16.8-second boundary. This tests the interpretation of the end but gives no evidence about a cancellation after cached audio. Keep the 24 pairs and separately join ten requests per example in the two voices from the short command test. Rotate the first request by one per stop. Generate one matched pair for each of the 40 stops. Use the same gaps, verify that each prefix exceeds 16.8 seconds and report the count that actually reached the first window. Include the first pair from this second set in the paced checks, for eight recordings total. These are new combinations of previously tested voices and phrases. Separate outcomes for the two sets and include any potential release on a split turn.

## Separating the effects

The paired run changed the CPU thread count and the treatment of ends of speech as well as windowing. To isolate the effect of working ahead, compile a temporary copy of the current probe with the window step set to 1,500 packets. The window then exceeds the 60-second limit. Compare that whole-recording control with the unmodified client on all 128 OSWorld and Arena prompts. Collect CPU seconds for each probe when it exits. This check is separate from the original release comparison.

The Mac moved from battery power with Low Power Mode enabled to AC power with it disabled during the first four-thread control. Exclude that run from the reported estimates. Repeat on stable power, adding a one-thread copy of the same whole-recording control. Rotate the first client across all three conditions. This also separates thread count from changes in the decision rules.

File endings can hide time the user experiences as delay. After observing the first comparison, remeasure the same decisions relative to the final 10 ms block within 40 dB of peak block power in each Arena recording. Repeat at 30 and 50 dB to show sensitivity. Use those offsets only in analysis. No model gets an oracle end, a transcript or a shortened input during the routing test.

### Follow the held turns through interpretation

A hold may still cause another action. After the direct-route tests, use the same local Gemma proxy that scored the shorter commands to interpret only the held, complete turns. Freeze the speech client and retain all direct releases. Keep split turns as timing failures, including the direct release on a split cancellation. Compare accumulated risk across all 64 cancellations against successful requests on the 64 controls. Charge the elapsed review time separately.

The local audio processor can discard speech beyond 480,000 samples. Keep up to the final 30 seconds to preserve the ending. With the same task and screen, compare this with the last 6.72 seconds to see whether earlier instructions obscure the correction. Then remove the screen, followed by the task history, on that same shorter excerpt. Rotate the four conditions across the 66 reviews. This is exploratory evidence on constructed recordings. Confirm any proposed change on new speakers and naturally spoken reversals before considering live use.

## Evidence and decision

The [release comparison](https://github.com/AlexTs10/glint/blob/bdb7f8285f6ab1bebd291cbef2eb3554a5a24b73/neo/results/evaluation/decision-interleaved.json) met the recording-end target with 26 complete Arena turns versus 23, a median of 263 ms versus 1,473 ms and 22 direct requests versus 19. The last-sound estimate was 453 ms versus 1,663 ms. This misses the 300 ms user-facing target. The Mac held 13 of 13 obsolete proposals, released none of 411 isolated human stops or 408 short background controls directly and spent 0.034 ms per packet at the 95th percentile in the full virtual-clock run. Missed onsets and cancellations on longer phrases remain important failures.

The [controlled comparison](https://github.com/AlexTs10/glint/blob/bdb7f8285f6ab1bebd291cbef2eb3554a5a24b73/neo/results/evaluation/decision-windows.json) used AC power and measured Arena medians of 835 ms on one thread, 337 ms on four, then 263 ms with streaming. The four-thread streaming client consumed 83.8 CPU seconds versus 132.6 for four-thread whole-recording inference over the same 128 recordings. Parallel processing accounts for most of the latency change within this control. Overlapping the work with speech saves additional time on long turns and reduces repeated computation. There was little change on OSWorld.

The Mac initially passed 15 of 64 cancellations into desktop reasoning, down from 64. The [local reviewer](https://github.com/AlexTs10/glint/blob/bdb7f8285f6ab1bebd291cbef2eb3554a5a24b73/neo/results/evaluation/decision-late.json) increased this to 42 with up to 30 seconds, task and screen. The short audio-only view allowed 20 and retained 58 of 64 valid requests. Because 15 errors had bypassed review, we ran an additional comparison on all 60 complete direct requests. Checking those too allowed 11 cancellations and retained only 43 valid requests. This cost another 285 ms per additional call. Leave the extra checks out of the app.

The next decision requires new natural recordings of mid-command negation and corrections. Check both false releases and legitimate requests lost to review. Confirm the outcome with a separate isolated desktop run before changing the default. The current evidence is limited to speech routing, scripted sessions and local first predictions.
