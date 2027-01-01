"""Generate English fixtures or replay them against a dedicated sandbox."""

import argparse
import asyncio
import json
from pathlib import Path

from aiohttp import ClientSession

from .drive import run
from .fixtures import KINDS, ROOT, prepare


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--prepare", action="store_true", help="create synthetic WAVs on macOS")
    mode.add_argument("--url", help="dedicated sandbox's Neo /v1/drive endpoint")
    parser.add_argument("--directory", type=Path, default=ROOT)
    parser.add_argument("--out", type=Path, default=ROOT.parent / "results.json")
    parser.add_argument("--kinds", nargs="+", choices=KINDS)
    args = parser.parse_args()
    if args.prepare:
        records = prepare(args.directory)
        print(f"Prepared {len(records['clips'])} synthetic English recordings in {args.directory}")
        return
    async with ClientSession() as client:
        result = await run(client, args.url, args.directory, args.kinds, out=args.out)
    print(json.dumps({k: v for k, v in result.items() if k not in ("trials", "verdicts")}, indent=2))
    if result["status"] != "complete":
        raise SystemExit(2)


if __name__ == "__main__":
    asyncio.run(main())
