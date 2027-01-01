"""Fixed 2x2 experiment. Identical audio features for both resolutions of each task."""

import hashlib
import json
import os
import subprocess
import time
from contextlib import ExitStack
from functools import partial
from io import BytesIO

from PIL import Image

from evals.hearing.readouts import record
from neo_drive.protocol import LIMIT, Frame

from .download import BASE
from .native import decode, extract, write, written
from .prepare import INPUT, annotations, resize
from .stage import archive, validate

N = 256
HIGH = BASE / "1920"
EDGES = (1280, 1920)


def pack():
    validate()
    selected = annotations()[-N:]
    HIGH.mkdir(exist_ok=True, parents=True)
    digest = hashlib.sha256()
    tasks, members = [], []
    for task in selected:
        uid = task["id"]
        tasks.append({"id": uid, "instruction": task["instruction"].strip()})
        resize(task, output=HIGH, max_edge=1920)
        pcm = INPUT / f"{uid}.pcm"
        members.append((pcm, pcm.name))
        digest.update(pcm.read_bytes())
        for edge, folder in zip(EDGES, (INPUT, HIGH), strict=True):
            path = folder / f"{uid}.jpg"
            buf = path.read_bytes()
            if len(buf) > LIMIT - 32:
                raise ValueError(f"Oversized JPEG {uid}")
            with Image.open(BytesIO(buf), formats=["JPEG"]) as image:
                expected = min(1.0, edge / max(task["img_size"]))
                if image.size != tuple(round(s * expected) for s in task["img_size"]):
                    raise ValueError("Unexpected resized dimensions")
            members.append((path, f"{uid}-{edge}.jpg"))
            digest.update(buf)
    manifest = HIGH / "tasks.json"
    manifest.write_text(
        json.dumps({"tasks": tasks, "media_sha256": digest.hexdigest()}, ensure_ascii=False)
    )
    print("Paired media digest", digest.hexdigest())
    return archive(BASE / "paired.tar", [(manifest, manifest.name), *members])


def memory():
    raw = subprocess.check_output(
        ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"], text=True
    )
    return [int(n) for n in raw.splitlines()]


def positions(index):
    return EDGES if index % 2 == 0 else EDGES[::-1]


def run(h, folder, cutoff):
    quant = os.environ["NEO_EVALUATE_QUANT"]
    if quant not in ("hybrid", "int4"):
        raise ValueError("Unknown decoder quantization")
    data = json.loads((INPUT / "tasks.json").read_bytes())
    if len(data["tasks"]) != N:
        raise ValueError("Incomplete paired manifest")
    status = {
        "returncode": 0,
        "total": N,
        "counts": {},
        "quantization": quant,
        "media_sha256": data["media_sha256"],
        "after_warmup_mib": memory(),
    }
    readouts = folder / "readouts.jsonl"

    def observe(*args, uid):
        if "readout_error" not in status:
            try:
                record(*args, path=readouts, uid=uid)
            except Exception as exc:  # noqa: BLE001 - optional, before the timed decoding interval.
                status["readout_error"] = type(exc).__name__
                print("Skipping speech detector comparison", status["readout_error"], flush=True)

    for mode in ("fixed", "text"):
        if mode == "text":
            os.environ.update(OSWORLD_PURE_TEXT="1", OSWORLD_REASONING_EFFORT="off")
            h.active_session = None
        with ExitStack() as context:
            streams = {
                edge: context.enter_context((folder / f"{mode}-{edge}.jsonl").open("w")) for edge in EDGES
            }
            for i, task in enumerate(data["tasks"]):
                if time.monotonic() + 15 > cutoff:
                    status["returncode"] = 124
                    return status
                uid = task["id"]
                if mode == "fixed":
                    signals, span = extract(
                        h, (INPUT / f"{uid}.pcm").read_bytes(), observer=partial(observe, uid=uid)
                    )
                for order, edge in enumerate(positions(i)):
                    jpeg = (INPUT / f"{uid}-{edge}.jpg").read_bytes()
                    frame = Frame(1, jpeg)
                    t0 = time.perf_counter()
                    if mode == "fixed":
                        prediction = decode(h, frame, signals, span)
                    else:
                        prediction = written(h, frame, task["instruction"])
                    elapsed = round(1000 * (time.perf_counter() - t0), 2)
                    row = {
                        "id": uid,
                        "variant": f"{quant}-{mode}-{edge}",
                        "second": bool(order),
                        "bytes": len(jpeg),
                        **prediction,
                        "elapsed_ms": elapsed,
                    }
                    streams[edge].write(json.dumps(row, allow_nan=False) + "\n")
                    streams[edge].flush()
                status["counts"][mode] = i + 1
                if i < 2 or (i + 1) % 32 == 0:
                    write(folder / "progress.json", status)
                    print(
                        "Paired",
                        quant,
                        mode,
                        i + 1,
                        "remaining",
                        int(cutoff - time.monotonic()),
                        flush=True,
                    )
        status[mode + "_mib"] = memory()
    return status


if __name__ == "__main__":
    pack()
