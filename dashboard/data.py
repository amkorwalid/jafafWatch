"""Data for the dashboard: load the panel (CSV or live databases) and derive the
season summaries and the early drought warning.

The warning uses the same rule as warning.py (H5 + H7 + C5): a dekad is
stressed when ASI > 50, looked for from January to March. It is computed here
in pandas so the dashboard never writes to the databases (warning.py runs the
C9 UPDATE; the dashboard only reads).
"""

from __future__ import annotations

import json
from datetime import date

import pandas as pd

from common import (
    ASI_STRESS_THRESHOLD,
    DATA_DIR,
    PANEL_COLUMNS,
    PANEL_PATH,
    campaign_of,
    couchbase_settings,
    hbase_settings,
    load_regions,
    read_panel,
)

REGIONS_GEOJSON = DATA_DIR / "regions.geojson"
SEASON_MONTHS = [10, 11, 12, 1, 2, 3, 4, 5, 6]
RAIN_MONTHS = [10, 11, 12, 1, 2, 3]
WARNING_MONTHS = [1, 2, 3]

# Window over which a season's peak ASI (asi_max) is taken for the drought flag.
FLAG_WINDOWS = {  # the first entry is the default, and matches load.py
    "January–June (adopted)": [1, 2, 3, 4, 5, 6],
    "October–June (original specification)": SEASON_MONTHS,
}


def regions_frame() -> pd.DataFrame:
    return pd.DataFrame(load_regions())


def regions_geojson() -> dict:
    with REGIONS_GEOJSON.open(encoding="utf-8") as f:
        return json.load(f)


def enrich(panel: pd.DataFrame) -> pd.DataFrame:
    """Add date, month and campaign columns."""
    df = panel.copy()
    df["date"] = pd.to_datetime(df["dekad_start"])
    df["month"] = df["date"].dt.month
    df["campaign"] = df["date"].map(campaign_of)
    return df


# --------------------------------------------------------------------------
# Sources
# --------------------------------------------------------------------------

def panel_from_csv(path=PANEL_PATH) -> pd.DataFrame:
    return enrich(read_panel(path))


def panel_from_hbase() -> pd.DataFrame:
    """Rebuild the panel by scanning the HBase table (read-only)."""
    import happybase

    s = hbase_settings()
    names = {r["code"]: r["name"] for r in load_regions()}
    conn = happybase.Connection(s["host"], port=s["port"], timeout=10000)
    rows = []
    try:
        for key, data in conn.table(s["table"]).scan(batch_size=1000):
            code, dekad = key.decode().split("#", 1)
            if code not in names:  # skips the TST rows of the CRUD tests
                continue

            def num(col):
                v = data.get(col)
                return float(v) if v is not None else float("nan")

            flag = data.get(b"meta:quality_flag")
            rows.append((code, names[code], dekad, num(b"veg:ndvi"), num(b"veg:asi"), num(b"veg:vhi"),
                         num(b"climate:precip_mm"), num(b"climate:temp_c"),
                         flag.decode() if flag else None))
    finally:
        conn.close()
    if not rows:
        raise RuntimeError(f"HBase table {s['table']} has no region rows: load the panel first.")
    return enrich(pd.DataFrame(rows, columns=PANEL_COLUMNS))


