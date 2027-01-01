# Local speech decisions for Drive

[Results and limitations](../../results/evaluation/decision.md) · [Speech test plan](../../../docs/research/2027-01-01-drive-decision.md) · [Context test plan](../../../docs/research/2027-01-01-drive-context.md) · [Model sources](../../checkpoints/decision/NOTICE.md)

## Interruption and interpretation

The Mac processes every 40 ms packet. A small recurrent network estimates quiet, speech and a possible end. Speech immediately cancels the local executor, releases held inputs and invalidates the previous speech turn. Only then does the remote service learn that a new turn began. A click that has already reached macOS cannot be undone.

At a possible end, an English Moonshine Tiny encoder and a trained attention classifier process up to 60 seconds of sound, including up to 400 ms of audio preceding the onset. The buffer only holds samples from after the previous completed turn. The encoder runs separately from the capture path. Audio keeps flowing while it works. A candidate loses authority if speech continues before scoring finishes. A fragment waits for more audio. Overlong clips are dropped through the next quiet interval. No speech decoder, keyword matcher, transcript or secondary voice-activity detector is used.

The [Swift client](../../mac/Sources/DriveCore/Decisions.swift) routes the accepted audio as follows. A classifier score is a model output and may be overconfident.

| Local result | Effect |
| --- | --- |
| Stop at 0.60 or higher | Forget the goal. Clear the desktop conversation before the next request. |
| Pause or aside at 0.90 or higher | Keep the goal and hold input until another instruction. |
| Request at 0.90 or higher | Ask Neo for the next desktop decision immediately. |
| Any resume or remaining complete speech | Keep input on hold. Ask Neo what the user meant. |
| Fragment | Keep collecting sound. |

For a contextual check, the Mac lets three more packets arrive after the tentative end. That 120 ms overlaps scoring. If speech resumes during that window, the opening and correction stay in one utterance. This delay never affects the first interruption.

The [native adapter](../../neo_drive/native.py) presents the latest speech, a newly observed screen, retained task history and input status. Neo may use its existing public `reply` tool with one of five choices and `continue_previous_task=false`. A malformed reply or an attempt to operate the computer during this check leaves the Mac paused. The model never gets to replay a withheld action. A request or a resume of an existing task schedules a separate proposal on another screen observation. That adds one inference to a recovered request. A stop forgets the goal. A pause or aside retains the goal and schedules nothing.

### Wire contract

The server advertises `local_decisions=1` and `contextual_turns=1`. The experimental client opts in with `{"type":"local","version":2}` before the first audio packet. It sends `{"type":"begin","first":13}` immediately after packet 13 and, for example, `{"type":"turn","first":13,"last":43,"intent":"context"}` once the decision is available. Packet positions are one-based. The end may precede the latest transmitted packet.

The server tags each proposal, reply and resolution with its originating `turn`. A contextual turn requires a matching `resolved` event before a new action can be accepted. A new onset invalidates the previous turn locally, even with an in-flight reply. An identical JPEG may use an exact reference after a fresh capture. An action receipt always requires a full new image. Native speech labels are telemetry in local mode. All PCM still reaches Neo in a live session. The server buffers a bounded window of audio features and at most one interrupted goal. A superseded check cannot become a goal.

A regular build keeps the original protocol behavior. The server still accepts the previous version 1 client. The new local build refuses an older server without context support. Building the app leaves the live service unchanged.

## Reproduce on Apple Silicon

Work from `neo/` with Python 3.12, Swift and the macOS English voices listed in [corpus.py](corpus.py). Create an isolated development environment so the Mac app and the regular Drive setup remain unchanged. The setup commands fetch public assets only. The speech archives total about 2.54 GB. The offline probe has no microphone, screen capture, network or input executor.

```sh
uv venv --python 3.12 artifacts/decision/env
source artifacts/decision/env/bin/activate
uv pip install 'numpy>=2.1,<3' 'pillow>=11,<14' aiohttp==3.13.3 pytest pytest-asyncio
python -m evals.decision.assets --stage --speech
python -m evals.decision.background
python -m evals.decision.corpus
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
python -m evals.decision.publish
python -m evals.decision.publish --check
```

