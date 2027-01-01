# Hearing speed and parity

The offline ScreenSpot-Pro worker can call `evals.hearing.run(harness, out, cutoff)` on its
single inference thread after the scored runs. The probe stops starting new advances five
seconds before its deadline and allows at most 150 seconds in total. Completed measurements
are saved in `hearing.json`. There is no network endpoint and the test never posts input.

The probe replays the first three complete, short Moira prompts in manifest order, with
two blocks of leading silence and six of trailing silence. Each arm starts a fresh stream.
The first two advances of a separate warm-up stream are excluded. Elapsed time covers one
240 ms input advance through CPU-visible probabilities. These timings exclude the real-time
wait for samples, network traffic, screen encoding, action generation and macOS execution.

| Arm | Work measured |
| --- | --- |
| `stock` | Unmodified hearing stack |
| `repeat` | Same code and media again to reveal run-to-run variation |
| `offsets` | Find the end of each sorted expert group with integer lower bounds |
| `routed` | Use those offsets and expand FP8 weights for routed rows only |

The pinned [MoE code](https://github.com/Skywalker-yqz/Skydive-Neo/blob/aabcd1e0e9033a4f63216bbdd80cfabbf0b95c7a/oss/engine/omni_hearing.py#L1110-L1150)
uses [CUDA bincount](https://github.com/pytorch/pytorch/blob/v2.9.1/aten/src/ATen/native/cuda/SummaryOps.cu#L264-L277),
which reads the minimum and maximum on the host. Integer `searchsorted` gives the same
offsets without those two scalar reads. In a steady tick, three tokens select eight experts
each. The routed arm expands 24 rows and keeps the original 128-group BF16 matrix layout.
Repeated expert IDs have distinct scratch destinations to avoid conflicting writes. The
prototype uses temporary memory and falls back to full expansion above 64 routes. It skips
the routed arm if either device reports less than 2 GiB free.

Inspect `status`, sample counts and label changes before comparing times. Each arm is
compared to the same clip's stock result. The four idle and four busy probabilities contribute
equally to the absolute error. The report separately checks the two auxiliary scores and
the uncompressed decoder inputs. [CUDA index addition](https://docs.pytorch.org/docs/2.9/generated/torch.Tensor.index_add_.html)
can vary when several experts contribute to one token. A final one-clip diagnostic requests
deterministic algorithms with warnings allowed, so it cannot establish bit-level determinism.
A successful sample provides no proof of equivalence on other utterances or desktops.

Run the CPU tests with `python -m pytest -q evals/hearing` in an environment with PyTorch.
The Mac client has no additional runtime dependency.