def couchbase_documents() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Region profiles and season documents from Couchbase (SELECT only)."""
    from datetime import timedelta

    from couchbase.auth import PasswordAuthenticator
    from couchbase.cluster import Cluster
    from couchbase.n1ql import QueryScanConsistency
    from couchbase.options import ClusterOptions, QueryOptions

    s = couchbase_settings()
    ks = f"`{s['bucket']}`.`{s['scope']}`"
    cluster = Cluster(s["connstr"], ClusterOptions(PasswordAuthenticator(s["username"], s["password"])))
    try:
        cluster.wait_until_ready(timedelta(seconds=10))
        opts = QueryOptions(scan_consistency=QueryScanConsistency.REQUEST_PLUS)
        regions = list(cluster.query(f"SELECT r.* FROM {ks}.regions AS r WHERE r.code != 'TST'", opts).rows())
        seasons = list(cluster.query(f"SELECT s.* FROM {ks}.seasons AS s WHERE s.region != 'TST'", opts).rows())
    finally:
        cluster.close()
    return pd.DataFrame(regions), pd.DataFrame(seasons)


# --------------------------------------------------------------------------
# Derived tables
# --------------------------------------------------------------------------

def campaigns(panel: pd.DataFrame) -> list[str]:
    return sorted(panel["campaign"].unique())


def season_summary(panel: pd.DataFrame, flag_window: str) -> pd.DataFrame:
    """One row per region and campaign, as in the Couchbase season documents,
    plus January–March warning figures."""
    season = panel[panel["month"].isin(SEASON_MONTHS)]
    keys = ["region_code", "campaign"]
    out = season.groupby(keys).agg(region_name=("region_name", "first")).reset_index()

    rain = panel[panel["month"].isin(RAIN_MONTHS)].groupby(keys)["precip_mm"].sum(min_count=1)
    out = out.merge(rain.rename("rain_oct_mar_mm").reset_index(), on=keys, how="left")

    ndvi = season.dropna(subset=["ndvi"])
    peak = ndvi.loc[ndvi.groupby(keys)["ndvi"].idxmax(), keys + ["ndvi", "dekad_start"]]
    out = out.merge(peak.rename(columns={"ndvi": "ndvi_peak", "dekad_start": "ndvi_peak_dekad"}), on=keys, how="left")

    window = panel[panel["month"].isin(FLAG_WINDOWS[flag_window])]
    amax = window.groupby(keys)["asi"].max().rename("asi_max").reset_index()
    out = out.merge(amax, on=keys, how="left")
    out["drought_flag"] = out["asi_max"] > ASI_STRESS_THRESHOLD

    jm = panel[panel["month"].isin(WARNING_MONTHS)]
    jm_stats = jm.groupby(keys).agg(
        asi_jan_mar=("asi", "mean"),
        stressed_dekads=("asi", lambda x: int((x > ASI_STRESS_THRESHOLD).sum())),
        asi_jan_mar_available=("asi", lambda x: int(x.notna().sum())),
    ).reset_index()
    out = out.merge(jm_stats, on=keys, how="left")
    out.loc[out["asi_jan_mar_available"] == 0, ["asi_jan_mar", "stressed_dekads"]] = float("nan")
    return out


def early_warning(panel: pd.DataFrame, summary: pd.DataFrame, harvest_mmdd: str) -> pd.DataFrame:
    """Stressed regions per season, January to March, driest first (warning.py's output)."""
    jm = panel[panel["month"].isin(WARNING_MONTHS) & (panel["asi"] > ASI_STRESS_THRESHOLD)]
    if jm.empty:
        return pd.DataFrame(columns=["campaign", "region_code", "region_name", "first_stress", "stressed_dekads",
                                     "weeks_before_harvest", "rain_oct_mar_mm", "asi_max", "drought_flag"])
    w = (jm.groupby(["campaign", "region_code"])
         .agg(first_stress=("dekad_start", "min"), stressed_dekads=("dekad_start", "count"))
         .reset_index())
    month, day = (int(x) for x in harvest_mmdd.split("-"))

    def weeks(first: str) -> int:
        d = date.fromisoformat(first)
        return (date(d.year, month, day) - d).days // 7

    w["weeks_before_harvest"] = w["first_stress"].map(weeks)
    w = w.merge(summary[["campaign", "region_code", "region_name", "rain_oct_mar_mm", "asi_max", "drought_flag"]],
                on=["campaign", "region_code"], how="left")
    return w.sort_values(["campaign", "rain_oct_mar_mm"])[
        ["campaign", "region_code", "region_name", "first_stress", "stressed_dekads",
         "weeks_before_harvest", "rain_oct_mar_mm", "asi_max", "drought_flag"]]


def national_by_season(summary: pd.DataFrame) -> pd.DataFrame:
    """Per campaign: regions stressed Jan–Mar, stressed dekads, mean ASI, flagged seasons."""
    g = summary.groupby("campaign")
    return pd.DataFrame({
        "regions_stressed": g.apply(lambda x: int((x["stressed_dekads"] > 0).sum()), include_groups=False),
        "stressed_dekads": g["stressed_dekads"].sum(min_count=1),
        "mean_asi_jan_mar": g["asi_jan_mar"].mean(),
        "regions_flagged": g["drought_flag"].sum(),
        "mean_rain_oct_mar_mm": g["rain_oct_mar_mm"].mean(),
    }).reset_index()
