# Can local speech decisions beat the next click?

**1 January 2027 · test plan · baseline f3fcc1b**

## Goal

The product brief asks for continuous English input, fast correction and low cost, with no command matching. Glint has no separate PRINCIPLES.md or GOALS.md. For this experiment the user's explicit speed and quality goals govern. All computations run on the Mac. Use public or generated audio only, no microphone, private screen, GPU rental or cloud inference.

An early pause is reversible. A posted click is permanent. Test the first decision on the Mac before the network and evaluate the end of the turn separately from intent. Only the desktop model may propose an input. An interruption invalidates the old proposal. Any resumption must observe a fresh frame, and a stopped task must stay stopped.

## Baselines and checks chosen before fitting

- The [controller replay](../../neo/results/evaluation/controller.md) withheld 13 of 13 superseded follow-ups when all due packets had arrived. It withheld 9 of 25 wanted follow-ups too. Reuse these exact proposal times and the original audio, count early holds separately from final decisions, and vary server delay. Target all 13 in time with no extra wait for openings. If a click would land before speech becomes observable, record the miss.
- The previous Glint readout finished 155 of 256 paired prompts, 101 within 480 ms, none below 300 ms. For the new model use each actual packet arrival, include early and extra endings, and require a single close. Target at least 90% usable ends within 480 ms, a median under 300 ms, and fewer than 2% premature turns. Also check the complete 1,581 utterances, mid-sentence pauses and timing at different offsets. Do not impute a new click score.
- Keep phrase and speaker splits separate. Choose model parameters on training and development examples only. Evaluate independent synthetic requests, genuine stops, pauses, explicit resumptions, unrelated speech, corrections and hard negatives. Use the public Speech Commands v0.02 test archive as an independent real-voice stress test for isolated stops. Report missed holds and incorrect terminal and resume decisions, with denominators. A one-word corpus cannot establish conversational intent.
- Aim for less than 4 ms at p95 per 40 ms packet. Count the cost of the intent decision separately. A one-time warmup, a packet and a complete click have different clocks.
- Enable automatic resumption only if no stop or correction becomes a resume in held-out evaluation and at least 90% of real resumption requests are recognized on the independent synthetic test. Also require no incorrect release on the stop and warning controls. Otherwise keep uncertain decisions with the desktop model and leave autonomous behavior experimental. A passed offline gate still needs an isolated end-to-end rollout.

## Design

Compare a small causal acoustic model with an English speech encoder for the higher-level decision. A development failure changes the design before evaluation. Keep measured benchmark audio out of fitting. Record results, limitations, data sources and reproduction instructions alongside the implementation.

## Development decisions before opening the test set

- Compare onset, timing, intent and actual forwarded messages. A model can return a plausible boundary and still suppress a real task. Count every original prompt, including failures, in the timely percentage. Report latency conditional on one non-premature accepted end. Judge any premature or extra release separately.
- A 200 ms training target balanced splits and promptness on the development voices. The original 160 ms target split too many phrases. Classify the captured speech directly with the frozen English encoder and four temporal attention heads. Compare with the pinned Jev text model using the exact transcript and zero assumed transcription time.
- Compare the two trainable components with and without a sample of Speech Commands training speakers. Give isolated non-stop words partial labels. They supply evidence against a stop, but do not establish that the assistant should handle a new task. Compare clean and noisy development voices and the reserved Speech Commands validation speakers. A candidate that forwards a real stop deserves particular scrutiny.
- Four trailing 40 ms packets cut into three noisy development examples. Reserve three packets for native lookahead and keep the remaining two as margin on the estimated speech end. Flag short native strides against actual clip ends. This measures sample availability. Remote computation, screen encoding and input execution are separate.
- The final speech classifier averages epochs 8 through 15 into one set of weights. The policy requires 0.90 confidence for resume and 0.60 for stop or request. Uncertain decisions pause the task. Selection used the combined clean and noisy development voices and disjoint real validation speakers. The extra training examples teach the difference between an aside, cancellation and calling for help. The final training loss also rejects resume on non-stop single words.
- Reconstruct 53 continuous streams from the original clip positions and 100 action deadlines. Missing source instructions cannot earn credit for blocking later actions. No replay can determine whether a new desktop model would have proposed those actions.
- Run a separate local MLX Gemma 4 E2B first-action comparison on the prior 16 synthetic boards and first 32 ScreenSpot-Pro prompts. Use identical images, prompts, model and settings with two audio inputs, the trimmed recording and the window kept by the client. Alternate order. A withheld response never earns credit as a correct abstention. Report the local model separately from Neo.

## First frozen result

[Measured results](../../neo/results/evaluation/decision-first.md) show that the matched timing and interruption targets passed. Explicit resumes reached 75%, two synthetic cancellations were forwarded, and the noise clips frequently caused a hold. The previous warning failures remain unresolved. Keep the system experimental.

## Follow-up plan after the first run

Keep the first measurements in Git. Freeze all original tests as regression checks. Before considering a second candidate, split independent MUSAN noise clips into 128 training examples, 32 for development and 32 for one final check. Test uninterrupted backgrounds and speech mixed with background. Keep the speech classifier separate from the capture clock. Add varied longer instructions, corrections and cancellations from an independent vocabulary. Make an additional test with unseen voices and wording. Score these only after selection. Any new assessment on the first suite is a regression comparison. Do not select operating points on those examples. Report the cost in detection time and real stops. Keep automation off if an explicit safety or warning check fails.

## Follow-up result

[Revised measurements](https://github.com/AlexTs10/glint/blob/94154d7a9214504d68b86dc7fee9e989b2245ab3/neo/results/evaluation/decision.md) show that the extra frequency detail, noise augmentation and a 400 ms pre-roll reduced background holds on the regression files from 406 to zero. Three of the 32 new environmental recordings triggered a hold. On longer development phrases with real background audio, 56/80 decisions were correct versus 5/80 originally. On new voices with new phrases, that result did not carry over sufficiently to support promotion. Of 24 clean explicit resumes, five were recognized. One of 24 clean stop requests was forwarded. All 13 obsolete proposals were blocked, but opening eligibility fell to 37/42. The evidence supports a local reversible hold. Keep the semantic policy experimental and measure recovery in a future isolated desktop test before promotion.