Run the text comparison first when preparing a combined report. The main evaluation includes its results if present. The context probes alternate presentation order for each of 120 challenge recordings. One compares audio alone with audio plus task history and an image of the synthetic color pad. The second keeps the task text and changes only the presence of the image. Both use a fixed unfinished task and no reference transcript. Only a single, complete speech window within 480 ms qualifies. Missing windows and invalid answers count as misses.

The `all.routed` and `all.routed_baseline` matrices retain every local decision and timing miss. They differ only on turns sent for interpretation. The first uses audio, task and screen. The second uses audio alone in the first experiment and audio with task text in the second. The `consultation_ms` distributions time those reviewed turns only. The `model_ms` distributions cover every valid recording, including ones the Mac would have handled itself.

The local model returns a single word for scoring. The live Neo adapter also requires a validated tool envelope. For standalone boards and screen prompts, a contextual consultation needs a `request` result to run a location prediction. The probe charges both inferences and cancels superseded answers. These are first-prediction comparisons on static images. They cannot establish real Neo task success.

The same MLX command separately tests 411 public stops, 408 background clips and 32 longer environmental recordings with an unfinished task on the virtual color pad. A potential release counts once per recording if any accepted turn is a request or resume, including checks superseded later. The probe makes no call for an unambiguous local hold. It counts missed onsets independently.

The publish command validates the local measurements against the same model files and writes the aggregate report. The final check also works from a checkout without downloaded assets. The [full reference](../../results/evaluation/decision-reference.json) comes from an isolated copy of [94154d7](https://github.com/AlexTs10/glint/tree/94154d7a9214504d68b86dc7fee9e989b2245ab3/neo) using the same fixtures, weights and full commands from that revision.

### Compare both clients under the same load

The original full runs happened at different times on battery. A slower classifier can leave a turn open until the speaker resumes. The [interleaved check](interleave.py) alternates which compiled Swift client sees a recording first. Both read identical audio and the same model files. It reports end timing and the change in routing delay on prompts where both clients closed cleanly within 480 ms. It uses no MLX model, microphone or network. Run after the other measurements have finished.

```sh
export NEO_ORT_ROOT="$PWD/artifacts/decision/ort"
ref="$PWD/artifacts/decision/reference"
mkdir -p "$ref"
git -C .. archive 94154d7a9214504d68b86dc7fee9e989b2245ab3 neo/mac | tar -xf - -C "$ref"
swift build --package-path "$ref/neo/mac" --scratch-path "$ref/neo/artifacts/decision/swift" -c release --product DecisionProbe
python -m evals.decision.interleave "$ref/neo"
```

## Train and package

Fitting uses an independent list of synthetic requests and incomplete phrases, plus public training speakers. Real isolated stops provide positive examples. Other spoken words teach the classifier to reject both stop and resume without assigning a specific action. A one-word instruction such as “pause” can occur independently in other datasets. No benchmark recording or test speaker from Speech Commands enters training. The final head averages weights from epochs 8 through 15 into one model. All original speech stays outside Git. Rebuilding the corpus depends on voice versions installed by macOS, so generated waveforms can vary.

```sh
uv pip install torch==2.16.0 onnx==1.21.0 onnxruntime==1.24.4
python -m evals.decision.acoustic --out artifacts/decision/fit/timing.onnx
python -m evals.decision.intent --out artifacts/decision/fit/intent.onnx
cp artifacts/decision/encoder_model_int8.onnx artifacts/decision/fit/
python -m evals.decision --models artifacts/decision/fit --dev
```

For a signed, separate build, use the [normal signing setup](../../README.md) and run `NEO_LOCAL_DECISIONS=1 ./build-mac.sh`. This produces `dist/SkydiveNeo-Local.app` with the verified weights, runtime and notices. Building does not install or launch the app. **Live Drive still requires a compatible remote service, streams microphone audio and screenshots, can post real input and can incur GPU charges.** The offline evaluation needs none of those permissions.
