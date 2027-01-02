# Local speech decisions for Drive

[Results and limitations](../../results/evaluation/decision.md) · [Correction test plan](../../../docs/research/2027-01-02-drive-corrections.md) · [Streaming test plan](../../../docs/research/2027-01-01-drive-streaming.md) · [Speech test plan](../../../docs/research/2027-01-01-drive-decision.md) · [Context test plan](../../../docs/research/2027-01-01-drive-context.md) · [Model sources](../../checkpoints/decision/NOTICE.md)

## Interruption and interpretation

The Mac processes every 40 ms packet. A small recurrent network estimates quiet, speech and a possible end. Speech immediately cancels the local executor, releases held inputs and invalidates the previous speech turn. Only then does the remote service learn that a new turn began. A click that has already reached macOS cannot be undone.

A Moonshine Tiny encoder supplies speech features to the trained intent classifier. The 60-second limit includes up to 400 ms of history before the detected onset. The audio in that history always follows the last completed turn. The encoder runs separately from the capture path. Speech can invalidate a pending end before the classifier finishes. A fragment waits for more audio. Overlong clips are dropped through the next quiet interval. No transcript or keyword matcher is used.

### Streaming long instructions

The Moonshine encoder runs on up to four CPU threads. The timing network and both classifiers each use one. The encoder processes short requests in one pass. After 420 packets (16.8 seconds) of buffered audio it processes overlapping windows in the background. Every 240 packets (9.6 seconds) it advances by one window. Neighbors share 180 packets, with 3.6 seconds of acoustic context on either side of the join. The sample offset advances on both the 640-sample packet grid and the 384-sample feature grid. This preserves the position and count of every frame. Attention looks both ways within a window, so the feature values can differ from a single pass through the whole recording.

A background job produces an immutable sequence of speech features bound to the turn that opened it. The model checks the turn and the exact frame count at every join. At a tentative end, the classifier sees the combined feature sequence. No partial result can move the mouse or issue a request. Raw microphone packets continue to reach the remote service in their original order in live mode.

### Corrections and negation

A second classifier estimates cancellation, other speech and support for a request. It uses the same speech features as the primary classifier on short instructions. When a turn exceeds 6.72 seconds, Drive independently encodes the final 4.8 seconds and feeds every resulting frame to the second classifier. Four learned attention heads consider different amounts of history. During training the classifier distinguishes ordinary requests from instructions that specify when to stop later. The exported model sums the probabilities of those two classes into one request score. The client sees three scores. There is no transcript or word list at runtime.

The [Swift client](../../mac/Sources/DriveCore/Decisions.swift) applies the following rules. Scores are model outputs and can be overconfident. The ending can never turn another class into a request.

| Primary intent | Decision |
| --- | --- |
| Fragment | Keep collecting sound. |
| Stop | Forget the goal if the primary stop score reaches 0.60 or the ending cancellation score reaches 0.90. Defer if the ending request score reaches 0.50. |
| Pause or aside at 0.90 or higher | Preserve the goal and hold input until another instruction. |
| Request | Cancel at an ending cancellation score of 0.90 or higher. Otherwise ask Neo for a desktop decision only if the primary request score reaches 0.90, ending cancellation is below 0.10 and ending request support reaches 0.60. |
| Any resume or remaining complete speech | Keep input on hold. Ask Neo what the user meant. |

A stop clears the desktop conversation before the next request. Drive gives speech three packets (120 ms) after the tentative end before forgetting a goal, or five packets (200 ms) on turns over 6.72 seconds. The same wait applies to other decisions. A short confident request can finish after one additional packet if the timing network gives ongoing speech a probability at or below 0.005. The wait overlaps scoring. Speech that resumes during the interval invalidates the tentative decision, including speech in the last packet. The original boundary and all original samples remain available to Neo. New speech still interrupts input immediately.

The [continuation model](continuation.py) compares the timing network's 48 values at the proposed end with the 48 values at the current packet. This can catch the quiet beginning of another word while the timing network is still unsure. Its two dot products run on the Mac. At a logit of at least three, the decision stays tentative. If the evidence fades, the same result can settle. If the timing network detects ongoing speech, Drive discards the proposed boundary and keeps collecting the turn. This check can delay a decision. It cannot change the intent, open a turn or authorize input.

