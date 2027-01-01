from pathlib import Path

import pytest

from neo_drive.heads import Heads, deployment

CHECKPOINTS = Path(__file__).resolve().parents[1] / "checkpoints"
JOINT = CHECKPOINTS / "joint.npz"


def test_original_speech_can_be_selected_without_losing_the_keyboard_update():
    assert deployment({}, JOINT) == (JOINT, Heads("glint", "glint"))
    assert deployment({"NEO_SPEECH_HEAD": "stock"}, JOINT) == (JOINT, Heads("stock", "glint"))
    for speech in ["stock", "glint", "combined"]:
        for keyboard in ["stock", "glint"]:
            config = Heads(speech, keyboard)
            assert deployment(config.environment(), JOINT) == (JOINT, config)
            packaged = Path("/opt/drive-head.npz")
            worker = {"NEO_DRIVE_CHECKPOINT": str(packaged), **config.environment()}
            assert deployment(worker, JOINT) == (packaged, config)
    with pytest.raises(ValueError):
        deployment({"NEO_SPEECH_HEAD": "typo"}, JOINT)


def test_legacy_selection_is_unambiguous():
    legacy = {"NEO_DUPLEX_HEAD": "stock"}
    assert deployment(legacy, JOINT)[1] == Heads("stock", "stock")
    assert deployment({"NEO_DUPLEX_HEAD": str(JOINT)}, JOINT)[1] == Heads("glint", "glint")
    speech = CHECKPOINTS / "duplex.npz"
    assert deployment({"NEO_DUPLEX_HEAD": str(speech)}, JOINT) == (speech, Heads("glint", "stock"))
    with pytest.raises(ValueError):
        deployment({**legacy, "NEO_KEYBOARD_HEAD": "glint"}, JOINT)


def test_paired_study_always_captures_both_detectors(monkeypatch):
    from evals import cloud

    monkeypatch.setattr(cloud.server, "heads", Heads("stock", "stock"))
    assert cloud.active_heads(["voice"]) == Heads("stock", "stock")
    assert cloud.active_heads(["paired"]) == Heads("glint", "glint")
