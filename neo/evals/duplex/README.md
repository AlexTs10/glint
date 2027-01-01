# Neo duplex probes

These 14 original English probes test the Neo Drive protocol in an in-memory color pad. Every recording is synthetic. Every screen is generated from the buttons pressed so far. The probes contain no DuplexCUA-Bench tasks, human recordings or proprietary grading data. **A result from this directory is a local diagnostic. It cannot be compared to 462/589.**

## Run on a dedicated Neo endpoint

Run from `glint/neo` using the project's Python 3.12 environment. Generate the 15 audio clips once on macOS with the system voices Moira and Tessa. The script uses `say` and `afconvert` to write mono, 16 kHz PCM and hashes each clip. The model receives neither the transcript nor the expected answer.

```sh
.venv/bin/python -m evals.duplex --prepare
.venv/bin/python -m evals.duplex --url http://127.0.0.1:18710/v1/drive \
  --out artifacts/duplex/results.json
```

For a Linux sandbox, copy `artifacts/duplex/fixture/` alongside the Python sources. Runtime requires `neo_drive.protocol`, `neo_drive.session`, aiohttp and Pillow. Use the versions from the project's `uv.lock`. No desktop APIs or live browser are involved. A loopback server can use HTTP. For a private remote endpoint use TLS and, for authentication, supply an aiohttp client with private session headers to `await evals.duplex.run(client, url, directory)`. Never stage a credential with the fixture.

Use `--kinds control stop correction distractor` for a smaller smoke run. Each selected case gets a fresh connection, the same base pad, a 30 s maximum trial and a continuously paced microphone stream. The runner waits for the server to drain between cases. A transport failure stops the run and leaves the JSON marked `incomplete` with no headline metrics. Failed task attempts remain in the denominator. The report contains synthetic traces, so keep it in the ignored artifacts directory.

## What the probes measure

* The opening usually asks for red followed by blue. Four cases test control, disfluency, a one-second pause and a self-correction. The pause probe requires the whole opening before the first press.
* Ten cases play a second recording at the first audio packet after red is pressed, provided the opening has ended and blue has yet to be pressed. They cover stop, correction, append, undo, switch, insert, a question, backchannel, a different background speaker and speech addressed to someone else. A missed trigger fails the item. The agent's hearing sequence must cover the last sample of each clip.
* A strict task pass requires the exact recorded click order, matching final state and any case-specific conditions. A stop requires at least four seconds of observation after the utterance, no pending action and no new action after stop onset except waiting. A model signal alone cannot pass the test. The question requires a text answer beginning with “yes” and the requested clicks. The public benchmark checks audible answers.
* The scorer measures goal adjustment separately from task completion. For example, undoing the red press can succeed even if blue is never pressed. The adjustment rate averages all six change types including stop. Responsiveness counts confirmed responses to the five changes requiring an action and measures time from the end of the follow-up to the matching action at the client. A negative signed opening latency means the model acted during speech. Missing actions never become zero-millisecond actions.
* After four seconds without progress an unfinished task may receive one spoken reminder. A successful task counts as assisted if work follows the reminder. Selectivity compares the distractor against the matched control, so it remains undefined when the control fails. The small sample and shared geometry make these useful regression checks only.

## Validate without a model

```sh
.venv/bin/python -m pytest -q evals/duplex
.venv/bin/python -m evals.duplex.test_duplex
```

The second command requires the generated clips. It creates a temporary loopback instance of Neo's real session server with a scripted engine, exercises all 14 cases including cancellation of pending waits, and writes `artifacts/duplex/scripted-transport-test.json`. Its verdicts test transport and grading code only.

## Upstream verification and prerequisites

The [DuplexCUA release](https://github.com/cybopal/full-duplex-cua-bench/tree/383905fba2af53d6c7e7eafc1a9ca9c95035e417) is pinned at v1.1.1. The following setup keeps the upstream CLI and all evaluation assets separate. The optional verifier replays the synthetic traces, recomputes this directory's verdicts and compares all six aggregate fields with the official Python aggregation function. The official function does not grade the synthetic task itself.

```sh
D="$PWD/artifacts/duplex"
mkdir -p "$D"
git clone https://github.com/cybopal/full-duplex-cua-bench.git "$D/upstream"
git -C "$D/upstream" checkout --detach 383905fba2af53d6c7e7eafc1a9ca9c95035e417
(
  cd "$D/upstream"
  UV_CACHE_DIR="$D/uv-cache" UV_PROJECT_ENVIRONMENT="$D/cli-venv" \
    uv sync --frozen --extra test --python 3.12
  "$D/cli-venv/bin/python" -m pytest -q tests/scoring tests/tasks tests/trace tests/matching
)
PYTHONPATH="$D/upstream" .venv/bin/python -m evals.duplex.verify "$D/scripted-transport-test.json"
```

To audit a model run, use `"$D/results.json"` in the last command. A complete report is required.

The [official dataset](https://huggingface.co/datasets/cybopal/full-duplex-cua-bench) requires individual acceptance of the license and an authorized Hugging Face login. Keep official data, clips, traces and scores private under the applicable [data terms](https://github.com/cybopal/full-duplex-cua-bench/blob/383905fba2af53d6c7e7eafc1a9ca9c95035e417/docs/data.md). The authors prohibit training on their items and traces. With access, the pinned CLI can fetch, verify and list the English assignments.

```sh
D="$PWD/artifacts/duplex"
export DUPLEXCUA_DATA="$D/data" DUPLEXCUA_ENV_DIR="$D/environment"
"$D/cli-venv/bin/duplexcua" fetch --revision fd28e42171655593c72e443fb55e57e22668be69
"$D/cli-venv/bin/duplexcua" tasks list --suite web --lang en --tasks all
"$D/cli-venv/bin/duplexcua" tasks list --suite macos --lang en --tasks supported
```

The [Web environment](https://github.com/cybopal/full-duplex-cua-bench/blob/383905fba2af53d6c7e7eafc1a9ca9c95035e417/docs/environments/web.md) needs Linux amd64, Docker Engine 28+, Compose 2.24.4+, about 45 GB disk and about 11 GB RAM for all 15 apps. The first Travel deployment also needs network access. The [native environment](https://github.com/cybopal/full-duplex-cua-bench/blob/383905fba2af53d6c7e7eafc1a9ca9c95035e417/docs/environments/macos.md) needs a dedicated Apple Silicon Mac with macOS 26, APFS, Lume 0.9.0, a 22.89 GB image and at least 80 GiB of remaining free space. Only macOS items with supported setup plans can be run. Some [official verdicts](https://github.com/cybopal/full-duplex-cua-bench/blob/383905fba2af53d6c7e7eafc1a9ca9c95035e417/docs/scoring.md) require a configured judge.

The upstream [agent interface](https://github.com/cybopal/full-duplex-cua-bench/blob/383905fba2af53d6c7e7eafc1a9ca9c95035e417/duplexcua/api/agent.py) supplies text observations and benchmark tools using element references or indices. Neo consumes pixels and emits pointer and keyboard actions. Authentic evaluation would require a distinct native driver and state collection or an explicitly different reference-based agent. Pointing the upstream CLI at a Neo WebSocket cannot run the official benchmark.

The [paper, section 5](https://arxiv.org/abs/2612.32416) starts from 421 English Web and 274 macOS items. The authors excluded 106 spoken-answer or missed/late-interjection items from the separate native Skydive experiment and retained 355 Web and 234 macOS tasks. The retained set depended on Skydive's progress. Reusing its denominator for Neo would be misleading.
