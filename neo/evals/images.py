"""Build the isolated test environment separately from the deployed service."""

import os
import shutil
import tempfile
from pathlib import Path

import modal

import server

PYTHON = "/opt/venv/bin/python"
RUNNER = "/opt/eval/bin/python"
ROOT = Path(__file__).resolve().parents[1]


def verify_workspace(name):
    if "NEO_DUPLEX_HEAD" in os.environ or "NEO_DRIVE_CHECKPOINT" in os.environ:
        raise ValueError("Unset checkpoint overrides to test the checked-in weights")
    workspace = modal.Workspace.from_context()
    workspace.hydrate()
    if name != workspace.name:
        raise ValueError("Wrong billing workspace")
    print("Billing workspace", workspace.name, flush=True)


def base():
    # Keep Office's NumPy 1.x dependency away from the CUDA environment.
    return (
        server.service_image.env({"PLAYWRIGHT_BROWSERS_PATH": "/opt/arena-browsers"})
        .apt_install(
            "xvfb",
            "xauth",
            "xdotool",
            "openbox",
            "libreoffice-calc",
            "libreoffice-impress",
            "fonts-liberation",
            "fonts-crosextra-carlito",
            "fonts-dejavu-core",
            "dbus-x11",
            "espeak-ng",
            "fonts-noto-color-emoji",
        )
        .add_local_file(ROOT / "evals/osworld/requirements.txt", "/opt/eval-requirements.txt", copy=True)
        .run_commands(
            "/usr/bin/python3.12 -m venv /opt/eval",
            f"{RUNNER} -m pip install --no-cache-dir -r /opt/eval-requirements.txt playwright==1.56.0",
            f"{RUNNER} -m playwright install --with-deps --only-shell chromium",
        )
    )


def files(image, src, dest, predicate):
    src = ROOT / src
    if not src.is_dir() or any(p.is_symlink() for p in src.rglob("*")):
        raise ValueError("Missing or linked asset in " + str(src))
    return image.add_local_dir(src, remote_path=dest, copy=True, ignore=lambda p: not predicate(p))


def cpu_image():
    image = base()
    for folder in ["arena/skydive-arena", "arena/prompts", "duplex/fixture", "osworld/bundle"]:
        image = files(
            image,
            "artifacts/" + folder,
            "/opt/neo/artifacts/" + folder,
            lambda p: "__pycache__" not in p.parts and p.name != ".DS_Store",
        )
    return image


def extra_image():
    source = "artifacts/osworld/extra/bundle"
    image = (
        base()
        .apt_install("libreoffice-writer")
        .run_commands(f"{RUNNER} -m pip install --no-cache-dir python-docx==1.2.0 odfpy==1.4.1")
    )
    return files(
        image,
        source,
        "/opt/neo/" + source,
        lambda p: "__pycache__" not in p.parts and p.name != ".DS_Store",
    )


def desktop_image():
    return (
        base()
        .apt_install("gimp", "vlc", "vlc-plugin-qt", "thunar")
        .run_commands(
            "useradd --no-create-home --home-dir /home/user --shell /bin/bash user",
            "test ! -e /home/user && command -v thunar && gimp --version && dpkg-query -W vlc",
        )
    )


def apps_image():
    source = "artifacts/osworld/apps/bundle"
    return files(
        desktop_image(),
        source,
        "/opt/neo/" + source,
        lambda p: "__pycache__" not in p.parts and p.name != ".DS_Store",
    )


def suites(image):
    # Modal reads files lazily. Snapshot the runner so a long build cannot mix revisions.
    snapshot = Path(tempfile.mkdtemp(prefix="runner-", dir=ROOT / "artifacts/evaluation"))
    for source in (ROOT / "evals").rglob("*.py"):
        if source.name.startswith("test_") or "__pycache__" in source.parts:
            continue
        if source.is_symlink() or not source.resolve().is_relative_to(ROOT / "evals"):
            raise ValueError("Unexpected evaluation source")
        dest = snapshot / source.relative_to(ROOT / "evals")
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, dest)
    return files(image, snapshot, "/opt/neo/evals", lambda p: p.suffix == ".py")


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True)
    args = parser.parse_args()
    verify_workspace(args.workspace)
    with modal.enable_output(), modal.App("glint-neo-eval-image").run() as app:
        cpu_image().build(app)
