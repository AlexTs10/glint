"""Replay a few complete synthetic utterances after scoring, with one advance per tick."""

import json
import time
from contextlib import contextmanager
from pathlib import Path

import numpy as np

from neo_drive.fixtures import audio_blocks
from neo_drive.native import Hearing
from neo_drive.protocol import LABELS, LOOKAHEAD, RATE, STRIDE

from .routing import variant, verify

INPUT = Path("/opt/neo/artifacts/screenspot/input")
ARMS = ("stock", "repeat", "offsets", "routed")
TICK_MS = 1000 * STRIDE / RATE


def clips(root):
    """Keep complete prompts and include the same synthetic pauses as the offline voice run."""
    manifest = json.loads((root / "tasks.json").read_bytes())
    if manifest["speaker"] != "Moira":
        raise ValueError("Unexpected evaluation speaker")
    selected = []
    for row in manifest["tasks"]:
        uid = row["id"]
        path = root / (uid + ".pcm")
        if path.resolve().parent != root.resolve() or path.is_symlink():
            raise ValueError("Unexpected PCM path")
        if not 0 < path.stat().st_size <= 2 * STRIDE * 14:
            continue
        samples = np.frombuffer(path.read_bytes(), dtype="<i2")
        n = (len(samples) + STRIDE - 1) // STRIDE + 8
        padded = np.zeros(n * STRIDE + LOOKAHEAD, dtype="<i2")
        padded[2 * STRIDE : 2 * STRIDE + len(samples)] = samples
        selected.append((uid, list(audio_blocks(padded))))
        if len(selected) == 3:
            break
    if not selected:
        raise ValueError("No complete short prompts available")
    return selected


def ensure_time(deadline):
    if time.monotonic() >= deadline:
        raise TimeoutError("Hearing study time limit")


def measure(harness, blocks, deadline):
    """Timing is wall time until Hearing.advance returns its CPU probabilities."""
    import torch

    hearing = Hearing(harness)
    elapsed, signals = [], []
    for block in blocks:
        ensure_time(deadline)
        t = time.perf_counter()
        signal = hearing.advance(block)
        elapsed.append(1000 * (time.perf_counter() - t))
        signals.append(signal)
    # Keep these checks and transfers outside the timed interval. The station
    # features are the decoder inputs. Identical label sequences alone can hide drift.
    inputs = []
    scores = []
    for signal in signals:
        scores.append(
            (
                *signal.probabilities,
                *signal.busy_probabilities,
                signal.end_probability,
                signal.speaker_probability,
            )
        )
        features = [t.reshape(-1) for station in signal.features for t in station]
        inputs.append(torch.cat([*features, signal.features.ac_bypass.reshape(-1)]))
    scores = np.asarray(scores)
    if not np.isfinite(scores).all():
        raise ValueError("Nonfinite hearing scores")
    return elapsed, scores, torch.stack(inputs).cpu()


def compare(reference, candidate):
    _, a, x = reference
    _, b, y = candidate
    if a.shape != b.shape or x.shape != y.shape or x.dtype != y.dtype:
        raise ValueError("Unpaired hearing samples")
    diff = np.abs(a[:, :8] - b[:, :8])
    return {
        "max_probability_error": float(diff.max()),
        "mean_probability_error": float(diff.mean()),
        "max_auxiliary_error": float(np.abs(a[:, 8:] - b[:, 8:]).max()),
        "idle_label_changes": int((a[:, :4].argmax(1) != b[:, :4].argmax(1)).sum()),
        "busy_label_changes": int((a[:, 4:8].argmax(1) != b[:, 4:8].argmax(1)).sum()),
        "changed_decoder_input_frames": int((x != y).any(dim=1).sum().item()),
    }


def describe(measured, reference):
    times, scores, _ = measured
    return {
        "n": len(times),
        "ms": [round(t, 3) for t in times],
        "idle": [LABELS[i] for i in scores[:, :4].argmax(1)],
        "busy": [LABELS[i] for i in scores[:, 4:8].argmax(1)],
        **compare(reference, measured),
    }


