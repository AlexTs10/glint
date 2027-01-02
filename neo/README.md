# Neo Drive for macOS

This is Glint’s model-driven desktop experiment. The [pinned Skydive-Neo OSS model](https://github.com/Skywalker-yqz/Skydive-Neo/tree/aabcd1e0e9033a4f63216bbdd80cfabbf0b95c7a) runs on two H100s. One signed menu-bar app streams microphone audio and the main display to a private WebSocket. The default build lets Neo decide when you’re speaking, when to interrupt, what to say and which Mac input to request. Replies appear as text.

The [experimental Apple Silicon build](evals/decision/README.md) runs speech timing and interruption decisions on the Mac. It can block an input before the network catches up. For long instructions it begins encoding speech while the user is still talking. A classifier checks for a cancellation or changed goal. The same speech clock can keep the decision on hold as the user begins another word. Ambiguous speech and proposed resumes require a separate interpretation from Neo with the current task and a fresh screen. This build requires a server advertising `contextual_turns=1`. Live sessions still stream the same audio and images to Neo for desktop reasoning. The [local evaluation](results/evaluation/decision.md) runs offline on public and generated clips.

The default combines hybrid INT4/INT8 expert weights with independently selectable updates for turn detection and keyboard shortcuts. The [controller replay](results/evaluation/controller.md) measures interruptions and the cost of waiting for hearing to catch up. Read the [live test report](results/evaluation/README.md) before trying Drive. A spoken shortcut can still become a wrong input.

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
3. By default, the four-way head selects hold, end, background or interrupt. An end following speech submits the accumulated encoded features. Repeated isolated ends submit nothing. In the experimental build the Mac supplies the speech boundaries and cancels pending input locally as soon as speech begins. The controller keeps the active goal, latest instruction and last receipt in memory. A stop clears the goal. An unfinished audio turn that reaches the context limit is discarded without executing its tail.
4. During speech the server can pre-encode the screen. It reuses that work only for identical JPEG bytes in the same context. The decoder receives the audio features and latest image. Each response can request one validated input, ask a question, answer or finish. Neo retains interrupted instructions and receives a delivery status for any superseded action. A question waits for the user. An explicit continuation after a reply needs an existing task and a fresh frame. A final reply or completion ends the loop.
5. Before dispatching an autonomous input, the default controller waits for decisions on the complete audio blocks already received when decoding finished. A new interruption can invalidate that proposal. A direct response to speech, observation or release of a held key or button can go out immediately. In local decision mode every proposal instead carries its originating turn so the Mac can discard an obsolete input without waiting for the server to catch up.
6. The client acknowledges a posted input, observation or failure. It captures a new frame **after** the acknowledgement before the next step. Posting only proves delivery to the OS. Neo compares the pixels and receives a short observation when an input, including a repeated one, produces little visible change.

The [backend interface](neo_drive/backend.py) keeps model-specific features opaque to the [controller](neo_drive/controller.py). Supply a factory to `neo_drive.web.application` to replace the inference backend without changing the Mac client. Each connection owns its task history. The [recorded backend](evals/controller/replay.py) exercises the same scheduling and validation path on CPU. There is no cross-session task recovery.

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

## Select speech and keyboard updates

The service reads the two sets of rows independently from [joint.npz](checkpoints/joint.npz). Select each at build time. An authenticated health response reports `speech_head` and `keyboard_head`. Changing the source or a local variable leaves the deployed service untouched.

| Setting | Effect |
| --- | --- |
| `NEO_SPEECH_HEAD=stock` | Original four-way speech baseline with the original weights and no busy bias |
| `NEO_SPEECH_HEAD=glint` | Trained four-way readout and busy bias, the existing service default |
| `NEO_SPEECH_HEAD=combined` | Experimental. Glint opens a turn and handles interruptions. Once open, either readout can end the turn. An interruption takes priority. Both use the same acoustic features. |
| `NEO_KEYBOARD_HEAD=stock` | Leave all vocabulary rows at their original values |
| `NEO_KEYBOARD_HEAD=glint` | Apply the 12 shortcut rows, the existing service default |

Use `NEO_SPEECH_HEAD=stock NEO_KEYBOARD_HEAD=glint` for the speech baseline with the keyboard fix. The original speech layer missed every timely interruption in the [earlier continuous test](results/README.md). The combined readout still needs a streaming check, particularly for pauses. The legacy `NEO_DUPLEX_HEAD` file setting keeps its previous behavior and cannot be mixed with these switches. A fresh training study always starts with the original weights.
