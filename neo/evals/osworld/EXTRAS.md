# Additional OSWorld document edits

The optional bundle adds **36 distinct cases** to the [original 54](README.md). Each case opens a single public document, edits it in place and scores the saved file. The two sets share no IDs. They cover 90 of 117 historical LibreOffice tasks and 16 of the authors' matched 64. Report the two sets separately when timing, model settings or step limits differ.

| Domain | Original | Additional | Remaining | Historical |
| --- | ---: | ---: | ---: | ---: |
| Calc | 36 | 2 | 9 | 47 |
| Impress | 18 | 17 | 12 | 47 |
| Writer | 0 | 17 | 6 | 23 |
| Total | 54 | 36 | 27 | 117 |

## Prepare and verify

Run these commands from `glint/neo` on macOS with the [independent Office scorer environment](README.md#prepare-from-glintneo) installed. The additional Python packages can stay in a separate directory.

```sh
.venv/bin/python -m evals.osworld.extra --prepare
uv pip install --python artifacts/osworld/.venv/bin/python \
  --target artifacts/osworld/extra/.deps --no-deps \
  python-docx==1.2.0 odfpy==1.4.1 defusedxml==0.7.1
export PYTHONPATH="$PWD/artifacts/osworld/extra/.deps"
artifacts/osworld/.venv/bin/python -B -m evals.osworld.extra --check
artifacts/osworld/.venv/bin/python -B -m pytest -q evals/osworld/test_extra.py
```

Preparation verifies the [historical task IDs](https://github.com/xlang-ai/OSWorld/blob/befe99dfe8a1e070e073daa3b83bca4cb0f851da/evaluation_examples/test_nogdrive.json), [task definitions](https://github.com/xlang-ai/OSWorld/tree/d8fa07996d58e6d0b88932502716d91b6feb3f6a/evaluation_examples), [public file cache](https://huggingface.co/datasets/xlangai/ubuntu_osworld_file_cache/tree/e28460ae734cb1b33901d232cef8747c20ccd677) and the repository's pivot-table reference. The original terms apply. It produces 82 document files and 36 synthetic prompts in `artifacts/osworld/extra/bundle`. The prompts use Samantha at 170 words per minute, converted to mono 16 kHz signed 16-bit PCM. The first preparation needs network access. Repeating it reuses verified files and matching audio.

The manifest pins document hashes, task order, instructions, original scoring arguments and reference choices. Speech hashes and durations are checked against the locally generated files because voice versions vary. The pinned [Writer scorer](https://github.com/xlang-ai/OSWorld/blob/d8fa07996d58e6d0b88932502716d91b6feb3f6a/desktop_env/evaluators/metrics/docs.py) has one import removed. Only the unused image-text comparison needs EasyOCR. The selected scoring functions are unchanged. The loader verifies both the source and derived hashes during preparation and the derived hash at runtime.

## Interpret the controls

`artifacts/osworld/extra/controls.json` records file-level controls only. All 36 unchanged files scored zero. All 36 positive controls scored one with no errors.

- 26 positive controls used a supplied reference directly.
- Eight used temporary edits of the input because the metric checks rules, geometry or a specific property.
- Two used temporary edits of a reference that scored zero as supplied. Writer `0a0faba3` needed a tab after three words in the third nonempty paragraph. Impress `5c1a6c3d` needed bold text inside a group on the first slide. Neither correction changes any file or scoring argument used to evaluate a model.

The control test never opens a desktop or calls a model. It checks scorer behavior only. Separately test an open-and-save cycle in the disposable worker before using model results. A save round trip can change formatting even when the agent posts no input.

## Run inside the isolated worker

Include LibreOffice Writer, Calc, Impress, the Office dependencies and the additional Python packages above. Stage the entire extra bundle including all files listed in each row's `checksums`, the scorer modules and their license. Keep only the input document visible to the desktop user. The worker must have no host display, user files, secrets or public network. Use a dedicated loopback relay for Drive.

```sh
python -m evals.osworld --isolated --extra --control --out /reports/extra-save.json
python -m evals.osworld --isolated --extra --url http://127.0.0.1:18710/v1/drive \
  --out /reports/extra.json --steps 100 --seconds 95
```

`extra.load(bundle)` returns rows and a metric registry. Pass `extra.reward(metrics, row, result, reference)` the saved document and the conventional path `<case>/reference.<ext>`. The scorer resolves each criterion in that directory. Some criteria inspect the input, use an inline rule or require only the result, so the conventional path may have no file. For multiple criteria the adapter follows [OSWorld's aggregation](https://github.com/xlang-ai/OSWorld/blob/d8fa07996d58e6d0b88932502716d91b6feb3f6a/desktop_env/desktop_env.py#L711-L750). An AND returns zero on any zero and otherwise averages the values. An OR returns the maximum. Keep fractional rewards. Keep documents, spoken prompts, generated text and reference contents out of public reports.

## Remaining Office cases

Each task appears once below, grouped by the first addition needed to support it. Short IDs identify cases in the pinned historical manifest. The simplest next case is the pre-open delay. The five CSV cases share one export procedure and need identical locale settings in the worker and control run.

| Count | Requirement | Task prefixes | What to validate |
| ---: | --- | --- | --- |
| 1 | Wait before opening | `04578141` | Reproduce the five-second wait and check both accepted color references. |
| 4 | Set the initial slide, cursor or focus | `550ce7e7`, `21760ecb`, `a669ef01`, `66399b0d` | Confirm the intended selection under the worker's layout before speech. |
| 4 | Stage additional media | `c59742c0`, `bf4e9888`, `c82632a4`, `6ada715d` | Reproduce the desktop paths, media checks and Writer cursor position. |
| 1 | Generate a date-dependent reference | `4e6fcf72` | Provide the same UTC date file to the desktop and evaluator. |
| 5 | Convert saved spreadsheets to CSV | `4f07fbe9`, `0bf05a7d`, `a01fbce3`, `21df9241`, `6e99a1ad` | Compare printed values with the specified LibreOffice export filter and supplied CSV references. |
| 1 | Render original and edited documents | `ecc2413d` | Check pagination and blank-page insertion against headless PDF exports. |
| 5 | Score a different output file | `3aaa4e37`, `aa3a8974`, `455d3c66`, `a097acff`, `4bcb1253` | Preserve the requested destination and apply the appropriate CSV, PDF, PNG or presentation metric. |
| 4 | Inspect application state | `ef9d12bd`, `0f84bef9`, `2cd43775`, `f178a4a9` | Check the accessibility tree or independent LibreOffice profile. |
| 2 | Upstream infeasibility judgment | `2bd59342`, `bb8ccc78` | Use the benchmark's explicit infeasible-action semantics. Do not treat an unchanged document as success. |
