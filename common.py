"""Shared constants and helpers for the Morocco Drought & Harvest Monitor MVP."""

from __future__ import annotations

import json
import os
from datetime import date
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
OUTPUT_DIR = ROOT / "outputs"
PANEL_PATH = DATA_DIR / "agri_panel.csv"
SAMPLE_PANEL_PATH = DATA_DIR / "agri_panel_sample.csv"
REGIONS_PATH = DATA_DIR / "regions.json"

# The 9 panel fields, in order (see the MVP specification, "Panel fields").
PANEL_COLUMNS = [
    "region_code",
    "region_name",
    "dekad_start",
    "ndvi",
    "asi",
    "vhi",
    "precip_mm",
    "temp_c",
    "quality_flag",
]

# A region is "stressed" when more than half its cropland is under stress.
ASI_STRESS_THRESHOLD = 50

# 10 campaigns, 2015-2016 to 2024-2025. A campaign runs from 1 October to
# 30 September, i.e. 36 dekads; season summaries only use October to June.
FIRST_CAMPAIGN_START_YEAR = 2015
N_CAMPAIGNS = 10


def load_regions() -> list[dict]:
    """The 12 region profiles (Couchbase `regions` documents)."""
    with REGIONS_PATH.open(encoding="utf-8") as f:
        return json.load(f)


def region_names() -> dict[str, str]:
    return {r["code"]: r["name"] for r in load_regions()}


def campaign_bounds(n_campaigns: int = N_CAMPAIGNS) -> tuple[date, date]:
    """First day and the day after the last day covered by the panel."""
    start = date(FIRST_CAMPAIGN_START_YEAR, 10, 1)
    end = date(FIRST_CAMPAIGN_START_YEAR + n_campaigns, 10, 1)
    return start, end


def dekad_start(d: date | pd.Timestamp) -> date:
    """Start of the dekad containing `d`: the 1st, 11th or 21st of the month."""
    day = 1 if d.day <= 10 else 11 if d.day <= 20 else 21
    return date(d.year, d.month, day)


def dekad_starts(start: date, end: date) -> list[date]:
    """All dekad start dates in [start, end)."""
    out = []
    y, m = start.year, start.month
    while date(y, m, 1) < end:
        for day in (1, 11, 21):
            d = date(y, m, day)
            if start <= d < end:
                out.append(d)
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def campaign_of(d: date | pd.Timestamp) -> str:
    """'2024-2025' for any date from 2024-10-01 to 2025-09-30."""
    first = d.year if d.month >= 10 else d.year - 1
    return f"{first}-{first + 1}"


def hbase_row_key(region_code: str, dekad: str) -> str:
    """Row key, e.g. SOU#2025-02-11: a region's history is contiguous and sorted."""
    return f"{region_code}#{dekad}"


def asi_cell(asi: float) -> str:
    """ASI as fixed-width text with one decimal: 58 -> '058.0', 50.5 -> '050.5'.

    HBase compares raw bytes, so every value must have the same width for
    'ASI > 50' (filter 'binary:050.0') to compare like numbers. The decimal is
    kept: rounding to whole numbers would turn 50.5 into '050', which is not
    above 50 (Python rounds halves to even).
    """
    value = round(float(asi), 1)
    if not 0 <= value <= 100:
        raise ValueError(f"ASI out of range 0-100: {asi}")
    return f"{value:05.1f}"


def hbase_settings() -> dict:
    return {
        "host": os.environ.get("HBASE_HOST", "localhost"),
        "port": int(os.environ.get("HBASE_THRIFT_PORT", "9090")),
        "table": os.environ.get("HBASE_TABLE", "agri_indicators"),
    }


def couchbase_settings() -> dict:
    return {
        "connstr": os.environ.get("CB_CONNSTR", "couchbase://localhost"),
        "username": os.environ.get("CB_USERNAME", "Administrator"),
        "password": os.environ.get("CB_PASSWORD", "password"),
        "bucket": os.environ.get("CB_BUCKET", "agri"),
        "scope": os.environ.get("CB_SCOPE", "monitor"),
    }


def read_panel(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path, dtype={"region_code": str, "quality_flag": str})
    missing = [c for c in PANEL_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"{path} is missing panel columns: {missing}")
    return df[PANEL_COLUMNS]
