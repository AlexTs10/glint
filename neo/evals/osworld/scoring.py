"""Use the upstream metrics unchanged, without installing the desktop providers."""

import argparse
import json
import math
import sys
import tempfile
from pathlib import Path

from .prepare import CALC, IMPRESS, METRICS, ROOT, VERIFIED, digest


def load(bundle: Path):
    scorer_dir = bundle / "scorers"
    for rel, expected in METRICS.items():
        path = scorer_dir / "desktop_env" / "evaluators" / rel
        if digest(path) != expected:
            raise ValueError(f"Incorrect upstream scorer {path}")
    rows = json.loads((bundle / "manifest.json").read_text())
    ids = {r["id"][:8] for r in rows}
    if ids != set(CALC + IMPRESS) or len(ids) != len(rows):
        raise ValueError("Missing or repeated reviewed tasks")
    for row in rows:
        path = bundle / row["id"]
        if path.parent != bundle or Path(row["filename"]).name != row["filename"]:
            raise ValueError("Invalid fixture path")
        for file, sha in row["checksums"].items():
            if Path(file).name != file or digest(path / file) != sha:
                raise ValueError(f"Incorrect fixture {path / file}")
    # Deliberately keep the providers and unrelated model dependencies out of
    # the evaluation environment. Only these four pinned upstream modules ship.
    sys.path.insert(0, str(scorer_dir.resolve()))
    try:
        from desktop_env.evaluators.metrics import slides, table

        # Upstream emits every slide's text when debug logging is enabled.
        slides.debug_logger.disabled = True
        for mod in (slides, table):
            if not Path(mod.__file__).resolve().is_relative_to(scorer_dir.resolve()):
                raise ValueError("Remove competing desktop_env packages from the scoring environment")
        metrics = {"compare_table": table.compare_table, "compare_pptx_files": slides.compare_pptx_files}
    finally:
        sys.path.pop(0)
    return rows, metrics


def reward(metrics, row, result: Path, reference: Path) -> float:
    value = float(metrics[row["metric"]](str(result), str(reference), **row["options"]))
    if not math.isfinite(value) or not 0 <= value <= 1:
        raise ValueError("Invalid reward")
    return value


def positive_control(row, reference, work):
    """Four position tests use a comparison baseline. Move its shape only for scorer tests."""
    opts = row["options"]
    if not any(k.startswith("examine_") and k.endswith("_position") and v for k, v in opts.items()):
        return reference
    from pptx import Presentation
    from pptx.enum.shapes import MSO_SHAPE_TYPE

    deck = Presentation(reference)
    if opts.get("examine_table_bottom_position"):
        shape = next(s for s in deck.slides[2].shapes if s.has_table)
        shape.top = deck.slide_height - shape.height
    elif opts.get("examine_title_bottom_position"):
        title = deck.slides[1].shapes.title
        title.top = deck.slide_height - title.height
    else:
        image = next(s for s in deck.slides[1].shapes if s.shape_type == MSO_SHAPE_TYPE.PICTURE)
        if opts.get("examine_right_position"):
            image.left = deck.slide_width - image.width
        elif opts.get("examine_top_position"):
            image.top = 0
        else:
            raise ValueError("Unexpected motion control")
    moved = Path(work) / "moved.pptx"
    deck.save(moved)
    return moved


def check(bundle: Path, out: Path) -> dict:
    rows, metrics = load(bundle)
    checks = []
    for row in rows:
        directory = bundle / row["id"]
        ext = Path(row["filename"]).suffix
        reference = directory / ("reference" + ext)
        result = {"id": row["id"], "metric": row["metric"]}
        with tempfile.TemporaryDirectory() as work:
            positive = positive_control(row, reference, work)
            result["control_source"] = "reference" if positive == reference else "moved_reference"
            for kind, file in (("unchanged", directory / ("input" + ext)), ("positive", positive)):
                try:
                    result[kind] = reward(metrics, row, file, reference)
                except Exception as exc:  # noqa: BLE001 - record independent scorer failures per file.
                    result[kind + "_error"] = f"{type(exc).__name__} {exc}"
        checks.append(result)
    summary = {
        "kind": "official_file_metric_controls_only",
        "osworld_commit": VERIFIED,
        "cases": len(rows),
        "positive_one": sum(c.get("positive") == 1 for c in checks),
        "unchanged_zero": sum(c.get("unchanged") == 0 for c in checks),
        "errors": sum(k.endswith("_error") for c in checks for k in c),
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({**summary, "controls": checks}, indent=2) + "\n")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, default=ROOT / "bundle")
    parser.add_argument("--out", type=Path, default=ROOT / "controls.json")
    args = parser.parse_args()
    result = check(args.bundle, args.out)
    print(json.dumps(result))
    if (
        result["errors"]
        or result["positive_one"] != result["cases"]
        or result["unchanged_zero"] != result["cases"]
    ):
        raise SystemExit(1)
