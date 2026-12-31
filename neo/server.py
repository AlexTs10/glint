"""One private, scale-to-zero Skydive-Neo OSS server for the original Mac client."""

import os
import socket
import subprocess
import tarfile
import time
from pathlib import Path

import modal

from weights import REV, ROOT, volume

CODE = "aabcd1e0e9033a4f63216bbdd80cfabbf0b95c7a"
ARCHIVE_SHA256 = "0dbb81d771a432dfef30dcfc078fc3fac0fb0f2023e0b68f948b0af38489062c"
app = modal.App("glint-neo")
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
    .apt_install("build-essential", "ca-certificates", "curl", "libnuma1", "libsndfile1",
                 "python3.12-dev", "python3.12-venv")
    .run_commands(
        f"curl -fsSL --retry 4 https://codeload.github.com/Skywalker-yqz/Skydive-Neo/tar.gz/{CODE} -o /tmp/neo.tar.gz"
        f" && echo '{ARCHIVE_SHA256}  /tmp/neo.tar.gz' | sha256sum -c -"
        " && mkdir /opt/neo && tar xzf /tmp/neo.tar.gz -C /opt/neo --strip-components=1 && rm /tmp/neo.tar.gz",
        "/usr/bin/python3.12 -m venv /opt/venv"
        " && /opt/venv/bin/python /opt/neo/env/install.py linux-oss-cuda --jobs 8 --cache /tmp/neo-wheels"
        " && rm -rf /tmp/neo-wheels",
    )
    .env({"CUDA_HOME": "/usr/local/cuda", "SKYDIVE_MODEL": str(ROOT),
          "SKYDIVE_KERNEL_CACHE": "/kernels", "TORCH_CUDA_ARCH_LIST": "9.0"})
    .run_commands("python - <<'PY'\n" + PATCH_VISION + "\nPY")
    .add_local_python_source("weights")
)


@app.server(
    image=image, gpu="H100:2", cpu=8, memory=131072,
    volumes={ROOT: volume.with_mount_options(read_only=True), "/kernels": cache},
    routing_region="eu-west", compute_region="eu", port=18710,
    min_containers=0, max_containers=1, target_concurrency=8,
    scaledown_window=120, startup_timeout=1800, unauthenticated=False,
)
class Neo:
    @modal.enter()
    def start(self):
        if (ROOT / "ready").read_text() != REV:
            raise RuntimeError("Run modal run weights.py::cache first")
        env = dict(os.environ, PATH="/opt/venv/bin:/usr/local/cuda/bin:" + os.environ["PATH"])
        base = {"cwd": "/opt/neo", "env": env}
        py = "/opt/venv/bin/python"
        serve = [py, "serve.py", "--arch", "oss", "--tp", "2", "--quant", "hybrid"]
        # Restore the compiler caches at their original paths. Triton records absolute paths.
        # One archive avoids thousands of small network reads during startup.
        first_boot = not STARTUP.exists()
        if first_boot:
            subprocess.run([py, "env/check.py", "linux-oss-cuda", "--tp", "2"], **base, check=True)
            subprocess.run([*serve, "--check"], **base, check=True)
            subprocess.run([*serve, "--precompile-only"], **base, check=True)
            cache.commit()
        else:
            with tarfile.open(STARTUP) as kernels:
                kernels.extractall("/root", filter="data")
            print("Restored Neo CUDA and Triton caches", flush=True)
        self.process = subprocess.Popen([*serve, "--host", "0.0.0.0", "--port", "18710"], **base)
        # The model binds its port after warm-up. Fail promptly if torchrun exits first.
        while self.process.poll() is None:
            with socket.socket() as sock:
                if sock.connect_ex(("127.0.0.1", 18710)) == 0:
                    break
            time.sleep(1)
        else:
            raise RuntimeError(f"Neo exited during startup ({self.process.returncode})")
        if first_boot:
            tmp = STARTUP.with_suffix(".tmp")
            subprocess.run(["tar", "-cf", str(tmp), "-C", "/root",
                            ".triton/cache", ".cache/skydive-neo/oss"], check=True)
            tmp.replace(STARTUP)
            cache.commit()
