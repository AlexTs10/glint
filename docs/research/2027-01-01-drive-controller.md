# Can Drive stop a follow-up click without delaying the first one?

**1 January 2027, offline engineering check.** The product brief prioritizes speed, continuous listening and model decisions. The project has no standalone PRINCIPLES.md or GOALS.md. The earlier [audio ordering study](2027-01-01-neo-audio-order.md) already established that a blanket wait could catch 13 superseded proposals while delaying the opening click by a median 321 ms and intercepting nine still-wanted proposals.

## Scope

The revised controller waits only on autonomous inputs, only for complete hearing blocks already received when decoding finishes. A voice response, observation or release of a held input can pass immediately. The model still owns cancellation and resumption. No fixed timeout, command matcher or secondary speech recognizer is involved. Stock speech with the keyboard patch is a separate change.

Before the paired controller run, the expectations are as follows.

- Match all 13 known cancellations under the original packet timing assumption, with zero extra opening waits. Count all intercepted wanted proposals and the wait on each surviving proposal. Recheck with the earlier interrupted worker's complete cases kept separate. Vary audio availability to see how quickly the benefit disappears.
- After cancellation, a newer turn can use the original goal. A delivered action retains its receipt. A reply can resume an existing task only on an explicit continuation signal with a fresh frame. No stale action can be emitted or replayed. Failure on any of these checks blocks the change.
- Preserve the original four-way speech readout and its timing in the baseline. Report coverage and latency together. A paired difference on saved states does not establish a change in desktop success.
- Check feedback against all 12 existing synthetic screen-change cases. Retain the visual observation while suppressing automatic nudges and duplication of typed content.

The earlier results informed the design. These are regression checks. New model behavior, end-to-end speed, cost and unattended safety require separate evidence. All tests here are confined to recorded decisions, generated screens and CPU fixtures.

## What the replay showed

The baseline is [074b8ea](https://github.com/AlexTs10/glint/commit/074b8ea1f98da30ba4d543d1313c65c27004b7d7). Run `python -m evals.controller --check` from `neo` with that commit available locally. The [measured comparison](../../neo/results/evaluation/controller.md) includes the data, limitations and complete reproduction steps.

- All 13 previously late cancellations caught the proposal at zero assumed additional audio delay. The count dropped to 11 with 120 ms less available audio. At zero delay, nine wanted inputs were also withheld. Released follow-ups waited a median 207 ms. First inputs had no added scheduling wait.
- The CPU feedback check matched the reference in 12 of 12 cases. Both changed and unchanged screen controls were included. This establishes what reaches the model, with the downstream decision still unmeasured.
- The earlier [continuous audio trial](../../neo/results/audio.json) found zero timely interruptions for stock and 24 for Glint over 26 commands. That evidence changed the initial plan to use stock throughout Drive. Keep the two heads independently selectable and retain Glint as the service default. An exploratory third condition permits a stock end only during an already open turn. The two sets of recorded ends together cover 256 commands. This projection does not test simultaneous interruptions or pauses.

The next discriminating measurement is a continuous run with held-out speech, including pauses, stops and changes of addressee. Record correct completion after a pause and the first conflicting input separately, along with the added wait on ordinary commands. A replay cannot supply those answers. No deployment, training or GPU use occurred in this phase.
