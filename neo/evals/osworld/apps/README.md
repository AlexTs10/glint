# Offline OSWorld application tasks

The fixed set adds 12 single-application tasks to the two Office subsets. Selection used the
public task definitions, local setup requirements and file-based evaluation criteria before
model runs. Each task needs a fresh Ubuntu home at `/home/user`, a private X server and no
external network access. The worker starts real applications and scores their persisted files.
The desktop, speech input and application versions differ from the full OSWorld environment.

| Domain | IDs | Evidence |
| --- | --- | --- |
| GIMP 2.10 | `7b7617bd`, `7767eef2`, `b148e375` | `gimprc` records undo levels, theme or the new layer name |
| GIMP 2.10 | `d52d6308` | A nonempty `sessionrc` after quitting shows hidden docks or removal of the left dock |
| VLC 3 Qt | `9195653c`, `d06f0d4d`, `a5bbbcd5`, `f3977615`, `215dfd39` | Volume maximum, slider colors, minimal UI, instance behavior or cone setting in `vlcrc` after restart |
| VLC 3 Qt | `8ba5ae7a` | Recording directory equals the literal `/home/user/Desktop` |
| OS | `e0df059f`, `23393935` | Original directory identity after a rename, or exactly four distinct copies of the original JPG files |

## Preparation and local checks

From the `neo` project on macOS, run these commands in the project environment.

```sh
python -m evals.osworld.apps --prepare --check
python -m pytest -q evals/osworld/apps
```

The first command reads the [historical manifest](https://github.com/xlang-ai/OSWorld/blob/befe99dfe8a1e070e073daa3b83bca4cb0f851da/evaluation_examples/test_nogdrive.json),
[verified task definitions](https://github.com/xlang-ai/OSWorld/tree/d8fa07996d58e6d0b88932502716d91b6feb3f6a/evaluation_examples/examples)
and [file cache](https://huggingface.co/datasets/xlangai/ubuntu_osworld_file_cache/tree/e28460ae734cb1b33901d232cef8747c20ccd677).
It reuses the locally pinned metadata if present. It verifies all six fixture files, synthesizes the
original English instructions with Samantha at 170 words per minute and saves 16 kHz mono PCM WAVs.
The stable plan digest covers the task definitions, instructions, original file hashes, scorer
arguments, paths and launch settings. Each manifest also records speech durations and checksums.
Keep the generated files under ignored `artifacts/osworld/apps/`. Only the `bundle/` directory is
needed by the worker.

Running `--check` alone works offline with a prepared bundle. It writes `controls.json` with
negative and positive file controls for each task. The settings controls use deliberately chosen
configuration values. OS controls rename and copy files in temporary directories. macOS uses the
local birth-time field for this check, while the worker uses GNU `stat -c '%d %i %w'`. No model,
input events or GUI are involved in these file controls. Report them separately from live results.

## Worker contract

Use the isolated worker's `--apps` mode with `--control` first. Check that all 12 main windows open,
every no-input reward is zero, all required files persist and no postcondition is blocked. Run a
real directory rename in Thunar as a worker positive control when possible. The image needs GIMP
2.10, VLC with its Qt plugin, Thunar, a private D-Bus session, GNU coreutils and the existing X11
worker dependencies. A filesystem without directory birth times cannot score `e0df059f`.

1. `rows, metrics = load(bundle)` checks the pinned plan, files, speech and original scorer sources.
   The loader compiles only the selected functions and their helpers from the hash-checked
   [upstream metrics](https://github.com/xlang-ai/OSWorld/tree/d8fa07996d58e6d0b88932502716d91b6feb3f6a/desktop_env/evaluators/metrics).
   No optional media or image-comparison libraries are needed.
2. `state = stage(bundle, row, home)` requires a freshly created empty worker home before dropping
   privileges. It stages the original XCF or photo tree where requested, creates the initial OS
   folders and keeps the original file evidence outside the GUI. A task's manifest row describes
   its setup, literal application arguments, center click and postcondition. No benchmark-provided
   shell commands run.
3. Use `row["launch"]` as argv under the disposable account. GIMP opens a blank context except for
   the original XCF on `b148e375`. VLC suppresses its first-run privacy prompt. Thunar shows the
   real Desktop directory because Openbox does not show file icons. Click the screen center once
   for the VLC and OS tasks. Read audio from `bundle / row["id"] / "prompt.wav"`.
4. Finish the indicated quit, restart or no-op while the home remains available. A blocked exit
   should be recorded. Never accept unsaved dialogs for the model. In particular `b148e375` scores
   GIMP's remembered layer name, which may have been written before a dialog appears. The original
   checker does not inspect the image layers. The dock task requires a nonempty saved session.
5. `reward(metrics, row, home, state)` uses the original rule functions with local file getters.
   The OS getters implement the pinned directory identity and hash checks and feed the original
   exact-text comparator. They also reject symlinked ancestors. Do not treat missing prerequisites
   or worker failures as measured task performance.