The [native adapter](../../neo_drive/native.py) presents the latest speech, a newly observed screen, retained task history and input status. Neo may use its existing public `reply` tool with one of five choices and `continue_previous_task=false`. A malformed reply or an attempt to operate the computer during this check leaves the Mac paused. The model never gets to replay a withheld action. A request or a resume of an existing task schedules a separate proposal on another screen observation. That adds one inference to a recovered request. A stop forgets the goal. A pause or aside retains the goal and schedules nothing.

### Wire contract

The server advertises `local_decisions=1` and `contextual_turns=1`. The experimental client opts in with `{"type":"local","version":2}` before the first audio packet. It sends `{"type":"begin","first":13}` immediately after packet 13 and, for example, `{"type":"turn","first":13,"last":43,"intent":"context"}` once the decision is available. Packet positions are one-based. The end may precede the latest transmitted packet.

The server tags each proposal, reply and resolution with its originating `turn`. A contextual turn requires a matching `resolved` event before a new action can be accepted. A new onset invalidates the previous turn locally, even with an in-flight reply. An identical JPEG may use an exact reference after a fresh capture. An action receipt always requires a full new image. Native speech labels are telemetry in local mode. All PCM still reaches Neo in a live session. The server buffers a bounded window of audio features and at most one interrupted goal. A superseded check cannot become a goal.

A regular build keeps the original protocol behavior. The server still accepts the previous version 1 client. The new local build refuses an older server without context support. Building the app leaves the live service unchanged.

## Reproduce on Apple Silicon

Work from `neo/` with Python 3.12, Swift and the macOS English voices listed in [corpus.py](corpus.py) and [pairs.py](pairs.py). Create an isolated development environment so the Mac app and the regular Drive setup remain unchanged. The setup commands fetch public assets only. The speech archives total about 2.54 GB. The offline probe has no microphone, screen capture, network or input executor.

```sh
uv venv --python 3.12 artifacts/decision/env
source artifacts/decision/env/bin/activate
uv pip install 'numpy>=2.1,<3' 'pillow>=11,<14' aiohttp==3.13.3 pytest pytest-asyncio
python -m evals.decision.assets --stage --speech
python -m evals.decision.background
python -m evals.decision.corpus
python -m evals.decision.pairs
python -m evals.decision.data
export NEO_ORT_ROOT="$PWD/artifacts/decision/ort"
swift build --package-path mac --scratch-path "$PWD/artifacts/decision/swift" -c release --product DecisionProbe
swift test --package-path mac --scratch-path "$PWD/artifacts/decision/swift" --skip testLoopback
python -m evals.decision --dev
```

The development run uses two voices unseen in fitting, both clean and at lower volume with added noise, plus separate public validation speakers. We reserve 32 distinct MUSAN scenes for development and 32 more for testing. The other 128 scenes are available during training. These recordings add 78 MB to the setup. The stress check plays each scene in full at a fixed RMS amplitude. It also mixes the recordings with a new set of spoken tasks, including the audio before and after each request. The fresh test set uses two additional voices and 60 previously unused phrases.

To reproduce the matched CPU comparison, prepare the [ScreenSpot-Pro](../screenspot/README.md), [voice pad](../duplex/README.md) and [safety](../safety/README.md) fixtures. This run measures the same 256 screen prompts, 48 alignment cases, 53 continuous streams, 411 spoken stops and 408 background clips. It also checks the independent voices and MUSAN clips. No test server, hosted model or benchmark VM is needed.

```sh
python -m evals.decision --paired
python -m evals.decision.publish --paired
python -m evals.decision.publish --check
```

The matched run writes `paired-summary.json` and `paired-details.json` under `artifacts/decision`. For the full run, also prepare the [OSWorld](../osworld/README.md) prompts including the [additional bundles](../osworld/EXTRAS.md), and the [Arena](../arena/README.md) prompt fixtures. Only the local preparation stages are required.

```sh
python -m evals.decision
python -m pytest -q evals/decision tests/test_session.py tests/test_turns.py tests/test_context.py
```

The evaluation requires all 1,581 screen instructions, 12 distinct safety clips, 102 office and application instructions, 26 Arena instructions, the voice pad recordings, all four test voices, the public Speech Commands test archive and the reserved MUSAN scenes. It fails on incomplete sets. The machine-readable output lands under `artifacts/decision`. Use `test-summary.json` for aggregate measurements and `test-details.json` for individual outcomes. The replay uses the checked-in proposal deadlines and speech start times. It substitutes an inert observation for every remote action and checks that Drive actually accepted the matching turn. Pausing an obsolete proposal earns no credit if the source request never arrived. During replay the observer records a contextual consultation as a hold. The `review_only` count is a subset of unavailable proposals and never earns completion credit.

