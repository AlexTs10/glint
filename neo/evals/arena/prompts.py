"""Render public Agent prompts offline, keyed by their exact UTF-8 bytes."""

import argparse
import asyncio
import hashlib
import json
from pathlib import Path

from neo_drive.protocol import RATE

from . import ARTIFACTS, DEFAULT_ARENA, TASKS
from .environment import chromium, isolated_page, setup
from .media import speech

CACHE = ARTIFACTS / "prompts"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def render(prompt, directory=CACHE, save=False):
    key = digest(prompt.encode())
    meta_path = directory / f"{key}.json"
    pcm_path = directory / f"{key}.pcm"
    if meta_path.exists():
        info = json.loads(meta_path.read_text())
        data = pcm_path.read_bytes()
        if info["pcm_sha256"] != digest(data) or info["prompt_sha256"] != key:
            raise ValueError("Invalid cached prompt")
    else:
        data, info = speech(prompt)
        info.update(prompt_sha256=key, pcm_sha256=digest(data), seconds=round(len(data) / (2 * RATE), 4))
        if save:
            directory.mkdir(parents=True, exist_ok=True)
            pcm_path.write_bytes(data)
            meta_path.write_text(json.dumps(info, indent=2) + "\n")
    if len(data) % 2 or not 0 < len(data) < 112 * RATE:
        raise ValueError("Invalid prompt length")
    return data, info


async def prepare(root, directory, levels):
    async with chromium() as browser:
        for level in levels:
            for task in TASKS:
                async with isolated_page(browser, root, lambda _: None) as (page, errors):
                    text = await setup(page, root, task, level)
                    if errors:
                        raise ValueError(errors)
                _, info = await asyncio.to_thread(render, text, directory, True)
                print(task, level or "ladder", json.dumps(info), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ARENA)
    parser.add_argument("--prompts", type=Path, default=CACHE)
    parser.add_argument(
        "--levels",
        type=int,
        nargs="+",
        choices=range(6),
        default=[0, 1],
        help="0 for the full ladder, 1–5 for single-level diagnostics",
    )
    args = parser.parse_args()
    asyncio.run(prepare(args.root, args.prompts, [level or None for level in args.levels]))
