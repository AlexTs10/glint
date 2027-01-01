"""Isolate windowing from changes to the CPU thread count and the decision policy."""

import os
import shutil
import subprocess
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from .__main__ import longer, save
from .assets import ROOT, SDK, inference_identity, sha
from .interleave import Interleaved, compare
from .probe import probe
from .replay import BASE

REPORT = BASE / "decision-windows.json"


def control_source():
    # The 60 s cap is enforced before scheduling a window. Push just that
    # window past the cap in a temporary build. No runtime switch in Drive.
    text = Path("mac/Sources/DriveCore/Decisions.swift").read_text()
    step = "static let step = 240 * packet"
    if text.count(step) != 1:
        raise ValueError("Check window dimensions before running the control")
    return text.replace(step, "static let step = 1500 * packet")


def single_thread_source():
    text = Path("mac/Sources/DecisionRuntime/DecisionRuntime.cpp").read_text()
    setting = "options.SetIntraOpNumThreads(4);"
    if text.count(setting) != 1:
        raise ValueError("Check encoder thread count before running the control")
    return text.replace(setting, "options.SetIntraOpNumThreads(1);")


def build_control(folder, *, single):
    folder.mkdir()
    shutil.copy("mac/Package.swift", folder)
    for name in ("Sources", "Tests"):
        shutil.copytree(Path("mac") / name, folder / name)
    source = folder / "Sources/DriveCore/Decisions.swift"
    source.write_text(control_source())
    runtime = folder / "Sources/DecisionRuntime/DecisionRuntime.cpp"
    if single:
        runtime.write_text(single_thread_source())
    subprocess.run(
        ["swift", "build", "--package-path", str(folder), "-c", "release", "--product", "DecisionProbe"],
        env={**os.environ, "NEO_ORT_ROOT": str(SDK.resolve())},
        check=True,
    )
    return folder / ".build/release/DecisionProbe", sha(source), sha(runtime)


def contrast(rows):
    threads = compare([(single, whole) for single, whole, _ in rows])
    data = compare([(whole, streamed) for _, whole, streamed in rows])
    data["single_thread"] = threads["previous"]
    data["single_to_four_readout_change_ms"] = threads["paired_readout_change_ms"]
    data["whole_recording"] = data.pop("previous")
    data["streaming"] = data.pop("current")
    if (
        data["single_thread"]["streamed"]
        or data["whole_recording"]["streamed"]
        or not data["streaming"]["streamed"]
    ):
        raise ValueError("Both streaming and whole-recording conditions are required")
    return data


def finished_cpu_seconds():
    import resource

    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return usage.ru_utime + usage.ru_stime


@contextmanager
def timed(client, times, name):
    # wait() charges a child's total CPU time as the probe exits.
    with client as process:
        yield process
        before = finished_cpu_seconds()
    times[name] = round(finished_cpu_seconds() - before, 3)


def run():
    release = ROOT / "release"
    with TemporaryDirectory() as folder:
        single, single_digest, runtime = build_control(Path(folder) / "single", single=True)
        batch, digest, _ = build_control(Path(folder) / "batch", single=False)
        if single_digest != digest or sha(single) == sha(batch):
            raise ValueError("Expected distinct encoders and identical whole-recording rules")
        times = {}
        with (
            timed(probe(release, single), times, "single_thread") as serial,
            timed(probe(release, batch), times, "whole_recording") as whole,
            timed(probe(release), times, "streaming") as streaming,
        ):
            meter = Interleaved(serial, whole, streaming)
            longer(meter)
    save(ROOT / "window-details.json", meter.rows)
    result = {
        "scope": "Same policy throughout. Latency changes compare four threads vs one, then streaming vs whole using four.",
        **inference_identity(release),
        "control_decisions_sha256": digest,
        "single_runtime_sha256": runtime,
        "probe_cpu_seconds": times,
        "padded_audio_seconds": round(len(meter.meters[0].clocks) * 0.04, 3),
        "osworld": contrast(meter.rows[:102]),
        "arena": contrast(meter.rows[102:]),
    }
    save(REPORT, result)
    for name in ("osworld", "arena"):
        print(name, result[name]["paired_readout_change_ms"])


if __name__ == "__main__":
    run()
