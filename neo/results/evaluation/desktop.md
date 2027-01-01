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

## Adaptations and coverage

- We ran generated English speech (Samantha, 170 words per minute) and continuous screenshots on fresh 1,920 × 1,080 Ubuntu desktops under Xvfb and Openbox. The public file scorers ran after the evaluator's save shortcut. The agent got no file contents, answer key or reference document.
- The client translates supported macOS shortcuts for Linux while the model retains its Mac prompt. Drive uses non-thinking mode. The 100-step or 95-second cutoff starts with the interaction, including speech. A rejected or late action remains a result if the file is scorable. Infrastructure failures stay outside the scored denominator.
- The original 54-task subset contains Calc and Impress. Nine were scored and **45 remain**. The additional 36 documents and 12 app tasks received environment and scoring controls only. All 102 no-input controls earned zero. The [coverage audit](coverage.json) describes the wider task inventory. In total 352 of the 361 original tasks are unscored by this build.
- The [authors' release](https://huggingface.co/Skywalker0410/Skydive-Neo-evallog/blob/6dd8fb5b407a11cb9561ce9065ff4ad05b64d587/DATA.md) had 33.33% mean reward on the same nine IDs, with a different high-effort configuration. Four of those nine selected attempts already spent more than 95 seconds in recorded server calls alone. These timing and environment differences prevent a controlled comparison.

[Per-task results](office.json) · [Matched counts and timing](desktop.json) · [No-input documents](office-controls.json) · [Extra documents](extra-controls.json) · [Apps](apps-controls.json) · [Resume procedure](../../evals/README.md#recover-after-a-worker-stops)
