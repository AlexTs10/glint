"""Stage the pinned public benchmark before entering an offline environment."""

from argparse import ArgumentParser
from hashlib import file_digest
from pathlib import Path
from shutil import copyfileobj
from tarfile import open as open_tar
from tempfile import TemporaryDirectory
from urllib.request import urlopen

from . import DEFAULT_ARENA, REVISION

SOURCE = f"https://codeload.github.com/MiG-NJU/MiniSkydive/tar.gz/{REVISION}"
SHA256 = "020cdf1cbd762968dff7c03c76b3b1206b899eb1d2741d85c0c2af39993cb313"


def stage(dest, archive=None):
    dest.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=dest.parent) as tmp:
        if archive is None:
            archive = Path(tmp) / "source.tar.gz"
            with urlopen(SOURCE, timeout=120) as source, archive.open("wb") as target:
                copyfileobj(source, target)
        with archive.open("rb") as source:
            if file_digest(source, "sha256").hexdigest() != SHA256:
                raise ValueError(f"Unverified MiniSkydive archive, expected SHA256 {SHA256}")
        root = f"MiniSkydive-{REVISION}/skydive-arena"
        with open_tar(archive, "r:gz") as tar:
            for entry in tar:
                if entry.name.startswith(root + "/") and entry.isfile():
                    tar.extract(entry, path=tmp, filter="data")
        staged = Path(tmp) / root
        # Idempotent verification. Never overwrite local changes in the benchmark.
        if dest.exists():
            if tree(staged) != tree(dest):
                raise FileExistsError(f"Existing benchmark differs from {REVISION} in {dest}")
        else:
            staged.rename(dest)
    print(f"Verified Skydive-Arena {REVISION} at {dest}")


def tree(root):
    result = {}
    for path in root.rglob("*"):
        if path.is_file() and "__pycache__" not in path.parts:
            with path.open("rb") as source:
                result[path.relative_to(root)] = file_digest(source, "sha256").hexdigest()
    return result


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, help="Reuse a previously downloaded archive")
    parser.add_argument("--dest", type=Path, default=DEFAULT_ARENA)
    args = parser.parse_args()
    stage(args.dest, args.archive)