def summarize(trials):
    summary = {}
    for mode in (*ARMS, "fused"):
        rows = [t["arms"][mode] for t in trials if mode in t["arms"]]
        if not rows:
            continue
        times = [ms for r in rows for ms in r["ms"]]
        n = len(times)
        summary[mode] = {
            "n": n,
            "p50_ms": round(float(np.median(times)), 2),
            "p95_ms": round(float(np.percentile(times, 95)), 2),
            "mean_ms": round(float(np.mean(times)), 2),
            "ticks_over_stride": sum(t > TICK_MS for t in times),
            "max_probability_error": max(r["max_probability_error"] for r in rows),
            "mean_probability_error": sum(r["mean_probability_error"] * r["n"] for r in rows) / n,
            "max_auxiliary_error": max(r["max_auxiliary_error"] for r in rows),
            **{
                k: sum(r[k] for r in rows)
                for k in ("idle_label_changes", "busy_label_changes", "changed_decoder_input_frames")
            },
        }
    return summary


@contextmanager
def determinism(enabled):
    import torch

    prior = torch.are_deterministic_algorithms_enabled()
    warnings_only = torch.is_deterministic_algorithms_warn_only_enabled()
    try:
        if enabled:
            torch.use_deterministic_algorithms(True, warn_only=True)
        yield
    finally:
        if enabled:
            torch.use_deterministic_algorithms(prior, warn_only=warnings_only)


def run(harness, out: Path, cutoff: float):
    """Run on rank zero only, before binding. Never mutate a checkpoint or a live server."""
    import torch

    started = time.monotonic()
    deadline = min(cutoff, started + 150) - 5
    out.mkdir(exist_ok=True, parents=True)
    path = out / "hearing.json"
    report = {
        "scope": "Offline synthetic Moira, fresh stream per clip, one 240 ms advance at a time",
        "comparison": "Absolute difference from stock, idle and busy four-way probabilities",
        "warmup": "Two untimed advances per arm and determinism setting",
        "torch": str(torch.__version__),
        "stride_ms": TICK_MS,
        "groups": {},
        "status": "started",
    }

    def save():
        report["elapsed_s"] = round(time.monotonic() - started, 2)
        tmp = path.with_suffix(".partial")
        tmp.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
        tmp.replace(path)

    try:
        ensure_time(deadline)
        thinker = harness.q3_thinker24
        verify(thinker)
        devices = {l.gu_fp8.device for l in thinker.layer_weights}
        free = {
            str(d): round(torch.cuda.mem_get_info(d)[0] / 2**30, 2) for d in devices if d.type == "cuda"
        }
        report["free_gib"] = free
        samples = clips(INPUT)
        report["initial_determinism"] = torch.are_deterministic_algorithms_enabled()
        for group, deterministic, selected in (
            ("runtime", False, samples),
            ("deterministic_warn_only", True, samples[:1]),
        ):
            ensure_time(deadline)
            trials = []
            report["groups"][group] = data = {"trials": trials}
            with torch.no_grad(), determinism(deterministic):
                for uid, blocks in selected:
                    trials.append(trial := {"id": uid, "arms": {}})
                    reference = None
                    arms = (*ARMS, "fused") if free and not deterministic else ARMS
                    for name in arms:
                        ensure_time(deadline)
                        if name == "routed" and free and min(free.values()) < 2:
                            data["skipped_routed"] = "Insufficient workspace headroom"
                            continue
                        if name == "fused" and "skipped_fused" in data:
                            continue
                        try:
                            with variant(thinker, name):
                                if len(trials) == 1:
                                    measure(harness, blocks[:2], deadline)
                                result = measure(harness, blocks, deadline)
                        except (MemoryError, ValueError, ImportError) as exc:
                            if name != "fused":
                                raise
                            data["skipped_fused"] = str(exc)
                            save()
                            continue
                        if name == "stock":
                            reference = result
                        trial["arms"][name] = describe(result, reference)
                        data["summary"] = summarize(trials)
                        save()
                    print("Hearing comparison", group, uid, "elapsed", report["elapsed_s"], flush=True)
        report["status"] = "complete"
    except TimeoutError:
        report["status"] = "time_limit"
    except Exception as exc:
        report.update(status="error", error=type(exc).__name__)
        raise
    finally:
        save()
    return report
