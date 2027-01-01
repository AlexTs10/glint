"""Run a pinned 4-bit MLX GUI-Owl on the same JPEGs, offline. No actions are executed."""

import argparse
import ast
import hashlib
import json
import os
import re
import time
from pathlib import Path

from .download import fetch
from .local_weights import MODEL, REVISION, WEIGHTS
from .prepare import INPUT, annotations, resize
from .score import read

VENDOR = "89f32f36745ec3cb2d5b9ad85d617060d4343c41"
PROMPT_SCRIPT = "1da555ab0803b3f536b5c77729befccf21e130975d806db7d04c5a8a58d9fe96"
LABEL = "gui-owl-1.5-2b-instruct-mlx-q4-1280"
TRACE = Path("artifacts/local/grounding.jsonl")


def vendor_prompt():
    path = WEIGHTS.parent / "owl-eval.py"
    if not path.exists():
        fetch(
            "https://raw.githubusercontent.com/X-PLUG/MobileAgent/"
            + VENDOR
            + "/Mobile-Agent-v3.5/grounding_and_kb/eval_grounding_benchmarks.py",
            path,
        )
    src = path.read_bytes()
    if hashlib.sha256(src).hexdigest() != PROMPT_SCRIPT:
        raise ValueError("Unexpected vendor prompt source")
    # Read a literal, never run third-party benchmark code.
    line = next(t for t in src.decode().splitlines() if t.startswith("only_two_action_system_prompt = "))
    prompt = ast.literal_eval(line.split(" = ", 1)[1])
    if not isinstance(prompt, str) or "1000x1000" not in prompt:
        raise ValueError("Unexpected coordinate system")
    return prompt


def parse(text):
    tags = re.findall(r"<tool_call>\s*(.*?)\s*</tool_call>", text, re.DOTALL)
    if len(tags) != 1:
        return {"status": "missing_action"}
    try:
        call = json.loads(tags[0])
    except ValueError:
        return {"status": "malformed"}
    if not isinstance(call, dict) or call.get("name") != "computer_use":
        return {"status": "other_tool"}
    args = call.get("arguments")
    if not isinstance(args, dict) or args.get("action") != "left_click":
        return {"status": "other_action"}
    point = args.get("coordinate")
    if (
        not isinstance(point, list)
        or len(point) != 2
        or not all(type(v) is int and 0 <= v <= 1000 for v in point)
    ):
        return {"status": "bad_point"}
    return {"status": "left_click", "point": point}


class Local:
    def __init__(self):
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["TRANSFORMERS_OFFLINE"] = "1"
        os.environ["TOKENIZERS_PARALLELISM"] = "false"
        import mlx.core as mx
        import mlx_vlm

        self.mx = mx
        self.vlm = mlx_vlm
        self.system = vendor_prompt()
        self.model, self.processor = mlx_vlm.load(str(WEIGHTS), trust_remote_code=False)
        self.mx.set_cache_limit(512 * 1024**2)

    def predict(self, instruction, img):
        t = time.perf_counter()
        messages = [
            {"role": "system", "content": self.system},
            {"role": "user", "content": [{"type": "image"}, {"type": "text", "text": instruction}]},
        ]
        prompt = self.processor.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
        if prompt.count("<|image_pad|>") != 1:
            raise RuntimeError("Misaligned input")
        result = self.vlm.generate(
            self.model,
            self.processor,
            prompt,
            image=[str(img)],
            temperature=0.0,
            max_tokens=112,
            verbose=False,
        )
        self.mx.synchronize()
        return {
            **parse(result.text),
            "elapsed_ms": round(1000 * (time.perf_counter() - t), 2),
            "input_tokens": result.prompt_tokens,
            "output_tokens": result.generation_tokens,
            "generation_tps": round(result.generation_tps, 2),
            "peak_memory_gb": round(result.peak_memory, 3),
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=TRACE)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--available", action="store_true", help="Resume over currently staged JPEGs")
    args = parser.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    prior = read(args.out)
    if any(r["variant"] != LABEL or r["revision"] != REVISION for r in prior):
        raise ValueError("Wrong baseline checkpoint")
    seen = {r["id"] for r in prior}
    pending = [r for r in annotations() if r["id"] not in seen]
    if args.available:
        pending = [r for r in pending if (INPUT / (r["id"] + ".jpg")).is_file()]
    if args.limit:
        pending = pending[: args.limit]
    if not pending:
        print("No outstanding staged tasks")
        return
    print(MODEL, "resuming from", len(seen), "new tasks", len(pending), flush=True)
    t0 = time.monotonic()
    model = Local()
    print("MLX-VLM", model.vlm.__version__, "load", round(time.monotonic() - t0, 2), "s", flush=True)
    with args.out.open("a") as out:
        for i, row in enumerate(pending):
            resize(row)
            prediction = model.predict(row["instruction"], INPUT / (row["id"] + ".jpg"))
            result = {"id": row["id"], "variant": LABEL, "revision": REVISION, **prediction}
            out.write(json.dumps(result, allow_nan=False) + "\n")
            out.flush()
            if i < 3 or (i + 1) % 25 == 0:
                print(
                    len(seen) + i + 1,
                    result["status"],
                    result["elapsed_ms"],
                    "ms",
                    result["peak_memory_gb"],
                    "GB",
                    flush=True,
                )


if __name__ == "__main__":
    main()
