"""Drive the compiled Mac inference code in one long-lived, offline process."""

import json
import os
import struct
import subprocess
from contextlib import contextmanager

import numpy as np

from .assets import ROOT

PACKET = 640


def packets(pcm, lead=480, tail=1400):
    data = np.asarray(pcm, dtype="<i2")
    end = lead * 16 + len(data)
    size = ((end + tail * 16 + PACKET - 1) // PACKET) * PACKET
    return np.pad(data, (lead * 16, size - end)), end


@contextmanager
def probe(directory, build=ROOT / "swift/release/DecisionProbe", *, paced=False):
    environment = {"DYLD_LIBRARY_PATH": str((ROOT / "ort/lib").resolve())}
    command = [str(build), str(directory)]
    if paced:
        command.append("--paced")
    with subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        env={**os.environ, **environment},
    ) as proc:

        def evaluate(pcm):
            data = pcm.astype("<i2", copy=False).tobytes()
            if not data or len(data) % 1280:
                raise ValueError("Incomplete packets")
            proc.stdin.write(struct.pack("<I", len(data)))
            proc.stdin.write(data)
            proc.stdin.flush()
            report = json.loads(proc.stdout.readline())
            if len(report["packet_ns"]) != len(data) // 1280:
                raise ValueError("Lost packet")
            return report

        try:
            yield evaluate
        finally:
            proc.stdin.close()
            if proc.wait(timeout=10) != 0:
                raise ValueError("Decision probe failed")
