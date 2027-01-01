"""Run an offline Skydive-Arena evaluation using a dedicated local Neo Drive."""

import argparse
import asyncio
import json
import time
import wave
from collections import Counter
from pathlib import Path
from statistics import mean
from subprocess import SubprocessError

from aiohttp import ClientError, ClientSession, ClientTimeout
from playwright.async_api import Error as BrowserError
from playwright.async_api import TimeoutError as BrowserTimeout

from neo_drive.protocol import RATE, VERSION

from . import ARTIFACTS, DEFAULT_ARENA, REVISION, TASKS, VIEWPORT
from .drive import Drive, health_url, wait_ready
from .environment import (
    Aborted,
    chromium,
    export,
    finished,
    isolated_page,
    score,
    setup,
    start_selector,
    started,
)
from .media import Sound
from .prompts import CACHE, render


class NoStart(Exception):
    pass


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    tmp.replace(path)


async def attempt(args, browser, client, task, row, directory):
    sound = Sound(monitor_only=args.idle or args.prompt_only)
    async with isolated_page(browser, args.root, sound.append) as (page, errors):
        text = await setup(page, args.root, task, args.level)
        await page.mouse.move(0, 0)
        if errors:
            raise RuntimeError(errors)
        drive = Drive(page, sound)

        async def watch():
            if args.idle:
                row["launcher"] = "idle_control"
                await page.click(start_selector(task))
                await started(page, task)
                if args.level and task in {"foley", "duet"}:
                    # Only single-level drills have a second, untimed Play overlay.
                    await page.click(".dt-play" if task == "duet" else ".fl .btn")
            else:
                grace = args.start_timeout + len(sound.prompt) / (RATE * 2)
                try:
                    await started(page, task, timeout=grace)
                    row["launcher"] = "model"
                except BrowserTimeout:
                    if not args.operator_start or not await page.is_visible(start_selector(task)):
                        raise NoStart from None
                    row["launcher"] = "operator"
                    target = page.locator(start_selector(task))
                    box = await target.bounding_box()
                    if not box:
                        raise NoStart from None
                    await target.click(timeout=3000)
                    drive.inputs.cursor = (box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
                    await started(page, task)
                row["started_ms"] = drive.ms()
            began = time.monotonic()
            try:
                await finished(page, task)
            finally:
                row["game_s"] = round(time.monotonic() - began, 3)

        try:
            if args.idle:
                await watch()
            else:
                sound.prompt, row["prompt"] = await asyncio.to_thread(render, text, args.prompts)
                await wait_ready(client, args.url)
                async with client.ws_connect(args.url, compress=0, heartbeat=15) as ws:
                    await drive.run(ws, watch)
        except NoStart:
            if errors:
                raise RuntimeError(errors) from None
            row["status"] = "not_started"
            return
        except Aborted:
            row["status"] = "aborted"
            return
        finally:
            row["audio"] = {
                "page_samples": sound.samples,
                "nonzero_samples": sound.nonzero,
                "peak_queued_ms": round(sound.peak_samples * 1000 / RATE, 1),
                "silence_padding_ms": round(sound.padded * 1000 / RATE, 1),
                "silence_reconciled_ms": round(sound.reconciled * 1000 / RATE, 1),
            }
            if not args.idle:
                row["drive"] = drive.metrics()
                save(directory / f"{task}.trace.json", drive.trace)
        report = await export(page, task)
        save(directory / f"{task}.json", report)
        if errors:
            raise RuntimeError(errors)
        if report.get("complete") is False and not any(r["voided"] for r in report["rounds"]):
            row["status"] = "aborted"
            return
        if task in {"that", "chorus", "stop", "desk", "mask", "duet"} and not sound.nonzero:
            raise RuntimeError("Expected page audio was missing")
        row.update(score(task, args.level, report), status="completed")


def summarize(results, settings):
    counts = Counter(row["status"] for row in results.values())
    completed = {k: row["score"] for k, row in results.items() if row["status"] == "completed"}
    summary = {
        "attempted": len(results),
        "status_counts": dict(counts),
        "launcher_counts": dict(Counter(row.get("launcher", "none") for row in results.values())),
        "official_ladder_mean": None,
        "diagnostic_ladder_mean": None,
    }
    # Cups drills have different maxima, and missing starts aren't official zeroes.
    if completed.keys() == TASKS.keys() and settings["level"] is None:
        key = "official_ladder_mean" if settings["mode"] == "model" else "diagnostic_ladder_mean"
        summary[key] = round(mean(completed.values()), 2)
        summary["categories"] = {
            category: round(mean(s for task, s in completed.items() if TASKS[task][0] == category), 2)
            for category in "ABCDE"
        }
    return summary


async def run(args):
    if args.url:
        health_url(args.url)
    settings = {
        "revision": REVISION,
        "lang": "en",
        "viewport": VIEWPORT,
        "level": args.level,
        "mode": "idle" if args.idle else "operator_fallback" if args.operator_start else "model",
        "protocol": None if args.idle else VERSION,
        "start_timeout_s": args.start_timeout,
        "model": None if args.idle else args.model,
    }
    if args.prompt_only:
        settings["mode"] = "prompt_only"
        settings["operator_start"] = args.operator_start
    book = {"settings": settings, "tasks": {}}
    if args.out.exists():
        if not args.resume:
            raise FileExistsError(f"Refusing to overwrite {args.out}, use --resume or change --out")
        book = json.loads(args.out.read_text())
        if book["settings"] != settings:
            raise ValueError("Incompatible checkpoint configuration")
    results = book["tasks"]
    directory = args.out.with_suffix(".reports")
    async with (
        chromium() as browser,
        ClientSession(timeout=ClientTimeout(total=None, sock_connect=10)) as client,
    ):
        for task in args.tasks:
            if task in results:
                continue
            row = {"id": TASKS[task], "status": "error", "score": None}
            start = time.monotonic()
            print(f"Starting {TASKS[task]} {task}", flush=True)
            try:
                async with asyncio.timeout(args.task_timeout):
                    await attempt(args, browser, client, task, row, directory)
            except (
                ClientError,
                BrowserError,
                OSError,
                RuntimeError,
                TypeError,
                ValueError,
                KeyError,
                SubprocessError,
                wave.Error,
            ) as exc:
                row.update(status="error", score=None, error=f"{type(exc).__name__}: {str(exc)[:500]}")
            row["elapsed_s"] = round(time.monotonic() - start, 2)
            results[task] = row
            book["summary"] = summarize(results, settings)
            save(args.out, book)
            print(json.dumps({task: row}), flush=True)
    print(json.dumps(book["summary"]), flush=True)
    return int(any(row["status"] == "error" for row in results.values()))


def options(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--url", help="Isolated worker's http://127.0.0.1:18710/v1/drive")
    source.add_argument("--idle", action="store_true", help="No model. Start the task and supply no inputs")
    parser.add_argument("--out", type=Path, default=ARTIFACTS / "results.json")
    parser.add_argument(
        "--resume", action="store_true", help="Skip recorded attempts, including failed starts"
    )
    parser.add_argument("--tasks", nargs="+", choices=TASKS, default=list(TASKS))
    parser.add_argument("--model", default="neo-drive", help="Model/configuration label for the checkpoint")
    parser.add_argument(
        "--level", type=int, choices=range(1, 6), help="Diagnostic single level or Cups drill"
    )
    parser.add_argument(
        "--start-timeout", type=float, default=20, help="Seconds after prompt audio to allow Start"
    )
    parser.add_argument("--task-timeout", type=float, default=1100, help="Total seconds per task")
    parser.add_argument(
        "--operator-start", action="store_true", help="Diagnostic Start click after model timeout"
    )
    parser.add_argument(
        "--prompt-only", action="store_true", help="Diagnostic for Cups and Penguin without game sounds"
    )
    parser.add_argument("--root", type=Path, default=DEFAULT_ARENA)
    parser.add_argument("--prompts", type=Path, default=CACHE)
    args = parser.parse_args(argv)
    if args.idle and args.operator_start:
        parser.error("--operator-start requires --url")
    if args.prompt_only and (args.idle or set(args.tasks) - {"cups", "penguin"}):
        parser.error("--prompt-only requires a model and visual games only")
    if not 0 <= args.start_timeout < args.task_timeout < 1800:
        parser.error("Expected 0 <= start timeout < task timeout < 1800")
    return args


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run(options())))
