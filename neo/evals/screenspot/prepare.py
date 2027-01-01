"""Create Drive-size screenshots and fixed synthetic instructions locally, with no private input."""

import argparse
import hashlib
import json
import random
import re
from concurrent.futures import ThreadPoolExecutor

from PIL import Image

from neo_drive.fixtures import synthesize

from .download import BASE, RAW

INPUT = BASE / "input"
SPEAKER = "Moira"
RATE = 175
PREFIX = "Click the target to "
COUNT = 1581


def annotations():
    rows = [r for p in sorted((RAW / "annotations").glob("*.json")) for r in json.loads(p.read_bytes())]
    ids = {r["id"] for r in rows}
    if len(rows) != COUNT or len(ids) != COUNT:
        raise ValueError("Incomplete ScreenSpot-Pro annotations")
    for row in rows:
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", row["id"]) or not row["instruction"].strip():
            raise ValueError("Unexpected task identifier or instruction")
    # Any time-limited partial run should cover more than one app.
    random.Random(794).shuffle(rows)
    return rows


def speech(row):
    target = INPUT / (row["id"] + ".pcm")
    if target.exists() and target.stat().st_size:
        return
    pcm = synthesize(PREFIX + row["instruction"].strip(), SPEAKER, RATE).tobytes()
    tmp = target.with_suffix(".tmp")
    tmp.write_bytes(pcm)
    tmp.replace(target)


def resize(row, *, output=INPUT, max_edge=1280):
    src = RAW / "images" / row["img_filename"]
    if not src.resolve().is_relative_to((RAW / "images").resolve()):
        raise ValueError("Unexpected source path")
    target = output / (row["id"] + ".jpg")
    if target.is_file():
        return
    with Image.open(src) as orig:
        scale = min(1.0, max_edge / max(orig.size))
        size = tuple(round(v * scale) for v in orig.size)
        if list(orig.size) != row["img_size"]:
            print("Annotation size mismatch", row["id"], orig.size, row["img_size"])
        small = orig.convert("RGB").resize(size, Image.Resampling.LANCZOS)
        tmp = target.with_suffix(".new")
        small.save(tmp, format="JPEG", quality=78)
        tmp.replace(target)


def manifest(rows):
    tasks = []
    digest = hashlib.sha256()
    for r in rows:
        name = r["id"]
        task = {"id": name, "instruction": r["instruction"].strip()}
        for ext in ["jpg", "pcm"]:
            data = (INPUT / f"{name}.{ext}").read_bytes()
            if not data:
                raise ValueError("Missing media for " + name)
            digest.update(data)
        tasks.append(task)
    doc = {
        "tasks": tasks,
        "media_sha256": digest.hexdigest(),
        "speaker": SPEAKER,
        "wpm": RATE,
        "prefix": PREFIX,
    }
    (INPUT / "tasks.json").write_text(json.dumps(doc, ensure_ascii=False))
    print("Media digest", doc["media_sha256"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=["speech", "resize", "manifest", "all"], default="all", nargs="?")
    args = parser.parse_args()
    INPUT.mkdir(exist_ok=True, parents=True)
    rows = annotations()
    for fn, n in [(speech, 2), (resize, 3)]:
        if args.step in ("all", fn.__name__):
            with ThreadPoolExecutor(max_workers=n) as pool:
                for i, _ in enumerate(pool.map(fn, rows), 1):
                    if i % 100 == 0:
                        print(fn.__name__, i, "/", len(rows), flush=True)
    if args.step in ("all", "manifest"):
        manifest(rows)


if __name__ == "__main__":
    main()
