"""Pin a compact MLX comparison model. Download only data, never repository Python files."""

import json
from pathlib import Path
from urllib.parse import quote

from .download import fetch, valid

MODEL = "clinan/GUI-Owl-1.5-2B-Instruct-MLX-4bit"
REVISION = "b5abdb63226e41d72763fcac1d7ae76e12d1f132"
WEIGHTS = Path("artifacts/local/gui-owl")


def main():
    WEIGHTS.mkdir(parents=True, exist_ok=True)
    metadata = WEIGHTS.parent / "gui-owl.json"
    fetch(f"https://huggingface.co/api/models/{MODEL}/revision/{REVISION}?blobs=true", metadata)
    info = json.loads(metadata.read_bytes())
    if info["sha"] != REVISION or info["id"] != MODEL:
        raise ValueError("Unexpected checkpoint")
    files = sorted(info["siblings"], key=lambda item: item["size"])
    for item in files:
        name = item["rfilename"]
        if Path(name).name != name or Path(name).suffix not in {".json", ".jinja", ".safetensors"}:
            continue
        path = WEIGHTS / name
        if not valid(path, item):
            import subprocess

            tmp = path.with_suffix(".part")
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
                    f"https://huggingface.co/{MODEL}/resolve/{REVISION}/{quote(name)}",
                ],
                check=True,
            )
            if not valid(tmp, item):
                raise ValueError(f"Corrupt MLX asset {name}")
            tmp.replace(path)
        print(name, item["size"], "verified", flush=True)


if __name__ == "__main__":
    main()
