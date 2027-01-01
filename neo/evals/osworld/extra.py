"""Prepare and check additional OSWorld document edits separately from the original Office subset."""

import argparse
import hashlib
import importlib.util
import io
import json
import math
import shutil
import sys
import tempfile
import wave
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from pathlib import Path
from urllib.parse import quote

from neo_drive.fixtures import read_wave, synthesize

from .prepare import FILES, GITHUB, HF, METRICS, ROOT, VERIFIED, digest, fetch, inventory

BUNDLE = ROOT / "extra/bundle"
CALC = ("357ef137", "30e3e107")
IMPRESS = (
    "5d901039",
    "9ec204e4",
    "ce88f674",
    "3b27600c",
    "ac9bb6cb",
    "358aa0a7",
    "a434992a",
    "08aced46",
    "f23acfd2",
    "57667013",
    "a53f80cd",
    "7ae48c60",
    "5cfb9197",
    "05dd4c1d",
    "5c1a6c3d",
    "4ed5abd0",
    "e4ef0baf",
)
WRITER = (
    "0810415c",
    "0a0faba3",
    "0b17a146",
    "0e47de2a",
    "0e763496",
    "3ef2b351",
    "6a33f9b9",
    "6f81754e",
    "72b810ef",
    "8472fece",
    "88fe4b2d",
    "936321ce",
    "adf5e2c3",
    "b21acd93",
    "d53ff5ee",
    "e246f6d8",
    "e528b65e",
)
REVIEWED = {
    "libreoffice_calc": CALC,
    "libreoffice_impress": IMPRESS,
    "libreoffice_writer": WRITER,
}
DOCS_SHA = "f6d8562373517f4508dc4aafb6955a125d57e65fd92daa897126f2dc63b9ec99"
DOCS_NO_OCR_SHA = "18c5b00b8a6c8ae66324214f121d64f680b334e8d2ed7d0fb5a92adb4cac4089"
PIVOT_SHA = "7bb507682b3f3670baf5b80e9b7a8f6a532e840325eae8b36feb4c0e4da854a3"
LICENSE_SHA = "a8d1d88a0f9cce3cdbff73b03a80dc5e5d69e3ba2443946c268815a550c9e0ec"
PLAN_SHA = "8788b692179f8b03f7fef099217182eea2f54f3a716a993ff1a6ae249b23e62d"
SCORERS = {**METRICS, "metrics/docs.py": DOCS_NO_OCR_SHA}
MEMBERS = {
    ".docx": "word/document.xml",
    ".odt": "content.xml",
    ".xlsx": "xl/workbook.xml",
    ".pptx": "ppt/presentation.xml",
}


def upstream(root, name, sha):
    source = root / "verified" / name
    if not source.is_file():
        source = root / "extra/sources" / name
    return fetch(f"{GITHUB}/{VERIFIED}/{name}", source, sha)


def install_scorers(root, bundle):
    dest = bundle / "scorers"
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(upstream(root, "LICENSE", LICENSE_SHA), dest / "LICENSE")
    for relative, expected in SCORERS.items():
        name = "desktop_env/evaluators/" + relative
        path = dest / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if relative == "metrics/docs.py":
            # Only compare_image_text requires this optional import. None of the Writer cases use it.
            source = upstream(root, name, DOCS_SHA).read_bytes()
            path.write_bytes(source.replace(b"import easyocr\n", b"", 1))
        else:
            shutil.copyfile(upstream(root, name, expected), path)
        if digest(path) != expected:
            raise ValueError(f"Incorrect scorer {relative}")


