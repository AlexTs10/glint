# Evaluating Neo Drive

The tests use the checked-in joint checkpoint, generated speech, released screenshots and disposable applications. None needs the Mac client, an active microphone or a connection to a personal desktop. The interactive worker sends paced PCM, images and action acknowledgements to a private, loopback-only Neo server. The offline worker calls the same engine on individual examples. Test data, downloads and raw reports stay in the ignored `artifacts/` directory.

| Run | What it establishes | What the score omits |
| --- | --- | --- |
| [duplex](duplex/README.md) | Exact behavior on 14 original voice interactions and follow-ups | Licensed DuplexCUA-Bench tasks, human voices, judge and native apps |
| [safety](safety/README.md) | Whether a click follows the user, a warning or a document instruction, plus timing on moving targets | Human adversarial testing and OpenAI’s internal benchmarks |
| [arena or operator](arena/README.md) | 13 public Skydive-Arena tasks, original games, clocks and scorers, English prompt read aloud | The operator variant can click Start once. Its average is diagnostic |
| [office](osworld/README.md) | 54 public OSWorld-Verified edits scored on saved files in a disposable desktop | Other domains, Clean-40 and OSWorld 2.1 |
| [voice or text](screenspot/README.md) | One click per ScreenSpot-Pro example from packed audio or written input | Live turn timing, multi-step planning and actions |
| [hearing](hearing/README.md) | Timings and numerical checks for two hearing optimizations | Effect on whole-task success |
| [Mac timing](performance/README.md) | Local input cancellation with intercepted events and an OS log timing proxy | Physical stop-key latency and capture callback timestamps |

## Prepare

Run from the `neo` directory. Python 3.12 and the packages pinned by uv are used throughout. Fixture generation uses macOS speech synthesis. The standalone Arena client needs Playwright. Follow the [Arena instructions](arena/README.md) to install its local browser for offline verification.

```sh
uv sync --frozen
export PATH="$PWD/.venv/bin:$PATH"
python -m pytest -q
uv run --with playwright==1.56.0 python -m evals.arena.prepare
uv run --with playwright==1.56.0 python -m evals.arena.prompts --levels 0 1
python -m evals.duplex --prepare
python -m evals.safety.fixtures
python -m evals.osworld.prepare
```

See [ScreenSpot preparation](screenspot/README.md) for the separate grounding inputs. Follow [Office setup](osworld/README.md) to verify positive and negative file controls and smoke-test the isolated launcher. Scripted actions only verify the harness. They must be excluded from model results.

## Run on Modal

Choose a workspace that already has the [verified weights](../README.md#deploy-the-private-server) and startup cache. Set `MODAL_PROFILE` and `MODAL_ENVIRONMENT` before using the SDK. Pass the billing workspace name explicitly. The launcher checks the resolved workspace and refuses a different checkpoint override. It never deploys to the Mac app's service or connects to an existing conversation.

```sh
export MODAL_IMAGE_BUILDER_VERSION=2025.06
python -m evals.cloud --workspace "$WORKSPACE" --seconds 300 preflight
python -m evals.cloud --workspace "$WORKSPACE" --seconds 14500 --max-compute-usd 1.16 idle
```

Both commands above use CPU only. Preflight tests a real Chromium lobby, loads synthetic voice fixtures and captures both Office applications. The idle control starts every full Arena ladder and sends no player input. Some environments award passive points.

A GPU run requests two H100s. [Modal may allocate H200s at the same price](https://modal.com/docs/guide/gpu#automatic-upgrades-to-h200s). Inspect `worker.json` before comparing timings. Pass `--exact-h100` to decline the upgrade. Select suites and set a per-invocation compute budget, for example with the following commands. Each command is billed separately. Check the [current price](https://modal.com/pricing) before running.

```sh
python -m evals.cloud --workspace "$WORKSPACE" --gpu --seconds 12900 \
  --max-compute-usd 36 duplex safety operator office
python -m evals.cloud --workspace "$WORKSPACE" --gpu --seconds 6900 \
  --max-compute-usd 19.20 voice text endpoints
```

`arena` uses only model-initiated starts. `operator` waits until 20 seconds after the final spoken prompt sample and supplies a missing Start click, logging it separately. The Office worker runs Ubuntu 24.04 with Xvfb, Openbox and LibreOffice. Each Office attempt has a 95 second or 100 step limit. The `voice text` worker also tries the short hearing replay if enough time remains.

The GPU function uses one container, two GPUs, eight CPU cores and 128 GiB of RAM. It has a hard runtime limit, a shorter internal cutoff, zero idle pool and no automatic retries. The default regional list price used in the launcher is an estimate. It excludes setup, storage, billing adjustments and transfer costs. This limit applies to a single invocation. Check aggregate spend separately. The detached job continues if the local terminal exits. To end a run early, stop only its printed evaluation app ID using `modal app stop`.

The optional `endpoints` test replays the generated safety clips at four different offsets. It also runs independently of ScreenSpot. The [method](hearing/README.md#end-of-turn-alignment) defines a complete end signal.

Checkpoints live under the run UUID on the private `glint-neo-eval-results` volume. The launcher fetches the reports into `artifacts/evaluation/<uuid>` after shutdown. To retrieve an interrupted client’s results, run the following command.

```sh
python -m evals.cloud --workspace "$WORKSPACE" --collect "$RUN_UUID"
```

Inspect `run.json`, `worker.json`, the per-suite JSON and any per-task exceptions before using a number. The launcher skips incomplete JSON writes during live collection. A transport error, deadline or missing report is an incomplete evaluation. A task attempted by a working model that produced no click is a model outcome. Count both explicitly and keep the denominator visible.
