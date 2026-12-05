"""Small helpers shared by the test modules (fixtures live in conftest.py)."""

from __future__ import annotations

import json
from pathlib import Path

SAMPLES = Path(__file__).resolve().parent / "samples"


def load_sample(relative: str) -> dict:
    """Read one sample payload by its path relative to tests/samples."""
    with (SAMPLES / relative).open("r", encoding="utf-8") as handle:
        return json.load(handle)


def load_manifest() -> dict:
    with (SAMPLES / "manifest.json").open("r", encoding="utf-8") as handle:
        return json.load(handle)

