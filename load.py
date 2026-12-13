"""Load the panel into HBase (every dekad row) and Couchbase (region profiles
and per-season summaries).

Usage:
  python load.py                                   # data/agri_panel.csv into both
  python load.py --panel data/agri_panel_sample.csv
  python load.py --only-region SOU                 # test the load on one region
  python load.py --skip-hbase | --skip-couchbase

Connection settings come from environment variables (defaults in brackets):
  HBASE_HOST [localhost], HBASE_THRIFT_PORT [9090], HBASE_TABLE [agri_indicators]
  CB_CONNSTR [couchbase://localhost], CB_USERNAME [Administrator],
  CB_PASSWORD [password], CB_BUCKET [agri], CB_SCOPE [monitor]
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import pandas as pd

from common import (
    PANEL_PATH,
    asi_cell,
    campaign_of,
    couchbase_settings,
    hbase_row_key,
    hbase_settings,
    load_regions,
    read_panel,
)

HBASE_BATCH_SIZE = 500

# panel column -> HBase column ("family:qualifier")
HBASE_COLUMNS = {
    "ndvi": "veg:ndvi",
    "vhi": "veg:vhi",
    "asi": "veg:asi",
    "precip_mm": "climate:precip_mm",
    "temp_c": "climate:temp_c",
    "quality_flag": "meta:quality_flag",
}

SEASON_MONTHS = {10, 11, 12, 1, 2, 3, 4, 5, 6}  # October to June
RAIN_MONTHS = {10, 11, 12, 1, 2, 3}  # October to March
# Peak ASI (asi_max, and so the C9 drought flag) is taken from January to June.
# October-December is left out: ASI often exceeds 50 at sowing, before the rains
# settle, which flagged wet seasons as droughts (write-up, section 3.6).
ASI_MAX_MONTHS = {1, 2, 3, 4, 5, 6}


def _missing(v) -> bool:
    return v is None or (isinstance(v, float) and math.isnan(v))


def _clean(v):
    """NaN -> None and numpy scalars -> Python, for JSON."""
    if _missing(v):
        return None
    return v.item() if hasattr(v, "item") else v


# --------------------------------------------------------------------------
# HBase
# --------------------------------------------------------------------------

def hbase_cells(row: pd.Series) -> dict[bytes, bytes]:
    """The cells of one panel row. Missing values get no cell (sparse storage)."""
    cells = {}
    for field, column in HBASE_COLUMNS.items():
        value = row[field]
        if _missing(value):
            continue
        text = asi_cell(value) if field == "asi" else str(value)
        cells[column.encode()] = text.encode()
    return cells


def load_hbase(panel: pd.DataFrame) -> None:
    import happybase

    s = hbase_settings()
    conn = happybase.Connection(s["host"], port=s["port"])
    try:
        if s["table"].encode() not in conn.tables():
            sys.exit(f"HBase table {s['table']} does not exist: run hbase/create_table.hbase first.")
        table = conn.table(s["table"])
        with table.batch(batch_size=HBASE_BATCH_SIZE) as batch:
            for _, row in panel.iterrows():
                key = hbase_row_key(row["region_code"], row["dekad_start"])
                batch.put(key.encode(), hbase_cells(row))
        print(f"HBase: put {len(panel)} rows into {s['table']}")
    finally:
        conn.close()


# --------------------------------------------------------------------------
# Couchbase
# --------------------------------------------------------------------------

def season_documents(panel: pd.DataFrame) -> dict[str, dict]:
    """One document per region and campaign, keyed season::SOU::2024-2025.

    drought_flag starts false: query C9 sets it where asi_max > 50.
    """
    df = panel.copy()
    dates = pd.to_datetime(df["dekad_start"])
    df["month"] = dates.dt.month
    df["campaign"] = dates.map(campaign_of)
    df = df[df["month"].isin(SEASON_MONTHS)]

    docs = {}
    for (code, campaign), g in df.groupby(["region_code", "campaign"]):
        rain = g.loc[g["month"].isin(RAIN_MONTHS), "precip_mm"]
        ndvi = g.dropna(subset=["ndvi"])
        peak = ndvi.loc[ndvi["ndvi"].idxmax()] if not ndvi.empty else None
        docs[f"season::{code}::{campaign}"] = {
            "type": "season",
            "region": code,
            "campaign": campaign,
            "rain_oct_mar_mm": _clean(round(rain.sum(min_count=1), 1)),
            "ndvi_peak": None if peak is None else _clean(peak["ndvi"]),
            "ndvi_peak_dekad": None if peak is None else peak["dekad_start"],
            "asi_max": _clean(g.loc[g["month"].isin(ASI_MAX_MONTHS), "asi"].max()),
            "drought_flag": False,
        }
    return docs


def region_documents(codes: set[str]) -> dict[str, dict]:
    return {f"region::{r['code']}": r for r in load_regions() if r["code"] in codes}


def load_couchbase(regions: dict[str, dict], seasons: dict[str, dict]) -> None:
    from datetime import timedelta

    from couchbase.auth import PasswordAuthenticator
    from couchbase.cluster import Cluster
    from couchbase.options import ClusterOptions

    s = couchbase_settings()
    cluster = Cluster(s["connstr"], ClusterOptions(PasswordAuthenticator(s["username"], s["password"])))
    cluster.wait_until_ready(timedelta(seconds=15))
    scope = cluster.bucket(s["bucket"]).scope(s["scope"])
    for name, docs in (("regions", regions), ("seasons", seasons)):
        coll = scope.collection(name)
        for key, doc in docs.items():
            coll.upsert(key, doc)
        print(f"Couchbase: upserted {len(docs)} documents into {s['bucket']}.{s['scope']}.{name}")
    cluster.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--panel", type=Path, default=PANEL_PATH)
    parser.add_argument("--only-region", help="load a single region code, e.g. SOU")
    parser.add_argument("--skip-hbase", action="store_true")
    parser.add_argument("--skip-couchbase", action="store_true")
    args = parser.parse_args()

    panel = read_panel(args.panel)
    if args.only_region:
        panel = panel[panel["region_code"] == args.only_region]
        if panel.empty:
            sys.exit(f"No rows for region {args.only_region} in {args.panel}")
    print(f"Read {len(panel)} rows from {args.panel}")

    if not args.skip_hbase:
        load_hbase(panel)
    if not args.skip_couchbase:
        load_couchbase(region_documents(set(panel["region_code"])), season_documents(panel))


if __name__ == "__main__":
    main()
