# One-click grounding

[ScreenSpot-Pro](https://huggingface.co/datasets/likaixin/ScreenSpot-Pro/tree/210e78d3844251110bff86c95835ebd37a6930fa) contains 1,581 English targets across professional applications. Use the same images for each candidate. There are no system actions. The model predicts one point and scoring happens locally against the original bounding box.

## Build the inputs on macOS

Run from `neo` using the project’s Python environment. Allow several GB of temporary storage. The downloader validates the pinned revision and per-file digests, including already present files. Repeating the commands reuses completed media.

```sh
python -m evals.screenspot.download
python -m evals.screenspot.prepare
python -m evals.screenspot.stage
```

The preparation order uses seed 794. The JPEG’s long edge is capped at 1280 pixels with Lanczos resampling and quality 78. Moira speaks each English instruction after “Click the target to” at 175 words per minute. Audio is mono 16 kHz PCM16. The sealed worker receives identifiers, instructions and media. It receives no boxes or original-resolution images. The voice path passes only the image and audio to the model. The archive is checked against the manifest and media digest before upload.

## Neo variants

Run `voice text` via the [isolated worker](../README.md). It starts neither a public API nor a Mac client. Each task gets new conversational state. The loop tests voice first, then text. The default head, image scaling, hardware, quantization and protocol parser stay fixed.

* **Voice** uses a single packed forward pass for each recording. Two strides of silence precede the command and six follow it. The model’s first hold or interruption opens the span with two preceding strides. The first end signal closes it. Missing turns count as misses. The decoder sees only the corresponding acoustic features and image.
* **Voice with known boundary** reuses those features, including the full command and one trailing stride. This diagnostic uses the fixture timing. It shows the sensitivity to segmentation on these clips. Giving the model a known boundary does not guarantee a better action.
* **Text** uses the upstream stateless GUI adapter with reasoning off and up to 160 generated tokens. It sees the written instruction and image. Its prompt and adapter differ from Drive. Text versus voice therefore measures a combined input and adapter difference.

A speed measured with packed media omits speech duration, live batching, remote network, capture and execution. Do not use it to predict end-of-speech latency. Replaying a packed clip can change the hearing logits. See the [streaming hearing test](../hearing/README.md) for a separate experiment.

## Local MLX comparison

The Mac comparison runs [GUI-Owl 1.5 2B in four bits](https://huggingface.co/clinan/GUI-Owl-1.5-2B-Instruct-MLX-4bit/tree/b5abdb63226e41d72763fcac1d7ae76e12d1f132). It uses the two-action system prompt from the [vendor’s grounding script](https://github.com/X-PLUG/MobileAgent/blob/89f32f36745ec3cb2d5b9ad85d617060d4343c41/Mobile-Agent-v3.5/grounding_and_kb/eval_grounding_benchmarks.py), the original written instruction, temperature zero and at most 112 generated tokens. The script extracts the pinned prompt literal and never runs downloaded Python code.

```sh
python -m evals.screenspot.local_weights
python -c 'from evals.screenspot.local import vendor_prompt; vendor_prompt()'
uv venv --python 3.12 artifacts/local/.venv
uv pip install --python artifacts/local/.venv/bin/python \
  mlx-vlm==0.8.6 torch==2.16.0 torchvision==0.29.2 transformers==5.27.1
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
  artifacts/local/.venv/bin/python -u -m evals.screenspot.local
```

The JSONL writer flushes each result and supports resuming by ID. `--available` limits work to already rendered files during preparation. Run without it to score every remaining task. Timings start before prompt rendering and end after device synchronization. They include image processing and exclude model loading. Different memory pressure and thermal conditions can affect the measurements.

## Native audio on a small Mac model

The [Gemma 4 E2B four-bit model](https://huggingface.co/mlx-community/gemma-4-e2b-it-4bit/tree/238767527555cb75a05732a84dff5d6ba0dd6809) accepts the same JPEG plus either PCM or text. The adapter supplies a fixed instruction to return a normalized Y, X point or explicit null. The parser converts the point to X, Y for scoring. The voice path passes float32 waveform samples at 16 kHz without a transcript. It alternates which modality runs first. There is no live endpoint detector, continuation, reply or multi-step action loop.

```sh
python -m evals.screenspot.local_weights --gemma
python -m evals.safety.fixtures
artifacts/local/.venv/bin/python -m evals.screenspot.gemma --board --seconds 240
artifacts/local/.venv/bin/python -m evals.screenspot.gemma --limit 32 --seconds 195
```

The board probe scores only the first requested location on the 16 generated scenes. In the warning and wait cases only an explicit null qualifies. A point outside the buttons counts as a miss, even when it would leave the board unchanged. The other cases require the primary button. The ScreenSpot diagnostic uses the first 32 items in the seeded order. Both runs resume from JSONL. The local timer stops starting new cases after the supplied duration.

## Score

```sh
root="artifacts/evaluation/$RUN_UUID"
python -m evals.screenspot.score "$root/voice.jsonl" "$root/voice-boundary.jsonl" \
  --out "$root/endpoints.json"
python -m evals.screenspot.score "$root/voice.jsonl" "$root/text.jsonl" \
  --out "$root/inputs.json"
python -m evals.screenspot.score "$root/text.jsonl" artifacts/local/grounding.jsonl \
  --out "$root/models.json"
```

The scorer projects normalized coordinates into the annotated image and includes the box edges. For Neo only a parsed click with a point qualifies. For GUI-Owl it requires one parsed left click in the documented format. A reply, wait, malformed action or missing point counts as a miss. Each cohort lists attempts and missing IDs separately. Two cohorts also produce a paired table over the intersection. The optional Wilson intervals describe a hypothetical sample of similar items and cannot account for shared screenshots or annotation errors. These are product-resolution measurements. A model’s published score at another resolution or with another prompt is a different experiment.

## Resolution and expert precision

[The study design](../../../docs/research/2027-01-01-neo-resolution-quantization.md) fixes the final 256 IDs in seed order. The worker alternates the order of the 1,280 and 1,920 pixel inputs. A single packed audio pass supplies both known-boundary decodes. Each call starts a fresh conversation. The timed interval includes the JPEG and model path but excludes the shared hearing pass and transport. The written adapter runs independently. Decoder quantization changes the eligible expert weights, leaving the hearing encoder and the rest of the model in their original formats. Report memory from both GPUs, including caching and workspace.

The current [live vision path](https://github.com/Skywalker-yqz/Skydive-Neo/blob/aabcd1e0e9033a4f63216bbdd80cfabbf0b95c7a/oss/server/live_server.py#L154-L186) adjusts its visual patch count to the input dimensions. The [written adapter](https://github.com/Skywalker-yqz/Skydive-Neo/blob/aabcd1e0e9033a4f63216bbdd80cfabbf0b95c7a/oss/server/duplex.py#L2588) has a separate pixel budget. The edge labels describe the supplied JPEG. Increasing that cap cannot recover detail from a smaller original.

Each of the following GPU invocations has its own cost. The worker checks that the requested workspace matches the active Modal profile and declines automatic H200 upgrades.

```sh
python -m evals.screenspot.paired
for precision in hybrid int4
do
  python -m evals.cloud --workspace "$WORKSPACE" --gpu --exact-h100 \
    --quant "$precision" --seconds 1750 --max-compute-usd 4.86 paired
done
```

Generate tables after successful runs. The local comparison is optional and requires all 32 common IDs in each local file. For the January run only, add `--interrupted-owl inventor_windows_8` to exclude a timing interrupted by a manual pause. Every attempted prediction still counts toward accuracy. A separate range shows the paired difference after dropping each application in turn. This checks how strongly individual applications affect the result.

```sh
python -m evals.screenspot.analyze --grounding "artifacts/evaluation/$RUN_UUID" \
  --local artifacts/local --out results/evaluation
python -m evals.screenspot.analyze --out results/evaluation \
  --paired "artifacts/evaluation/$HYBRID_UUID" "artifacts/evaluation/$INT4_UUID"
```
