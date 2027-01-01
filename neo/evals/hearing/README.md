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
| `fused` | Use the upstream CUDA top-eight projection with a second layout of the same quantized weights |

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

The [fused CUDA path](https://github.com/Skywalker-yqz/Skydive-Neo/blob/aabcd1e0e9033a4f63216bbdd80cfabbf0b95c7a/oss/engine/fast_qwen4_kernels.py#L8031-L8205)
consumes transposed FP8 weights and FP32 scales. Packing happens outside the measured interval.
The benchmark preserves the original scales and routing weights at BF16 precision before widening
to FP32. Multiplication and accumulation order change. The probe checks the input sizes of the
fixed-size kernel and skips this arm if space for the alternate layout is unavailable. It is
included in the ordinary runtime group only.

## End-of-turn alignment

The separate `endpoints` option replays the synthetic [behavior test](../safety/README.md)
recordings. It deduplicates identical PCM by SHA-256, runs an empty hearing stream per clip,
and advances by one 240 ms block at a time. Four leading silence durations (500, 560, 620,
680 ms) move the same waveform across the window while leaving its contents unchanged.
After the final partial block, a further ten blocks of silence test for a late boundary.

A complete result requires a speech opening followed by an end signal that had access to
the whole waveform, including the 90 ms lookahead. The lower bound in the report is the
sample availability time relative to the waveform end. It excludes inference and delivery.
A status change under this replay can reflect window placement or numerical variation.
This diagnostic uses no app, screen, action decoder, busy-session bias or live queue.

Run the CPU tests with `python -m pytest -q evals/hearing` in an environment with PyTorch.
The Mac client has no additional runtime dependency.

## Comparing learned detectors

The [frozen readout test](../../../docs/research/2027-01-01-neo-turn-readouts.md) runs alongside the paired resolution study. The disposable worker copies the original four-class weights before Glint loads its tuned speech layer. On each packed clip the test applies both output layers to identical acoustic states and verifies that the recomputed tuned decisions match the ones returned by the regular worker. The binary gate sees exactly the same acoustic path. The probe substitutes its end decision only after each four-class detector has opened a turn.

A premature close occurs before the last waveform sample is available. A timely close falls between zero and 480 ms after the final sample, using sample availability alone. A clip with no opening or no end counts as a miss. Only IDs, indices, delays and labels leave the worker. Evaluation never feeds the alternative decisions to the action model. No training is involved.

## Live comparison

The [interactive protocol](../../../docs/research/2027-01-01-neo-live-hearing.md) compares two isolated workers. Each command incurs its own bill. Keep both result folders. The experimental worker starts only on loopback. It packs one hearing layer at a time after the checkpoint loads and writes `fused.json` before listening. The stock worker retains the upstream hearing implementation.

```sh
python -m evals.cloud --workspace "$WORKSPACE" --gpu --exact-h100 \
  --seconds 810 --max-compute-usd 2.25 --hearing stock duplex safety
python -m evals.cloud --workspace "$WORKSPACE" --gpu --exact-h100 \
  --seconds 810 --max-compute-usd 2.25 --hearing fused duplex safety
python -m evals.hearing.compare "$ORIGINAL" "$STOCK" "$FUSED" --out results/evaluation
```

In the new interactive comparisons, a client also observes the existing binary endpoint probability for the first command. It stops at the actual four-class decision, ignores binary ends before a real opening and records only indices and times. A missing binary observation at the cutoff says nothing about when it would have arrived later. This diagnostic never changes an action. It was added after the initial run and inspection of the first packed readout results.
