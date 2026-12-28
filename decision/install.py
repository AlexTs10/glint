"""Install the pinned 8-bit Jev-Style reference runtime outside the app bundle."""
import hashlib
import json
from pathlib import Path
import subprocess
from concurrent.futures import ThreadPoolExecutor

root = Path.home() / "Library/Application Support/Glint/jev-v3"
spec = json.loads(Path(__file__).with_name("files.json").read_text())
base = "https://huggingface.co/chaoliangUNSW/Jev-Style-0.8B-Decision-v3-MLX/resolve/" + spec["revision"]
root.mkdir(parents=True, exist_ok=True)


def valid(path, digest):
    if not path.is_file():
        return False
    # Hugging Face LFS uses SHA256. Small files use Git blob identifiers.
    with path.open('rb') as stream:
        if len(digest) == 64:
            return hashlib.file_digest(stream, "sha256").hexdigest() == digest
        header = f"blob {path.stat().st_size}\0".encode()
        return hashlib.sha1(header + stream.read()).hexdigest() == digest


def fetch(item):
    name, digest = item
    path = root / name
    if valid(path, digest):
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".part")
    subprocess.run(["curl", "-fsSL", "--retry", "3", "-C", "-", "-o", str(tmp), f"{base}/{name}"], check=True)
    if not valid(tmp, digest):
        tmp.unlink()
        raise ValueError(f"Bad download for {name}")
    tmp.replace(path)
    print("Verified", name, flush=True)


with ThreadPoolExecutor(4) as pool:
    downloads = list(pool.submit(fetch, item) for item in spec["files"].items())
    python = root / "env/bin/python"
    if not python.exists():
        subprocess.run(["uv", "venv", "--python", "3.12", str(root / "env")], check=True)
    subprocess.run(["uv", "pip", "install", "--python", str(python), "mlx==0.33.0", "mlx-lm==0.31.3",
                    "numpy==2.5.5", "tokenizers==0.23.3", "transformers==5.27.1"], check=True)
    for job in downloads:
        job.result()
print("Installed Jev-Style 0.8B MLX in", root)
