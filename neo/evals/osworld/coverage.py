"""Audit historical OSWorld inputs without executing tasks, downloading frames or running a model.

Run python -m evals.osworld.coverage after preparation, or use a fresh --root for
a metadata-only audit. The first run caches public inputs under root/coverage.
Subsequent runs use the pinned local files. The optional --check-candidate
uses the scorer environment and a prepared Office bundle.
"""

import argparse
import csv
import hashlib
import io
import json
import subprocess
import tarfile
import zipfile
from collections import Counter
from math import comb
from pathlib import Path
from urllib.parse import unquote

from .prepare import FILES, HF, HISTORICAL, LOGS, ROOT, VERIFIED, digest, fetch, inventory

ARCHIVE_SHA = "fe8a1aebdc7a02032a1b5bae2725d4cce353f25b75eaca64241b19bc456c2e58"
CATALOG_SHA = "509a91ffa75ef0bbccb1125e42b903ed178d47dae20ab692cfe17b07f9afb175"
RETIRED = "da46d875-6b82-4681-9284-653b0c7ae241"
CACHE_PREFIX = f"{HF}/main/"
TRAJECTORIES = "5473c39e42a538a187a9b2c2b499db59d560fd8c"
ZIP_URL = (
    "https://huggingface.co/datasets/xlangai/ubuntu_osworld_verified_trajs/"
    f"resolve/{TRAJECTORIES}/results_opus4p5_single_agent.zip"
)
# Only the central directory and end record, with no compressed member contents.
DIRECTORY_BYTES = 1_255_260
DIRECTORY_SHA = "e4efd3076babc8082937d0585b242cc9d0574cfa105d9398733875d0b66818c6"
EXPLORER = "https://osworld-v1.xlang.ai/static/data"
DISPLAY = {
    "multi_apps": "Workflow",
    "chrome": "Chrome",
    "gimp": "GIMP",
    "libreoffice_calc": "LibreOffice Calc",
    "libreoffice_impress": "LibreOffice  Impress",
    "libreoffice_writer": "LibreOffice Writer",
    "os": "OS",
    "thunderbird": "Thunderbird",
    "vlc": "VLC",
    "vs_code": "VS Code",
}
OFFICE = {
    "libreoffice_calc": ("compare_table", ".xlsx"),
    "libreoffice_impress": ("compare_pptx_files", ".pptx"),
}


def definitions(root, rows):
    """Read only pinned JSON members. The retired definition is for historical accounting only."""
    path = root / "verified.tar.gz"
    if not path.exists():
        path = root / "coverage" / "verified.tar.gz"
    fetch(f"https://codeload.github.com/xlang-ai/OSWorld/tar.gz/{VERIFIED}", path, ARCHIVE_SHA)
    prefix = f"OSWorld-{VERIFIED}/evaluation_examples/"
    expected = {}
    for row in rows:
        uid = row["id"]
        folder = "retired" if uid == RETIRED else "examples"
        expected[f"{prefix}{folder}/{row['domain']}/{uid}.json"] = uid
    tasks, active = {}, set()
    # Read in archive order to avoid decompressing from the beginning for every task.
    with tarfile.open(path, "r:gz") as archive:
        for member in archive:
            if member.name == prefix + "test_nogdrive.json":
                listing = json.load(archive.extractfile(member))
                active = {(domain, uid) for domain, ids in listing.items() for uid in ids}
            if member.name not in expected:
                continue
            uid = expected[member.name]
            task = json.load(archive.extractfile(member))
            if uid != task["id"] or uid in tasks or not task["instruction"].strip():
                raise ValueError(f"Invalid task definition for {uid}")
            tasks[uid] = task
    historical = {(r["domain"], r["id"]) for r in rows}
    if historical - active != {("chrome", RETIRED)} or active - historical or len(tasks) != len(rows):
        raise ValueError("Unexpected change to the active task list or task definitions")
    return tasks


