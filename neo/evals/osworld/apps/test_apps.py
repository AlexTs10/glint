"""Local scorer, file identity, bundle integrity and worker-boundary checks."""

import json
import shutil
from collections import Counter

import pytest

from .. import extra
from ..prepare import CALC, IMPRESS
from . import BUNDLE, _evidence, _photos, _stage_files, load, reward, stage
from .__main__ import controls
from .prepare import REVIEWED, describe, verify_plan


def test_disjoint_from_document_subsets():
    cases = [prefix for prefixes in REVIEWED.values() for prefix in prefixes]
    assert len(set(cases)) == len(cases) == 12
    assert set(cases).isdisjoint([*CALC, *IMPRESS, *extra.CALC, *extra.IMPRESS, *extra.WRITER])


def test_cannot_stage_on_host_or_in_existing_profile(monkeypatch, tmp_path):
    monkeypatch.setenv("DISPLAY", ":1")
    with pytest.raises(RuntimeError, match="headless"):
        stage(BUNDLE, {}, tmp_path)
    (tmp_path / "existing").touch()
    with pytest.raises(ValueError, match="empty"):
        _stage_files(BUNDLE, {}, tmp_path)


def test_reject_unreviewed_or_networked_setups():
    row = {"id": "test", "domain": "gimp"}
    with pytest.raises(ValueError, match="Unexpected task"):
        describe(row, {})
    row["id"] = "7b7617bd"
    with pytest.raises(ValueError, match="Unexpected task"):
        describe(row, {"id": row["id"], "proxy": True})


def test_rename_checks_identity_and_rejects_replacement(tmp_path):
    row = {"id": "e0df059f", "files": {}}
    original = _stage_files(BUNDLE, row, tmp_path)
    first = tmp_path / "Desktop/todo_list_Jan_1"
    second = tmp_path / "Desktop/todo_list_Jan_2"
    assert not _evidence(row, tmp_path)
    first.rename(second)
    assert _evidence(row, tmp_path) == original
    second.rename(tmp_path / "elsewhere")
    second.mkdir()
    assert _evidence(row, tmp_path) != original
    second.rmdir()
    second.symlink_to(tmp_path / "elsewhere", target_is_directory=True)
    assert not _evidence(row, tmp_path)


@pytest.fixture
def prepared():
    if not (BUNDLE / "manifest.json").is_file():
        pytest.skip("Prepare the optional application bundle for integration checks")
    rows, metrics = load()
    return {row["id"][:8]: row for row in rows}, metrics


def test_all_original_scorers_and_controls(prepared):
    cases, _ = prepared
    assert Counter(row["domain"] for row in cases.values()) == {"gimp": 4, "os": 2, "vlc": 6}
    assert Counter(row["post"] for row in cases.values()) == {"restart": 5, "quit": 4, "none": 3}
    assert sum(len(row["files"]) for row in cases.values()) == 6
    report = controls(BUNDLE)
    assert report["cases"] == report["positive_one"] == report["negative_zero"] == 12


@pytest.mark.parametrize("key", ["metric", "launch", "options", "instruction", "files", "post"])
def test_plan_rejects_changes(key, prepared):
    cases, _ = prepared
    rows = list(cases.values())
    verify_plan(rows)
    rows[0][key] = "changed"
    with pytest.raises(ValueError, match="Unrecognized"):
        verify_plan(rows)


@pytest.mark.parametrize("target", ["source", "speech", "file"])
def test_bundle_rejects_changes(target, tmp_path, prepared):
    bundle = tmp_path / "bundle"
    shutil.copytree(BUNDLE, bundle)
    paths = {
        "source": bundle / "scorers/vlc.py",
        "speech": next(bundle.glob("*/prompt.wav")),
        "file": next(bundle.glob("*/*.xcf")),
    }
    paths[target].write_bytes(b"bad")
    with pytest.raises(ValueError, match="Incorrect"):
        load(bundle)


def test_missing_speech_and_wrong_length_are_invalid(tmp_path, prepared):
    bundle = tmp_path / "bundle"
    shutil.copytree(BUNDLE, bundle)
    manifest = bundle / "manifest.json"
    rows = json.loads(manifest.read_text())
    rows[0]["speech_s"] += 1
    manifest.write_text(json.dumps(rows))
    with pytest.raises(ValueError, match="speech"):
        load(bundle)
    rows[0]["checksums"].pop("prompt.wav")
    manifest.write_text(json.dumps(rows))
    with pytest.raises(ValueError, match="fixture"):
        load(bundle)


def test_copy_rejects_links_changes_and_extras(prepared, tmp_path):
    cases, metrics = prepared
    row = cases["23393935"]
    state = _stage_files(BUNDLE, row, tmp_path)
    sources = _photos(row, tmp_path)
    output = tmp_path / "Desktop/cpjpg"
    for src in sources[1:]:
        shutil.copyfile(src, output / src.name)
    src = sources[0]
    dest = output / src.name
    dest.hardlink_to(src)
    assert reward(metrics, row, tmp_path, state) == 0
    dest.unlink()
    dest.symlink_to(src)
    assert reward(metrics, row, tmp_path, state) == 0
    dest.unlink()
    shutil.copyfile(src, dest)
    assert reward(metrics, row, tmp_path, state) == 1
    (output / "extra").touch()
    assert reward(metrics, row, tmp_path, state) == 0
    (output / "extra").unlink()
    src.write_bytes(b"modified")
    shutil.copyfile(src, dest)
    assert reward(metrics, row, tmp_path, state) == 0


def test_required_session_must_exist_and_left_dock_may_be_removed(prepared, tmp_path):
    cases, metrics = prepared
    row = cases["d52d6308"]
    path = tmp_path / row["profile"]
    path.parent.mkdir(parents=True)
    with pytest.raises(RuntimeError, match="sessionrc"):
        reward(metrics, row, tmp_path, None)
    content = (
        '(single-window-mode yes)\n(hide-docks no)\n(session-info "toplevel" '
        '(factory-entry "gimp-single-image-window") (open-on-exit) (gimp-dock (side right)))\n'
    )
    path.write_text(content)
    assert reward(metrics, row, tmp_path, None) == 1
    path.write_text(content.replace("right", "left"))
    assert reward(metrics, row, tmp_path, None) == 0


def test_vlc_comments_last_assignment_and_symlinked_config(prepared, tmp_path):
    cases, metrics = prepared
    row = cases["9195653c"]
    path = tmp_path / row["profile"]
    path.parent.mkdir(parents=True)
    assert reward(metrics, row, tmp_path, None) == 0
    path.write_text("qt-max-volume=200\n#qt-max-volume=125\n")
    assert reward(metrics, row, tmp_path, None) == 1
    path.write_text("qt-max-volume=200\nqt-max-volume=125\n")
    assert reward(metrics, row, tmp_path, None) == 0
    path.write_text("qt-max-volume=200\n")
    path.parent.rename(tmp_path / "other")
    path.parent.symlink_to(tmp_path / "other", target_is_directory=True)
    assert reward(metrics, row, tmp_path, None) == 0
