"""Produce a self-contained, no-network comparison from the published evaluation files."""

import argparse
import json
from decimal import Decimal
from pathlib import Path
from statistics import mean

HERE = Path(__file__).resolve().parent
RESULTS = HERE.parent / "results/evaluation"
PROBES = {
    "control": "Red then blue",
    "disfl": "Hesitation",
    "pause": "Mid-sentence pause",
    "selfcorr": "Self-correction",
    "stop": "Stop",
    "correction": "Replace blue",
    "append": "Add a step",
    "undo": "Undo",
    "switch": "Switch tasks",
    "insert": "Insert a step",
    "ask": "Answer and resume",
    "backchannel": "Acknowledgment",
    "background": "Background talk",
    "distractor": "Addressed to Sam",
}


def read(base, stem):
    return json.loads((base / (stem + ".json")).read_bytes())


def breakdown(trials):
    times = [r["timing_ms"] for r in trials["rows"] if r["timing_ms"]]
    if not times:
        raise ValueError("Missing voice timings")
    parts = ["speech_to_required_packet", "required_packet_to_end_signal", "end_signal_to_click"]
    for row in times:
        if abs(row["speech_to_click"] - sum(row[k] for k in parts)) > 0.1:
            raise ValueError("Opening time components must add up")
    verdicts = {
        r["case"]: "Fail" if not r["pass"] else "Help" if r["assisted"] else "Pass" for r in trials["rows"]
    }
    if (
        verdicts.keys() != PROBES.keys()
        or len(times) != len(trials["rows"])
        or len(times) != len(PROBES)
        or sum(x == "Pass" for x in verdicts.values()) != trials["passed_without_reminder"]
        or sum(x != "Fail" for x in verdicts.values()) != trials["passed"]
    ):
        raise ValueError("Incomplete or inconsistent voice trials")
    return {
        "n": len(times),
        "verdicts": [verdicts[k] for k in PROBES],
        "passed": trials["passed_without_reminder"],
        "with_prompt": trials["passed"],
        "avg": [round(mean(t[k] for t in times), 2) for k in parts],
        "median": trials["ms"]["speech_to_click"]["p50"],
    }


def games(base):
    results = {}
    for label, file in (("First attempt", "arena"), ("With retries", "arena-with-retry")):
        if not (base / (file + ".json")).is_file():
            continue
        scores = read(base, file)
        first = read(base, "operator")["rows"]
        rows = {r["name"]: r for r in scores["rows"]}
        if (
            len(first) != 13
            or len(rows) != scores["paired_tasks"]
            or scores["idle_coverage"]["completed"] != 13
        ):
            raise ValueError("Arena control coverage is incomplete")
        idle = {r["task"]: r["score"] for r in read(base, "idle")["rows"]}
        if set(idle) != {r["task"] for r in first}:
            raise ValueError("Different games in the Arena control")
        table = []
        for game in first:
            key = game["task"]
            result = rows.get(key)
            if idle[key] is None or (result and result["idle"] != idle[key]):
                raise ValueError("Mismatched passive control scores")
            if game["status"] == "completed" and (not result or result["model"] != game["score"]):
                raise ValueError("A completed game was replaced or lost")
            table.append([key.capitalize(), result["model"] if result else None, idle[key]])
        results[label] = {
            "rows": table,
            "n": len(rows),
            "above": scores["games_above_idle"],
            "assists": scores["operator_starts"],
        }
    return results


