import pytest

from .capture import ORDER, summarize


def test_preserve_first_measurement_and_enforce_phase_marker():
    rows = []
    for i in range(220):
        method = ORDER[i // 55]
        t = 90 if i % 55 == 0 else 40 if method == "shot" else 14
        rows.append(
            {
                "code": i + 1,
                "block": i // 55,
                "method": method,
                "received_ms": t,
                "ready_ms": t + 6,
                "jpeg_ms": 5,
                "size": 700,
                "stale": 0,
            }
        )
    result = summarize(rows)
    assert result["shot"]["n"] == result["stream"]["n"] == 100
    assert result["blocks"][0]["first"]["received_ms"] == 90
    assert result["shot"]["received_ms"]["p95"] == 40
    assert result["stream"]["under_16_ms"] == 100 and result["merits_full_display_test"]
    with pytest.raises(ValueError, match="Incomplete"):
        summarize(rows[:-1])
    rows[2]["code"] = 2
    with pytest.raises(ValueError, match="marker"):
        summarize(rows)
    rows[2]["code"] = 3
    rows[6]["jpeg_ms"] = 9
    with pytest.raises(ValueError, match="clocks"):
        summarize(rows)