def catalog(cache):
    url = (
        f"https://huggingface.co/api/datasets/xlangai/ubuntu_osworld_file_cache/revision/{FILES}?blobs=true"
    )
    data = json.loads(fetch(url, cache / "cache.json").read_text())
    # Pin only immutable fields. The API also returns counters that vary between requests.
    entries = {
        d["rfilename"]: [d["size"], d["blobId"], d.get("lfs", {}).get("sha256")] for d in data["siblings"]
    }
    if (
        data["sha"] != FILES
        or hashlib.sha256(json.dumps(entries, sort_keys=True).encode()).hexdigest() != CATALOG_SHA
    ):
        raise ValueError("Unexpected public file catalog")
    return entries


def urls(value):
    """Find explicit URL values in setup and evaluation. Never follow them or parse shell code."""
    if isinstance(value, dict):
        yield from urls(list(value.values()))
    elif isinstance(value, list):
        for item in value:
            yield from urls(item)
    elif isinstance(value, str) and value.startswith(("https://", "http://")):
        yield value


def cache_key(url):
    if not url.startswith(CACHE_PREFIX):
        raise ValueError("Expected OSWorld file cache URL")
    return unquote(url[len(CACHE_PREFIX) :])


def verify_file(path, entry):
    size, blob, sha256 = entry
    data = path.read_bytes()
    if sha256:
        matches = hashlib.sha256(data).hexdigest() == sha256
    else:
        matches = hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest() == blob
    if len(data) != size or not matches:
        raise ValueError(f"Fixture does not match the pinned public file at {path}")


def frames(cache):
    path = cache / "frames.dir"
    if not path.exists():
        data = subprocess.check_output(
            [
                "curl",
                "-q",
                "--proto",
                "=https",
                "-fsSL",
                "--max-time",
                "60",
                "--retry",
                "2",
                "--range",
                f"-{DIRECTORY_BYTES}",
                "--max-filesize",
                str(DIRECTORY_BYTES),
                ZIP_URL,
            ]
        )
        if hashlib.sha256(data).hexdigest() != DIRECTORY_SHA:
            raise ValueError("Unexpected trajectory ZIP directory")
        path.write_bytes(data)
    if digest(path) != DIRECTORY_SHA:
        raise ValueError("Corrupt trajectory ZIP directory")
    index = {}
    with zipfile.ZipFile(io.BytesIO(path.read_bytes())) as archive:
        for item in archive.infolist():
            if not item.filename.endswith("/step_0.png"):
                continue
            domain, uid, _ = item.filename.split("/")[-3:]
            if (domain, uid) in index or not item.file_size:
                raise ValueError(f"Invalid step-zero entry for {uid}")
            index[domain, uid] = {"member": item.filename, "compressed_bytes": item.compress_size}
    return index


def explorer(cache):
    records = fetch(
        f"{EXPLORER}/test_small_recording.json",
        cache / "recordings.json",
        "4d1a9c50b92c128047db3c71ff3cb39d74a93fcfba9a2fb9b8ee591f1333e17c",
    )
    annotations = fetch(
        f"{EXPLORER}/test_small_annotations_2.json",
        cache / "annotations.json",
        "2dee73854157f364aca9c0865b12d84bcb4483ba240d3417a8659033040cba3d",
    )
    recorded = json.loads(records.read_text())
    return {
        (a["domain"], a["id"]): a["instruction"]
        for a in json.loads(annotations.read_text())
        if a["id"] in recorded.get(a["domain"], []) and a["actions"].strip()
    }


def disposition(domain, task, reviewed):
    """Return the first unmet Office-worker requirement. A layout match never expands its allowlist."""
    if task["id"] == RETIRED:
        return "retired_live_appointment"
    if domain not in OFFICE:
        return "unsupported_domain"
    metric, ext = OFFICE[domain]
    ev = task["evaluator"]
    cfg = task.get("config", [])
    if [step["type"] for step in cfg] != ["download", "open"] or len(cfg[0]["parameters"]["files"]) != 1:
        return "different_setup"
    if ev["func"] != metric:
        return "different_or_multiple_metrics"
    if ev.get("expected", {}).get("type") != "cloud_file":
        return "different_reference"
    path = cfg[0]["parameters"]["files"][0]["path"]
    if not (
        path.endswith(ext)
        and cfg[1]["parameters"]["path"] == ev["result"]["path"] == path
        and ev["result"]["type"] == "vm_file"
        and ev.get("postconfig")
    ):
        return "different_output_or_save"
    return "reviewed_office" if reviewed else "layout_match_outside_allowlist"


