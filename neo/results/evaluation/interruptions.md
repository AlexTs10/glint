# Why a pending click can beat a spoken stop

Across three live runs the user changed which color should come next 15 times. **In 13 of those trials, the pad got the superseded blue click before it got a cancellation.** The most recent main audio block processed before each of those 13 clicks ended no later than the onset of the new instruction. Even including lookahead, no decision available by the click had seen more than 90 ms of that request.

This is a timing failure on a generated pad. It can happen even when a model eventually knows how to correct the action. The 15 trials cover five repeated situations per worker. They use stop, replace the next click, undo the previous click, switch goals, and insert a step. An append request keeps the original next click valid and is outside this count.

## A correction in the faster worker

| Time after the start of the second recording | Event |
| ---: | --- |
| 0 ms | The audio changes the next requested color from blue to green. |
| 320 ms | The last 40 ms packet needed for the eventual interrupt decision is due. |
| 420 ms | The old blue click arrives. The most recent hearing result has at most 50 ms of this recording in its lookahead. |
| 505 ms | Drive cancels the pending work. The click already landed. |
| 3,486 ms | The first green click arrives. Repeated undo and green actions follow. |

The audio clock tells us when each packet was due. Network delivery, scheduling, GPU work and model state all affect when a signal actually arrives. The report does not assign the whole gap to one component. Across the 13 late cancellations the packet was due 100–561 ms before the wrong click. The click beat cancellation by 35–250 ms.

## What if every click waited for hearing to catch up?

We [specified a replay](../../../docs/research/2027-01-01-neo-audio-order.md) after discovering the late clicks. For each proposal, freeze its timestamp, identify the latest complete audio block due at that time, then inspect when the matching decision or an earlier cancellation arrived. This only reorders the recorded events around that one proposal. It cannot establish how the agent would behave after changing an input. Every proposal in this table had a recorded outcome.

| Proposed wait | Cancellations seen before releasing an obsolete blue click | Cancellations also seen on requested blue clicks | Extra first-click wait, median / p95 |
| --- | ---: | ---: | ---: |
| Until all due blocks are processed | 13/13 | 9/25 | 321 / 666 ms |
| Allow one block of lag | 9/13 | 6/25 | 37 / 434 ms |
| Cap wait at 50 ms | 2/13 | 3/25 | 50 / 50 ms |
| Cap wait at 150 ms | 5/13 | 4/25 | 150 / 150 ms |
| Cap wait at 300 ms | 13/13 | 9/25 | 300 / 300 ms |

The final column uses all 42 initial red clicks. None was cancelled in the replay. Requested blue clicks are the 25 observed where the task still called for blue. Temporarily cancelling those proposals may be appropriate during a question or other interruption. Completing the requested action later would require resumption, which this replay cannot measure.

A fixed delay has poor tradeoffs. Waiting for all due audio would add a median 426 ms on the stock repeat and 75 ms with fused hearing. Even with faster hearing, the replay would catch four of nine still-requested blue clicks as well as all five unwanted ones.

**Next experiment.** Give the model’s early interruption decision priority over decoder work. Send a provisional action with the audio sample index it used. Let the model pause a pending action when a correction is likely, then decide whether to resume it, replace it or stop. Keep the physical stop path independent. Measure the first wrong input after speech starts, resumption on neutral speech, and additional delay on ordinary clicks. Keep in-flight proposals inside a fake desktop until these checks pass.

[Per-trial timing and replay](interruptions.json) · [Analysis code](../../evals/hearing/interruptions.py) · [Three live runs](live-hearing.md)
