"""Summarize anonymous timestamps from macOS log show, without ever reading screen images."""

import argparse
import json
from datetime import datetime
from pathlib import Path

import numpy as np


def stats(times):
    if not times:
        return None
    return {
        "n": len(times),
        "p50_ms": round(float(np.median(times)), 3),
        "p95_ms": round(float(np.percentile(times, 95)), 3),
        "maximum_ms": round(float(max(times)), 3),
    }


def summarize(lines):
    first = start = last = None
    durations, gaps = [], []
    count = abandoned = 0
    for line in lines:
        if "SkydiveNeo[" not in line:
            continue
        if "RPDaemonProxy captureScreenshot:" in line:
            stamp = datetime.strptime(line[:23], "%Y-%m-%d %H:%M:%S.%f")
            if start is not None:
                abandoned += 1
            if last:
                gaps.append((stamp - last).total_seconds() * 1000)
            first = first or stamp
            last = start = stamp
            count += 1
        if "SCStream dealloc" in line and start is not None:
            stamp = datetime.strptime(line[:23], "%Y-%m-%d %H:%M:%S.%f")
            durations.append((stamp - start).total_seconds() * 1000)
            start = None
    if not durations or not gaps or last <= first or min(durations) < 0:
        raise ValueError("No matching sequential capture interval")
    return {
        "capture_requests": count,
        "unpaired": abandoned + int(start is not None),
        "request_to_stream_deallocation": stats(durations),
        "request_spacing": stats(gaps),
        "mean_requests_per_second": round((count - 1) / (last - first).total_seconds(), 3),
        "interval_note": "ReplayKit request to SCStream deallocation. A lifecycle proxy, not the capture callback or the JPEG upload. Includes initial frame.",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    print(json.dumps(summarize(parser.parse_args().log.read_text().splitlines()), indent=2))
