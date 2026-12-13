"""Compute data/fao_region_weights.csv: how the 15 FAO ASIS units map onto
the 12 regions, weighted by cropland area.

FAO ASIS publishes ASI and VHI per first-level unit of FAO GAUL 2015, which for
Morocco are the 15 regions from before the 2015 reform. Several of them were
split between the new regions (Souss-Massa-Draâ went to Souss-Massa and
Drâa-Tafilalet, for example). ASI is a share of cropland, so each old unit
contributes to a new region in proportion to the cropland they share.

Cropland: MODIS MCD12Q1 (IGBP classes 12 "croplands" and 14 "cropland/natural
vegetation mosaics"), year CROPLAND_YEAR, at 500 m.

Usage:
  python scripts/fao_region_weights.py --ee-project <project>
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

OUT = DATA_DIR / "fao_region_weights.csv"
REGIONS_GEOJSON = DATA_DIR / "regions.geojson"
GAUL_2015_L1 = "FAO/GAUL/2015/level1"  # the units FAO ASIS reports on
CROPLAND_YEAR = 2020  # middle of the study period
CROPLAND_CLASSES = [12, 14]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--ee-project", default=os.environ.get("EE_PROJECT"))
    args = parser.parse_args()
    if not args.ee_project:
        sys.exit("Give the Earth Engine Cloud project: --ee-project or EE_PROJECT.")

    import ee

    ee.Initialize(project=args.ee_project)

    with REGIONS_GEOJSON.open(encoding="utf-8") as f:
        geo = json.load(f)
    codes = [feat["properties"]["code"] for feat in geo["features"]]
    for i, feat in enumerate(geo["features"], start=1):
        feat["properties"]["idx"] = i
    regions = ee.FeatureCollection(geo)

    gaul = ee.FeatureCollection(GAUL_2015_L1).filter(ee.Filter.eq("ADM0_NAME", "Morocco"))
    names = dict(zip(gaul.aggregate_array("ADM1_CODE").getInfo(), gaul.aggregate_array("ADM1_NAME").getInfo()))

    lc = (ee.ImageCollection("MODIS/061/MCD12Q1")
          .filterDate(f"{CROPLAND_YEAR}-01-01", f"{CROPLAND_YEAR + 1}-01-01").first().select("LC_Type1"))
    cropland_km2 = lc.remap(CROPLAND_CLASSES, [1] * len(CROPLAND_CLASSES), 0).multiply(ee.Image.pixelArea()).divide(1e6)

    # Rasterise both boundary sets and sum cropland per (old unit, new region) pair.
    new_idx = ee.Image().int().paint(regions, "idx")
    old_code = ee.Image().int().paint(gaul, "ADM1_CODE")
    key = old_code.multiply(100).add(new_idx).rename("key")
    stats = cropland_km2.rename("km2").addBands(key).reduceRegion(
        reducer=ee.Reducer.sum().group(groupField=1, groupName="key"),
        geometry=regions.geometry().bounds(),
        scale=500, maxPixels=1e10, tileScale=4,
    ).getInfo()

    rows = []
    for g in stats["groups"]:
        old, idx = divmod(int(g["key"]), 100)
        if g["sum"] > 0:
            rows.append((old, names[old], codes[idx - 1], g["sum"]))
    w = pd.DataFrame(rows, columns=["fao_adm1_code", "fao_name", "region_code", "cropland_km2"])
    w["weight"] = w["cropland_km2"] / w.groupby("region_code")["cropland_km2"].transform("sum")
    w["share_of_fao_unit"] = w["cropland_km2"] / w.groupby("fao_adm1_code")["cropland_km2"].transform("sum")
    w = w.sort_values(["region_code", "weight"], ascending=[True, False])
    w["cropland_km2"] = w["cropland_km2"].round(1)
    w[["weight", "share_of_fao_unit"]] = w[["weight", "share_of_fao_unit"]].round(4)
    w.to_csv(OUT, index=False, encoding="utf-8")

    missing = sorted(set(codes) - set(w["region_code"]))
    print(f"Wrote {OUT} : {len(w)} pairs; regions without FAO cropland: {missing or 'none'}")


if __name__ == "__main__":
    main()
