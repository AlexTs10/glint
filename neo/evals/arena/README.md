# Skydive-Arena for Neo Drive

The [published tasks and scorers](https://github.com/MiG-NJU/MiniSkydive/tree/b7c2c19481b74910b5afabc13981b1d23b92ba17/skydive-arena)
run in an offline, disposable Chromium profile. The [paper, §5.1 and Appendix B](https://arxiv.org/abs/2612.35593)
specifies the English track at 1280 × 800, the official seed, five consecutive levels
per task, and ten rounds for Cups. The page clock keeps advancing during inference.

This adapter measures Neo through its continuous audio and screenshot interface.
It reads the public Agent Prompt from the lobby and delivers the exact text as
offline speech. That adaptation, the voice, the early Start behavior, and headless
rendering can affect comparisons with a published leaderboard. A run here cannot
reproduce OpenAI's private implementation.

## Prepare once with network access

Run from the `neo` directory in an isolated Python 3.12 environment. The base
dependencies are the ones in this project's `pyproject.toml`. A Debian/Ubuntu
worker also needs the Chromium system libraries, emoji fonts and, if prompts
are uncached, eSpeak NG.

```sh
python -m pip install playwright==1.56.0 aiohttp==3.13.3 'numpy>=2.1,<3' 'pillow>=11,<14'
export PLAYWRIGHT_BROWSERS_PATH=/opt/arena-browsers
python -m playwright install --with-deps --only-shell chromium
apt-get install -y fonts-noto-color-emoji espeak-ng
python -m evals.arena.prepare
python -m evals.arena.prompts --levels 0 1
```

Preparation verifies the pinned archive SHA-256 and extracts only the Arena
subdirectory under `artifacts/arena/skydive-arena`. Repeating it verifies the
existing tree. Pass `--archive path/to/source.tar.gz` for offline preparation.
Prompt rendering caches 16 kHz mono PCM files keyed by prompt SHA-256, with
voice, speech rate, duration and audio digest in adjacent JSON. The default
uses eSpeak NG en-US where installed or Samantha with macOS `say` elsewhere.
It starts at 210 WPM and increases speed only for prompts exceeding 56 seconds.

Copy `neo_drive/`, `evals/arena/`, `artifacts/arena/skydive-arena/` and
`artifacts/arena/prompts/` into the offline worker. Keep the same relative
paths and browser environment variable. The benchmark and full plus L1 prompt
assets total about 68 MiB. No online model, browser account, host screen,
microphone, clipboard, or host input API is required by this client.

## Verify the installation without inference

```sh
python artifacts/arena/skydive-arena/check.py
python -m evals.arena.run --idle --level 1 --out artifacts/arena/idle.json
ARENA_OFFLINE_TEST=1 python -m pytest -q evals/arena
```

The upstream check launches all tasks in both languages. The idle control
starts each task and supplies no player actions. In single-level Foley and
Duet only, it also dismisses the extra Play overlay. Some games award points
for unchanged state. Idle results are useful controls, never model scores.
The [recorded L1 control](idle-level1.json) covers all 13 environments and
17 scored rounds. Penguin earned 52 and Desk 50 without any player action.
Their raw scores include credit that an idle run can also receive. The
report hashes identify the original local exports, which include timestamps
and vary across runs.

The opt-in test uses pytest and pytest-asyncio from this project's dev group.
It exercises the production WebSocket session with a stub engine on loopback,
including a real C1 browser round, a posted input, audio and report export.
No inference weights are loaded.

## Run on a dedicated, network-isolated worker

Make an idle Neo Drive evaluation server available on loopback, with no desktop
client attached. Each task receives a new browser context and socket. Run one
real-time evaluation per server. Heavy concurrent browser workloads can delay
the frame and audio streams.

```sh
python -m evals.arena.run --url http://127.0.0.1:18710/v1/drive \
  --out artifacts/arena/results.json --model neo-drive
```

- `--tasks stop that` selects individual tasks. Add `--resume` to skip every
  already recorded attempt, including errors and failed starts. Remove the task
  filter to continue with the rest of the suite. Use a fresh output file for
  deliberate reruns or changes to the configuration.
- The prompt asks the model to click Start once. The default waits for the full
  spoken prompt plus `--start-timeout 20` seconds, allowing the model to start
  earlier. A missing Start records `not_started` and a null score.
- `--operator-start` is a diagnostic fallback. It sends exactly the same speech,
  waits the same interval, then clicks the public Start button once if it is
  still available. The per-task launcher shows whether that was necessary.
  There is no coaching or task-specific intervention during gameplay.
- `--level 1` through `--level 5` request single-level diagnostics. Cups uses
  a five-round drill with its own maximum. Foley and Duet include a second
  Play control that the agent must operate in this mode. Full ladders launch
  these activities automatically.
- `--task-timeout 1100` bounds one attempt in seconds. Failures are recorded
  separately from score zero. Exit status 1 reports a harness or transport
  error. A model failing to start is an observed outcome with exit status 0.

## Interpret the results

The runner writes a JSON checkpoint after each task. The adjacent
`results.reports/` directory holds original downloaded scores and compact
timestamped action traces. Model inputs consist only of the prompt waveform,
the page's final Web Audio mix and JPEG viewport frames. Chromium captures
the viewport at JPEG quality 95, then the adapter draws the last pointer
position and encodes the Drive frame at quality 78. The audio monitor uses a one-way Chromium
binding, sends 40 ms PCM packets including silence, and reconciles late
all-zero samples with silent padding already transmitted. An unrecovered
backlog over one second invalidates the run. No page state is sent to Neo.
Only validated Drive mouse and keyboard events are emitted inside the page.

`official_ladder_mean` is calculated from the upstream scores only for 13
complete unassisted tasks. A complete operator fallback or idle run has a
separate `diagnostic_ladder_mean`. Neither drills nor partial runs produce
an overall score. Scripted playback, idle controls and mocked sessions are
never evidence of model quality.

Timing includes capture and JPEG encoding, audio scheduling lag, action
acknowledgements, and time to the first posted input relative to prompt end.
Negative values mean the model acted during the prompt. A posted event
confirms dispatch only. The benchmark's own scorer determines task success.
These measurements cover the headless worker. They exclude the Mac's display
capture, remote network path and physical event delivery.

## Audit pauses and passive scores

With completed `operator` and `idle` results, run the following in the Playwright environment.

```sh
python -m evals.arena.activity "artifacts/evaluation/$RUN_UUID" \
  "artifacts/evaluation/$IDLE_UUID" --out results/evaluation/arena.json
```

The audit checks each original export against its summary, including game, seed, mode, edition, valid rounds and total points. It matches by task. Scores use the game's original scoring rule. A no-input control can earn passive points. A small difference from it may reflect browser timing. Neither score is adjusted by subtracting the other.

The inactivity metric starts at the first cancellation following work and stops at the next `working` event or game end. Repeated cancellations cannot double-count time. Durations are clipped to gameplay. Inputs use their dispatch acknowledgements after the game started, excluding earlier Start clicks. Some game events ask the model to stop or wait. The trace measures time without another decode request and cannot establish why the cancellation happened or what the correct duration should be.

When a passive worker fails, rerun only its errored games in idle mode with the same settings. Supply their folder with `--idle-recovery` and export the combined controls via `--control-out`. Completed zeros are preserved.

For a separate audit of discarded turns, save the original worker's timestamped game and drop messages locally. This command makes no new model calls.

```sh
modal app logs "$APP_ID" --timestamps | grep -E 'Starting [A-E][0-9] |Dropped unfinished turn|Completed operator' > artifacts/evaluation/arena-window.log
python -m evals.arena.limits "$MODEL" artifacts/evaluation/arena-window.log --out results/evaluation/arena-limits.json
```

Each logged block must match exactly one client cancellation from 90 to 1,500 ms after its audio edge, allowing for lookahead, scheduling and inference. Check its time against the server's one-second clock, allowing one second of rounding and up to three seconds for setup. Require disjoint 60-second windows. Count windows whose entire 257-block buffer starts after the last spoken prompt sample and check for decode starts on the client clock in the preceding minute. The association describes timing. It does not identify a trigger.

For a separate retry of an interrupted ladder, use a fresh evaluation invocation with `--game courier` or repeat the option for several tasks. It applies only to a standalone `operator` or `arena` job. Keep the original result, indicate the number of unscored attempts and report the retry separately. A partial set cannot earn a 13-task mean.

## Isolate synthesized effects

The [sound diagnostic](../../../docs/research/2027-01-01-neo-arena-sound.md) repeats Cups and Penguin twice each. It compares normal sound against an identical spoken prompt followed by continuous silence. The muted variant still records the amount of sound generated by the page. These are separate trials and must never replace a primary score.

```sh
python -m evals.cloud --workspace "$WORKSPACE" --gpu --exact-h100 \
  --seconds 1770 --max-compute-usd 4.92 sound
```

## Check incomplete ladders

Keep the first-attempt report, even when a game ends without a score. The audit reports a range for the mean by assigning all missing games their lowest and highest possible scores. Neither endpoint estimates the missing games. A completed zero is final.

If there were any unscored games, run exactly those once more under the same settings. For example, pass `--game courier` before `operator` to the same worker to rerun only Courier. The second command below verifies the model, hardware, prompt and game identities before filling gaps. It refuses to overwrite an existing score. Use a distinct output path for the second report.

```sh
python -m evals.arena.activity "$MODEL" "$IDLE" --out results/evaluation/arena.json
python -m evals.arena.activity "$MODEL" "$IDLE" --retry "$RETRY" \
  --out results/evaluation/arena-with-retry.json
```
