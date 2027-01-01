"""Package model inputs only. Annotation boxes and scores stay on the Mac."""

import hashlib
import json
import tarfile

from PIL import Image

from .download import BASE
from .prepare import COUNT, INPUT, annotations


def validate():
    doc = json.loads((INPUT / "tasks.json").read_bytes())
    tasks = doc["tasks"]
    if len(tasks) != COUNT or tasks != [
        {"id": r["id"], "instruction": r["instruction"].strip()} for r in annotations()
    ]:
        raise ValueError("Mismatched English instructions")
    trusted = []
    sha = hashlib.sha256()
    for task in tasks:
        for ext in ("jpg", "pcm"):
            path = INPUT / (task["id"] + "." + ext)
            if path.is_symlink() or path.parent != INPUT or not path.is_file():
                raise ValueError("Unexpected media")
            data = path.read_bytes()
            if ext == "jpg":
                with Image.open(path, formats=["JPEG"]) as thumb:
                    if max(thumb.size) > 1280 or min(thumb.size) < 32 or len(data) > 2000000:
                        raise ValueError("Invalid screen")
            elif len(data) % 2 or not (3200 <= len(data) <= 32000 * 18):
                raise ValueError("Invalid synthetic WAV payload")
            sha.update(data)
            trusted.append(path)
    if sha.hexdigest() != doc["media_sha256"]:
        raise ValueError("Media changed after preparation")
    return [INPUT / "tasks.json", *trusted]


def pack():
    media = validate()
    return archive(BASE / "inputs.tar", [(path, path.name) for path in media])


def archive(out, members):
    tmp = out.with_suffix(".tmp")
    with tarfile.open(tmp, "w", format=tarfile.USTAR_FORMAT) as tar:
        for p, name in members:
            if p.is_symlink() or not p.is_file() or "/" in name or name in (".", ".."):
                raise ValueError("Invalid media member")
            info = tar.gettarinfo(str(p), arcname=name)
            info.mtime = info.uid = info.gid = 0
            info.uname = info.gname = ""
            with p.open("rb") as f:
                tar.addfile(info, f)
    tmp.replace(out)
    print("Packed", len(members), "files,", out.stat().st_size, "bytes", flush=True)
    return out


if __name__ == "__main__":
    pack()
