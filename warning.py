"""Early drought warning: which regions show crop stress from January to March,
before the harvest? (MVP specification, "Knowledge extraction")

  1. HBase (H5 + H7): per region and season, scan January-March and keep the
     dekads where ASI > 50 (more than half the cropland under stress).
  2. Couchbase (C9): flag every season whose peak ASI went above 50.
  3. Couchbase (C5): join seasons with regions for names and Oct-Mar rainfall,
     driest first.

Usage:
  python warning.py [--harvest 05-15] [--campaign 2024-2025]

Writes outputs/drought_warning.csv and prints one table per season.
The harvest date is an assumption used only to count weeks of warning.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

import pandas as pd

from common import (
    ASI_STRESS_THRESHOLD,
    OUTPUT_DIR,
    asi_cell,
    couchbase_settings,
    hbase_settings,
    load_regions,
)

STRESS_FILTER = (
    f"SingleColumnValueFilter('veg', 'asi', >, 'binary:{asi_cell(ASI_STRESS_THRESHOLD)}', true, true)"
)


def stressed_dekads(campaigns: list[str]) -> pd.DataFrame:
    """HBase: dekads from January to March with ASI above the threshold."""
    import happybase

    s = hbase_settings()
    conn = happybase.Connection(s["host"], port=s["port"])
    table = conn.table(s["table"])
    rows = []
    try:
        for region in load_regions():
            code = region["code"]
            for campaign in campaigns:
                year = int(campaign[-4:])
                start, stop = f"{code}#{year}-01-01", f"{code}#{year}-04-01"
                for key, data in table.scan(row_start=start.encode(), row_stop=stop.encode(),
                                            filter=STRESS_FILTER, columns=[b"veg:asi"]):
                    rows.append((code, campaign, key.decode().split("#", 1)[1], float(data[b"veg:asi"])))
    finally:
        conn.close()
    return pd.DataFrame(rows, columns=["region", "campaign", "dekad_start", "asi"])


def season_context(campaigns: list[str]) -> pd.DataFrame:
    """Couchbase: run C9, then C5 (seasons joined with regions, driest first)."""
    from datetime import timedelta

    from couchbase.auth import PasswordAuthenticator
    from couchbase.cluster import Cluster
    from couchbase.n1ql import QueryScanConsistency
    from couchbase.options import ClusterOptions, QueryOptions

    s = couchbase_settings()
    ks = f"`{s['bucket']}`.`{s['scope']}`"
    cluster = Cluster(s["connstr"], ClusterOptions(PasswordAuthenticator(s["username"], s["password"])))
    cluster.wait_until_ready(timedelta(seconds=15))
    opts = dict(scan_consistency=QueryScanConsistency.REQUEST_PLUS)

    # C9: a season is a drought season when its peak ASI went above the threshold.
    cluster.query(
        f"UPDATE {ks}.seasons SET drought_flag = true WHERE asi_max > $t",
        QueryOptions(named_parameters={"t": ASI_STRESS_THRESHOLD}, **opts),
    ).execute()

    # C5: seasons joined with region profiles, driest first.
    result = cluster.query(
        f"""SELECT s.region, r.name, s.campaign, s.rain_oct_mar_mm, s.asi_max, s.drought_flag
            FROM {ks}.seasons AS s JOIN {ks}.regions AS r ON r.code = s.region
            WHERE s.campaign IN $campaigns
            ORDER BY s.campaign, s.rain_oct_mar_mm""",
        QueryOptions(named_parameters={"campaigns": campaigns}, **opts),
    )
    rows = list(result.rows())
    cluster.close()
    return pd.DataFrame(rows, columns=["region", "name", "campaign", "rain_oct_mar_mm", "asi_max", "drought_flag"])


def build_warning(stress: pd.DataFrame, context: pd.DataFrame, harvest_mmdd: str) -> pd.DataFrame:
    """One row per stressed region and season, driest first within each season."""
    if stress.empty:
        return pd.DataFrame(columns=["campaign", "region", "name", "first_stress", "stressed_dekads",
                                     "weeks_before_harvest", "rain_oct_mar_mm", "asi_max", "drought_flag"])
    summary = (
        stress.groupby(["campaign", "region"])
        .agg(first_stress=("dekad_start", "min"), stressed_dekads=("dekad_start", "count"))
        .reset_index()
    )
    month, day = (int(x) for x in harvest_mmdd.split("-"))

    def weeks_before(row) -> int:
        first = date.fromisoformat(row["first_stress"])
        return (date(first.year, month, day) - first).days // 7

    summary["weeks_before_harvest"] = summary.apply(weeks_before, axis=1)
    out = summary.merge(context, how="left", on=["campaign", "region"])
    out = out.sort_values(["campaign", "rain_oct_mar_mm"], na_position="last")
    return out[["campaign", "region", "name", "first_stress", "stressed_dekads",
                "weeks_before_harvest", "rain_oct_mar_mm", "asi_max", "drought_flag"]]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--harvest", default="05-15", help="assumed harvest start, MM-DD (default 05-15)")
    parser.add_argument("--campaign", action="append",
                        help="season to report, e.g. 2024-2025 (repeatable; default: all 10)")
    parser.add_argument("--out", type=Path, default=OUTPUT_DIR / "drought_warning.csv")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")  # region names have accents

    campaigns = args.campaign or [f"{y}-{y + 1}" for y in range(2015, 2025)]
    stress = stressed_dekads(campaigns)
    context = season_context(campaigns)
    warning = build_warning(stress, context, args.harvest)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    warning.to_csv(args.out, index=False, encoding="utf-8-sig")  # BOM: Excel reads the accents

    with pd.option_context("display.width", 160, "display.max_columns", None):
        for campaign in campaigns:
            part = warning[warning["campaign"] == campaign]
            print(f"\n=== {campaign}: {len(part)} regions stressed in January-March ===")
            if not part.empty:
                print(part.drop(columns="campaign").to_string(index=False))
        flagged = context[context["drought_flag"] == True]  # noqa: E712
        print("\nDrought seasons (C9, peak ASI > 50):")
        if flagged.empty:
            print("  none")
        for campaign, regions in flagged.groupby("campaign")["region"]:
            print(f"  {campaign}: {', '.join(sorted(regions))}")
    print(f"\nWrote {args.out}")


if __name__ == "__main__":
    main()
