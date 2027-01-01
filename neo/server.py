"""A private, scale-to-zero Neo OSS websocket for Drive."""

import os
import subprocess
import tarfile
from pathlib import Path

import modal

from weights import REV, ROOT, volume

CODE = "aabcd1e0e9033a4f63216bbdd80cfabbf0b95c7a"
ARCHIVE_SHA256 = "0dbb81d771a432dfef30dcfc078fc3fac0fb0f2023e0b68f948b0af38489062c"
app = modal.App("glint-neo-drive")
cache = modal.Volume.from_name("glint-neo-kernels-" + CODE[:10], create_if_missing=True)
STARTUP = Path("/kernels/sm90-cu128.tar")
# Each input to this particular Conv3d is exactly one kernel wide in T, H and W.
# Reuse its weights as a linear map to avoid a very slow per-patch convolution.
PATCH_VISION = """
from pathlib import Path

source = Path("/opt/venv/lib/python3.12/site-packages/transformers/models/qwen4_moe/modeling_qwen4_moe.py")
text = source.read_text()
old = "self.proj(hidden_states.to(dtype=target_dtype)).view(-1, self.embed_dim)"
new = "torch.nn.functional.linear(hidden_states.to(dtype=target_dtype).flatten(1), self.proj.weight.flatten(1), self.proj.bias)"
if text.count(old) != 1 or "kernel_size=kernel_size, stride=kernel_size" not in text:
    raise RuntimeError("Unexpected Qwen4 patch embedding implementation")
source.write_text(text.replace(old, new))
"""
image = (
    modal.Image.from_registry("nvidia/cuda:12.8.1-devel-ubuntu24.04", add_python="3.12")
    .entrypoint([])
    .apt_install(
        "build-essential",
        "ca-certificates",
        "curl",
        "libnuma1",
        "libsndfile1",
        "python3.12-dev",
        "python3.12-venv",
    )
    .run_commands(
        f"curl -fsSL --retry 4 https://codeload.github.com/Skywalker-yqz/Skydive-Neo/tar.gz/{CODE} -o /tmp/neo.tar.gz"
        f" && echo '{ARCHIVE_SHA256}  /tmp/neo.tar.gz' | sha256sum -c -"
        " && mkdir /opt/neo && tar xzf /tmp/neo.tar.gz -C /opt/neo --strip-components=1 && rm /tmp/neo.tar.gz",
        "/usr/bin/python3.12 -m venv /opt/venv"
        " && /opt/venv/bin/python /opt/neo/env/install.py linux-oss-cuda --jobs 8 --cache /tmp/neo-wheels"
        " && rm -rf /tmp/neo-wheels",
    )
    .env(
        {
            "CUDA_HOME": "/usr/local/cuda",
            # Leave space for concurrent hearing scratch, independent sessions and visual prefill.
            "QWEN4_PREFILL_RESERVE_FREE_GB": "15",
            "SKYDIVE_MODEL": str(ROOT),
            "SKYDIVE_KERNEL_CACHE": "/kernels",
            "TORCH_CUDA_ARCH_LIST": "9.0",
        }
    )
    .run_commands("python - <<'PY'\n" + PATCH_VISION + "\nPY")
    .run_commands("/opt/venv/bin/python -m pip install --no-cache-dir aiohttp==3.13.3")
    .env({"PYTHONPATH": "/opt/neo", "PYTHONDONTWRITEBYTECODE": "1"})
    .add_local_dir(
        Path(__file__).parent / "neo_drive",
        remote_path="/opt/neo/neo_drive",
        ignore=lambda p: p.suffix != ".py",
        copy=True,
    )
    .run_commands("cd /opt/neo && /opt/venv/bin/python -m neo_drive.install /opt/neo")
)

# Only the service gets the reviewed checkpoint. An isolated study starts from stock weights.
head = os.environ.get("NEO_DUPLEX_HEAD", str(Path(__file__).parent / "checkpoints" / "joint.npz"))
service_image = image
if head and head != "stock":
    service_image = image.add_local_file(head, "/opt/drive-head.npz", copy=True).env(
        {"NEO_DUPLEX_HEAD": "/opt/drive-head.npz"}
    )


def launch(host):
    if (ROOT / "ready").read_text() != REV:
        raise RuntimeError("Run modal run weights.py::cache first")
    env = dict(os.environ, PATH="/opt/venv/bin:/usr/local/cuda/bin:" + os.environ["PATH"])
    base = {"cwd": "/opt/neo", "env": env}
    py = "/opt/venv/bin/python"
    serve = [py, "serve.py", "--arch", "oss", "--tp", "2", "--quant", "hybrid"]
    if STARTUP.exists():
        with tarfile.open(STARTUP) as kernels:
            kernels.extractall("/root", filter="data")
        print("Restored Neo CUDA and Triton caches", flush=True)
    else:
        subprocess.run([py, "env/check.py", "linux-oss-cuda", "--tp", "2"], **base, check=True)
        subprocess.run([*serve, "--check"], **base, check=True)
        subprocess.run([*serve, "--precompile-only"], **base, check=True)
        cache.commit()
    return subprocess.Popen([*serve, "--host", host, "--port", "18710"], **base)


@app.function(
    image=service_image.add_local_python_source("weights"),
    gpu="H100:2",
    cpu=8,
    memory=131072,
    volumes={ROOT: volume.with_mount_options(read_only=True), "/kernels": cache},
    region="eu",
    routing_region="eu-west",
    min_containers=0,
    max_containers=1,
    scaledown_window=60,
    timeout=3600,
)
@modal.concurrent(max_inputs=4)
@modal.web_server(port=18710, startup_timeout=1200, requires_proxy_auth=True)
def drive():
    launch("0.0.0.0")
