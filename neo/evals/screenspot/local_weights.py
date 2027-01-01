"""Pin a compact MLX comparison model. Download only data, never repository Python files."""

import argparse
import json
import subprocess
from pathlib import Path
from urllib.parse import quote

from .download import fetch, valid

MODEL = "clinan/GUI-Owl-1.5-2B-Instruct-MLX-4bit"
REVISION = "b5abdb63226e41d72763fcac1d7ae76e12d1f132"
WEIGHTS = Path("artifacts/local/gui-owl")
GEMMA = "mlx-community/gemma-4-e2b-it-4bit"
GEMMA_REV = "238767527555cb75a05732a84dff5d6ba0dd6809"
GEMMA_DIR = Path("artifacts/local/gemma/model")


def download(model, revision, dest):
    dest.mkdir(parents=True, exist_ok=True)
    metadata = dest.with_suffix(".json")
    fetch(f"https://huggingface.co/api/models/{model}/revision/{revision}?blobs=true", metadata)
    info = json.loads(metadata.read_bytes())
    if info["sha"] != revision or info["id"] != model:
        raise ValueError("Unexpected checkpoint")
    files = sorted(info["siblings"], key=lambda item: item["size"])
    for item in files:
        name = item["rfilename"]
        if Path(name).name != name or Path(name).suffix not in {".json", ".jinja", ".safetensors"}:
            continue
        path = dest / name
        if not valid(path, item):
            tmp = path.with_suffix(path.suffix + ".part")
            subprocess.run(
                [
                    "curl",
                    "--fail",
                    "--location",
                    "--show-error",
                    "--silent",
                    "--proto",
                    "=https",
                    "--retry",
                    "5",
                    "--retry-all-errors",
                    "--connect-timeout",
                    "20",
                    "--max-time",
                    "7200",
                    "-C",
                    "-",
                    "-o",
                    str(tmp),
                    f"https://huggingface.co/{model}/resolve/{revision}/{quote(name)}",
                ],
                check=True,
            )
            if not valid(tmp, item):
                raise ValueError(f"Corrupt MLX asset {name}")
            tmp.replace(path)
        print(name, item["size"], "verified", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gemma", action="store_true")
    if parser.parse_args().gemma:
        download(GEMMA, GEMMA_REV, GEMMA_DIR)
    else:
        download(MODEL, REVISION, WEIGHTS)
