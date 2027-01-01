"""Offline evaluation of Neo Drive on the published Skydive-Arena tasks."""

from pathlib import Path

REVISION = "b7c2c19481b74910b5afabc13981b1d23b92ba17"
ARTIFACTS = Path(__file__).resolve().parents[2] / "artifacts" / "arena"
DEFAULT_ARENA = ARTIFACTS / "skydive-arena"
TASKS = {
    "cups": "A1",
    "penguin": "A2",
    "that": "B1",
    "chorus": "B2",
    "foley": "B3",
    "stop": "C1",
    "studio": "C2",
    "courier": "D1",
    "festival": "D2",
    "duet": "E1",
    "desk": "E2",
    "mask": "E3",
    "robot": "E4",
}
VIEWPORT = {"width": 1280, "height": 800}
