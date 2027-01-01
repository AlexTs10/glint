# OSWorld desktop evaluations for Neo Drive

The runnable subset covers 36 Calc and 18 Impress file edits with English speech. Each task gets a new 1920 × 1080 Xvfb desktop, an empty LibreOffice profile and a copy of the input document. Neo receives only the desktop frames and synthetic PCM over Drive v1. A fixed executor applies structured input events inside Xvfb. The upstream file metric scores the saved document after the session closes.

This is an **adapted offline Office subset**. Report the task count and the mean of the official fractional file rewards for the scored tasks. The Debian desktop, action timing, synthesized prompts and task selection differ from the official Ubuntu environment. A "done" reply does not establish success. Reports keep errors and coverage against all 361 historical tasks. Other applications, web interactions, account-dependent workflows and unreviewed cases stay outside the allowlist.

## Prepare from `glint/neo`

```sh
.venv/bin/python -m evals.osworld.prepare
.venv/bin/python -m evals.osworld.audit --calls
.venv/bin/python -m pytest -q evals/osworld/test_osworld.py
```

Preparation uses macOS `say` with Samantha at 170 words/minute and `afconvert` to produce 16 kHz mono WAVs. It downloads the pinned public cases, reference files and unmodified scorer modules into the ignored `artifacts/osworld/` directory. The ~113 MiB bundle includes an inventory of 361 IDs and a 54-case manifest with checksums. No real desktop, microphone or user accounts are involved.

Run positive and negative controls in an independent Python 3.12 environment. The upstream scorer uses a different NumPy version from the production server.

```sh
uv venv --python 3.12 artifacts/osworld/.venv
uv pip install --python artifacts/osworld/.venv/bin/python -r evals/osworld/requirements.txt
artifacts/osworld/.venv/bin/python -m evals.osworld.scoring
```

The unchanged files should score zero. Fifty supplied references are positive controls. Four Impress tasks measure movement relative to a baseline. The control test separately moves the appropriate title, table or picture before scoring those four. This test never drives a model. Its results go to `artifacts/osworld/controls.json`.

## Local CPU worker

```sh
sh evals/osworld/build.sh
.venv/bin/python -m evals.osworld.local --smoke --out artifacts/osworld/smoke.json
.venv/bin/python -m evals.osworld.local --url http://127.0.0.1:18710/v1/drive \
  --out artifacts/osworld/office.json --steps 100 --seconds 180
```

The Docker build sends only the Dockerfile and public dependency list. Evaluation creates a disposable worker with two CPUs, 4 GiB, no GPU, no host mounts and `--network=none`. Only the benchmark code and fixture files are copied in. A stdio relay connects each new WebSocket to the selected host loopback port using `docker exec`. The app runs unprivileged and sees the input file in its own home directory. The launcher copies out a JSON report, then removes only the container it created.

Use a dedicated Drive endpoint with no active desktop session. The smoke command starts its own loopback scripted policy and checks one transpose and one untouched slide deck. It requires no model. For a smaller real run, use `--id 73c99fb9 --id 51b11269 --id 9cf05d24 --steps 20 --seconds 60 --fail-fast`. With no IDs, the launcher alternates Calc and Impress tasks in manifest order, then finishes the remaining Calc tasks. A prefix selected by `--limit` is a convenience sample.

Inside an already disposable Linux sandbox with the same dependencies and copied bundle, run `python -m evals.osworld --isolated --url http://127.0.0.1:18710/v1/drive --out /reports/osworld.json`. This requires a headless worker isolated from user files, secrets, the host desktop and public networks. The program refuses inherited X11 and Wayland displays.

### Interpretation

- `first_action_after_speech_ms` measures when the client received the first action that posted input relative to the end of the synthetic waveform. Negative values indicate overlap. Waiting, taking screenshots and replying are excluded. `first_applied_after_speech_ms` includes dispatch and a 35 ms window for the UI to respond.
- `xvfb_capture_and_jpeg_median_ms` measures the isolated Linux capture path. macOS capture has a separate latency budget.
- Audio is paced in 40 ms packets. The first packet goes out at 40 ms and each subsequent packet at the end of its audio interval. Desktop observations refresh approximately every 240 ms and immediately after an action. Unchanged images use a reference packet. `steps` counts all action requests, while `posted` counts applied input. Command shortcuts map to Control. Separate key down/up events support Control and Shift. Unsupported shortcuts stop the attempt and remain visible.
- All 54 source tasks activate the document and send Control-S during evaluation. The worker does the same when the original document remains open and can receive input. The model can leave its edits open. If it closes the document, discards changes or leaves a blocking dialog, only the file already on disk can be scored. `evaluation_save_posted` records whether the harness sent the shortcut. That shortcut does not count as a model action.
- `duration_s` starts with streaming after server readiness. Every run has explicit step and wall-time limits. Exit reasons, infra errors and model failures remain separate. The launcher stores action kinds and times without model text, typed content or recordings.

