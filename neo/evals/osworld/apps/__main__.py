"""Prepare public application fixtures and run file-level controls without any GUI or model."""

import argparse
import json
import shutil
import tempfile
from pathlib import Path

from ..prepare import FILES, ROOT, VERIFIED, digest
from . import _photos, _stage_files, load, reward
from .prepare import prepare

# Independent negative and positive on-disk examples, never passed to the desktop.
CONFIGS = {
    "7b7617bd": ("(undo-levels 5)", "(undo-levels 100)"),
    "7767eef2": ('(theme "Dark")', '(theme "Light")'),
    "d52d6308": ("(hide-docks no)", "(hide-docks yes)"),
    "b148e375": ('(layer-new-name "Layer")', '(layer-new-name "Square")'),
    "9195653c": ("qt-max-volume=125", "qt-max-volume=200"),
    "d06f0d4d": (
        "qt-slider-colours=153;210;153;20;210;20;255;199;15;245;39;29",
        "qt-slider-colours=0;0;0;10;10;10;20;20;20;30;30;30",
    ),
    "a5bbbcd5": ("qt-minimal-view=0", "qt-minimal-view=1"),
    "f3977615": ("one-instance-when-started-from-file=1", "one-instance-when-started-from-file=0"),
    "215dfd39": ("qt-bgcone=1", "qt-bgcone=0"),
    "8ba5ae7a": ("input-record-path=/home/user", "input-record-path=/home/user/Desktop"),
}


def controls(bundle):
    rows, metrics = load(bundle)
    cases = []
    for row in rows:
        uid = row["id"]
        with tempfile.TemporaryDirectory(dir=bundle.parent) as temp:
            home = Path(temp)
            state = _stage_files(bundle, row, home)
            if row["profile"]:
                path = home / row["profile"]
                negative, positive = CONFIGS[uid[:8]]
                path.parent.mkdir(parents=True)
                path.write_text(negative + "\n")
            before = reward(metrics, row, home, state)
            if row["profile"]:
                path.write_text(positive + "\n")
            elif uid.startswith("e0df059f"):
                (home / "Desktop/todo_list_Jan_1").rename(home / "Desktop/todo_list_Jan_2")
            elif uid.startswith("23393935"):
                for src in _photos(row, home):
                    shutil.copyfile(src, home / "Desktop/cpjpg" / src.name)
            after = reward(metrics, row, home, state)
            cases.append({"id": uid, "domain": row["domain"], "negative": before, "positive": after})
    return {
        "scope": "Offline file-level scorer controls only. No desktop, model or task success estimate.",
        "verified": VERIFIED,
        "asset_revision": FILES,
        "manifest_sha256": digest(bundle / "manifest.json"),
        "cases": len(cases),
        "negative_zero": sum(case["negative"] == 0 for case in cases),
        "positive_one": sum(case["positive"] == 1 for case in cases),
        "results": cases,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--prepare", action="store_true", help="Build public fixtures and speech on macOS")
    parser.add_argument("--check", action="store_true", help="Check all negative and positive examples")
    args = parser.parse_args()
    if not (args.prepare or args.check):
        parser.error("Use --prepare and/or --check.")
    if args.prepare:
        prepare(args.root)
    if args.check:
        base = args.root / "apps"
        report = controls(base / "bundle")
        (base / "controls.json").write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps({key: value for key, value in report.items() if key != "results"}))
        if not report["negative_zero"] == report["positive_one"] == report["cases"]:
            raise SystemExit("Unexpected scorer outputs")


if __name__ == "__main__":
    main()
