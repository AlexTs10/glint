"""Fixture coverage tests never connect to a network, model, or desktop."""

import hashlib
import subprocess

import pytest

from .coverage import (
    CACHE_PREFIX,
    RETIRED,
    ROOT,
    cache_key,
    coverage,
    disposition,
    frames,
    split_evidence,
    urls,
    verify_file,
)


@pytest.fixture(autouse=True)
def forbid_download(monkeypatch):
    def fail(*args, **kwargs):
        pytest.fail("A coverage unit test attempted a subprocess")

    monkeypatch.setattr(subprocess, "run", fail)
    monkeypatch.setattr(subprocess, "check_output", fail)


def test_office_layout_does_not_grant_eligibility():
    file = {"path": "example.xlsx"}
    task = {
        "id": "test",
        "config": [
            {"type": "download", "parameters": {"files": [file]}},
            {"type": "open", "parameters": file},
        ],
        "evaluator": {
            "func": "compare_table",
            "expected": {"type": "cloud_file"},
            "result": {"type": "vm_file", **file},
            "postconfig": [{"type": "execute"}],
        },
    }
    assert disposition("libreoffice_calc", task, False) == "layout_match_outside_allowlist"
    assert disposition("libreoffice_calc", task, True) == "reviewed_office"
    task["evaluator"]["result"]["path"] = ["example.xlsx", "export.csv"]
    assert disposition("libreoffice_calc", task, True) == "different_output_or_save"
    task["evaluator"]["func"] = ["compare_table", "compare_table"]
    assert disposition("libreoffice_calc", task, True) == "different_or_multiple_metrics"
    assert disposition("chrome", task, True) == "unsupported_domain"
    assert disposition("chrome", {"id": RETIRED}, True) == "retired_live_appointment"


@pytest.mark.parametrize("lfs", [True, False])
def test_upstream_content_checks_reject_same_size_substitution(tmp_path, lfs):
    path = tmp_path / "input"
    path.write_bytes(b"abc")
    entry = (
        3,
        hashlib.sha1(b"blob 3\x00abc").hexdigest(),
        hashlib.sha256(b"abc").hexdigest() if lfs else None,
    )
    verify_file(path, entry)
    path.write_bytes(b"xyz")
    with pytest.raises(ValueError, match="pinned public file"):
        verify_file(path, entry)


def test_explicit_references_only():
    nested = {"setup": [{"url": CACHE_PREFIX + "foo/a%20b+1"}, {"command": "open https://example.com"}]}
    assert [cache_key(link) for link in urls(nested)] == ["foo/a b+1"]
    with pytest.raises(ValueError, match="file cache"):
        cache_key("https://example.com/file")


def test_corrupt_cached_directory_is_never_used(tmp_path):
    (tmp_path / "frames.dir").write_bytes(b"not a zip directory")
    with pytest.raises(ValueError, match="Corrupt trajectory"):
        frames(tmp_path)


def test_split_rejects_an_equal_sized_list_with_a_duplicate(tmp_path):
    rows = [{"domain": "os", "id": f"{i:08x}", "in_matched64": True} for i in range(64)]
    source = tmp_path / "scores.csv"
    ids = rows[:63] + [rows[0]]
    source.write_text(
        "run,task_id,reward\n"
        + "".join(f"Skydive-Neo-Internal-64-100,osworld_os_{row['id']},1.0\n" for row in ids)
    )
    with pytest.raises(ValueError, match="Mismatched subset in Skydive-Neo-Internal"):
        split_evidence(source, rows)


def test_full_pinned_coverage_when_cached():
    cache = ROOT / "coverage"
    required = ("cache.json", "frames.dir", "recordings.json", "annotations.json")
    sources = ("matched361.json", "logs/scores.csv", "verified.tar.gz")
    if not all((cache / f).is_file() for f in required) or not all(
        (ROOT / f).is_file() or (cache / f).is_file() for f in sources
    ):
        pytest.skip("Run python -m evals.osworld.coverage to cache metadata")
    report = coverage(ROOT)
    assert report["kind"] == "historical_input_coverage_only"
    assert len({r["id"] for r in report["tasks"]}) == report["historical_tasks"] == 361
    assert report["active_tasks"] == 360
    assert report["catalog"]["distinct_paths"] == 583
    assert report["step_zero"]["members"] == 361
    assert report["step_zero"]["compressed_bytes"] == 194_828_748
    assert report["explorer"]["recordings_with_actions"] == 50
    assert report["explorer"]["exact_instructions"] == 36
    assert report["split"]["matched_ids"] == 64
    assert report["split"]["clean40_membership"] == "unavailable"
    assert report["split"]["subsets_consistent_with_internal_pass_at_1_alone"] == 11_043_804_400_629_000
    assert sum(report["first_unmet_requirement_or_reviewed"].values()) == 361
    assert report["reviewed_office"] == 54 and report["reviewed_in_matched64"] == 8
    assert report["office_files_verified_against_upstream"] == (
        108 if (ROOT / "bundle/manifest.json").exists() else 0
    )
    assert all("instruction" not in row and "reward" not in row for row in report["tasks"])
