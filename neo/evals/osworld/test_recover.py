import json
from uuid import UUID

import pytest

from evals.worker import command

from . import recover


def write(folder, name, data):
    (folder / (name + ".json")).write_text(json.dumps(data))


def fixture(monkeypatch, root):
    monkeypatch.setitem(recover.SIZE, "office", 3)
    monkeypatch.setattr(recover, "BASE", root)
    first, second = root / "a", root / "b"
    first.mkdir()
    second.mkdir()
    ids = [str(UUID(int=n)) for n in (1, 2, 3)]
    rows = [{"domain": "libreoffice_calc", "id": uid, "reward": 0} for uid in ids]
    ctrl = {"subset": "original", "rows": rows, "missing_or_failed": 0, "nonzero_rewards": 0}
    write(root, "office-controls", ctrl)
    meta = {k: "same" for k in recover.IDENTITY} | {"suites": ["office"], "exact_h100": True}
    result = {
        "historical_manifest": recover.HISTORICAL,
        "scorers": recover.VERIFIED,
        "asset_revision": recover.FILES,
        "step_limit": 100,
        "time_limit_s": 95,
        "eligible": 3,
        "benchmark": "osworld_verified_offline_office_synthetic_speech",
    }
    for i, folder in enumerate((first, second)):
        attempted = rows[:1] if not i else [dict(rows[1], reward=1), rows[2]]
        write(folder, "worker", {"hardware": ["H100", "H100"]})
        write(folder, "run", meta if not i else dict(meta, remaining_ids=ids[1:]))
        write(
            folder,
            "office",
            dict(result, results=attempted, completed_attempts=len(attempted), selected=3 - i),
        )
    return first, second, ids


def test_resume_preserves_zero_and_refuses_duplicate_retries(monkeypatch, tmp_path):
    a, b, ids = fixture(monkeypatch, tmp_path)
    todo = recover.todo(a, recover.read(b, "run"))
    assert todo == ids[1:]
    assert command("office", cases=todo)[-4:] == ["--id", ids[1], "--id", ids[2]]
    with pytest.raises(ValueError, match="desktop"):
        command("arena", cases=todo)
    target = tmp_path / "joined.json"
    recover.join(a, b, target, "office")
    data = recover.read(tmp_path, "joined")
    assert [r["reward"] for r in data["results"]] == [0, 1, 0]
    with pytest.raises(FileExistsError):
        recover.join(a, b, target, "office")
    wrong = recover.read(b, "office")
    wrong["results"][0]["id"] = ids[0]
    write(b, "office", wrong)
    with pytest.raises(ValueError, match="duplicated"):
        recover.join(a, b, tmp_path / "bad.json", "office")


def test_resume_rejects_changed_model_and_mismatched_budget(monkeypatch, tmp_path):
    a, b, ids = fixture(monkeypatch, tmp_path)
    meta = recover.read(b, "run")
    with pytest.raises(ValueError, match="identity"):
        recover.todo(a, dict(meta, quantization="other"))
    for changed in ({"speech_head": "stock"}, {"keyboard_head": "stock"}, {"drive_sha256": "new"}):
        with pytest.raises(ValueError, match="identity"):
            recover.todo(a, {**meta, **changed})
    with pytest.raises(ValueError, match="H100"):
        recover.todo(a, dict(meta, exact_h100=False))
    raw = recover.read(a, "office")
    write(a, "office", dict(raw, time_limit_s=60))
    with pytest.raises(ValueError, match="limits"):
        recover.todo(a, meta)
    raw["results"][0]["id"] = ids[1]
    write(a, "office", raw)
    with pytest.raises(ValueError, match="initial segment"):
        recover.todo(a, meta)
