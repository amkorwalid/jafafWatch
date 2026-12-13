"""Measure the region profile fields from satellite maps and update data/regions.json.

For each of the 12 regions, the script measures:

- irrigated_share: irrigated cropland / all cropland, from USGS GFSAD1000
  (global cropland map, nominal 2010, 1 km; classes 1-2 irrigated, 3-5 rainfed).
  Left null where GFSAD finds less than MIN_CROPLAND_KM2 of cropland: at 1 km
  the map misses small oasis plots, so the share there is not measurable.
- climate_zone: UNEP aridity class of the region's median aridity index
  (rainfall / potential evapotranspiration, 1970-2000), from the Global Aridity
  Index v3 (Zomer, Xu & Trabucco 2022), stored x10,000 in Earth Engine.
- winter cereal area, from ESA WorldCereal 2021 (10 m, sampled on a 300 m grid).
  This is evidence for main_crops, which stays a hand-written field: no map
  covers olives, citrus, dates and the other crops. The cereal area is written
  to data/region_profiles.csv for the report.

Only irrigated_share and climate_zone are changed in data/regions.json; the
measurements go to data/region_profiles.csv.

Usage:
  python scripts/region_profiles.py --ee-project <project>
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from common import DATA_DIR  # noqa: E402

REGIONS_JSON = DATA_DIR / "regions.json"
REGIONS_GEOJSON = DATA_DIR / "regions.geojson"
OUT = DATA_DIR / "region_profiles.csv"

GFSAD = "USGS/GFSAD1000_V1"
ARIDITY = "projects/sat-io/open-datasets/global_ai/global_ai_yearly"
WORLDCEREAL = "ESA/WorldCereal/2021/MODELS/v100"
MIN_CROPLAND_KM2 = 500

# UNEP aridity classes (upper bounds of the aridity index)
ARIDITY_CLASSES = [(0.05, "hyper-arid"), (0.20, "arid"), (0.50, "semi-arid"), (0.65, "dry sub-humid")]


def aridity_class(ai: float) -> str:
    for upper, name in ARIDITY_CLASSES:
        if ai < upper:
            return name
    return "humid"


def measure(ee, geometry) -> dict:
    area = ee.Image.pixelArea().divide(1e6)
    lc = ee.Image(GFSAD).select("landcover")
    gfsad = ee.Image.cat(
        area.rename("area_km2"),
        area.updateMask(lc.gte(1)).rename("cropland_km2"),
        area.updateMask(lc.gte(1).And(lc.lte(2))).rename("irrigated_km2"),
    ).reduceRegion(ee.Reducer.sum(), geometry, scale=1000, maxPixels=1e10, tileScale=4)
    ai = (
        ee.Image(ARIDITY).divide(10000).rename("aridity_index")
        .reduceRegion(ee.Reducer.median(), geometry, scale=1000, maxPixels=1e10, tileScale=4)
    )
    wc = ee.ImageCollection(WORLDCEREAL).filterBounds(geometry)
    cereals = (
        wc.filter(ee.Filter.eq("product", "wintercereals")).mosaic()
        .select("classification").eq(100).unmask(0).rename("cereal_share_of_area")
        .reduceRegion(ee.Reducer.mean(), geometry, scale=300, maxPixels=1e10, tileScale=16)
    )
    return ee.Dictionary(gfsad).combine(ai).combine(cereals).getInfo()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--ee-project", default=os.environ.get("EE_PROJECT"))
    args = parser.parse_args()

    import ee

    ee.Initialize(project=args.ee_project)
    features = json.loads(REGIONS_GEOJSON.read_text(encoding="utf-8"))["features"]

    rows = []
    for f in features:
        code = f["properties"]["code"]
        m = measure(ee, ee.Geometry(f["geometry"]))
        rows.append({"code": code, **m})
        print(f"{code}: measured", flush=True)

    df = pd.DataFrame(rows).set_index("code")
    df["cereal_share_of_area"] = df["cereal_share_of_area"].fillna(0)
    df["winter_cereals_km2"] = df["cereal_share_of_area"] * df["area_km2"]
    df["share_of_national_cereals"] = df["winter_cereals_km2"] / df["winter_cereals_km2"].sum()
    df["irrigated_share"] = (df["irrigated_km2"] / df["cropland_km2"]).where(df["cropland_km2"] >= MIN_CROPLAND_KM2)
    df["climate_zone"] = df["aridity_index"].map(aridity_class)
    out = df[["area_km2", "cropland_km2", "irrigated_km2", "irrigated_share", "aridity_index",
              "climate_zone", "winter_cereals_km2", "share_of_national_cereals"]]
    out.round({"area_km2": 0, "cropland_km2": 0, "irrigated_km2": 0, "irrigated_share": 3,
               "aridity_index": 3, "winter_cereals_km2": 0, "share_of_national_cereals": 3}).to_csv(OUT)
    print(f"Wrote {OUT}")

    regions = json.loads(REGIONS_JSON.read_text(encoding="utf-8"))
    for r in regions:
        share = out.loc[r["code"], "irrigated_share"]
        r["irrigated_share"] = None if pd.isna(share) else round(float(share), 2)
        r["climate_zone"] = out.loc[r["code"], "climate_zone"]
    lines = ",\n".join("  " + json.dumps(r, ensure_ascii=False) for r in regions)
    REGIONS_JSON.write_text(f"[\n{lines}\n]\n", encoding="utf-8")
    print(f"Updated irrigated_share and climate_zone in {REGIONS_JSON}")


if __name__ == "__main__":
    main()
