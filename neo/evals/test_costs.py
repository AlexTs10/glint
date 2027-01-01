import json
from decimal import Decimal

import pytest

from evals.costs import reconcile


def test_reconcile_exact_cost_without_leaking_account_or_other_activity():
    run = {"app_id": "app-user-name", "suites": ["duplex"], "gpu_count": 2, "quantization": "hybrid"}
    item = {
        "description": "glint-neo-evaluation",
        "object_id": run["app_id"],
        "interval_start": "2027-01-01T02:00:00",
        "environment": "main",
        "resource": "H100",
        "cost": "0.12345678",
    }
    charges = [
        item,
        {**item, "interval_start": "2027-01-01T01:00:00", "cost": "1.01"},
        {**item, "resource": "CPU", "cost": "0.01"},
        {**item, "object_id": "build-user-name", "description": "glint-neo-eval-image", "cost": "0.005"},
        {**item, "object_id": "preflight-user-name", "cost": "0.004"},
        {**item, "description": "personal"},
        {**item, "environment": "test"},
    ]
    report = reconcile(charges, [run])
    assert report["last_hour_end_utc"] == "2027-01-01T03:00:00"
    assert Decimal(report["total_usd"]) == Decimal("1.15245678")
    assert report["jobs"][0]["usd"] == "1.14345678"
    assert "user-name" not in json.dumps(report)
    with pytest.raises(ValueError, match="Repeated resource"):
        reconcile([item, item], [run])
    with pytest.raises(ValueError, match="Repeated run"):
        reconcile([item], [run, run])
    with pytest.raises(ValueError, match="Invalid resource"):
        reconcile([{**item, "cost": "NaN"}], [run])
    with pytest.raises(ValueError, match="No matching"):
        reconcile([], [])
