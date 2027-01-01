"""Run the isolated, synthetic-speech Office subset. Never connects to a host desktop."""

import argparse
import asyncio
import json
import statistics
import tempfile
from itertools import zip_longest
from pathlib import Path

from aiohttp import ClientSession

from neo_drive.fixtures import read_wave

from .drive import run
from .office import require_isolated, sandbox
from .prepare import FILES, HISTORICAL, ROOT, VERIFIED
from .scoring import load, reward


def select(rows, requested, limit):
    if requested:
        selected = []
        for prefix in requested:
            matches = [r for r in rows if r["id"].startswith(prefix)]
            if len(matches) != 1 or matches[0] in selected:
                raise ValueError(f"Unknown, repeated or ambiguous task {prefix!r}")
            selected.append(matches[0])
    else:
        calc = [r for r in rows if r["metric"] == "compare_table"]
        slides = [r for r in rows if r["metric"] == "compare_pptx_files"]
        selected = [r for pair in zip_longest(calc, slides) for r in pair if r]
    if limit is not None and limit <= 0:
        raise ValueError("Use a positive task limit")
    return selected[:limit]


def save(args, results, total, selected):
    scored = [r["reward"] for r in results if "reward" in r]
    data = {
        "benchmark": "osworld_verified_offline_office_synthetic_speech",
        "scope": "adapted Xvfb desktop, official file metrics, synthetic English speech",
        "historical_manifest": HISTORICAL,
        "scorers": VERIFIED,
        "asset_revision": FILES,
        "reference_count": 361,
        "eligible": total,
        "outside_subset": 361 - total,
        "selected": selected,
        "completed_attempts": len(results),
        "scored": len(scored),
        "unscored": 361 - len(scored),
        "errors": len(results) - len(scored),
        "mean_reward_scored_subset": statistics.fmean(scored) if scored else None,
        "step_limit": args.steps,
        "time_limit_s": args.seconds,
        "results": results,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    tmp = args.out.with_suffix(".partial")
    tmp.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n")
    tmp.replace(args.out)


async def evaluate(args):
    require_isolated()
    rows, metrics = load(args.bundle)
    cases = select(rows, args.id, args.limit)
    results = []
    save(args, results, len(rows), len(cases))
    async with ClientSession() as client:
        for row in cases:
            uid = row["id"]
            result = {"id": uid, "domain": row["domain"], "speech_s": row["speech_s"]}
            directory = args.bundle / uid
            ext = Path(row["filename"]).suffix
            src, ref = directory / ("input" + ext), directory / ("reference" + ext)
            pcm = read_wave(directory / "prompt.wav").tobytes()
            try:
                with tempfile.TemporaryDirectory() as work:
                    actual = Path(work) / ("result" + ext)
                    with sandbox(src, row["filename"]) as desktop:
                        result.update(
                            await run(
                                client, args.url, desktop, pcm, steps=args.steps, seconds=args.seconds
                            )
                        )
                        result["evaluation_save_posted"] = desktop.finish(actual)
                    result["reward"] = reward(metrics, row, actual, ref)
            except Exception as exc:  # noqa: BLE001 - preserve every failed attempt in the report.
                result["error"] = f"{type(exc).__name__} {exc}".replace(args.url, "<drive>")[:300]
            results.append(result)
            save(args, results, len(rows), len(cases))
            print(json.dumps({k: v for k, v in result.items() if k != "events"}), flush=True)
            if args.fail_fast and "error" in result:
                break
    return any("error" in row for row in results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--isolated",
        required=True,
        action="store_true",
        help="Confirm a disposable Linux worker with no host files or public network access",
    )
    parser.add_argument("--url", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--bundle", type=Path, default=ROOT / "bundle")
    parser.add_argument("--id", action="append", help="Reviewed task UUID or unique prefix")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--steps", type=int, default=100)
    parser.add_argument("--seconds", type=float, default=180)
    parser.add_argument("--fail-fast", action="store_true")
    args = parser.parse_args()
    if args.steps < 1 or not 0 < args.seconds < float("inf"):
        parser.error("Use a positive step and time budget")
    raise SystemExit(int(asyncio.run(evaluate(args))))


if __name__ == "__main__":
    main()
