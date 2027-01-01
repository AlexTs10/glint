"""Tests for the additional Office files, separated from policy and desktop runs."""

import json
import re
import sys
from collections import Counter
from pathlib import Path

import pytest

from . import extra
from .prepare import CALC, IMPRESS, ROOT


def test_additional_ids_do_not_change_the_original_set():
    new = extra.CALC + extra.IMPRESS + extra.WRITER
    assert len(set(new)) == len(new) == 36
    assert set(new).isdisjoint(CALC + IMPRESS)


def test_only_single_document_tasks_are_accepted():
    row = {"id": "357ef137", "domain": "libreoffice_calc", "status": "outside_offline_subset"}
    path = "/home/user/sample.xlsx"
    task = {
        "id": row["id"],
        "proxy": False,
        "instruction": "Calculate cell E3.",
        "config": [
            {"type": "download", "parameters": {"files": [{"path": path, "url": "fixture"}]}},
            {"type": "open", "parameters": {"path": path}},
        ],
        "evaluator": {
            "postconfig": [{"type": "execute"}],
            "func": "compare_table",
            "result": {"type": "vm_file", "path": path},
            "options": {"rules": [{"type": "check_cell"}]},
        },
    }
    spec, assets = extra.describe(row, task)
    assert assets == {"fixture": "input.xlsx"}
    assert spec["criteria"][0]["argument"] is None
    with pytest.raises(ValueError, match="Unexpected task"):
        extra.describe(dict(row, status="eligible"), task)
    with pytest.raises(ValueError, match="Unexpected task"):
        extra.describe(row, dict(task, proxy=True))
    with pytest.raises(ValueError, match="Unexpected task"):
        extra.describe(row, dict(task, config=[*task["config"], {"type": "execute"}]))
    task["evaluator"]["result"]["path"] = "/home/user/export.csv"
    with pytest.raises(ValueError, match="single saved document"):
        extra.describe(row, task)


def criterion(argument=None, **options):
    return {"metric": "measure", "argument": argument, "options": options}


@pytest.mark.parametrize(
    "conj,scores,expected,calls",
    [
        ("and", [0.5, 0.75], 0.625, 2),
        ("and", [0.5, 0, 0.25], 0.0, 2),
        ("or", [0.25, 0.75], 0.75, 2),
        ("or", [1, 0.25], 1.0, 1),
    ],
)
def test_matches_upstream_aggregation(conj, scores, expected, calls):
    seen = []

    def measure(result, *, value):
        seen.append((result, value))
        return value

    row = {"conj": conj, "criteria": [criterion(value=score) for score in scores]}
    assert extra.reward({"measure": measure}, row, Path("actual"), Path("ref")) == expected
    assert seen == [("actual", v) for v in scores[:calls]]


def test_multiple_references_and_rules_are_passed_in_order(capsys):
    args = []

    def measure(*values):
        print("upstream diagnostic text")
        args.append(values)
        return 0.5

    files = ["reference.docx", "input.docx"]
    row = {
        "conj": "and",
        "checksums": dict.fromkeys(files),
        "criteria": [criterion(files), criterion(files[0]), criterion({"font_name": "ABC"}), criterion()],
    }
    assert extra.reward({"measure": measure}, row, Path("actual"), Path("fixtures/ref")) == 0.5
    assert args == [
        ("actual", ["fixtures/reference.docx", "fixtures/input.docx"]),
        ("actual", "fixtures/reference.docx"),
        ("actual", {"font_name": "ABC"}),
        ("actual",),
    ]
    assert not capsys.readouterr().out
    row["criteria"] = [criterion("../input.docx")]
    with pytest.raises(ValueError, match="Unexpected reference"):
        extra.reward({"measure": measure}, row, Path("actual"), Path("fixtures/ref"))


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -0.5, 1.01])
def test_reject_invalid_metric_output(value):
    row = {"conj": "or", "criteria": [criterion()]}
    with pytest.raises(ValueError, match="Invalid file reward"):
        extra.reward({"measure": lambda _: value}, row, Path("actual"), Path("ref"))


def prepared_rows():
    path = extra.BUNDLE / "manifest.json"
    if not path.is_file():
        pytest.skip("Prepare the optional additional bundle for the integration checks")
    return json.loads(path.read_text())


