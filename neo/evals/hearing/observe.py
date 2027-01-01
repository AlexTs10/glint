"""Observe the existing binary endpoint signal until the actual first turn closes."""

from neo_drive.protocol import LOOKAHEAD, RATE, STRIDE


class FirstTurn:
    """No effect on the event stream or on model decisions."""

    def __init__(self):
        self.open = self.closed = self.binary = None

    def observe(self, event, now_ms):
        if self.closed is not None:
            return
        if self.open is None:
            if event["label"] in ("hold", "interrupt"):
                self.open = event["index"]
            return
        if self.binary is None and event.get("end", 0) > 0.5:
            self.binary = event["index"], now_ms
        if event["label"] == "end":
            self.closed = event["index"], now_ms

    def report(self, last_ms, *, samples=None):
        clip_ms = 1000 * samples / RATE if samples is not None else last_ms

        def timing(pair):
            if pair is None:
                return None
            index, receipt_ms = pair
            available = (index * STRIDE + LOOKAHEAD) * 1000 / RATE
            return {
                "index": index,
                "sample_delay_ms": round(available - clip_ms, 2),
                "arrival_ms": round(receipt_ms - last_ms, 2),
            }

        return {"opened": self.open, "learned": timing(self.closed), "binary": timing(self.binary)}


def summarize(rows):
    """Compare only observable decisions. A binary decision after a real end is censored."""
    data = [r["first_turn"] for r in rows if r.get("first_turn") is not None]
    if not data:
        return None
    missed = [r for r in data if r["learned"] is None]
    return {
        "observed": len(data),
        "no_opening": sum(r["opened"] is None for r in data),
        "no_four_way_end": len(missed),
        "binary_complete_without_four_way_end": sum(
            r["binary"] is not None and r["binary"]["sample_delay_ms"] >= 0 for r in missed
        ),
        "binary_before_last_sample": sum(
            r["binary"] is not None and r["binary"]["sample_delay_ms"] < 0 for r in data
        ),
        "four_way_before_last_sample": sum(
            r["learned"] is not None and r["learned"]["sample_delay_ms"] < 0 for r in data
        ),
    }