def split_evidence(path, rows):
    """Check all three published subsets. Quantify ambiguity from the paper's Pass@1 total alone."""
    expected = {f"osworld_{r['domain']}_{r['id'][:8]}" for r in rows if r["in_matched64"]}
    with path.open() as stream:
        scores = list(csv.DictReader(stream))
    internal = "Skydive-Neo-Internal-64-100"
    for run in (internal, "Skydive-Neo-OSS-64-100", "Skydive-Neo-OSS-64-50"):
        subset = [r for r in scores if r["run"] == run]
        if len(subset) != 64 or {r["task_id"] for r in subset} != expected:
            raise ValueError(f"Mismatched subset in {run}")
    # The paper reports 19/40 for the Internal run. The public file has no TTS audit flag.
    binary = Counter(r["reward"] for r in scores if r["run"] == internal)
    if set(binary) != {"1.0", "0.0"}:
        raise ValueError("Expected binary Internal outcomes")
    return {
        "matched_ids": len(expected),
        "clean40_membership": "unavailable",
        "subsets_consistent_with_internal_pass_at_1_alone": comb(binary["1.0"], 19)
        * comb(binary["0.0"], 21),
        "requires": "The original audit of the 24 prompts with dropped words and the original waveforms",
    }


def verify_pair(folder, task, entries):
    source = task["config"][0]["parameters"]["files"][0]
    ext = Path(source["path"]).suffix
    verify_file(folder / ("input" + ext), entries[cache_key(source["url"])])
    verify_file(folder / ("reference" + ext), entries[cache_key(task["evaluator"]["expected"]["path"])])


def candidate_control(root, task, entries):
    """Run only the unchanged and supplied-reference controls in the isolated scorer environment."""
    from .prepare import download_asset
    from .scoring import load, reward

    _, metrics = load(root / "bundle")
    folder = root / "coverage" / task["id"]
    source = task["config"][0]["parameters"]["files"][0]
    ev = task["evaluator"]
    ext = Path(source["path"]).suffix
    untouched, reference = (folder / (name + ext) for name in ("input", "reference"))
    download_asset(source["url"], untouched)
    download_asset(ev["expected"]["path"], reference)
    verify_pair(folder, task, entries)
    row = {"metric": ev["func"], "options": ev.get("options", {})}
    return {
        "id": task["id"],
        "unchanged": reward(metrics, row, untouched, reference),
        "reference": reward(metrics, row, reference, reference),
    }


