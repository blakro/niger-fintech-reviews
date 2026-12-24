import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "analysis"))


@pytest.fixture(scope="session")
def agg() -> dict:
    return json.loads((ROOT / "analysis/aggregates.json").read_text(encoding="utf-8"))
