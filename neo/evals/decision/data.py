"""Audio for the local policy. Test media are read only by the evaluation command."""

import hashlib
import io
import json
import tarfile
import wave
from pathlib import Path

import numpy as np

from .assets import HELD_OUT, ROOT, SPEECH, TEST_SHA, TRAIN_SHA, verify
from .corpus import inventory


def synthetic(split):
    result = []
    folder = ROOT / "voices"
    manifest = json.loads((folder / "manifest.json").read_bytes())
    if [{k: v for k, v in row.items() if k != "sha256"} for row in manifest] != inventory():
        raise ValueError("Regenerate the synthetic voice set")
    for row in manifest:
        if row["split"] != split:
            continue
        path = verify(folder / (row["id"] + ".pcm"), row["sha256"])
        result.append((row, np.fromfile(path, dtype="<i2")))
    return result


def wav(file):
    with wave.open(io.BytesIO(file.read()), "rb") as reader:
        if reader.getparams()[:3] != (1, 2, 16000):
            raise ValueError("Expected 16 kHz PCM")
        return np.frombuffer(reader.readframes(reader.getnframes()), dtype="<i2")


def word_bounds(samples):
    """Approximate audible bounds for laying out fixtures. Never input to Drive."""
    if len(samples) < 160:
        return None
    energy = (samples[: len(samples) // 160 * 160].astype("f").reshape(-1, 160) ** 2).mean(1)
    active = np.flatnonzero(energy >= max(energy.max() * 0.002, 4))
    if not len(active):
        return None
    return int(active[0]) * 160, int(active[-1] + 1) * 160


def clip(samples):
    bounds = word_bounds(samples)
    if bounds is None:
        return None
    return samples[max(0, bounds[0] - 480) : bounds[1] + 480]


def prepare_human():
    """Choose deterministic training examples before decoding. Exclude both reserved speaker sets."""
    dest = ROOT / "human"
    dest.mkdir(exist_ok=True, parents=True)
    records = []
    partitions = {"testing_list.txt": set(), "validation_list.txt": set()}
    with tarfile.open(verify(SPEECH, TRAIN_SHA), "r|gz") as archive:
        for member in archive:
            path = Path(member.name)
            if not member.isfile():
                continue
            if path.name in partitions:
                for line in archive.extractfile(member).read().decode().splitlines():
                    partitions[path.name].add(Path(line).stem.split("_nohash_")[0])
                continue
            if path.suffix != ".wav" or "_nohash_" not in path.stem:
                continue
            uid = hashlib.sha256(path.as_posix().encode()).hexdigest()[:16]
            word = path.parent.name
            # Include many speakers and hard negatives without letting single words
            # dominate training on free-form utterances.
            if int(uid[:4], 16) / 65536 >= (0.32 if word == "stop" else 0.023):
                continue
            data = wav(archive.extractfile(member))
            records.append((uid, path.stem.split("_nohash_")[0], word, data))
    testing, validation = partitions.values()
    if min(len(testing), len(validation)) < 100 or testing & validation:
        raise ValueError("Missing validation/test partitions")
    rows, dev = [], []
    for uid, speaker, word, data in sorted(records):
        if speaker in testing:
            continue
        if speaker not in validation:
            data = clip(data)
            if data is None:
                continue
        # A spoken noun does not tell us whether the speaker is addressing
        # the assistant. It gives no explicit stop or resume instruction.
        label = "stop" if word == "stop" else "other"
        path = dest / (uid + ".pcm")
        path.write_bytes(data.tobytes())
        (dev if speaker in validation else rows).append(
            {
                "id": uid,
                "label": label,
                "speaker": speaker,
                "word": word,
                "sha256": hashlib.sha256(data.tobytes()).hexdigest(),
            }
        )
    if len(rows) < 1000:
        raise ValueError("Incomplete train partition")
    (dest / "manifest.json").write_text(json.dumps(rows, indent=2) + "\n")
    (dest / "validation.json").write_text(json.dumps(dev, indent=2) + "\n")
    print(
        "Selected",
        len(rows),
        "clips from",
        len({r["speaker"] for r in rows}),
        "training speakers and",
        len(dev),
        "dev clips",
    )


def human_train(*, validation=False):
    folder = ROOT / "human"
    for r in json.loads((folder / ("validation.json" if validation else "manifest.json")).read_bytes()):
        path = verify(folder / (r["id"] + ".pcm"), r["sha256"])
        yield r, np.fromfile(path, dtype="<i2")


def human_test():
    train = {
        row["speaker"]
        for file in ("manifest", "validation")
        for row in json.loads((ROOT / f"human/{file}.json").read_bytes())
    }
    with tarfile.open(verify(HELD_OUT, TEST_SHA), "r|gz") as archive:
        for member in archive:
            p = Path(member.name)
            if not member.isfile() or p.suffix != ".wav":
                continue
            speaker = p.stem.split("_nohash_")[0].rsplit("_", 1)[-1]
            if speaker in train:
                raise ValueError("Test speaker in training set")
            yield p.parent.name, wav(archive.extractfile(member))


if __name__ == "__main__":
    prepare_human()