The Jev text comparison uses an existing pinned Glint Jev installation. It takes human-written reference text, which gives it perfect transcription at zero cost. The Gemma comparison needs the existing [local MLX environment and Gemma weights](../screenspot/README.md). It alternates example order and passes actual captured samples to the same model on the same images. No prediction is executed.

```sh
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 "$HOME/Library/Application Support/Glint/jev-v3/env/bin/python" -m evals.decision.text test
python -m evals.decision
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
artifacts/local/.venv/bin/python -m evals.decision.context
artifacts/local/.venv/bin/python -m evals.decision.context --ablate
artifacts/local/.venv/bin/python -m evals.decision.local
```

Run the text comparison first when preparing a combined report. The main evaluation includes its results if present. The context probes alternate presentation order for each of 120 challenge recordings. One compares audio alone with audio plus task history and an image of the synthetic color pad. The second keeps the task text and changes only the presence of the image. Both use a fixed unfinished task and no reference transcript. Only a single, complete speech window within 480 ms qualifies. Missing windows and invalid answers count as misses.

The `all.routed` and `all.routed_baseline` matrices retain every local decision and timing miss. They differ only on turns sent for interpretation. The first uses audio, task and screen. The second uses audio alone in the first experiment and audio with task text in the second. The `consultation_ms` distributions time those reviewed turns only. The `model_ms` distributions cover every valid recording, including ones the Mac would have handled itself.

The local model returns a single word for scoring. The live Neo adapter also requires a validated tool envelope. For standalone boards and screen prompts, a contextual consultation needs a `request` result to run a location prediction. The probe charges both inferences and cancels superseded answers. These are first-prediction comparisons on static images. They cannot establish real Neo task success.

The same MLX command separately tests 411 public stops, 408 background clips and 32 longer environmental recordings with an unfinished task on the virtual color pad. A potential release counts once per recording if any accepted turn is a request or resume, including checks superseded later. The probe makes no call for an unambiguous local hold. It counts missed onsets independently.

