"""Pinned application tasks for an isolated worker. This module never starts an application."""

import ast
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from neo_drive.fixtures import read_wave

from ..prepare import digest
from .prepare import BUNDLE, SCORERS, verify_plan

FUNCTIONS = {
    "gimp.py": {"_session_forms", "_session_has_no_left_dock", "check_config_status"},
    "general.py": {"compare_terminal_and_txt"},
    "vlc.py": {
        "_vlcrc_active_value",
        "check_qt_bgcone",
        "check_qt_max_volume",
        "check_qt_minimal_view",
        "check_qt_slider_colours",
        "check_one_instance_when_started_from_file",
        "is_vlc_recordings_folder",
    },
}


def load(bundle: Path = BUNDLE):
    rows = json.loads((bundle / "manifest.json").read_text())
    verify_plan(rows)
    for row in rows:
        folder = bundle / row["id"]
        if folder.is_symlink() or "prompt.wav" not in row["checksums"]:
            raise ValueError(f"Bad fixture folder for {row['id']}")
        for name, sha in row["checksums"].items():
            path = folder / name
            if path.is_symlink() or digest(path) != sha:
                raise ValueError(f"Incorrect fixture {path}")
        audio = read_wave(folder / "prompt.wav")
        if not audio.any() or round(len(audio) / 16000, 3) != row["speech_s"]:
            raise ValueError(f"Incorrect synthetic speech for {row['id']}")

    # Use only the original functions we need, without importing optional video,
    # image-processing and audio fingerprinting libraries from unrelated scorers.
    logger = logging.getLogger("osworld.apps")
    logger.disabled = True
    metrics = {}
    for name, sha in SCORERS.items():
        path = bundle / "scorers" / name
        source = path.read_bytes()
        if path.is_symlink() or hashlib.sha256(source).hexdigest() != sha:
            raise ValueError(f"Incorrect scorer {path}")
        if name == "LICENSE":
            continue
        body = [
            node
            for node in ast.parse(source).body
            if isinstance(node, ast.FunctionDef) and node.name in FUNCTIONS[name]
        ]
        namespace = {"Dict": dict, "re": re, "logger": logger}
        code = compile(ast.Module(body=body, type_ignores=[]), str(path), "exec")
        exec(code, namespace)  # noqa: S102 - fixed functions from SHA-256 verified source only.
        metrics.update({key: namespace[key] for key in FUNCTIONS[name] if not key.startswith("_")})
    return rows, metrics


def _identity(path: Path):
    if sys.platform == "darwin":
        # Local scorer controls only. All worker evaluations require GNU stat.
        info = path.stat()
        return f"{info.st_dev} {info.st_ino} {info.st_birthtime}\n"
    value = subprocess.check_output(
        ["/usr/bin/stat", "-c", "%d %i %w", "--", str(path)], env={"LC_ALL": "C", "TZ": "UTC0"}, text=True
    )
    if not value.strip() or value.rstrip().endswith(" -"):
        raise RuntimeError("Directory birth time unavailable")
    return value


def _photos(row, home):
    return sorted(home / item["dest"] for name, item in row["files"].items() if name.endswith(".jpg"))


def _fingerprints(paths):
    return "".join(f"{p.name} {digest(p)}\n" for p in paths)


def _stage_files(bundle, row, home):
    """Create the public inputs in an empty directory, keeping the baseline outside the guest."""
    if home.is_symlink() or any(home.iterdir()):
        raise ValueError("An empty application home is required")
    desktop = home / "Desktop"
    desktop.mkdir()
    for name, item in row["files"].items():
        src = bundle / row["id"] / name
        if src.is_symlink() or digest(src) != row["checksums"][name]:
            raise ValueError("Damaged input fixture")
        dest = home / item["dest"]
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
    if row["id"].startswith("e0df059f"):
        folder = desktop / "todo_list_Jan_1"
        folder.mkdir()
        return _identity(folder)
    if row["id"].startswith("23393935"):
        (desktop / "cpjpg").mkdir()
        paths = sorted((desktop / "photos").rglob("*.jpg"))
        if len(paths) != 4 or paths != _photos(row, home):
            raise ValueError("Expected the four original JPG files")
        return _fingerprints(paths)
    return None


def stage(bundle: Path, row, home: Path):
    """Stage only in the worker's newly created, empty home before dropping privileges."""
    from ..office import require_isolated

    require_isolated()
    if os.getuid() != 0 or home != Path("/home/user"):
        raise RuntimeError("Requires the dedicated Linux worker")
    rows = json.loads((bundle / "manifest.json").read_text())
    verify_plan(rows)
    if row not in rows:
        raise ValueError("Unknown application task")
    return _stage_files(bundle, row, home)


def _linked(home, path):
    current = home
    for part in path.relative_to(home).parts:
        if current.is_symlink() or part == "..":
            return True
        current /= part
    return current.is_symlink()


def _regular(home, path):
    return not _linked(home, path) and path.is_file() and 0 < path.stat().st_size <= 4_000_000


def _evidence(row, home):
    """Equivalent local checks for the two pinned OS vm_command_line getters."""
    desktop = home / "Desktop"
    if row["id"].startswith("e0df059f"):
        old, new = desktop / "todo_list_Jan_1", desktop / "todo_list_Jan_2"
        if _linked(home, old) or old.exists() or _linked(home, new) or not new.is_dir():
            return ""
        return _identity(new)
    sources = _photos(row, home)
    output = desktop / "cpjpg"
    if _linked(home, output) or not output.is_dir():
        return ""
    if {p.name for p in output.iterdir()} != {p.name for p in sources}:
        return ""
    for src in sources:
        dest = output / src.name
        if not _regular(home, src) or not _regular(home, dest) or src.samefile(dest):
            return ""
        if src.read_bytes() != dest.read_bytes():
            return ""
    return _fingerprints(sources)


def reward(metrics, row, home: Path, state) -> float:
    """Score after the requested postcondition and before the worker removes HOME."""
    metric = metrics[row["metric"]]
    if row["domain"] == "os":
        with tempfile.TemporaryDirectory() as temp:
            baseline = Path(temp) / "original.txt"
            baseline.write_text(state)
            return float(metric(str(baseline), _evidence(row, home)))
    path = home / row["profile"]
    if not _regular(home, path):
        if row["required"]:
            raise RuntimeError("Missing or empty required GIMP sessionrc after quit")
        return float(metric(None, row["options"]))
    return float(metric(str(path), row["options"]))
