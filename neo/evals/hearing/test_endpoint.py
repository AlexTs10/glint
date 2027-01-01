import json
import time

from neo_drive.protocol import LABELS, LOOKAHEAD, STRIDE, Signal

from . import endpoint


def test_endpoint_order_and_sample_coverage():
    last = 2 * STRIDE + LOOKAHEAD
    assert endpoint.describe(["hold", "end"], last)["status"] == "complete"
    assert endpoint.describe(["hold", "end"], last + 1)["status"] == "too_early"
    assert endpoint.describe(["end", "background", "hold"], last)["status"] == "missed_end"
    assert endpoint.describe(["end", "background"], last)["status"] == "not_opened"


def test_replay_changes_only_alignment_and_deduplicates(tmp_path, monkeypatch):
    monkeypatch.setattr(endpoint, "MEDIA", tmp_path)
    for name in endpoint.CASES:
        for i in range(len(endpoint.VOICES)):
            (tmp_path / f"{name}-{i}.pcm").write_bytes(b"\x01\x00" * (8000 + i))
    assert len(endpoint.unique_recordings(tmp_path)) == 2

    class Probe:
        def __init__(self, _h):
            self.seen = 0

        def advance(self, block):
            self.seen += 1
            label = "background"
            if self.seen == 3:
                label = "hold"
            if self.seen == 4:
                label = "end"
            return Signal(tuple(float(k == label) for k in LABELS), 0, 0, None)

    monkeypatch.setattr(endpoint, "Hearing", Probe)
    data = endpoint.run(None, tmp_path, time.monotonic() + 10)
    assert data == json.loads((tmp_path / "endpoints.json").read_bytes())
    assert data["summary"]["paired"] == 2
    assert data["summary"]["alignment_sensitive"] == 2
    assert len(data["rows"]) == 8
    partial = endpoint.run(None, tmp_path, time.monotonic() - 3)
    assert partial["status"] == "incomplete" and partial["summary"]["paired"] == 0