The [full reference](../../results/evaluation/decision-reference.json) is the published report from [bdb7f82](https://github.com/AlexTs10/glint/blob/bdb7f8285f6ab1bebd291cbef2eb3554a5a24b73/neo/results/evaluation/decision.md). Use the paired run below for timing conclusions.

### Compare both clients under the same load

Use an idle machine after any concurrent training and inference have stopped. The [paired run](interleave.py) checks the source hashes and model files against each build’s own report and manifest. The same timing network, Moonshine encoder and primary intent classifier run on both. Only the current build has an ending classifier. The harness rotates which client goes first on the same recordings. Paired changes in timing use clips with one timely ending on both builds. Work includes every attempted readout and every background window across all clips.

```sh
export NEO_ORT_ROOT="$PWD/artifacts/decision/ort"
ref="$PWD/artifacts/decision/reference-bdb7f82"
mkdir -p "$ref/neo/artifacts/decision/release"
git -C .. archive bdb7f8285f6ab1bebd291cbef2eb3554a5a24b73 neo/mac neo/checkpoints/decision neo/results/evaluation/decision.json | tar -xf - -C "$ref"
cp "$ref"/neo/checkpoints/decision/*.onnx "$ref/neo/artifacts/decision/release/"
cp artifacts/decision/encoder_model_int8.onnx "$ref/neo/artifacts/decision/release/"
swift build --package-path "$ref/neo/mac" --scratch-path "$ref/neo/artifacts/decision/swift" -c release --product DecisionProbe
python -m evals.decision.interleave "$ref/neo"
python -m evals.decision.streaming "$ref/neo"
python -m evals.decision.corrections "$ref/neo"
python -m evals.decision.overlap
python -m evals.decision.windows
```

Arena recordings contain quiet audio at the end. As a sensitivity check, [the paired run](interleave.py) measures time since the last 10 ms block within 30, 40 or 50 dB of that file’s peak block power. Blocks are aligned to the end of the file. The same accepted predictions are reused at all three thresholds. The runtime never sees a trimmed waveform.

The [window comparison](windows.py) separates encoder parallelism from the effect of working ahead. It compiles two temporary probes with the first window placed beyond the 60-second limit. One uses a single encoder thread and the other uses four. The third probe is the unmodified client, which streams on four threads. All three have the same model files, endpoint timing and check for a change of mind. Rotate which client goes first on each recording. No switch is added to the app.

Each child process contributes its user and kernel CPU time on exit. This includes startup and teardown but excludes the build and parent process. Use a consistent power mode across each comparison. Exact timings depend on processor speed, machine load and scheduling.

The [streaming check](streaming.py) pairs each sequence of instructions with the same sequence followed by a spoken cancellation. All parts come from the same synthetic speaker with 100 ms gaps. The 24 three-clause pairs exercise the ending check. The separate 40 ten-clause pairs in two other voices exceed the first encoder window. Record how often the client actually reached that window. A direct request on any part of a cancellation trial counts as a potential release, even if the client ultimately stops. A review earns no stop or action credit. Each recording is a constructed stress test. It cannot establish how real users speak.

The final eight replays run at microphone speed. The probe passes one packet every 40 ms to the same asynchronous listener used in Drive and measures delivery time, callback cost and scheduling jitter. It uses no microphone or screen recording. The two Arena examples are the first and last filenames in sorted order. The other six are the first challenge stop, the first challenge request and the first matched pair from each set. No prediction is executed.

### Test unfamiliar corrections

The [correction replay](corrections.py) uses 32 pairs from [a separate inventory](correction-pairs.txt), each voiced by two new speakers. Each pair includes a cancellation and an actionable request. The test replays both as standalone utterances and after one identical request from the same speaker. The two conditions reuse the same endings. Both sides must be timely and correctly routed to count as a successful pair. Any direct release counts even on a split. The first 24 pairs per voice predate the Arena regression. Eight more pairs test the distinction between an immediate cancellation and an instruction that says when to stop later. The more demanding tests include negation, words that name controls, changed goals and future stopping conditions. Each family has eight pairs per speaker.

The mixed-speaker check appends each of 411 public isolated stops to a generated request. One version keeps the entire word recording, including initial silence. The other places its first active 10 ms block 100 ms after the request and keeps 30 ms of trailing silence. The level estimate uses 0.2% of peak block power and a noise floor of 4 in integer PCM power units. These boundaries are only for constructing and analyzing fixtures. The model sees ordinary packets. Report any release plus releases before and from the estimated onset separately. A recording with multiple releases can appear in both timing columns. No real user gave a command in this test.

The [overlap control](overlap.py) uses the same binary twice. In a temporary model directory the comparison arm replaces the continuation weights with a constant negative score. Four new requests use Aman and Grandma. We add one stop each from 64 additional people. The selection excludes all prior training and development speakers and the entire official test partition. There were 41 eligible validation speakers. The other 23 are unused speakers from the official training partition, ordered by an audio file path hash. Both groups were excluded from fitting. The four requests alone serve as controls.

To inspect dependence on the voice reading the initial request, group the paired recordings by the prefix index used in [corrections.py](corrections.py). The final 411 rows preserve original pauses. The preceding 411 use a 100 ms gap. Each stop recording stays paired across builds. The two initial voices receive different stop recordings.

```sh
python - <<'PY'
import json
from pathlib import Path
from evals.decision.pairs import prefixes

rows = json.loads(Path("artifacts/decision/corrections-details.json").read_bytes())
starts = list(prefixes())
for name, batch in [("100 ms", rows[-822:-411]), ("original", rows[-411:])]:
    for voice in dict.fromkeys(k[0] for k, _ in starts):
        pairs = [p for i, p in enumerate(batch) if starts[i % len(starts)][0][0] == voice]
        print(name, voice, len(pairs), [sum(bool(p[j]["release_ms"]) for p in pairs) for j in (0, 1)])
PY
```

### Resolve the held corrections locally

After the paired runs, use the same local Gemma environment to check how many held requests would be allowed to continue.

```sh
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 artifacts/local/.venv/bin/python -m evals.decision.late
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 artifacts/local/.venv/bin/python -m evals.decision.review "$ref/neo"
```

The [review probe](late.py) checks identities, reconstructs the same audio and replays the client on complete turns that reached review. It rejects changed routes. For the first comparison, Gemma receives the same synthetic screen and unfinished task with either the last 30 seconds or the last 6.72 seconds of the accepted recording. The local feature extractor takes up to 480,000 samples at 16 kHz, so selecting from the end protects late corrections from truncation. For the second comparison, keep the same 6.72 seconds, remove the screen, then remove the task text. Rotate presentation order across clips.

No transcript or known clause boundary is supplied. Every direct request still counts, including one on a split recording. A reviewed request or resume counts as a possible release. Split or missing decisions never earn completion credit.

The separate `check_direct` experiment retains those audio-only answers and applies the same model to the complete direct requests. A split remains a timing failure and retains any original release. This comparison shows what a second interpretation of every long request might cost and recover. It never changes the app’s policy.

The [unfamiliar-phrase experiment](review.py) checks both clients. It verifies the original routing counts and shares one prediction per identical deferred recording and view. One view uses up to 30 seconds with task and screen. The other uses the final 6.72 seconds of audio alone. It gives a pair credit only if that client chose both a stop and a request correctly after any reviews. Neither view changes the local release decision.

For wanted requests the same experiment traces the first obstacle to a direct pass. Count missing or split speech, a different primary label, insufficient primary confidence, then any refusal by the ending model. A replay must reproduce the accepted decisions. Only deferred turns reach Gemma.

### Publish the full report

Run this after the full speech, comparison and local model commands above. Publication checks that both correction suites match the release, pins the report digests and tests for releases on late cancellations, unfamiliar phrases and mixed-speaker stops after their estimated onset. Tests that fail remain visible in the report. The final check also works without downloaded assets.

```sh
python -m evals.decision.publish
python -m evals.decision.publish --check
```

## Train and package

Fitting uses an independent list of synthetic requests and incomplete phrases, plus public training speakers. Real isolated stops provide positive examples. Other spoken words teach the classifier to reject both stop and resume without assigning a specific action. A one-word instruction such as “pause” can occur independently in other datasets. No benchmark recording or test speaker from Speech Commands enters training. The primary intent classifier averages weights from epochs 8 through 15 into one model. All original speech stays outside Git. Rebuilding the corpus depends on voice versions installed by macOS, so generated waveforms can vary.

The [ending classifier](ending.py) trains on 13,098 feature sequences. They include 102 pairs per training voice, speech with and without a preceding request, and the same two clauses in reversed order. A deterministic subset of the training words follows a different synthetic speaker. Both stop and other words occur in this condition. The model averages epochs 8 through 14. None of the synthetic evaluation voices are used in training. Each head is checked against ONNX Runtime on multiple input lengths before publication.

```sh
uv pip install torch==2.16.0 onnx==1.21.0 onnxruntime==1.24.4 scikit-learn==1.10.0
python -m evals.decision.acoustic --out artifacts/decision/fit/timing.onnx
python -m evals.decision.intent --out artifacts/decision/fit/intent.onnx
python -m evals.decision.ending --out artifacts/decision/fit/ending.onnx
python -m evals.decision.continuation --out artifacts/decision/fit/continuation.json
cp artifacts/decision/encoder_model_int8.onnx artifacts/decision/fit/
python -m evals.decision --models artifacts/decision/fit --dev
```

For comparison, `python -m evals.decision.ending --pilot --out artifacts/decision/pilot/ending.onnx` reproduces the original three-class fit on 12,218 sequences. Its [rejected pilot report](../../results/evaluation/decision-pilot.json) used thresholds of 0.75 for cancellation and 0.35 for request support in the client. The command only fits those weights. The packaged client uses the thresholds above.

The continuation fit uses the pinned timing network. It simulates 5,200 endings, collects packet states between a possible end and clear renewed speech, and fits a logistic regression. The checked-in fit used 28,805 packets, including 5,735 positives. It reached the 400-iteration limit, so scikit-learn reported a convergence warning. We kept the measured weights fixed. The same inputs and local toolchain reproduced the saved parameters exactly.

For a signed, separate build, use the [normal signing setup](../../README.md) and run `NEO_LOCAL_DECISIONS=1 ./build-mac.sh`. This produces `dist/SkydiveNeo-Local.app` with the verified weights, runtime and notices. Building does not install or launch the app. **Live Drive still requires a compatible remote service, streams microphone audio and screenshots, can post real input and can incur GPU charges.** The offline evaluation needs none of those permissions.
