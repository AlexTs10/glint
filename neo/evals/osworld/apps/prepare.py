"""Build a separate, pinned offline bundle for GIMP, VLC and file-manager tasks."""

import hashlib
import json
import shutil
import wave
from pathlib import Path
from urllib.parse import quote

from neo_drive.fixtures import read_wave, synthesize

from ..coverage import cache_key, catalog, definitions, verify_file
from ..prepare import FILES, GITHUB, HF, ROOT, VERIFIED, digest, fetch, inventory

BUNDLE = ROOT / "apps/bundle"
REVIEWED = {
    "gimp": ("7b7617bd", "7767eef2", "d52d6308", "b148e375"),
    "os": ("e0df059f", "23393935"),
    "vlc": ("9195653c", "d06f0d4d", "a5bbbcd5", "f3977615", "215dfd39", "8ba5ae7a"),
}
SCORERS = {
    "LICENSE": "a8d1d88a0f9cce3cdbff73b03a80dc5e5d69e3ba2443946c268815a550c9e0ec",
    "gimp.py": "961b15d1ac2f40e3c0927c47c093521e8635521ef17f02df766720d268131ac5",
    "vlc.py": "8c34abbf8e7828ca43a1c2e86e0763eb6bff25f604c27200bf00d42999f3abbd",
    "general.py": "317da19b8b2a0d4b1289781c94adee8d35945d246221675e2309d072bb320ee1",
}
PLAN_SHA = "ac36a50d913a3c78ba9d5f9c2b77e0c35e88e3d1d78e0dd06b228a0b4278ea57"


def canonical(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def verify_plan(rows):
    """Pin all setup details, file hashes, instructions and evaluation arguments before use."""
    plan = [
        {**r, "speech_s": 0, "checksums": {k: v for k, v in r["checksums"].items() if k != "prompt.wav"}}
        for r in rows
    ]
    if canonical(plan) != PLAN_SHA:
        raise ValueError(f"Unrecognized OSWorld application plan {canonical(plan)}")


def describe(row, task):
    """Use literal launch arguments only. No shell or setup code from a task runs."""
    uid, domain = row["id"], row["domain"]
    if uid[:8] not in REVIEWED.get(domain, ()) or task["id"] != uid or task["proxy"]:
        raise ValueError(f"Unexpected task {uid}")
    ev = task["evaluator"]
    result = ev["result"]
    opts = ev["expected"].get("rules", {})
    profile = None
    if domain == "gimp":
        launch = task["config"][-1]["parameters"]["command"]
        if launch not in (["gimp"], ["gimp", "/home/user/Desktop/white_background.xcf"]):
            raise ValueError("Unexpected GIMP startup")
        post = "quit"
        profile = ".config/GIMP/2.10/" + result["file_name"]
    elif domain == "vlc":
        launch = ["vlc", "--no-audio", "--no-video-title-show", "--no-qt-privacy-ask"]
        post = "restart" if ev.get("postconfig") else "none"
        profile = ".config/vlc/vlcrc"
    else:
        # Openbox has no desktop icons. Show the real task directory in a file manager.
        launch, post = ["thunar", "/home/user/Desktop"], "none"
    files = {}
    for step in task["config"]:
        if step["type"] == "download":
            for item in step["parameters"]["files"]:
                rel = Path(item["path"]).relative_to("/home/user")
                if rel.parts[0] != "Desktop" or ".." in rel.parts or rel.name in files:
                    raise ValueError("Unexpected fixture path")
                files[rel.name] = {"dest": str(rel), "key": cache_key(item["url"])}
    return {
        "id": uid,
        "domain": domain,
        "in_matched64": row["in_matched64"],
        "instruction": task["instruction"],
        "definition_sha256": canonical(task),
        "metric": ev["func"],
        "options": opts,
        "profile": profile,
        "required": result.get("required", False),
        "launch": launch,
        "click_center": domain in ("os", "vlc"),
        "post": post,
        "files": files,
        "setup": {
            "e0df059f": "Create Desktop/todo_list_Jan_1 and capture its device, inode and birth time.",
            "23393935": "Create Desktop/cpjpg and capture original JPG hashes under Desktop/photos.",
        }.get(uid[:8], "Create Desktop and stage listed files in a clean profile."),
    }


def prepare(root=ROOT):
    base = root / "apps"
    bundle = base / "bundle"
    source = root if (root / "matched361.json").exists() and (root / "logs/scores.csv").exists() else base
    rows = inventory(source)
    tasks = definitions(root if (root / "verified.tar.gz").exists() else base, rows)
    entries = catalog(root / "coverage" if (root / "coverage/cache.json").exists() else base)
    scorers = bundle / "scorers"
    scorers.mkdir(parents=True, exist_ok=True)
    for name, sha in SCORERS.items():
        upstream = name if name == "LICENSE" else "desktop_env/evaluators/metrics/" + name
        path = root / "verified" / upstream
        if not path.exists():
            path = base / "sources" / upstream
        shutil.copyfile(fetch(f"{GITHUB}/{VERIFIED}/{upstream}", path, sha), scorers / name)

    manifest = [describe(r, tasks[r["id"]]) for r in rows if r["id"][:8] in REVIEWED.get(r["domain"], ())]
    speech = base / "speech.json"
    cached = json.loads(speech.read_text()) if speech.is_file() else {}
    for row in manifest:
        uid = row["id"]
        folder = bundle / uid
        folder.mkdir(parents=True, exist_ok=True)
        for name, item in row["files"].items():
            key = item["key"]
            entry = entries[key]
            asset = fetch(f"{HF}/{FILES}/{quote(key)}", folder / name, entry[2])
            verify_file(asset, entry)
        wav = folder / "prompt.wav"
        previous = cached.get(uid, {})
        if (
            previous.get("instruction") != row["instruction"]
            or not wav.is_file()
            or digest(wav) != previous.get("sha256")
        ):
            audio = synthesize(row["instruction"], "Samantha", 170)
            with wave.open(str(wav), "wb") as w:
                w.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
                w.writeframes(audio.tobytes())
            cached[uid] = {"instruction": row["instruction"], "sha256": digest(wav)}
            speech.write_text(json.dumps(cached, indent=2) + "\n")
        row["speech_s"] = round(len(read_wave(wav)) / 16000, 3)
        row["checksums"] = {name: digest(folder / name) for name in [*row["files"], "prompt.wav"]}
    verify_plan(manifest)
    (bundle / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest
