"""Prepare the public tasks, files and speech on macOS, with no GUI access."""

import argparse
import csv
import hashlib
import json
import subprocess
import wave
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote, unquote

from neo_drive.fixtures import synthesize

ROOT = Path("artifacts/osworld")
VERIFIED = "d8fa07996d58e6d0b88932502716d91b6feb3f6a"
HISTORICAL = "befe99dfe8a1e070e073daa3b83bca4cb0f851da"
FILES = "e28460ae734cb1b33901d232cef8747c20ccd677"
LOGS = "6dd8fb5b407a11cb9561ce9065ff4ad05b64d587"
GITHUB = "https://raw.githubusercontent.com/xlang-ai/OSWorld"
HF = "https://huggingface.co/datasets/xlangai/ubuntu_osworld_file_cache/resolve"
METRICS = {
    "color_utils.py": "568f5b7ce35b6175a11d90b18a09bbcda23841bba962d38716f2222e52b54fcf",
    "metrics/slides.py": "b7f4f1cb358b83f2092451749ebaec1a3af894d61e3f66c6120dbcd833c2c296",
    "metrics/table.py": "2f51cd7a544e8e4a02d95f64f0f7c5634b13b0d9e609fb396d8a9d55390f3a6f",
    "metrics/utils.py": "8e5e6fafc0ec8c52fc0797815de5b2abb5b38b1342857e9f4291dc41ba8de17c",
}
# Reviewed instructions. Only edit-in-place Calc and Impress tasks with a single
# official file metric, one source file, one reference file and a save postcondition.
CALC = [
    "42e0a640",
    "51719eea",
    "1954cced",
    "1273e544",
    "12382c62",
    "f9584479",
    "535364ea",
    "7e429b8d",
    "04d9aeaf",
    "6054afcb",
    "abed40dc",
    "37608790",
    "26a8440e",
    "d681960f",
    "035f41ba",
    "7efeb4b1",
    "1de60575",
    "51b11269",
    "1e8df695",
    "ecb0df7a",
    "8b1ce5f2",
    "0326d92d",
    "0a2e43bf",
    "4188d3a4",
    "347ef137",
    "eb03d19a",
    "0cecd4f3",
    "1d17d234",
    "01b269ae",
    "a9f325aa",
    "7a4e4bc8",
    "4de54231",
    "4172ea6e",
    "1334ca3e",
    "3a7c8185",
    "21ab7b40",
]
IMPRESS = [
    "af23762e",
    "73c99fb9",
    "15aece23",
    "986fc832",
    "7dbc52a6",
    "841b50aa",
    "8979838c",
    "b8adbc24",
    "2b94c692",
    "9cf05d24",
    "edb61b14",
    "39be0d19",
    "ac1b39ff",
    "70bca0cc",
    "af2d657a",
    "0a211154",
    "ed43c15f",
    "3161d64e",
]


