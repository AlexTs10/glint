"""Fetch only public, pinned dependencies for the experimental Apple Silicon build."""

import argparse
import hashlib
import json
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path("artifacts/decision")
ENCODER_SHA = "2981b85cfd6a4647ec37fe139e268cbc2c8a24102bf1fbb70dedeb7964995be8"
ENCODER = ROOT / "encoder_model_int8.onnx"
SDK = ROOT / "ort"
VERSION = "1.24.4"
ORT_NAME = f"libonnxruntime.{VERSION}.dylib"
WEIGHTS = Path("checkpoints/decision")
MODEL_FILES = ("timing.onnx", "intent.onnx", "ending.onnx", "continuation.json", ENCODER.name)
SOURCES = (
    "DriveCore/Decisions.swift",
    "DecisionRuntime/DecisionRuntime.cpp",
    "DecisionRuntime/include/DecisionRuntime.h",
    "DecisionProbe/main.swift",
    "SkydiveNeo/Drive.swift",
)
TRAIN_SHA = "af14739ee7dc311471de98f5f9d2c9191b18aedfe957f4a6ff791c709868ff58"
TEST_SHA = "cc2a00c1147c2254e9be3fa0f779d8c17421dc349b86366567a8edfa9acd51df"
SPEECH = ROOT / "speech_commands_v0.02.tar.gz"
HELD_OUT = ROOT / "speech_commands_test_set_v0.02.tar.gz"


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def inference_identity(directory):
    sources = Path("mac/Sources")
    return {
        "weights": {name: sha(directory / name) for name in MODEL_FILES},
        "mac_sha256": {name: sha(sources / name) for name in SOURCES},
    }


def verify(path, expected):
    if sha(path) != expected:
        raise ValueError(f"Unexpected digest for {path.name}")
    return path


def fetch(url, path, digest):
    if path.exists():
        return verify(path, digest)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(path.suffix + ".part")
    subprocess.run(
        ["curl", "-fsSL", "--proto", "=https", "--retry", "3", "-C", "-", "-o", str(part), url], check=True
    )
    verify(part, digest).replace(path)
    return path


def runtime():
    archive = fetch(
        f"https://github.com/microsoft/onnxruntime/releases/download/v{VERSION}/onnxruntime-osx-arm64-{VERSION}.tgz",
        ROOT / "ort.tgz",
        "93787795f47e1eee369182e43ed51b9e5da0878ab0346aecf4258979b8bba989",
    )
    if not SDK.exists():
        with TemporaryDirectory(dir=ROOT) as temp:
            path = Path(temp) / "ort"
            path.mkdir()
            subprocess.run(
                ["tar", "xzf", str(archive), "--strip-components=1", "-C", str(path)], check=True
            )
            path.rename(SDK)
    for name in (ORT_NAME, "libonnxruntime.dylib"):
        verify(SDK / "lib" / name, "872533f130f1839a5bc01788ddb4f75c83a189763441ba1178788ed965449289")
    fetch(
        "https://huggingface.co/onnx-community/moonshine-tiny-ONNX/resolve/"
        "a6da1241cd305dcd64eab1edbd615f2bb9aabb95/onnx/encoder_model_int8.onnx",
        ENCODER,
        ENCODER_SHA,
    )
    fetch(
        "https://raw.githubusercontent.com/moonshine-ai/moonshine/"
        "d8d8fa29d05ca67441a7719e70099f9f48917a93/LICENSE",
        ROOT / "moonshine-license",
        "fa7d1174dd8af6a7cd280be20b80d10095ed4c19b5b20b61a7715c3ad790dc5f",
    )


def stage():
    """Recreate the same model files for the development probe and signed app."""
    manifest = json.loads((WEIGHTS / "manifest.json").read_bytes())
    target = ROOT / "release"
    target.mkdir(exist_ok=True, parents=True)
    for name in MODEL_FILES:
        path = ENCODER if name == ENCODER.name else WEIGHTS / name
        source = verify(path, manifest["weights"][path.name])
        shutil.copyfile(source, target / source.name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", action="store_true", help="Verify and stage the published model files")
    parser.add_argument(
        "--speech",
        action="store_true",
        help="Include the two public Speech Commands archives for evaluation",
    )
    args = parser.parse_args()
    runtime()
    if args.stage:
        stage()
    if args.speech:
        for path, sha in ((SPEECH, TRAIN_SHA), (HELD_OUT, TEST_SHA)):
            fetch("https://storage.googleapis.com/download.tensorflow.org/data/" + path.name, path, sha)


if __name__ == "__main__":
    main()
