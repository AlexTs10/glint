# Neo Drive test report

December 31, 2026 · English synthetic speech · generated Mac screen · no desktop events posted

The later [controller replay](evaluation/controller.md) compares interruption handling on saved events. The results below describe the earlier live model and its training study.

## What worked in real time

In the [WebSocket replay](hybrid-replay.json), Neo clicked inside the blue button, received a simulated green result screen and ended the task. The first click arrived **1.44 seconds** after the labeled end of speech. In a separate trial the model cancelled a pending action **1.02 seconds** after the interruption audio started. It rejected a Spotlight shortcut and missed the end of a color question, so the question timed out after ten seconds. These four trials ran on GPU loopback and exclude the Mac network path.

The default uses the hybrid INT4/INT8 expert weights, early screen encoding and the [joint checkpoint](../checkpoints/joint.npz). A wrong action can still pass schema validation. In one fixed-boundary test the model clicked a button when asked to save. Keep initial testing on a disposable desktop. Press **Esc twice** to stop.

## What changed in the model

The [generator](../neo_drive/fixtures.py) made 13 spoken examples and two silence or noise examples per speaker. Training used Samantha, Daniel and Karen. Moira and Tessa supplied the held-out voices. Both groups used the same prompts and button layout. There were no real microphone recordings or third-party conversations. The evaluation helped select the checkpoint, so these numbers are exploratory.

The first update fitted the existing four-way speech readout and a bias for when Neo is busy. The hearing encoder stayed frozen. Each example was scored once in the idle state and once in the busy state. A turn counted as correct when the model produced one end after speech within one 240 ms step early to two steps late. A timely interruption meant detecting the onset within two steps. The busy labels mark all speech onsets as interruptions. The experiment cannot establish how well Neo distinguishes background conversations or a second speaker.

| Held-out speech | Original | Trained |
| --- | ---: | ---: |
| Correctly ended turns while idle | 6 / 26 | 21 / 26 |
| Timely interruptions when busy | 0 / 26 | 24 / 26 |
| Correct labels across both states | 360 / 1,048 | 1,023 / 1,048 |
| Four-class macro F1 | 0.1465 | 0.9216 |

The [speech report](audio.json) includes confusion matrices in hold, end, background and interrupt order. Processing a single 240 ms audio step took a median of 250.3 ms on the held-out continuous stream. Drive can process up to four queued steps together to catch up without skipping audio.

The second update fitted small changes to 12 existing Qwen output rows using correctly formatted key arrays from 27 training examples. The rest of the language model stayed frozen. The following comparison used identical labeled audio intervals, a warm decoder and the same two H200s. The timer starts after any early image encoding. It excludes speech duration, turn detection, network transport and Mac input delivery. Latency includes rejections.

| Decoder test | Exact shortcuts | Clicks and questions | Rejected | Median | p95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Original](hybrid-baseline.json) | 11 / 18 | 4 / 6 | 5 | 448.9 ms | 510.0 ms |
| [Encode the screen during speech](hybrid-overlap.json) | 10 / 18 | 4 / 6 | 6 | 303.1 ms | 330.3 ms |
| [Early screen plus shortcut training](hybrid-keys.json) | 12 / 18 | 5 / 6 | 2 | 304.7 ms | 323.0 ms |

The shortcut score requires the exact expected array. One equivalent `command` spelling in the trained test counted as a miss because the target used `cmd`. The client accepts either spelling. A color answer counted only if it included the English word “blue.” One response gave the correct color in Chinese. Check the linked per-case outputs before generalizing from the small sample.

## Why the faster hearing cache is off

In a [separate test on two H100s](int4-hearing.json), reusing expanded hearing weights cut median processing from 264.2 to 154.7 ms across 18 steps. A predicted probability shifted by as much as 0.191, above the 0.01 tolerance. That check halted the trial before the all-INT4 decoder comparison. The retry lost its client connection and yielded no recoverable decoder scores. Both the cache and all-INT4 decoder remain experimental. The change in hardware also limits comparisons across trials.

The [network check](../transport_check.py) separately used an authenticated, CPU-only simulated service. One Swift exchange over the EU route took 234 ms from sending the synthetic inputs to receiving an action on an open connection. It included no GPU inference. No live microphone, screen capture or real input delivery was tested.

## Reproduction and provenance

The hybrid run used the [original study code](https://github.com/AlexTs10/glint/tree/61a97d37c277a01ed1d340827d9d95a0941b999c/neo), [Skydive-Neo source](https://github.com/Skywalker-yqz/Skydive-Neo/tree/aabcd1e0e9033a4f63216bbdd80cfabbf0b95c7a) and [OSS weights](https://huggingface.co/Skywalker0410/Skydive-Neo/tree/0e0263f01c6c7659a3cb57891f8c138224345acc/oss). The small readouts were trained on the generated fixtures. The base model, generated audio, screenshots and account details are excluded from this repository. See [training instructions](../README.md#reproduce-the-checks-and-training) and [upstream notices](https://github.com/Skywalker-yqz/Skydive-Neo/blob/aabcd1e0e9033a4f63216bbdd80cfabbf0b95c7a/LICENSES.md).
