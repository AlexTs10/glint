"""Run isolated OSWorld subsets with synthetic speech. Never connects to a host desktop."""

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


def select(rows, requested, limit):
    if requested:
        selected = []
        for prefix in requested:
            matches = [r for r in rows if r["id"].startswith(prefix)]
            if len(matches) != 1 or matches[0] in selected:
                raise ValueError(f"Unknown, repeated or ambiguous task {prefix!r}")
            selected.append(matches[0])
    else:
        # Preserve the original Calc/Impress order and include each new domain.
        by_domain = {}
        for r in rows:
            by_domain.setdefault(r["domain"], []).append(r)
        selected = [
            r for group in zip_longest(*(by_domain[k] for k in sorted(by_domain))) for r in group if r
        ]
    if limit is not None and limit <= 0:
        raise ValueError("Use a positive task limit")
    return selected[:limit]


def save(args, results, total, selected):
    scored = [r["reward"] for r in results if "reward" in r]
    data = {
        "benchmark": "osworld_verified_offline_office_synthetic_speech",
        "scope": "adapted Xvfb desktop, official file metrics, synthetic English speech",
        "subset": "additional" if getattr(args, "extra", False) else "original",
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
    if getattr(args, "apps", False):
        data.update(
            subset="applications",
            benchmark="apps_no_input" if args.control else "osworld_verified_offline_apps_synthetic_speech",
            scope="Offline application settings and files in a fresh Xvfb desktop",
        )
    elif getattr(args, "control", False):
        data.update(
            benchmark="office_unchanged_files_after_save",
            scope="Open and save each file with the real desktop worker and no model",
            nonzero_rewards=sum(value > 0 for value in scored),
        )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    tmp = args.out.with_suffix(".partial")
    tmp.write_text(json.dumps(data, indent=2, allow_nan=False) + "\n")
    tmp.replace(args.out)


async def interact(client, args, desktop, directory, result):
    if args.control:
        if not desktop.observe().startswith(b"\xff\xd8"):
            raise ValueError("Missing initial desktop image")
    else:
        pcm = read_wave(directory / "prompt.wav").tobytes()
        result.update(await run(client, args.url, desktop, pcm, steps=args.steps, seconds=args.seconds))


async def evaluate(args):
    require_isolated()
    if args.apps:
        from .app_desktop import sandbox as app_sandbox
        from .apps import load, reward
    elif args.extra:
        from .extra import load, reward
    else:
        from .scoring import load, reward
    rows, metrics = load(args.bundle)
    cases = select(rows, args.id, args.limit)
    results = []
    save(args, results, len(rows), len(cases))
    async with ClientSession() as client:
        for row in cases:
            uid = row["id"]
            result = {"id": uid, "domain": row["domain"], "speech_s": row["speech_s"]}
            directory = args.bundle / uid
            try:
                if args.apps:
                    with app_sandbox(args.bundle, row) as (desktop, state):
                        await interact(client, args, desktop, directory, result)
                        result["postcondition"] = desktop.finish()
                        if result["postcondition"] != row["post"] and (
                            row["post"] != "quit" or row["required"]
                        ):
                            raise RuntimeError("Application did not complete its evaluation postcondition")
                        result["reward"] = reward(metrics, row, desktop.home, state)
                else:
                    ext = Path(row["filename"]).suffix
                    src, ref = directory / ("input" + ext), directory / ("reference" + ext)
                    with tempfile.TemporaryDirectory() as work:
                        actual = Path(work) / ("result" + ext)
                        with sandbox(src, row["filename"]) as desktop:
                            await interact(client, args, desktop, directory, result)
                            result["evaluation_save_posted"] = desktop.finish(actual)
                        result["reward"] = reward(metrics, row, actual, ref)
            except Exception as exc:  # noqa: BLE001 - preserve every failed attempt in the report.
                result["error"] = f"{type(exc).__name__} {exc}".replace(
                    args.url or "http://127.0.0.1", "<drive>"
                )[:300]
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
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--url")
    mode.add_argument("--control", action="store_true", help="Check scoring after just opening and saving")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--bundle", type=Path)
    subset = parser.add_mutually_exclusive_group()
    subset.add_argument("--extra", action="store_true", help="Run the independent additional document set")
    subset.add_argument("--apps", action="store_true", help="Run the isolated non-Office applications")
    parser.add_argument("--id", action="append", help="Reviewed task UUID or unique prefix")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--steps", type=int, default=100)
    parser.add_argument("--seconds", type=float, default=180)
    parser.add_argument("--fail-fast", action="store_true")
    args = parser.parse_args()
    if args.bundle is None:
        args.bundle = ROOT / ("extra/bundle" if args.extra else "apps/bundle" if args.apps else "bundle")
    if args.steps < 1 or not 0 < args.seconds < float("inf"):
        parser.error("Use a positive step and time budget")
    raise SystemExit(int(asyncio.run(evaluate(args))))


if __name__ == "__main__":
    main()
