# Local speech decisions for Drive

[Results and limitations](../../results/evaluation/decision.md) · [Test plan](../../../docs/research/2027-01-01-drive-decision.md) · [Model sources](../../checkpoints/decision/NOTICE.md)

## Two local decisions

The Mac processes every 40 ms packet. A small recurrent network estimates quiet, speech and a possible end. Speech immediately cancels the local executor, releases held inputs and invalidates the previous speech turn. Only then does the remote service learn that a new turn began. A click that has already reached macOS cannot be undone.

At a possible end, an English Moonshine Tiny encoder and a trained attention classifier process up to 60 seconds of sound, including up to 120 ms of audio preceding the onset. The encoder runs separately from the capture path. Audio keeps flowing while it works. A candidate loses authority if speech continues before scoring finishes. A fragment waits for more audio. Overlong clips are dropped through the next quiet interval. No speech decoder, keyword matcher, transcript or secondary voice-activity detector is used.

| Decision | Effect |
| --- | --- |
| Stop | Forget the goal and clear the desktop conversation before the next request. |
| Pause or aside | Keep the goal without posting any more input. There is no automatic continuation after an aside. |
| Resume | Require a pending task, another screen capture and a new desktop model proposal. |
| Request | Send the current voice to the desktop model. This includes corrections and questions. |
| Fragment | Keep collecting sound. |

The classifier never generates a desktop event. Confidence thresholds in [Decisions.swift](../../mac/Sources/DriveCore/Decisions.swift) downgrade uncertain stop, resume and request predictions to pause. The client also checks the originating turn immediately before accepting each action, including autonomous follow-ups. A new onset invalidates the old turn even if the server cancellation is delayed.

### Wire contract

The server advertises `local_decisions=1` in its ready event. The experimental client opts in with `{"type":"local","version":1}` before the first audio packet. It sends `{"type":"begin","first":13}` immediately after packet 13 and, for example, `{"type":"turn","first":13,"last":43,"intent":"request"}` once the decision is available. Packet positions are one-based. The end may precede the latest transmitted packet. Working, input and response messages carry the originating `turn`. All PCM still reaches the remote audio encoder in a live session. Native speech labels are telemetry in this mode. The server keeps a bounded history to align the selected window to native features and a single completed but interrupted goal as context. A stop invalidates that context too.

A regular build keeps the original protocol behavior. The local build refuses an older server that lacks this capability. No service is deployed by either build command.

## Reproduce on Apple Silicon

Work from `neo/` with Python 3.12, Swift and the macOS English voices listed in [corpus.py](corpus.py). Create an isolated development environment so the Mac app and the regular Drive setup remain unchanged. The setup commands fetch public assets only. The speech archives total about 2.54 GB. The offline probe has no microphone, screen capture, network or input executor.

```sh
uv venv --python 3.12 artifacts/decision/env
source artifacts/decision/env/bin/activate
uv pip install 'numpy>=2.1,<3' 'pillow>=11,<14' aiohttp==3.13.3 pytest pytest-asyncio
python -m evals.decision.assets --stage --speech
python -m evals.decision.corpus
python -m evals.decision.data
export NEO_ORT_ROOT="$PWD/artifacts/decision/ort"
swift build --package-path mac --scratch-path "$PWD/artifacts/decision/swift" -c release --product DecisionProbe
swift test --package-path mac --scratch-path "$PWD/artifacts/decision/swift" --skip testLoopback
python -m evals.decision --dev
```

The development run uses two voices unseen in fitting, both clean and at lower volume with added noise, plus separate public validation speakers. For the full run, prepare the existing [ScreenSpot-Pro](../screenspot/README.md), [voice pad](../duplex/README.md), [safety](../safety/README.md), [OSWorld](../osworld/README.md) including the [additional bundles](../osworld/EXTRAS.md), and [Arena](../arena/README.md) prompt fixtures. Only the local preparation stages are required. No test server, hosted model or benchmark VM is needed.

```sh
python -m evals.decision
python -m pytest -q evals/decision tests/test_session.py tests/test_turns.py
```

The evaluation requires all 1,581 screen instructions, 12 distinct safety clips, 102 office and application instructions, 26 Arena instructions, the voice pad recordings, the two unseen test voices and the public Speech Commands test archive. It fails on incomplete sets. The machine-readable output lands under `artifacts/decision`. Use `test-summary.json` for aggregate measurements and `test-details.json` for individual outcomes. The replay uses the checked-in proposal deadlines and speech start times. It substitutes an inert observation for every remote action and checks that Drive actually accepted the matching turn. Pausing an obsolete proposal earns no credit if the source request never arrived.

The Jev text comparison uses an existing pinned Glint Jev installation. It takes human-written reference text, which gives it perfect transcription at zero cost. The Gemma comparison needs the existing [local MLX environment and Gemma weights](../screenspot/README.md). It alternates example order and passes actual captured samples to the same model on the same images. No prediction is executed.

```sh
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 "$HOME/Library/Application Support/Glint/jev-v3/env/bin/python" -m evals.decision.text test
python -m evals.decision
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 artifacts/local/.venv/bin/python -m evals.decision.local
python -m evals.decision.publish
python -m evals.decision.publish --check
```

Run the text comparison first when preparing a combined report. The main evaluation includes its results if present. The publish command validates both measurements against the same model files and writes the aggregate report. The final check also works from a checkout without downloaded assets.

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