def describe(row, task):
    """Translate only reviewed, single-document in-place edits into file scoring calls."""
    uid = row["id"]
    if (
        uid[:8] not in REVIEWED.get(row["domain"], ())
        or uid != task["id"]
        or row["status"] != "outside_offline_subset"
        or task["proxy"]
        or [step["type"] for step in task["config"]] != ["download", "open"]
    ):
        raise ValueError(f"Unexpected task {uid}")
    source, opened = task["config"]
    (file,) = source["parameters"]["files"]
    path = Path(file["path"])
    ext = path.suffix
    ev = task["evaluator"]
    if ext not in MEMBERS or opened["parameters"]["path"] != file["path"] or not ev.get("postconfig"):
        raise ValueError(f"Unexpected document setup for {uid}")
    files = {file["url"]: "input" + ext}

    def reference(url):
        if url not in files:
            index = "" if len(files) == 1 else str(len(files))
            files[url] = f"reference{index}{ext}"
        return files[url]

    multiple = isinstance(ev["func"], list)
    names = ev["func"] if multiple else [ev["func"]]
    parts = []
    for i, name in enumerate(names):
        result = ev["result"][i] if multiple else ev["result"]
        if result["type"] != "vm_file" or result["path"] != file["path"]:
            raise ValueError(f"Expected a single saved document for {uid}")
        expected = ev.get("expected")
        options = ev.get("options", {})
        if multiple:
            expected = expected[i]
            options = options[i] if isinstance(options, list) else {}
        if expected is None:
            arg = None
        elif expected["type"] == "rule":
            arg = expected["rules"]
        elif expected["type"] in ("cloud_file", "local_file"):
            paths = expected["path"]
            if isinstance(paths, list):
                if expected.get("gives") != [0, 1] or not expected.get("multi"):
                    raise ValueError(f"Unsupported reference list for {uid}")
                arg = [reference(p) for p in paths]
            else:
                arg = reference(paths)
        else:
            raise ValueError(f"Unsupported reference type for {uid}")
        parts.append({"metric": name, "options": options, "argument": arg})
    return {
        **row,
        "status": "eligible",
        "filename": path.name,
        "instruction": task["instruction"],
        "metric": parts[0]["metric"],
        "options": parts[0]["options"],
        "criteria": parts,
        "conj": ev.get("conj", "and"),
    }, files