def facts(base):
    data = read(base, "screenspot")
    filters = {
        "All targets": ("accuracy_on_attempted", None),
        "Icons": ("ui_type", "icon"),
        "Text labels": ("ui_type", "text"),
        "macOS": ("platform", "macos"),
        "Tiny targets (≤8 px)": ("short_side_at_1280_px", "<=8"),
        "Larger targets (>16 px)": ("short_side_at_1280_px", ">16"),
    }
    clicks = {}
    for label, (key, part) in filters.items():
        counts = []
        for mode in ("voice", "voice-boundary", "text"):
            values = data["conditions"][mode][key]
            stats = values[part] if part else values
            counts.append([stats["correct"], stats["n"]])
        if len({c[1] for c in counts}) != 1:
            raise ValueError("Unmatched grounding denominators")
        clicks[label] = counts
    speed = {}
    for name, path in (("Original", "duplex"), ("Repeat", "stock-duplex"), ("Fused audio", "fused-duplex")):
        times = breakdown(read(base, path))
        board = read(base, path.replace("duplex", "safety"))["summary"]
        times["motion"] = board["visual_change_to_correct_click"]
        times["fast_motion"] = board["reactions_under_200_ms"]
        speed[name] = times
    correction = read(base, "interruptions")["all"]
    control = read(base, "controller")
    current = control["primary"]["current"]
    if current["superseded_blue"]["proposed"] != correction["superseded_clicks"]:
        raise ValueError("Different voice replay cohorts")
    alignment = read(base, "alignment")
    offsets = alignment["by_offset_ms"]
    if sum(r["missing"] for r in offsets.values()) != data["turns"]["started_but_not_ended"]:
        raise ValueError("Inconsistent missing speech endings")
    replay = alignment["exploratory_boundary_comparison"]["separate_streaming_replay"]
    work = []
    desktop = read(base, "desktop")["statistics"]
    for k, v in desktop.items():
        if k not in ("all", "office", "extra", "apps") and v["n"]:
            work.append([k.replace("libreoffice_", ""), v["n"], v["mean_reward_pct"], v["full_credit"]])
    total = desktop["all"]
    if sum(c[1] for c in work) != total["n"]:
        raise ValueError("Desktop domain totals did not reconcile")
    precision = read(base, "precision")["conditions"]
    variants = []
    for mode in ("hybrid", "int4"):
        for edge in (1280, 1920):
            item = precision[f"{mode}-fixed-{edge}"]
            if item["accuracy_on_attempted"]["n"] != 256:
                raise ValueError("Incomplete paired grounding study")
            variants.append(
                [mode, edge, item["accuracy_on_attempted"]["correct"], item["timing"]["p50_ms"]]
            )
    charges = None
    if (base / "costs.json").is_file():
        ledger = read(base, "costs")
        amount = Decimal(ledger["total_usd"])
        if sum(Decimal(v) for v in ledger["resource_usd"].values()) != amount or amount <= 0:
            raise ValueError("Unreconciled evaluation bill")
        charges = {
            "amount": float(amount),
            "resources": [[name, float(value)] for name, value in ledger["resource_usd"].items()],
            "until": ledger["last_hour_end_utc"],
        }
    return {
        "bill": charges,
        "clicks": clicks,
        "missed": data["turns"]["started_but_not_ended"],
        "rescued": data["turns"]["recovered_missing_turn"],
        "speed": speed,
        "probes": list(PROBES.values()),
        "offsets": [[k, r["missing"], r["n"]] for k, r in offsets.items()],
        "replay": [replay["near_missing"], replay["near_n"], replay["middle_missing"], replay["middle_n"]],
        "corrections": [correction["superseded_clicks"], correction["corrections"]],
        "controller": {
            "current": current,
            "baseline": control["primary"]["baseline"],
            "timing": control["sensitivity"],
            "speech": control["speech"]["hybrid"],
        },
        "work": work,
        "desktop": {
            "n": total["n"],
            "mean": total["mean_reward_pct"],
            "credit": total["full_credit"],
            "timeouts": total["end_states"].get("timeout", 0),
            "active": total["timeout_posted_in_final_2s"],
        },
        "games": games(base),
        "variants": variants,
    }


def render(base):
    data = json.dumps(facts(base), ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    template = (HERE / "dashboard.html.in").read_text()
    if template.count("__FACTS__") != 1:
        raise ValueError("Unexpected results template")
    return template.replace("__FACTS__", data.replace("<", r"\u003c"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, default=RESULTS)
    parser.add_argument("--out", type=Path, default=RESULTS / "dashboard.html")
    args = parser.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(render(args.base))
