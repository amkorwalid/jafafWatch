"""Convert the FAO ASIS downloads into data/raw/fao_asis/asis.csv, the tidy
table extract.py reads (columns: region, date, asi, vhi).

Inputs, in data/raw/fao_asis/source/ (public, no login; Latin-1 encoded),
downloaded automatically when missing:
  ASI_Dekad_Season1_data.csv   Agricultural Stress Index, % of cropland
  MVHI_Dekad_Season1_data.csv  Weighted Mean VHI of cropland, 0-1
downloaded from
  https://www.fao.org/giews/earthobservation/asis/data/country/MAR/MAP_ASI/DATA/<file>
Morocco has a single growing season, so there are no Season 2 files.

FAO reports on the 15 pre-2015 regions (FAO GAUL 2015). Each of the 12 regions
gets the cropland-weighted mean of the FAO units it overlaps, using
data/fao_region_weights.csv (scripts/fao_region_weights.py). When a unit has
no value for a dekad (FAO leaves out off-season dekads), the weights of the
others are rescaled, but only if units holding at least MIN_COVERAGE of the
region's cropland have a value; otherwise the region gets no value, so a thin
sliver of a neighbouring unit never stands in for the whole region. VHI is
rescaled from 0-1 to 0-100.

Usage:
  python scripts/fao_asis_to_tidy.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from common import DATA_DIR, RAW_DIR  # noqa: E402

SOURCE_DIR = RAW_DIR / "fao_asis" / "source"
OUT = RAW_DIR / "fao_asis" / "asis.csv"
WEIGHTS = DATA_DIR / "fao_region_weights.csv"
MIN_COVERAGE = 0.5  # share of the region's cropland weight that must have data
SOURCE_URL = "https://www.fao.org/giews/earthobservation/asis/data/country/MAR/MAP_ASI/DATA/"
FILES = {"asi": ("ASI_Dekad_Season1_data.csv", 1.0), "vhi": ("MVHI_Dekad_Season1_data.csv", 100.0)}


def download(name: str) -> None:
    import urllib.request

    SOURCE_DIR.mkdir(parents=True, exist_ok=True)
    print(f"  downloading {SOURCE_URL}{name}")
    # FAO's server refuses urllib's default user agent.
    req = urllib.request.Request(SOURCE_URL + name, headers={"User-Agent": "Mozilla/5.0 (compatible; agri-panel)"})
    with urllib.request.urlopen(req, timeout=120) as r:
        (SOURCE_DIR / name).write_bytes(r.read())


def read_source(name: str, factor: float) -> pd.DataFrame:
    if not (SOURCE_DIR / name).exists():
        download(name)
    df = pd.read_csv(SOURCE_DIR / name, skipinitialspace=True, encoding="latin-1")
    df.columns = [c.strip() for c in df.columns]
    n = len(df)
    df = df.drop_duplicates()
    # FAO's file repeats rows; any key still duplicated after that is averaged.
    conflicts = int(df.duplicated(["ADM1_CODE", "Date"]).sum())
    df = df.groupby(["ADM1_CODE", "Date"], as_index=False)["Data"].mean()
    print(f"  {name}: {n} rows, {n - len(df)} duplicates removed ({conflicts} with differing values, averaged)")
    df["value"] = df["Data"] * factor
    return df[["ADM1_CODE", "Date", "value"]]


def to_regions(df: pd.DataFrame, weights: pd.DataFrame) -> pd.DataFrame:
    """Cropland-weighted mean per region and dekad, rescaling over units present."""
    m = df.merge(weights, left_on="ADM1_CODE", right_on="fao_adm1_code")
    m["wv"] = m["weight"] * m["value"]
    g = m.groupby(["region_code", "Date"]).agg(wv=("wv", "sum"), w=("weight", "sum"))
    g = g[g["w"] >= MIN_COVERAGE]
    return (g["wv"] / g["w"]).rename("value").reset_index()


def main() -> None:
    weights = pd.read_csv(WEIGHTS)
    out = None
    for field, (name, factor) in FILES.items():
        part = to_regions(read_source(name, factor), weights).rename(columns={"value": field})
        out = part if out is None else out.merge(part, how="outer", on=["region_code", "Date"])
    out = out.rename(columns={"region_code": "region", "Date": "date"}).sort_values(["region", "date"])
    out[["asi", "vhi"]] = out[["asi", "vhi"]].round(2)
    out.to_csv(OUT, index=False)
    print(f"Wrote {OUT} : {len(out)} rows, {out['region'].nunique()} regions, {out['date'].min()} -> {out['date'].max()}")


if __name__ == "__main__":
    main()
