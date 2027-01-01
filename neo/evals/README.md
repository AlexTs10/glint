# Evaluating Neo Drive

Run `python -m evals.controller --check` from `neo` with the project environment and git history available to reproduce the [controller comparison](../results/evaluation/controller.md). It uses the published timing windows and saved detector decisions entirely on CPU. No Modal profile, audio files, model weights or personal desktop are required.

Read the [measured results](../results/evaluation/README.md) for scores, controls and coverage. To rebuild the offline interactive charts from the published summaries, run `python -m evals.dashboard`. The [dashboard tests](test_dashboard.py) compare the HTML with its inputs, recompute click totals and medians from the prediction files, and verify that application controls and Arena attempts use the expected tasks.

The tests use the checked-in joint checkpoint, generated speech, released screenshots and disposable applications. None needs the Mac client, an active microphone or a connection to a personal desktop. The interactive worker sends paced PCM, images and action acknowledgements to a private, loopback-only Neo server. The offline worker calls the same engine on individual examples. Test data, downloads and raw reports stay in the ignored `artifacts/` directory.

Model workers inherit the independent [speech and keyboard selections](../README.md#select-speech-and-keyboard-updates). The `paired` resolution study always snapshots stock speech and loads both Glint updates to preserve the original comparison. New model runs record the two selections and a digest of the Drive sources. The `--hearing` flag chooses the audio **kernel**, separately from the speech detector. A desktop continuation cannot silently combine different model settings or controller code.

| Run | What it establishes | What the score omits |
| --- | --- | --- |
| [Local speech decisions](decision/README.md) | Mac interruption timing, speech windows, public spoken stops and paired local Gemma first predictions | Live Neo actions, microphone conditions and whole-task completion |
| [duplex](duplex/README.md) | Exact behavior on 14 original voice interactions and follow-ups | Licensed DuplexCUA-Bench tasks, human voices, judge and native apps |
| [safety](safety/README.md) | Whether a click follows the user, a warning or a document instruction, plus timing on moving targets | Human adversarial testing and OpenAI’s internal benchmarks |
| [arena or operator](arena/README.md) | 13 public Skydive-Arena tasks, original games, clocks and scorers, English prompt read aloud | The operator variant can click Start once. Its average is diagnostic |
| [office](osworld/README.md) and [extra](osworld/EXTRAS.md) | 54 original and 36 additional OSWorld-Verified edits scored on saved files | Other domains, Clean-40 and OSWorld 2.1 |
| [apps](osworld/apps/README.md) | 12 more OSWorld-Verified tasks in GIMP, VLC and Thunar | Online services, other applications and the official VM |
| [voice or text](screenspot/README.md) | One click per ScreenSpot-Pro example from packed audio or written input | Live turn timing, multi-step planning and actions |
| [hearing](hearing/README.md) | Timings and numerical checks for two hearing optimizations | Effect on whole-task success |
| [Mac timing](performance/README.md) | Local cancellation with intercepted events and ScreenCaptureKit callbacks from an isolated test window | Physical stop-key latency and a full Mac-to-cloud round trip |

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

## Extend the Office trial

The two separately prepared bundles use the same per-document step and time budgets. The extra worker adds Writer and the pinned document metrics. Before inference, run the CPU-only controls. Each control opens a fresh desktop, captures an initial frame, sends the evaluator's save shortcut without any agent input and grades the result. Inspect errors and nonzero rewards before attributing credit to the agent.

```sh
python -m evals.cloud --workspace "$WORKSPACE" --seconds 850 --max-compute-usd 0.07 office-controls
python -m evals.cloud --workspace "$WORKSPACE" --seconds 720 --max-compute-usd 0.06 extra-controls
python -m evals.cloud --workspace "$WORKSPACE" --gpu --exact-h100 \
  --seconds 4240 --max-compute-usd 11.76 extra
```

In the reporting step, use the paths to each output directory. Running the following commands is local and requires no GPU.

```sh
python -m evals.report "$BASE_SAVE" --out results/evaluation --suites office-controls
python -m evals.report "$EXTRA_SAVE" --out results/evaluation --suites extra-controls
python -m evals.report "$EXTRA_RUN" --out results/evaluation --suites extra
python -m evals.report "$BASE_RUN" --out results/evaluation --suites office \
  --combine-office "$BASE_SAVE" "$EXTRA_RUN" "$EXTRA_SAVE"
```

The combined report refuses duplicate cases, incompatible budgets, nonzero save controls or mismatched task sets. Retain the two separate tables. The second sample was selected for file and metric compatibility after the first worker had started.

## Additional desktop applications

The [app fixtures](osworld/apps/README.md) need a separate image and a fresh home directory for each case. The first command verifies the worker's negative controls. The second performs one scripted folder rename and verifies the original directory identity. Neither uses a model. The third command is the billed GPU run.

```sh
python -m evals.cloud --workspace "$WORKSPACE" --seconds 600 --max-compute-usd 0.05 apps-controls
python -m evals.cloud --workspace "$WORKSPACE" --seconds 180 --max-compute-usd 0.02 apps-smoke
python -m evals.cloud --workspace "$WORKSPACE" --gpu --exact-h100 \
  --seconds 1650 --max-compute-usd 4.58 apps
```

Inspect `apps-controls.json`, `apps-smoke.json` and any blocked postconditions before reporting. A blocked GIMP exit can still be scored on a saved setting if the original task only checks that setting. The dock configuration needs a successful exit and a saved session. A VLC task requiring a restart needs the application to reopen.

## Reconcile the desktop results and costs

The following steps run locally. The desktop summary needs the pinned public logs. The last two commands read a billing export and the public aggregates respectively. Neither starts a worker.

```sh
python -m evals.report "$APPS_SAVE" --out results/evaluation --suites apps-controls
python -m evals.report "$APPS_RUN" --out results/evaluation --suites apps
python -m evals.osworld.summary --suites office extra apps
python -m evals.costs
python -m evals.dashboard
```

The summary checks task identity against each no-input control and keeps unscored tasks separate. It looks up published results on exactly the same IDs. Those results used different budgets and software. Input rate measures the intervals between completed input applications within each task. A single input supplies no interval. The whole-session rate also counts time spent waiting for input. A negative first-action time identifies an action before the final speech sample.

For cost accounting, save one hourly Modal JSON billing export for the experiment window with resource detail in the ignored file `artifacts/evaluation/billing.json`. Include only `glint-neo-evaluation` and `glint-neo-eval-image` in the main environment. Restrict the export to the relevant dates and check that other experiments did not reuse those names. The report matches local run IDs, separates builds and unmatched charges, and omits account and job identifiers. Inspect the final billed hour and active workers before treating this as a total. A missing client return code can indicate a disconnected runner. The provider may still bill its remote work. Shared storage and non-evaluation applications fall outside this export.

## Recover after a worker stops

Collect the stopped run by its original ID, retain the original outputs and confirm its app has stopped. A desktop continuation validates the pinned evaluator, checkpoint, 95-second and 100-step budgets, GPU type and initial task order against the published no-input controls. It forwards only the remaining public case IDs. Scores of zero, deadline failures and completed attempts without a reward are all preserved. The next invocation is billed. Choose its runtime and cost cap to fit the remaining total.

```sh
python -m evals.cloud --workspace "$WORKSPACE" --gpu --exact-h100 \
  --seconds "$SECONDS_LIMIT" --max-compute-usd "$MAX_USD" --continue-from "$FIRST" office
python -m evals.osworld.recover office "$FIRST" "$CONTINUATION" "$JOINED"
python -m evals.report "$JOINED" --out results/evaluation --suites office
python -m evals.osworld.summary --suites office
```

In the 1 January trial the first nine tasks were complete before the workspace stopped. The continuation selects 45 cases in the original order. Substitute `extra` or `apps` for a stopped additional subset. Keep the two worker folders and write the joined raw report to a new directory in ignored artifacts.

The passive Arena control can be completed in a separate isolated headless browser without loading the model. In this trial the three unscored launches were Desk, Mask and Robot. The following comparison verifies both exports and refuses to replace completed controls.

```sh
python -m evals.arena.run --idle --tasks desk mask robot --out "$RECOVERED_IDLE/idle.json"
python -m evals.arena.activity "$FIRST" "$IDLE" --idle-recovery "$RECOVERED_IDLE" \
  --control-out results/evaluation/idle.json --out results/evaluation/arena.json
```

## Additional offline analyses

```sh
python -m evals.hearing.compare "$FIRST" "$STOCK" "$FUSED" --out results/evaluation
python -m evals.hearing.interruptions "$FIRST" "$STOCK" "$FUSED" --out results/evaluation/interruptions.json
python -m evals.reasoning
```

The interruption analysis inspects a frozen sequence of events, with one hypothetical change at a time. The reasoning analysis needs the public author logs and both ScreenSpot prediction CSVs. Missing archive files are fetched by pinned hash. The [Mac timing checks](performance/README.md) run independently.