def prepare(root=ROOT):
    from .coverage import cache_key, catalog, definitions, verify_file

    base = root / "extra"
    bundle = base / "bundle"
    source = root if (root / "matched361.json").exists() and (root / "logs/scores.csv").exists() else base
    rows = inventory(source)
    tasks = definitions(root if (root / "verified.tar.gz").exists() else base, rows)
    entries = catalog(root / "coverage" if (root / "coverage/cache.json").exists() else base)
    install_scorers(root, bundle)
    plans = [describe(r, tasks[r["id"]]) for r in rows if r["id"][:8] in REVIEWED.get(r["domain"], ())]

    def document(job):
        source, dest = job
        dest.parent.mkdir(parents=True, exist_ok=True)
        if source.startswith("evaluation_examples/hf_patches/"):
            shutil.copyfile(upstream(root, source, PIVOT_SHA), dest)
        else:
            key = cache_key(source)
            entry = entries[key]
            fetch(f"{HF}/{FILES}/{quote(key)}", dest, entry[2])
            verify_file(dest, entry)
        with zipfile.ZipFile(dest) as doc:
            if MEMBERS[dest.suffix] not in doc.namelist():
                raise ValueError(f"Unexpected document format for {dest}")

    jobs = [(url, bundle / r["id"] / name) for r, files in plans for url, name in files.items()]
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(document, jobs))

    speech = base / "speech.json"
    cached = json.loads(speech.read_text()) if speech.is_file() else {}
    manifest = []
    for row, files in plans:
        uid = row["id"]
        folder = bundle / uid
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
        row["checksums"] = {name: digest(folder / name) for name in [*files.values(), "prompt.wav"]}
        manifest.append(row)
    verify_plan(manifest)
    (bundle / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def verify_plan(rows):
    """Pin the ordered task IDs, file hashes, instructions and complete evaluation arguments."""
    plan = [
        {
            **r,
            "speech_s": 0,
            "checksums": {k: v for k, v in r["checksums"].items() if k != "prompt.wav"},
        }
        for r in rows
    ]
    if hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest() != PLAN_SHA:
        raise ValueError("Unexpected extra Office task list or file scoring configuration")


def load(bundle: Path):
    rows = json.loads((bundle / "manifest.json").read_text())
    verify_plan(rows)
    for row in rows:
        folder = bundle / row["id"]
        for name, sha in row["checksums"].items():
            path = folder / name
            if path.is_symlink() or digest(path) != sha:
                raise ValueError(f"Incorrect fixture {path}")
        audio = read_wave(folder / "prompt.wav")
        if (
            "prompt.wav" not in row["checksums"]
            or not audio.any()
            or round(len(audio) / 16000, 3) != row["speech_s"]
        ):
            raise ValueError(f"Incorrect synthetic speech for {row['id']}")

    scorer_dir = bundle / "scorers/desktop_env/evaluators"
    for name, sha in SCORERS.items():
        path = scorer_dir / name
        if path.is_symlink() or digest(path) != sha:
            raise ValueError(f"Incorrect scorer {path}")

    def module(name):
        path = scorer_dir / name
        spec = importlib.util.spec_from_file_location("neo_osworld_" + path.stem, path)
        obj = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(obj)
        return obj

    # Only two upstream imports use absolute names. Restore them immediately so the
    # original 54-case scorer can verify its own module paths in either load order.
    utils = module("metrics/utils.py")
    dependencies = {
        "desktop_env.evaluators.color_utils": module("color_utils.py"),
        "desktop_env.evaluators.metrics.utils": utils,
    }
    old = {name: sys.modules.get(name) for name in dependencies}
    try:
        sys.modules.update(dependencies)
        docs, slides, table = (module(f"metrics/{name}.py") for name in ("docs", "slides", "table"))
    finally:
        for name, previous in old.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous
    # Upstream diagnostic output can include document contents.
    for logger in (docs.logger, slides.logger, slides.debug_logger, table.logger, utils.logger):
        logger.disabled = True
    by_domain = {"libreoffice_writer": docs, "libreoffice_impress": slides, "libreoffice_calc": table}
    metrics = {
        part["metric"]: getattr(by_domain[r["domain"]], part["metric"])
        for r in rows
        for part in r["criteria"]
    }
    return rows, metrics


def reward(metrics, row, result: Path, reference: Path) -> float:
    """Mirror OSWorld's short-circuit and/or semantics for the pinned file criteria."""

    def resolve(name):
        if Path(name).name != name or name not in row["checksums"]:
            raise ValueError("Unexpected reference file")
        return str(reference.parent / name)

    if row["conj"] not in ("and", "or") or not row["criteria"]:
        raise ValueError("Unsupported evaluator combination")
    values = []
    for part in row["criteria"]:
        arg = part["argument"]
        if isinstance(arg, str):
            arg = resolve(arg)
        elif isinstance(arg, list):
            arg = [resolve(name) for name in arg]
        args = [] if arg is None else [arg]
        with redirect_stdout(io.StringIO()):
            score = float(metrics[part["metric"]](str(result), *args, **part["options"]))
        if not math.isfinite(score) or not 0 <= score <= 1:
            raise ValueError("Invalid file reward")
        if (row["conj"] == "and" and score == 0) or (row["conj"] == "or" and score == 1):
            return score
        values.append(score)
    return sum(values) / len(values) if row["conj"] == "and" else max(values)


def writer_control(case, source, output):
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    doc = Document(source)
    if case == "0e47de2a":
        for section in doc.sections:
            footers = [section.footer]
            if section.different_first_page_header_footer:
                footers.append(section.first_page_footer)
            if doc.settings.odd_and_even_pages_header_footer:
                footers.append(section.even_page_footer)
            for footer in footers:
                p = footer.paragraphs[0]
                p.alignment = WD_ALIGN_PARAGRAPH.LEFT
                field = OxmlElement("w:fldSimple")
                field.set(qn("w:instr"), "PAGE")
                p._p.append(field)
    elif case == "0e763496":
        for paragraph in doc.paragraphs:
            for run in paragraph.runs:
                run.font.name = "Times New Roman"
    elif case == "3ef2b351":
        doc.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
    elif case == "0a0faba3":
        # The third nonempty paragraph of the published reference splits after two words.
        for paragraph in doc.paragraphs:
            words = paragraph.text.split()
            if words and len(paragraph.text.split("\t", 1)[0].split()) != 3:
                paragraph.text = " ".join(words[:3]) + "\t" + " ".join(words[3:])
    else:
        raise ValueError(f"No Writer control for {case}")
    doc.save(output)


def slide_control(case, source, output):
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_SHAPE_TYPE
    from pptx.oxml.xmlchemy import OxmlElement
    from pptx.text.text import Font

    deck = Presentation(source)
    if case == "5d901039":
        picture = next(s for s in deck.slides[0].shapes if s.shape_type == MSO_SHAPE_TYPE.PICTURE)
        width, height = picture.image.size
        scale = (width / height) / (deck.slide_width / deck.slide_height)
        picture.crop_left = picture.crop_right = max(0, (1 - 1 / scale) / 2)
        picture.crop_top = picture.crop_bottom = max(0, (1 - scale) / 2)
        picture.width, picture.height = deck.slide_width, deck.slide_height
        picture.top = picture.left = 0
    elif case == "ce88f674":
        deck.slide_width, deck.slide_height = deck.slide_height, deck.slide_width
    elif case == "3b27600c":
        for slide in deck.slides:
            fill = slide.background.fill
            fill.solid()
            fill.fore_color.rgb = RGBColor(0, 0, 255)
    elif case == "ac9bb6cb":
        for slide in deck.slides:
            for field in slide.element.xpath('.//a:fld[@type="slidenum"]'):
                props = field.find(OxmlElement("a:rPr").tag)
                if props is None:
                    props = OxmlElement("a:rPr")
                    field.insert(0, props)
                Font(props).color.rgb = RGBColor(255, 0, 0)
    elif case == "5c1a6c3d":
        # The supplied references omit bold on text nested in a group.
        for props in deck.slides[0].element.xpath(".//a:r/a:rPr"):
            props.set("b", "1")
    else:
        raise ValueError(f"No Impress control for {case}")
    deck.save(output)


def positive_control(row, source, reference, work):
    """Construct controls outside the evaluated desktop. Never modify the pinned reference."""
    case = row["id"][:8]
    corrected = case in {"0a0faba3", "5c1a6c3d"}
    if reference.is_file() and not corrected:
        return "supplied_reference", reference
    original = reference if corrected else source
    output = Path(work) / ("positive" + original.suffix)
    if case == "357ef137":
        from openpyxl import load_workbook

        book = load_workbook(original)
        sheet = book.worksheets[0]
        hours = load_workbook(original, data_only=True).worksheets[0]["D3"].value
        sheet["E3"] = (hours.hour + hours.minute / 60) * sheet["F3"].value
        book.save(output)
    elif row["domain"] == "libreoffice_writer":
        writer_control(case, original, output)
    else:
        slide_control(case, original, output)
    return ("edited_reference" if corrected else "edited_input"), output


def check(bundle=BUNDLE, out=None):
    rows, metrics = load(bundle)
    checks = []
    for row in rows:
        folder = bundle / row["id"]
        ext = Path(row["filename"]).suffix
        source, ref = folder / ("input" + ext), folder / ("reference" + ext)
        result = {"id": row["id"], "metric": row["metric"]}
        with tempfile.TemporaryDirectory() as work:
            try:
                result["unchanged"] = reward(metrics, row, source, ref)
                kind, positive = positive_control(row, source, ref, work)
                result["control_source"] = kind
                if kind == "edited_reference":
                    result["reference_as_is"] = reward(metrics, row, ref, ref)
                result["positive"] = reward(metrics, row, positive, ref)
            except Exception as exc:  # noqa: BLE001 - keep unrelated control results and omit document text.
                result["error"] = type(exc).__name__
        checks.append(result)
    summary = {
        "kind": "additional_office_scorer_controls_only",
        "osworld_commit": VERIFIED,
        "asset_revision": FILES,
        "cases": len(rows),
        "matched64": sum(r["in_matched64"] for r in rows),
        "unchanged_zero": sum(c.get("unchanged") == 0 for c in checks),
        "positive_one": sum(c.get("positive") == 1 for c in checks),
        "errors": sum("error" in c for c in checks),
    }
    out = out or bundle.parent / "controls.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({**summary, "controls": checks}, indent=2) + "\n")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument(
        "--prepare", action="store_true", help="Download public files and synthesize prompts"
    )
    parser.add_argument("--check", action="store_true", help="Check all document scorers with two controls")
    args = parser.parse_args()
    if not (args.prepare or args.check):
        parser.error("Choose --prepare, --check, or both")
    if args.prepare:
        print(f"Prepared {len(prepare(args.root))} additional Office tasks")
    if args.check:
        report = check(args.root / "extra/bundle")
        print(json.dumps(report))
        if (
            report["errors"]
            or report["cases"] != report["positive_one"]
            or report["cases"] != report["unchanged_zero"]
        ):
            raise SystemExit(1)