def digest(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def fetch(url, target, sha=None):
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.is_file():
        temp = target.with_suffix(target.suffix + ".partial")
        subprocess.run(
            [
                "curl",
                "--proto",
                "=https",
                "-fsSL",
                "--retry",
                "3",
                "--max-time",
                "180",
                "--max-filesize",
                "64000000",
                url,
                "-o",
                str(temp),
            ],
            check=True,
        )
        if sha and digest(temp) != sha:
            raise ValueError(f"Hash mismatch for {target}")
        temp.replace(target)
    if sha and digest(target) != sha:
        raise ValueError(f"Hash mismatch for {target}")
    return target


def source_task(cache, domain, uid):
    rel = f"evaluation_examples/examples/{domain}/{uid}.json"
    path = fetch(f"{GITHUB}/{VERIFIED}/{rel}", cache / "verified" / rel)
    task = json.loads(path.read_text())
    e = task["evaluator"]
    source, opened = task["config"]
    (file,) = source["parameters"]["files"]
    if not (
        source["type"] == "download"
        and opened["type"] == "open"
        and task["id"] == uid
        and e["result"]["type"] == "vm_file"
        and e["expected"]["type"] == "cloud_file"
        and e["result"]["path"] == file["path"] == opened["parameters"]["path"]
        and e["postconfig"]
    ):
        raise ValueError(f"Unexpected fixture layout for {uid}")
    metric, ext = ("compare_table", ".xlsx") if uid[:8] in CALC else ("compare_pptx_files", ".pptx")
    if metric != e["func"] or not file["path"].endswith(ext):
        raise ValueError(f"Unexpected file metric for {uid}")
    return task, file, ext


def download_asset(url, dest):
    prefix = f"{HF}/main/"
    if not url.startswith(prefix):
        raise ValueError("Unexpected upstream URL")
    filename = quote(unquote(url[len(prefix) :]), safe="/")
    path = fetch(f"{HF}/{FILES}/{filename}", dest)
    with zipfile.ZipFile(path) as archive:
        if not any(n in archive.namelist() for n in ("xl/workbook.xml", "ppt/presentation.xml")):
            raise ValueError(f"Invalid document {dest}")
    return digest(path)


def prepare(cache, row):
    uid, domain = row["id"], row["domain"]
    task, file, ext = source_task(cache, domain, uid)
    e = task["evaluator"]
    dst = cache / "bundle" / uid
    dst.mkdir(parents=True, exist_ok=True)
    files = {
        "input" + ext: download_asset(file["url"], dst / ("input" + ext)),
        "reference" + ext: download_asset(e["expected"]["path"], dst / ("reference" + ext)),
    }
    return {
        **row,
        "instruction": task["instruction"],
        "filename": Path(file["path"]).name,
        "metric": e["func"],
        "options": e.get("options", {}),
        "checksums": files,
    }


def inventory(cache):
    historical = fetch(
        f"{GITHUB}/{HISTORICAL}/evaluation_examples/test_nogdrive.json",
        cache / "matched361.json",
        "fcb9497e93a8986407345d3012c872c9c2fed253420730fbea64ccfcace67dbb",
    )
    published = fetch(
        f"https://huggingface.co/Skywalker0410/Skydive-Neo-evallog/resolve/{LOGS}/scores.csv",
        cache / "logs/scores.csv",
        "1cfab83d5c52ed446557a3ae9bcb817ff6b8d6e6a2f0df5643e2b332382d9432",
    )
    with published.open() as f:
        scores = list(csv.DictReader(f))
    full = {r["task_id"] for r in scores if r["run"] == "Skydive-Neo-OSS-361-100"}
    matched = {r["task_id"] for r in scores if r["run"] == "Skydive-Neo-OSS-64-100"}
    rows = []
    for domain, ids in json.loads(historical.read_text()).items():
        for uid in ids:
            short = f"osworld_{domain}_{uid[:8]}"
            if short not in full:
                raise ValueError(f"Unknown task {uid}")
            reviewed = (domain == "libreoffice_calc" and uid[:8] in CALC) or (
                domain == "libreoffice_impress" and uid[:8] in IMPRESS
            )
            rows.append(
                {
                    "id": uid,
                    "domain": domain,
                    "in_matched64": short in matched,
                    "status": "eligible" if reviewed else "outside_offline_subset",
                }
            )
    if len(full) != len(rows) or len(full) != 361 or len(matched) != 64 or not matched.issubset(full):
        raise ValueError("Inconsistent historical task IDs")
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    cache = args.root
    rows = inventory(cache)
    subset = [r for r in rows if r["status"] == "eligible"]
    dst = cache / "bundle"
    dst.mkdir(parents=True, exist_ok=True)
    (dst / "inventory.json").write_text(json.dumps(rows, indent=2) + "\n")
    fetch(
        f"{GITHUB}/{VERIFIED}/LICENSE",
        dst / "scorers/LICENSE",
        "a8d1d88a0f9cce3cdbff73b03a80dc5e5d69e3ba2443946c268815a550c9e0ec",
    )
    for relative, expected in METRICS.items():
        name = "desktop_env/evaluators/" + relative
        target = dst / "scorers" / name
        fetch(f"{GITHUB}/{VERIFIED}/{name}", target, expected)
    with ThreadPoolExecutor(max_workers=5) as pool:
        tasks = list(pool.map(lambda row: prepare(cache, row), subset))
    if len(tasks) != len(CALC + IMPRESS):
        raise ValueError("Missing selected tasks")
    manifest = dst / "manifest.json"
    previous = {r["id"]: r for r in json.loads(manifest.read_text())} if manifest.is_file() else {}
    for row in tasks:
        wav = dst / row["id"] / "prompt.wav"
        old = previous.get(row["id"], {})
        if (
            old.get("instruction") == row["instruction"]
            and wav.is_file()
            and digest(wav) == old.get("checksums", {}).get(wav.name)
        ):
            row["speech_s"] = old["speech_s"]
        else:
            audio = synthesize(row["instruction"], "Samantha", 170)
            with wave.open(str(wav), "wb") as w:
                w.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
                w.writeframes(audio.tobytes())
            row["speech_s"] = round(len(audio) / 16000, 3)
        row["checksums"][wav.name] = digest(wav)
    print(f"{len(tasks)}/{len(rows)} tasks prepared with English synthetic speech")
    manifest.write_text(json.dumps(tasks, indent=2) + "\n")


if __name__ == "__main__":
    main()
