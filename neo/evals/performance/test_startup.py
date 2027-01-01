from datetime import UTC, datetime, timedelta

import pytest

from .startup import MARKERS, aggregate, stages


def test_measure_only_first_prefill_and_validate_provider_clock():
    worker = {"quantization": "hybrid", "hardware": ["H100", "H100"], "ready_s": 9.2, "cache_s": 0.3}
    origin = datetime(2027, 1, 1, tzinfo=UTC)
    rows = [
        (origin + timedelta(seconds=i)).isoformat(" ") + " " + v for i, v in enumerate(MARKERS.values())
    ]
    rows[-1] += "9.2"
    rows.insert(7, rows[6])
    data = aggregate({"test": stages(rows, worker)})
    assert data["median_interval_s"]["graphs_to_first_prefill"] == 1
    assert data["ready_s"]["median"] == 9.2
    with pytest.raises(ValueError, match="match worker"):
        stages(rows, dict(worker, ready_s=11))
    with pytest.raises(ValueError, match="Incomplete"):
        stages(rows[:-1], worker)
    with pytest.raises(ValueError, match="Multiple"):
        stages(rows + rows, worker)
