# What Neo actually accomplished in LibreOffice

**Nine tasks received a file score before the workspace stopped. One received full credit.** Seven reached the 95-second deadline and one ended in a rejected action. Neo was still posting inputs within the final second on all seven timeouts. This is a small, interrupted diagnostic on public OSWorld-Verified tasks. It cannot estimate a 361-task score, a Clean-40 score or performance on OSWorld 2.1.

## Evidence from the saved documents

| Public task ID prefix | Application | Terminal state | Posted inputs | First applied input after speech | Reward |
| --- | --- | --- | ---: | ---: | ---: |
| 42e0a640 | Calc | Deadline | 67 | 2,163 ms | 0 |
| af23762e | Impress | Deadline | 64 | 2,358 ms | 0 |
| 51719eea | Calc | Deadline | 61 | 2,048 ms | 0 |
| 73c99fb9 | Impress | Deadline | 70 | 1,945 ms | 0 |
| 1954cced | Calc | Rejected | 3 | −2,002 ms | 0 |
| 15aece23 | Impress | Deadline | 70 | 1,909 ms | 0 |
| 1273e544 | Calc | Done | 28 | 1,529 ms | 1 |
| 986fc832 | Impress | Deadline | 68 | −8,281 ms | 0 |
| 12382c62 | Calc | Deadline | 65 | −943 ms | 0 |

Neo completed a [column-copy task](https://github.com/xlang-ai/OSWorld/blob/d8fa07996d58e6d0b88932502716d91b6feb3f6a/evaluation_examples/examples/libreoffice_calc/1273e544-688f-496b-8d89-3e0f40aa0606.json) in 40.59 seconds. The scorer checked the new sheet and preservation of the original sheet. The same file earned zero in the no-input control. The separate scripted smoke test checks the harness and is excluded from all model counts.

A negative number means input occurred before the instruction finished playing. Three trials began that early, with no credit. None of the other six began within 300 ms of speech ending. The traces establish the timing, without telling us whether each early action was intended preparation.

Across the nine trials the executor posted **496** inputs. The pooled rate between the first and last applied input was **0.76/s** over 487 intervals. Including wait time it was **0.69/s**. The slowest of the seven timed-out tasks still applied 61 inputs. An active stream of clicks gives little information about progress. The median of per-task median Xvfb capture and JPEG times was 24.6 ms. The corresponding input application figure was 143.8 ms. Those are properties of the virtual desktop and its executor.

## Where the time went

We inspected the sequence of applied action types after seeing the deadline failures. In **six of seven timeouts**, the last 54–67 posts followed a short repeating pattern. Three ended with 61, 66 and 54 left clicks, two with 56 and 67 keyboard actions, and one with 22 cycles of click, move and drag. Those six stretches contained 370 of 496 posts and spanned 483.69 of 714.81 seconds across the entire nine-task sample. The successful copy ended with six posts in a repeating pattern too.

The [calculation](../../evals/report.py) finds the longest suffix containing complete repetitions of a one-, two- or three-action sequence, preferring the shortest period on ties. The time spans run from the first to last applied input in each suffix. The original logs contain action types only. Different keys or coordinates look identical here. These are candidates for reviewing task progress, with no evidence that simply suppressing consecutive clicks would help.

The [instrumented client](../../evals/osworld/drive.py) now records two booleans in future runs. One compares a posted action and its arguments with the previous post. The other compares the last JPEG before application with the first one after. The images can differ from cursor movement alone, and slow changes may arrive after the sample. No action arguments or screen content enter the report.

The wire protocol sent 1,002 full images and 2,120 references to unchanged images, totaling 244.0 MB over 714.81 seconds (2.73 Mbit/s for image packets). The client always sends a complete image after acknowledgement. A reference records exact consecutive JPEG equality where reuse is allowed. These measurements exclude the voice channel and transport overhead, and the worker ran on loopback. A remote desktop would add upload time.

## What the model hears back after a repeated action

The [Drive adapter](../../neo_drive/native.py) and [upstream Neo](https://github.com/Skywalker-yqz/Skydive-Neo/blob/aabcd1e0e9033a4f63216bbdd80cfabbf0b95c7a/oss/server/live_server.py#L542-L601) attach different messages to the next screenshot. We exercised the actual feedback functions on CPU with two identical mouse clicks, two identical keyboard shortcuts, or two identical text entries. Each 1,280 × 800 frame inverted the specified number of black or white pixels. The table shows the second message in each pair.

| Pixels changed | Upstream click | Upstream shortcut | Upstream text | Drive, all three |
| ---: | --- | --- | --- | --- |
| 0 | Repetition warning | Repetition warning | Repetition warning | Posted |
| 32 | Repetition warning | Repetition warning | Repetition warning | Posted |
| 400 | Repetition warning | Repetition warning | No note | Posted |
| 1,200 | No note | No note | No note | Posted |

This [component test](feedback.json) confirms a difference in the prompt given to the model. There were no model calls. The actual screenshots and action arguments are unavailable for the nine recorded trials. We cannot infer whether a warning would have appeared there, or whether the model would have recovered. The next controlled comparison should change only the feedback, keep the same model and budget, and score the resulting file. A neutral alternative is to supply observations of change and let the model judge progress.

## Adaptations and coverage

- We ran generated English speech (Samantha, 170 words per minute) and continuous screenshots on fresh 1,920 × 1,080 Ubuntu desktops under Xvfb and Openbox. The public file scorers ran after the evaluator's save shortcut. The agent got no file contents, answer key or reference document.
- The client translates supported macOS shortcuts for Linux while the model retains its Mac prompt. Drive uses non-thinking mode. The 100-step or 95-second cutoff starts with the interaction, including speech. A rejected or late action remains a result if the file is scorable. Infrastructure failures stay outside the scored denominator.
- The original 54-task subset contains Calc and Impress. Nine were scored and **45 remain**. The additional 36 documents and 12 app tasks received environment and scoring controls only. All 102 no-input controls earned zero. The [coverage audit](coverage.json) describes the wider task inventory. In total 352 of the 361 original tasks are unscored by this build.
- The [authors' release](https://huggingface.co/Skywalker0410/Skydive-Neo-evallog/blob/6dd8fb5b407a11cb9561ce9065ff4ad05b64d587/DATA.md) had 33.33% mean reward on the same nine IDs, with a different high-effort configuration. Four of those nine selected attempts already spent more than 95 seconds in recorded server calls alone. These timing and environment differences prevent a controlled comparison.

[Per-task results](office.json) · [Matched counts and timing](desktop.json) · [No-input documents](office-controls.json) · [Extra documents](extra-controls.json) · [Apps](apps-controls.json) · [Resume procedure](../../evals/README.md#recover-after-a-worker-stops)
