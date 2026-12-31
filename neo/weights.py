"""Fetch the pinned Neo OSS weights inside Modal, without reserving any GPUs."""

import concurrent.futures
import hashlib
import json
import subprocess
import urllib.request
from pathlib import Path

import modal

REPO = "Skywalker0410/Skydive-Neo"
REV = "0e0263f01c6c7659a3cb57891f8c138224345acc"
ROOT = Path("/weights")
volume = modal.Volume.from_name("glint-neo-oss-" + REV[:10], create_if_missing=True, version=2)
app = modal.App("glint-neo-weights")


def manifest():
    url = f"https://huggingface.co/api/models/{REPO}/revision/{REV}?blobs=true"
    with urllib.request.urlopen(url, timeout=60) as response:
        metadata = json.load(response)
    files = [f for f in metadata["siblings"] if f["rfilename"].startswith("oss/")]
    if metadata["sha"] != REV or len(files) != 57 or sum(f["size"] for f in files) != 146670358937:
        raise ValueError("Unexpected Neo OSS file list")
    return files


def download(entry):
    name = entry["rfilename"]
    dest = ROOT / name
    if not dest.resolve().is_relative_to((ROOT / "oss").resolve()):
        raise ValueError(name)
    if dest.exists() and dest.stat().st_size == entry["size"]:
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    subprocess.run(
        [
            "curl",
            "--fail",
            "--silent",
            "--show-error",
            "--location",
            "--proto",
            "=https",
            "--connect-timeout",
            "30",
            "--speed-time",
            "90",
            "--speed-limit",
            "1024",
            "--retry",
            "5",
            "--retry-all-errors",
            "--continue-at",
            "-",
            "--output",
            str(part),
            f"https://huggingface.co/{REPO}/resolve/{REV}/{name}",
        ],
        check=True,
    )
    size = part.stat().st_size
    with part.open("rb") as stream:
        if "lfs" in entry:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
            expected = entry["lfs"]["sha256"]
        else:
            digest = hashlib.sha1(f"blob {size}\0".encode() + stream.read()).hexdigest()
            expected = entry["blobId"]
    if size != entry["size"] or digest != expected:
        part.unlink()
        raise ValueError(f"Bad checksum for {name}")
    part.replace(dest)
    print(f"Verified {name} ({size / 1e6:.1f} MB)", flush=True)


@app.function(
    image=modal.Image.from_registry("python:3.12-bookworm"),
    volumes={ROOT: volume},
    cpu=4,
    memory=8192,
    timeout=7200,
    max_containers=1,
)
def cache():
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        list(pool.map(download, manifest()))
    (ROOT / "ready").write_text(REV)
    volume.commit()
    print("Neo OSS weights ready", flush=True)
