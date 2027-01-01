# Neo Drive for macOS

This is Glint’s model-driven desktop experiment. The [pinned Skydive-Neo OSS model](https://github.com/Skywalker-yqz/Skydive-Neo/tree/aabcd1e0e9033a4f63216bbdd80cfabbf0b95c7a) runs on two H100s. One signed menu-bar app streams microphone audio and the main display to a private WebSocket. The same model decides when you’re speaking, when to interrupt, what to say and which Mac input to request. Replies appear as text. There is no voice synthesis or local speech recognizer in this client.

The default combines hybrid INT4/INT8 expert weights with two small updates for turn detection and keyboard shortcuts. Read the [test report and known failures](results/README.md) before trying Drive. A spoken shortcut can still become a wrong input.

## Use it

Open **SkydiveNeo.app**. Press **⌥ Space** or choose **Start Drive**. Use **Check Permissions…** in the menu for missing macOS grants. The microphone, screen and Accessibility permissions are required. Quit any other app that owns the shortcut. A session starts only after a manual start and a successful server handshake.

**Live Drive posts real input to the main display.** Start on a test desktop. While active, every microphone sample, including quiet periods, and main-display screenshots leave the Mac for the selected Modal workspace. System audio is excluded. The app does not ask before each input. A model-generated action can be wrong. Press **Esc twice**, press **⌥ Space** again, use **Stop**, or quit the app. A stop releases held keys and mouse buttons, closes the connection and revokes its temporary grant. It cannot undo inputs already posted.

The helper uses the selected Modal profile to mint a temporary proxy credential and passes it through a private pipe. The Swift app connects directly to Modal. No local port, foreground Terminal process, transcript, keyword router, fake user turns or action scripts are required. A startup health check can retry while the model warms up. A live session never reconnects or replays automatically. Sessions end after 30 minutes at the latest. An abrupt kill of the credential helper can leave a proxy credential that needs removal in Modal.

## Install

Use macOS 14 or newer, Swift 6, uv and a stable Apple Development signing identity. From the Glint checkout, choose your existing Modal workspace and set a local signing identity once.

```sh
cd neo
export MODAL_PROFILE=YOUR_PROFILE MODAL_ENVIRONMENT=main
export MODAL_IMAGE_BUILDER_VERSION=2025.06
uv sync --frozen
security find-identity -v -p codesigning
git config --local glint.signingIdentity YOUR_CERTIFICATE_HASH
./build-mac.sh --install "$MODAL_PROFILE"
```

Running `./build-mac.sh` alone stages and verifies `dist/SkydiveNeo.app`. Installation keeps the existing bundle ID and checks the previous signing requirement. It moves the previous app, launcher and profile into a dated directory under `~/Library/Application Support/SkydiveNeo/Backups/`, with a `.previous` suffix. A failed installation restores the moved files. The profile name stays outside git. The English client needs uv and the Modal account. The old patched client remains in git history at `6b93ff1`.

## Deploy the private server

```sh
# Only needed once per workspace. Downloads 146.7 GB of verified weights on CPU.
uv run modal run weights.py::cache
uv run modal deploy server.py::app
# Optional paid health and socket check. Does not read the microphone or screen.
uv run connect.py --check
```

The service is `glint-neo-drive` in the selected workspace. It scales to zero, accepts one active conversation and uses an authenticated web server. Startup, active time and the idle window are billable. A session can take minutes to start from cold. `uv run modal app stop glint-neo-drive` removes the deployment and keeps the model and compiler volumes.

The build checks both the [source archive](https://github.com/Skywalker-yqz/Skydive-Neo/tree/aabcd1e0e9033a4f63216bbdd80cfabbf0b95c7a) and the [weight revision](https://huggingface.co/Skywalker0410/Skydive-Neo/tree/0e0263f01c6c7659a3cb57891f8c138224345acc/oss). The server replaces a slow one-patch convolution with the equivalent flattened linear projection. The pinned integration in [install.py](neo_drive/install.py) exposes the native duplex outputs, substitutes the Drive harness, and starts the WebSocket server after the original TP warmup. The Mac icon comes from the same upstream revision. See [upstream attribution](https://github.com/Skywalker-yqz/Skydive-Neo/blob/aabcd1e0e9033a4f63216bbdd80cfabbf0b95c7a/LICENSES.md).

## How the stream works

1. The Mac converts every microphone buffer to 16 kHz mono PCM16 and sends 40 ms packets. ScreenCaptureKit captures the main display at up to 1280 pixels on the long edge roughly four times per second. It excludes Neo. Input and screen capture stay independent.
2. The hearing worker advances the native Qwen3-Omni and CAM++ path in 240 ms steps, with 90 ms of lookahead. If the worker falls behind, it processes up to four steps already in the queue together and returns each decision in order. It publishes the four-way probabilities, end probability and target-speaker probability while the decoder is running. It rebases bounded acoustic caches with overlap to avoid keeping every sample forever.
3. The four-way head selects hold, end, background or interrupt. An end following speech submits the accumulated encoded features. Repeated isolated ends submit nothing. A model interrupt invalidates pending work immediately. The decoder drains an in-flight computation and discards its result. Rollback uses Neo’s saved state when available. An interrupted first step can require a clean model context.
4. During speech the server can pre-encode the screen. It reuses that work only for identical JPEG bytes in the same context. The Qwen4 decoder receives the audio features and latest image. A single validated public tool call can request mouse, keyboard, text, wait or observation. A final reply or completion ends the action loop. Only the model’s explicit continuation flag resumes a task after a reply.
5. The client acknowledges a posted input, observation or failure. It captures a new frame **after** the acknowledgement before the next step. A posted event only proves delivery to the OS. The model inspects the image to decide what happened.

The versioned [protocol](neo_drive/protocol.py) uses a WebSocket at `/v1/drive`. A binary audio message contains `A`, a big-endian UInt64 sequence and little-endian PCM. A frame contains `F`, its own UInt64 sequence, the UInt64 ID of the last acknowledged action, and a JPEG. An identical recapture can use a 17-byte `R` reference in the same frame sequence. An acknowledgement always invalidates this cache. Sequences start at one. Results include the action ID, frame ID, epoch and status. Cancellation advances the epoch. Invalid sequences, excessive backlog, failed capture, expired sessions and lost connections stop the stream.

## Reproduce the checks and training

The [evaluation guide](evals/README.md) covers offline desktop tasks, interaction, grounding, safety probes and timing. It runs in isolation without connecting the Mac client. Read the [measured results and limits](results/evaluation/README.md) before granting desktop control. The current model clicked through explicit warnings during testing.

```sh
uv run --with torch python -m pytest -q
swift test --package-path mac
uv run python -m neo_drive.fixtures artifacts/synthetic
# Optional paid CPU checks for the authenticated transport and training inputs.
uv run python transport_check.py
uv run python study.py --workspace "$MODAL_PROFILE"
# Explicitly reserves two H100s for one isolated sandbox, capped at 19 minutes.
uv run python study.py --workspace "$MODAL_PROFILE" --gpu
```

The local tests use a simulated model and intercept CGEvents before posting. The Swift loopback test runs through pytest on macOS. Fixtures use macOS `say` and `afconvert` to generate English speech and Pillow to draw screens. Only the two selected readouts and synthetic test results are included. Generated audio, base weights, diagnostic logs, signing material and billing profiles stay outside git.

The CPU preflight checks all media and passes the shortcut episodes through upstream’s training input validator. The GPU study reads the existing checkpoint and kernel volumes read-only and binds only loopback inside a network-isolated sandbox. It compares mixed INT4/INT8 experts with all-INT4 experts if the first run leaves enough time. The measurement of decoder quality uses known speech boundaries. The separate real-time replay uses the model’s own boundaries and a simulated action recipient.

Set `--seconds` to cap one GPU reservation including startup. Each invocation has its own cost. An independent `--gpu --int4-only` run uses the last matching local readouts or the checked-in pair. GPU runs save synthetic reports and readouts to the private `glint-neo-study-results` volume in a per-run directory, then download them to `artifacts/results`. If the connection drops, use the recovery command printed before startup to retrieve saved files without launching a GPU. The live deployment has no access to this volume.

The [training code](neo_drive/training.py) updates the native four-way readout on frozen 512-dimensional hearing features. One learned bias vector gives it the session’s busy state. A second experiment teacher-forces correct key arrays and fits sparse changes to the corresponding existing Qwen output rows. No secondary runtime classifier or per-command substitutions are added. Training and evaluation speakers are disjoint. The data are synthetic, so a good outcome here does not establish reliability on real microphones, accents or overlapping voices.

The service loads [joint.npz](checkpoints/joint.npz) by default. To use only the speech update, deploy with `NEO_DUPLEX_HEAD=checkpoints/duplex.npz uv run modal deploy server.py::app`. Use `NEO_DUPLEX_HEAD=stock` to disable both updates. A fresh study always starts with the original weights. The experimental expanded hearing cache stays off in the service because it failed a probability comparison.