def coverage(root, check_candidate=False):
    cache = root / "coverage"
    cache.mkdir(parents=True, exist_ok=True)
    source = root if (root / "matched361.json").exists() and (root / "logs/scores.csv").exists() else cache
    rows = inventory(source)
    split = split_evidence(source / "logs/scores.csv", rows)
    tasks = definitions(root, rows)
    entries, index, actions = catalog(cache), frames(cache), explorer(cache)
    if set(index) != {(r["domain"], r["id"]) for r in rows}:
        raise ValueError("Trajectory archive does not match historical domain and ID pairs")

    bundle = root / "bundle"
    manifest = bundle / "manifest.json"
    prepared = manifest.is_file()
    if prepared:
        documents = json.loads(manifest.read_text())
        if Counter(d["id"] for d in documents) != Counter(
            r["id"] for r in rows if r["status"] == "eligible"
        ):
            raise ValueError("The Office manifest does not match the reviewed tasks")
        for doc in documents:
            definition = tasks[doc["id"]]
            ev = definition["evaluator"]
            if (
                doc["instruction"] != definition["instruction"]
                or doc["metric"] != ev["func"]
                or doc["options"] != ev.get("options", {})
            ):
                raise ValueError(f"Different Office instruction or metric for {doc['id']}")
    elif check_candidate:
        raise ValueError("Prepare the Office bundle before running additional controls")
    references = Counter()
    controls = []
    for row in rows:
        domain, uid = row["domain"], row["id"]
        task = tasks[uid]
        reviewed = row.pop("status") == "eligible"
        reason = disposition(domain, task, reviewed)
        if reviewed and reason != "reviewed_office":
            raise ValueError(f"Reviewed task no longer meets the worker requirements: {uid}")
        if reviewed and prepared:
            verify_pair(bundle / uid, task, entries)
        if check_candidate and reason == "layout_match_outside_allowlist":
            controls.append(candidate_control(root, task, entries))

        config, ev = task.get("config", []), task["evaluator"]
        links = list(urls([config, ev]))
        files = [cache_key(u) for u in links if u.startswith(CACHE_PREFIX)]
        if any(f not in entries for f in files):
            raise ValueError(f"Missing cache entry for {uid}")
        references.update(files)
        sample = actions.get((DISPLAY[domain], uid))
        row.update(
            disposition=reason,
            snapshot=task["snapshot"],
            setup=[s["type"] for s in config],
            metric=ev["func"],
            proxy=task["proxy"],
            other_url_values=len(links) - len(files),
            catalog_references=len(files),
            office_pair_verified=reviewed and prepared,
            explorer_actions=sample is not None,
            explorer_instruction_matches=sample == task["instruction"],
            step_zero=index[domain, uid],
        )

    selected = [r for r in rows if r["disposition"] == "reviewed_office"]
    return {
        "kind": "historical_input_coverage_only",
        "sources": {
            "historical": HISTORICAL,
            "definitions": VERIFIED,
            "logs": LOGS,
            "cache": FILES,
            "trajectory_archive": ZIP_URL,
            "explorer": EXPLORER,
        },
        "historical_tasks": len(rows),
        "active_tasks": sum(r["id"] != RETIRED for r in rows),
        "domains": Counter(r["domain"] for r in rows),
        "first_unmet_requirement_or_reviewed": Counter(r["disposition"] for r in rows),
        "reviewed_office": len(selected),
        "reviewed_in_matched64": sum(r["in_matched64"] for r in selected),
        "office_files_verified_against_upstream": 2 * sum(r["office_pair_verified"] for r in rows),
        "additional_scorer_controls": controls,
        "catalog": {
            "url_occurrences": references.total(),
            "distinct_paths": len(references),
            "listed_bytes_by_path": sum(entries[k][0] for k in references),
            "tasks_with_files": sum(r["catalog_references"] > 0 for r in rows),
            "tasks_with_other_url_values": sum(r["other_url_values"] > 0 for r in rows),
            "tasks_flagged_proxy": sum(r["proxy"] for r in rows),
            "scope": "Explicit URL values in config and evaluator. Other URLs may be examples or rules.",
        },
        "step_zero": {
            "members": len(index),
            "compressed_bytes": sum(item["compressed_bytes"] for item in index.values()),
            "scope": "ZIP directory only. Another model's frames have no verified alignment to Neo.",
        },
        "explorer": {
            "recordings_with_actions": sum(r["explorer_actions"] for r in rows),
            "exact_instructions": sum(r["explorer_instruction_matches"] for r in rows),
            "in_matched64": sum(r["in_matched64"] and r["explorer_actions"] for r in rows),
            "scope": "Matched by domain and ID. Action examples lack success labels and timestamps.",
        },
        "split": split,
        "tasks": rows,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--check-candidate", action="store_true", help="Run extra Office scorer controls")
    args = parser.parse_args()
    report = coverage(args.root, args.check_candidate)
    target = args.root / "coverage" / "manifest.json"
    target.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: v for k, v in report.items() if k != "tasks"}, indent=2))
