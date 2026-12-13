"""Build agri_panel.csv: one row per region per dekad (10-day period).

Sources (see docs/, "Sources"):
  - MODIS MOD13Q1 NDVI (16-day composites), via Google Earth Engine
  - ERA5-Land daily rainfall and 2 m temperature, via Google Earth Engine
  - FAO ASIS ASI and VHI, from table downloads placed in data/raw/fao_asis/

Usage:
  python extract.py                    # pull from Earth Engine, then build the panel
  python extract.py --from-cache       # rebuild the panel from data/raw/ee_*.csv only
  python extract.py --campaigns 5      # fallback: 5 seasons instead of 10

Earth Engine needs `earthengine authenticate` once and a Cloud project,
given with --ee-project or the EE_PROJECT environment variable.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import unicodedata
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from common import (
    DATA_DIR,
    PANEL_COLUMNS,
    PANEL_PATH,
    RAW_DIR,
    campaign_bounds,
    dekad_starts,
    load_regions,
)

NDVI_CACHE = RAW_DIR / "ee_ndvi.csv"
ERA5_CACHE = RAW_DIR / "ee_era5.csv"
FAO_DIR = RAW_DIR / "fao_asis"
FAO_REGION_MAP = FAO_DIR / "region_map.csv"

# Region boundaries. The catalog sets in Earth Engine (FAO GAUL, geoBoundaries)
# do not hold the 12 regions: they split the two southern regions off as
# "Western Sahara". The default is therefore data/regions.geojson, built by
# scripts/make_regions_geojson.py from OpenStreetMap-derived data.
# To use an Earth Engine asset instead, set EE_REGIONS_ASSET, the property
# holding the region name (EE_REGIONS_NAME_PROP) and optionally a filter
# EE_REGIONS_FILTER=property=value (e.g. shapeGroup=MAR).
DEFAULT_REGIONS_GEOJSON = DATA_DIR / "regions.geojson"
GEOJSON_NAME_PROP = "code"

# A dekad is "cloudy" when more than this share of the region's MODIS pixels
# are flagged cloudy (SummaryQA == 3).
CLOUDY_SHARE = 0.5

# Other spellings of region names found in boundary files and FAO tables.
# Keys are normalised with norm(); add to this when a source does not match.
ALIASES = {
    "tangertetouanalhoceima": "TTA",
    "tangiertetouanalhoceima": "TTA",
    "oriental": "ORI",
    "loriental": "ORI",
    "lorientale": "ORI",
    "fesmeknes": "FME",
    "fezmeknes": "FME",
    "rabatsalekenitra": "RSK",
    "benimellalkhenifra": "BMK",
    "casablancasettat": "CAS",
    "grandcasablancasettat": "CAS",
    "marrakechsafi": "MSA",
    "marrakeshsafi": "MSA",
    "draatafilalet": "DRA",
    "soussmassa": "SOU",
    "guelmimouednoun": "GON",
    "laayounesakiaelhamra": "LSH",
    "laayounesaguiaelhamra": "LSH",
    "dakhlaouededdahab": "DOD",
    "dakhlaoueddahab": "DOD",
}


def norm(name: str) -> str:
    """Lower-case ASCII letters only: 'Drâa-Tafilalet' -> 'draatafilalet'."""
    ascii_name = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z]", "", ascii_name.lower())


def build_name_index(regions: list[dict], extra: dict[str, str] | None = None) -> dict[str, str]:
    index = dict(ALIASES)
    for r in regions:
        index[norm(r["name"])] = r["code"]
        index[norm(r["code"])] = r["code"]
    for name, code in (extra or {}).items():
        index[norm(name)] = code
    return index


# --------------------------------------------------------------------------
# Earth Engine
# --------------------------------------------------------------------------

def ee_regions(ee, regions: list[dict], geojson: Path | None):
    """FeatureCollection of the 12 regions, each with a `region_code` property.

    Source, in order: --regions-geojson, then EE_REGIONS_ASSET, then
    data/regions.geojson.
    """
    asset = os.environ.get("EE_REGIONS_ASSET")
    if geojson or not asset:
        import json

        path = geojson or DEFAULT_REGIONS_GEOJSON
        if not path.exists():
            sys.exit(f"{path} not found: build it with scripts/make_regions_geojson.py (see README).")
        with path.open(encoding="utf-8") as f:
            fc = ee.FeatureCollection(json.load(f))
        name_prop = os.environ.get("EE_REGIONS_NAME_PROP", GEOJSON_NAME_PROP)
        print(f"  regions from {path.name}")
    else:
        fc = ee.FeatureCollection(asset)
        if os.environ.get("EE_REGIONS_FILTER"):
            prop, value = os.environ["EE_REGIONS_FILTER"].split("=", 1)
            fc = fc.filter(ee.Filter.eq(prop, value))
        name_prop = os.environ.get("EE_REGIONS_NAME_PROP", "shapeName")
        print(f"  regions from Earth Engine asset {asset}")

    names = fc.aggregate_array(name_prop).getInfo()
    index = build_name_index(regions)
    mapping = {n: index.get(norm(n)) for n in names}
    unmatched = sorted(n for n, c in mapping.items() if c is None)
    found = {c for c in mapping.values() if c}
    missing = sorted({r["code"] for r in regions} - found)
    if unmatched or missing:
        sys.exit(
            "Region boundaries do not match the 12 regions.\n"
            f"  names in the boundary file: {names}\n"
            f"  unmatched names: {unmatched}\n  regions not found: {missing}\n"
            "Add aliases to ALIASES in extract.py, or use another boundary source "
            "(EE_REGIONS_ASSET / --regions-geojson)."
        )

    keys = ee.List(list(mapping.keys()))
    codes = ee.List(list(mapping.values()))
    lookup = ee.Dictionary.fromLists(keys, codes)
    return fc.map(
        lambda f: ee.Feature(f.geometry(), {"region_code": lookup.get(f.get(name_prop))})
    )


def ee_to_frame(ee, fc, attempts: int = 6) -> pd.DataFrame:
    """Fetch a FeatureCollection as a DataFrame, retrying when Earth Engine
    answers 429 (too many requests or concurrent aggregations)."""
    import time

    for attempt in range(attempts):
        try:
            df = ee.data.computeFeatures({"expression": fc, "fileFormat": "PANDAS_DATAFRAME"})
            return df.drop(columns=[c for c in ("geo",) if c in df.columns])
        except ee.EEException as e:
            if "Too many" not in str(e) or attempt == attempts - 1:
                raise
            wait = 10 * 2 ** attempt
            print(f"    Earth Engine busy ({e}); retrying in {wait} s")
            time.sleep(wait)
    raise AssertionError("unreachable")


def _stacked_means(ee, fc, img, scale: int) -> pd.DataFrame:
    """Mean of every band of `img` over each region, in one aggregation.

    Stacking all dates as bands of one image, rather than one reduceRegions per
    date, keeps Earth Engine within its limit on concurrent aggregations.
    """
    stats = img.reduceRegions(collection=fc, reducer=ee.Reducer.mean(), scale=scale, tileScale=4)
    bands = img.bandNames()
    stats = stats.map(lambda f: f.select(bands.add("region_code"), None, False))
    return ee_to_frame(ee, stats)


def _unstack(wide: pd.DataFrame, fields: dict[str, str], key: str) -> pd.DataFrame:
    """Columns like 'p_20151001' -> rows (region_code, key=2015-10-01, field)."""
    long = wide.melt(id_vars="region_code", var_name="band", value_name="value")
    parts = long["band"].str.extract(r"^(?P<prefix>[a-z]+)_(?P<day>\d{8})$")
    long = long.join(parts).dropna(subset=["prefix"])
    long["field"] = long["prefix"].map(fields)
    long[key] = pd.to_datetime(long["day"], format="%Y%m%d").dt.strftime("%Y-%m-%d")
    out = long.pivot_table(index=["region_code", key], columns="field", values="value", aggfunc="mean")
    out = out.reset_index().rename_axis(columns=None)
    for col in fields.values():  # a field with no value at all still gets a column
        if col not in out.columns:
            out[col] = float("nan")
    return out[["region_code", key, *fields.values()]]


def extract_ndvi(ee, fc, start: date, end: date) -> pd.DataFrame:
    """Region mean NDVI and cloudy-pixel share for each MOD13Q1 composite."""
    modis = ee.ImageCollection("MODIS/061/MOD13Q1")
    frames = []
    for y0, y1 in _yearly_chunks(start, end):
        print(f"  MODIS NDVI {y0} -> {y1}")
        # The composite that starts just before 1 October still covers its
        # first days: reach back 16 days on the first chunk only.
        lo = y0 - timedelta(days=16) if y0 == start else y0
        col = modis.filterDate(str(lo), str(y1))
        days = col.aggregate_array("system:time_start").getInfo()
        bands = []
        for ms in days:
            img = col.filter(ee.Filter.eq("system:time_start", ms)).first()
            tag = pd.Timestamp(ms, unit="ms").strftime("%Y%m%d")
            bands.append(img.select("NDVI").multiply(0.0001).rename(f"ndvi_{tag}"))
            bands.append(img.select("SummaryQA").eq(3).rename(f"cloudy_{tag}"))
        wide = _stacked_means(ee, fc, ee.Image.cat(bands), scale=1000)
        frames.append(_unstack(wide, {"ndvi": "ndvi", "cloudy": "cloudy_share"}, key="date"))
    return pd.concat(frames, ignore_index=True)


def extract_era5(ee, fc, start: date, end: date) -> pd.DataFrame:
    """Region mean rainfall (sum, mm) and 2 m temperature (mean, °C) per dekad."""
    daily = ee.ImageCollection("ECMWF/ERA5_LAND/DAILY_AGGR")
    frames = []
    for y0, y1 in _yearly_chunks(start, end):
        print(f"  ERA5-Land {y0} -> {y1}")
        starts = dekad_starts(y0, y1)
        bands = []
        for d0, d1 in zip(starts, starts[1:] + [y1]):
            window = daily.filterDate(str(d0), str(d1))
            tag = d0.strftime("%Y%m%d")
            bands.append(window.select("total_precipitation_sum").sum().multiply(1000).rename(f"p_{tag}"))
            bands.append(window.select("temperature_2m").mean().subtract(273.15).rename(f"t_{tag}"))
        wide = _stacked_means(ee, fc, ee.Image.cat(bands), scale=11132)
        frames.append(_unstack(wide, {"p": "precip_mm", "t": "temp_c"}, key="dekad_start"))
    return pd.concat(frames, ignore_index=True)


def _yearly_chunks(start: date, end: date):
    """[start, end) cut into campaign-long pieces, to keep each request small."""
    cur = start
    while cur < end:
        nxt = min(date(cur.year + 1, cur.month, cur.day), end)
        yield cur, nxt
        cur = nxt


# --------------------------------------------------------------------------
# FAO ASIS
# --------------------------------------------------------------------------

def read_fao(regions: list[dict]) -> pd.DataFrame:
    """ASI and VHI from every CSV in data/raw/fao_asis/ (except region_map.csv).

    Expected columns: region (name or code), date (any day in the dekad), and
    asi and/or vhi. Several rows for one region and dekad (for example several
    FAO units inside one region) are averaged.
    """
    extra = {}
    if FAO_REGION_MAP.exists():
        m = pd.read_csv(FAO_REGION_MAP)
        extra = dict(zip(m["fao_name"], m["region_code"]))
    index = build_name_index(regions, extra)

    files = sorted(p for p in FAO_DIR.glob("*.csv") if p.name != FAO_REGION_MAP.name)
    if not files:
        print(f"  WARNING: no FAO ASIS tables in {FAO_DIR}; asi and vhi will be empty.")
        return pd.DataFrame(columns=["region_code", "dekad_start", "asi", "vhi"])

    frames = []
    for path in files:
        df = pd.read_csv(path)
        df.columns = [c.strip().lower() for c in df.columns]
        if "region" not in df.columns or "date" not in df.columns:
            sys.exit(f"{path}: needs columns 'region' and 'date', plus 'asi' and/or 'vhi'.")
        for col in ("asi", "vhi"):
            if col not in df.columns:
                df[col] = float("nan")
        df["region_code"] = df["region"].map(lambda n: index.get(norm(n)))
        unknown = sorted(df.loc[df["region_code"].isna(), "region"].astype(str).unique())
        if unknown:
            sys.exit(f"{path}: unknown regions {unknown}. Map them in {FAO_REGION_MAP.name} "
                     "(columns fao_name,region_code).")
        df["dekad_start"] = pd.to_datetime(df["date"]).map(_dekad_str)
        frames.append(df[["region_code", "dekad_start", "asi", "vhi"]])
    fao = pd.concat(frames, ignore_index=True)
    return fao.groupby(["region_code", "dekad_start"], as_index=False)[["asi", "vhi"]].mean()


def _dekad_str(ts: pd.Timestamp) -> str:
    day = 1 if ts.day <= 10 else 11 if ts.day <= 20 else 21
    return f"{ts.year:04d}-{ts.month:02d}-{day:02d}"


# --------------------------------------------------------------------------
# Panel
# --------------------------------------------------------------------------

def ndvi_to_dekads(ndvi: pd.DataFrame, end: date) -> pd.DataFrame:
    """Spread each 16-day composite over its days, then average per dekad."""
    if ndvi.empty:
        return pd.DataFrame(columns=["region_code", "dekad_start", "ndvi", "cloudy_share"])
    ndvi = ndvi.groupby(["region_code", "date"], as_index=False)[["ndvi", "cloudy_share"]].mean()
    rows = []
    for code, g in ndvi.groupby("region_code"):
        g = g.assign(date=pd.to_datetime(g["date"])).sort_values("date")
        starts = list(g["date"])
        # A composite covers 16 days, or fewer when the next one starts sooner
        # (the last composite of each year).
        stops = starts[1:] + [starts[-1] + timedelta(days=16)]
        for (_, r), stop in zip(g.iterrows(), stops):
            stop = min(stop, r["date"] + timedelta(days=16), pd.Timestamp(end))
            for day in pd.date_range(r["date"], stop - timedelta(days=1)):
                rows.append((code, _dekad_str(day), r["ndvi"], r["cloudy_share"]))
    daily = pd.DataFrame(rows, columns=["region_code", "dekad_start", "ndvi", "cloudy_share"])
    return daily.groupby(["region_code", "dekad_start"], as_index=False)[["ndvi", "cloudy_share"]].mean()


def build_panel(ndvi: pd.DataFrame, era5: pd.DataFrame, fao: pd.DataFrame,
                regions: list[dict], start: date, end: date) -> pd.DataFrame:
    """Merge the sources onto the full region x dekad grid; flag, never drop."""
    # A region drawn as several features gives several rows: average them.
    era5 = era5.groupby(["region_code", "dekad_start"], as_index=False)[["precip_mm", "temp_c"]].mean()
    grid = pd.DataFrame(
        [(r["code"], r["name"], str(d)) for r in regions for d in dekad_starts(start, end)],
        columns=["region_code", "region_name", "dekad_start"],
    )
    panel = (
        grid.merge(ndvi_to_dekads(ndvi, end), how="left", on=["region_code", "dekad_start"])
        .merge(fao, how="left", on=["region_code", "dekad_start"])
        .merge(era5, how="left", on=["region_code", "dekad_start"])
    )
    values = ["ndvi", "asi", "vhi", "precip_mm", "temp_c"]
    panel["quality_flag"] = "ok"
    panel.loc[panel["cloudy_share"] > CLOUDY_SHARE, "quality_flag"] = "cloudy"
    panel.loc[panel[values].isna().any(axis=1), "quality_flag"] = "gap"

    panel["ndvi"] = panel["ndvi"].round(4)
    panel["asi"] = panel["asi"].round(1)
    panel["vhi"] = panel["vhi"].round(1)
    panel["precip_mm"] = panel["precip_mm"].round(1)
    panel["temp_c"] = panel["temp_c"].round(1)
    return panel[PANEL_COLUMNS].sort_values(["region_code", "dekad_start"]).reset_index(drop=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--campaigns", type=int, default=10, help="number of seasons from 2015-2016 (default 10)")
    parser.add_argument("--from-cache", action="store_true", help="skip Earth Engine; reuse data/raw/ee_*.csv")
    parser.add_argument("--ee-project", default=os.environ.get("EE_PROJECT"), help="Google Cloud project for Earth Engine")
    parser.add_argument("--regions-geojson", type=Path, help="GeoJSON of the 12 regions (default: data/regions.geojson)")
    parser.add_argument("--out", type=Path, default=PANEL_PATH)
    args = parser.parse_args()

    regions = load_regions()
    start, end = campaign_bounds(args.campaigns)
    RAW_DIR.mkdir(parents=True, exist_ok=True)

    if args.from_cache:
        ndvi, era5 = pd.read_csv(NDVI_CACHE), pd.read_csv(ERA5_CACHE)
    else:
        import ee

        if not args.ee_project:
            sys.exit("Give the Earth Engine Cloud project: --ee-project or EE_PROJECT.")
        ee.Initialize(project=args.ee_project)
        fc = ee_regions(ee, regions, args.regions_geojson)
        print("Extracting from Earth Engine...")
        ndvi = extract_ndvi(ee, fc, start, end)
        ndvi.to_csv(NDVI_CACHE, index=False)
        era5 = extract_era5(ee, fc, start, end)
        era5.to_csv(ERA5_CACHE, index=False)

    print("Reading FAO ASIS tables...")
    fao = read_fao(regions)

    panel = build_panel(ndvi, era5, fao, regions, start, end)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    panel.to_csv(args.out, index=False)
    flags = panel["quality_flag"].value_counts().to_dict()
    print(f"Wrote {args.out} : {len(panel)} rows, quality flags {flags}")


if __name__ == "__main__":
    main()
