"""Download verified ScreenSpot-Pro originals. Local assets stay under artifacts/."""

import hashlib
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

REPO = "likaixin/ScreenSpot-Pro"
REVISION = "210e78d3844251110bff86c95835ebd37a6930fa"
BASE = Path("artifacts/screenspot")
RAW = BASE / "raw"


def fetch(url, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "curl",
            "--fail",
            "--show-error",
            "--silent",
            "--location",
            "--proto",
            "=https",
            "--connect-timeout",
            "15",
            "--max-time",
            "900",
            "--retry",
            "5",
            "--retry-delay",
            "3",
            "--retry-all-errors",
            "--output",
            str(path),
            url,
        ],
        check=True,
    )


def valid(path, meta):
    if not path.is_file() or path.stat().st_size != meta["size"]:
        return False
    if "lfs" in meta:
        with path.open("rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest() == meta["lfs"]["sha256"]
    data = path.read_bytes()
    return (
        hashlib.sha1(f"blob {len(data)}\0".encode() + data, usedforsecurity=False).hexdigest()
        == meta["blobId"]
    )


def download(meta):
    name = meta["rfilename"]
    out = RAW / name
    if not out.resolve().is_relative_to(RAW.resolve()):
        raise ValueError("Unexpected dataset path")
    if valid(out, meta):
        return True
    temp = out.with_suffix(out.suffix + ".part")
    try:
        fetch(f"https://huggingface.co/datasets/{REPO}/resolve/{REVISION}/{quote(name)}", temp)
        if not valid(temp, meta):
            raise ValueError(f"Dataset integrity check failed for {name}")
        temp.replace(out)
        return True
    except (ValueError, subprocess.CalledProcessError) as err:
        print(f"Retry on next run: {err}", flush=True)
        return False


def main():
    pinned = BASE / "pinned.json"
    if not pinned.exists():
        fetch(f"https://huggingface.co/api/datasets/{REPO}/revision/{REVISION}?blobs=true", pinned)
    info = json.loads(pinned.read_text())
    if info["sha"] != REVISION or info["id"] != REPO:
        raise ValueError("Unexpected ScreenSpot-Pro release")
    files = [
        m
        for m in info["siblings"]
        if m["rfilename"].startswith(("images/", "annotations/"))
        and Path(m["rfilename"]).suffix.lower() in {".json", ".png", ".jpg"}
    ]
    print(f"{len(files)} files, {sum(m['size'] for m in files):,} bytes", flush=True)
    good = 0
    with ThreadPoolExecutor(max_workers=6) as pool:
        for i, ok in enumerate(pool.map(download, files), 1):
            good += int(ok)
            if i % 100 == 0:
                print(i, "processed,", good, "verified", flush=True)
    print(good, "verified out of", len(files), flush=True)
    if good != len(files):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
