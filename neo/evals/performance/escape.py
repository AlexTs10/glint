"""Compile the app's key and cancellation methods in a headless Mac test with intercepted events."""

import hashlib
import json
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).parent
SOURCES = HERE.parents[1] / "mac/Sources"


def method(text, signature):
    # The outer closing brace is at exactly four spaces in these four methods.
    start = "    " + signature
    if text.count(start) != 1:
        raise ValueError(f"Expected a single {signature} method")
    i = text.index(start)
    return text[i : text.index("\n    }", i) + 6]


def build():
    app = (SOURCES / "SkydiveNeo/App.swift").read_text()
    drive = (SOURCES / "SkydiveNeo/Drive.swift").read_text()
    methods = [
        method(app, "private func onKey("),
        method(app, "@objc private func close("),
        method(drive, "func stop("),
        method(drive, "private func cancelAction("),
    ]
    text = (HERE / "EscapeProbe.swift.in").read_text()
    for name, replacement in zip(
        ("APP_KEY", "APP_CLOSE", "DRIVE_STOP", "DRIVE_CANCEL"), methods, strict=True
    ):
        token = "// " + name
        if text.count(token) != 1:
            raise ValueError("Missing Mac probe source placeholder")
        text = text.replace(token, replacement)
    return text, hashlib.sha256("\n".join(methods).encode()).hexdigest()


def measure():
    source, digest = build()
    with tempfile.TemporaryDirectory() as work:
        file = Path(work) / "EscapeProbe.swift"
        binary = Path(work) / "probe"
        file.write_text(source)
        linked = [SOURCES / f"DriveCore/{name}.swift" for name in ("Wire", "Executor")]
        subprocess.run(
            ["swiftc", "-O", "-parse-as-library", *linked, file, "-o", binary], check=True, timeout=120
        )
        result = json.loads(subprocess.check_output([binary], timeout=45))
    return {"methods_sha256": digest, **result}


if __name__ == "__main__":
    print(json.dumps(measure(), allow_nan=False, indent=2))