def test_pinned_manifest_rejects_metric_and_document_changes():
    rows = prepared_rows()
    extra.verify_plan(rows)
    assert Counter(r["domain"] for r in rows) == {
        "libreoffice_calc": 2,
        "libreoffice_impress": 17,
        "libreoffice_writer": 17,
    }
    assert sum(r["in_matched64"] for r in rows) == 8
    assert sum(len(r["checksums"]) - 1 for r in rows) == 82
    rows[0]["criteria"][0]["metric"] = "different_metric"
    with pytest.raises(ValueError, match="scoring configuration"):
        extra.verify_plan(rows)
    rows = prepared_rows()
    rows[0]["checksums"]["input.xlsx"] = "changed"
    with pytest.raises(ValueError, match="scoring configuration"):
        extra.verify_plan(rows)


def test_only_the_unused_ocr_import_is_removed():
    prepared_rows()
    path = Path("desktop_env/evaluators/metrics/docs.py")
    original = ROOT / "verified" / path
    if not original.is_file():
        original = ROOT / "extra/sources" / path
    data = original.read_bytes()
    assert data.count(b"import easyocr\n") == 1
    assert (extra.BUNDLE / "scorers" / path).read_bytes() == data.replace(b"import easyocr\n", b"", 1)


def test_documented_exclusions_complete_the_office_inventory():
    rows = prepared_rows()
    inventory = ROOT / "bundle/inventory.json"
    if not inventory.is_file():
        pytest.skip("Prepare the original Office manifest for the complete ID check")
    remaining = {
        r["id"][:8]: r["domain"]
        for r in json.loads(inventory.read_text())
        if r["domain"] in extra.REVIEWED and r["status"] != "eligible"
    }
    for row in rows:
        assert remaining.pop(row["id"][:8]) == row["domain"]
    notes = Path(__file__).with_name("EXTRAS.md").read_text().split("## Remaining Office cases")[1]
    documented = re.findall(r"`([a-f0-9]{8})`", notes)
    assert len(documented) == len(set(documented)) == len(remaining) == 27
    assert set(documented) == set(remaining)
    assert Counter(remaining.values()) == {
        "libreoffice_calc": 9,
        "libreoffice_impress": 12,
        "libreoffice_writer": 6,
    }


def test_reject_modified_document_bytes(monkeypatch):
    rows = prepared_rows()
    original_digest = extra.digest
    file = extra.BUNDLE / rows[0]["id"] / "input.xlsx"
    monkeypatch.setattr(extra, "digest", lambda p: "wrong" if p == file else original_digest(p))
    with pytest.raises(ValueError, match="Incorrect fixture"):
        extra.load(extra.BUNDLE)


def require_scorer():
    prepared_rows()
    for package in ("docx", "odf", "pptx", "formulas", "pandas"):
        pytest.importorskip(package, reason="Use the Office scorer environment to run file controls")


def test_loaders_are_independent_in_either_order():
    from .scoring import load as original

    require_scorer()
    if not (ROOT / "bundle/manifest.json").is_file():
        pytest.skip("Prepare the original Office manifest to test both loaders together")
    assert len(extra.load(extra.BUNDLE)[0]) == 36
    assert len(original(ROOT / "bundle")[0]) == 54
    names = {k: v for k, v in sys.modules.items() if k.startswith("desktop_env.")}
    assert len(extra.load(extra.BUNDLE)[0]) == 36
    assert names == {k: v for k, v in sys.modules.items() if k.startswith("desktop_env.")}


def test_real_unchanged_and_positive_controls_when_prepared(tmp_path):
    require_scorer()
    target = tmp_path / "controls.json"
    summary = extra.check(extra.BUNDLE, target)
    assert summary["cases"] == summary["positive_one"] == summary["unchanged_zero"] == 36
    assert summary["errors"] == 0
    controls = json.loads(target.read_text())["controls"]
    assert Counter(c["control_source"] for c in controls) == {
        "supplied_reference": 26,
        "edited_input": 8,
        "edited_reference": 2,
    }
    assert {c["id"][:8] for c in controls if c.get("reference_as_is") == 0} == {"0a0faba3", "5c1a6c3d"}
