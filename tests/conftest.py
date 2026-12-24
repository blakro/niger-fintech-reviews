import json
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "analysis"))


@pytest.fixture(scope="session")
def agg() -> dict:
    return json.loads((ROOT / "analysis/aggregates.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def clean() -> pd.DataFrame:
    return pd.read_csv(ROOT / "data/reviews_clean.csv", parse_dates=["at"])