## Public sources and reproducibility

The [historical no-Drive task list](https://github.com/xlang-ai/OSWorld/blob/befe99dfe8a1e070e073daa3b83bca4cb0f851da/evaluation_examples/test_nogdrive.json) exactly matches all 361 short IDs in the [authors’ score export](https://huggingface.co/Skywalker0410/Skydive-Neo-evallog/blob/6dd8fb5b407a11cb9561ce9065ff4ad05b64d587/scores.csv). One live web task was later retired. The subset uses [pinned OSWorld task definitions and metrics](https://github.com/xlang-ai/OSWorld/tree/d8fa07996d58e6d0b88932502716d91b6feb3f6a) and [pinned public file assets](https://huggingface.co/datasets/xlangai/ubuntu_osworld_file_cache/tree/e28460ae734cb1b33901d232cef8747c20ccd677). Their original terms apply.

The audit reproduces eight published run averages and verifies the [OSWorld 2.1 release manifest](https://github.com/xlang-ai/OSWorld-V2/blob/osworld-v2.1/benchmark_releases/osworld-v2.1.json). With `--calls`, it additionally checks SHA-256 digests and measures the same 64 task IDs across all three published OSS configurations, using the original selected attempt. First request and subsequent requests are separated. The recorded server field measures post-speech or per-step time, distinct from client latency or time to actual desktop input. The original runs used different token limits, sampling and infrastructure. The comparisons are observational.

[Clean-40](https://arxiv.org/abs/2612.36607) is based on a specific speech audit of 64 tasks. The [public archive](https://huggingface.co/Skywalker0410/Skydive-Neo-evallog/blob/main/DATA.md) omits audio and provides no Clean-40 membership file. Retain the original audited mapping and audio as prerequisites for comparable results. Regenerating 40 prompts would define a different evaluation.

## Compare the feedback functions

The [synthetic comparison](../../results/evaluation/desktop.md#what-the-model-hears-back-after-a-repeated-action) needs a local copy of the [pinned source](https://github.com/Skywalker-yqz/Skydive-Neo/tree/aabcd1e0e9033a4f63216bbdd80cfabbf0b95c7a) and CPU PyTorch. From the Neo directory run `python -m evals.osworld.feedback "$NEO_UPSTREAM"` in a fresh process. The script validates both source hashes, stages only those two files, substitutes unused GPU dependencies, and invokes the classification and screen feedback methods with synthetic pixel tensors. The tokenizer returns its input for categorization. No socket, model, desktop, files from a task or input events are used.

## Full OSWorld 2.1 prerequisites

The release contains 108 task hashes. Obtain authorized access to the [task classes](https://huggingface.co/datasets/xlangai/osworld_v2_tasks) and [complete assets](https://huggingface.co/datasets/xlangai/osworld_v2_assets_gated), then follow the [official release instructions](https://github.com/xlang-ai/OSWorld-V2/tree/osworld-v2.1). Pin `osworld-v2.1` for the controller, tasks, assets and self-hosted web services. The official Docker provider uses a 14.89 GB x86 Ubuntu image. The full suite also requires the isolated website and GitLab services. Before executing reviewed cases, verify the local class files using `python -m evals.osworld.audit --tasks /path/to/evaluation_examples/task_class`. The audit reads hashes only, executes no task code and reports missing or mismatched files. A clean audit verifies input integrity and does not produce a model score.

## Check coverage of the historical 361

After preparing the bundle and scorer environment, run `artifacts/osworld/.venv/bin/python -m evals.osworld.coverage --check-candidate`. The audit compares all 361 definitions, released file metadata and initial-frame entries, and records the first unsatisfied worker requirement for each excluded task. It verifies all 108 files used as initial states or references against the upstream catalog. The [aggregate table](../../results/evaluation/coverage.json) excludes the per-task inventory in `artifacts/osworld/coverage/manifest.json`.

The archive has one [retired live task](https://github.com/xlang-ai/OSWorld/issues/607). An additional Impress fixture passed its scorer controls after the evaluation subset was fixed. It stays out of that run. Static screenshots of other models' trajectories do not contain the changing desktop and outcome of a Neo attempt.
