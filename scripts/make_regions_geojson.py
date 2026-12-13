"""Build data/regions.geojson, the 12 region boundaries used by extract.py.

Source: the `morocco-map` package (https://github.com/yousfiSaad/morocco-map),
data/regions.json, a TopoJSON of Morocco's 12 regions with ISO 3166-2 ids,
derived from OpenStreetMap. Licence: ODbL 1.0, © OpenStreetMap contributors.

Standard boundary sets (FAO GAUL, geoBoundaries) split off the two southern
regions as "Western Sahara", so this file is used instead (see README).

Usage:
  curl -L -o regions.topo.json https://cdn.jsdelivr.net/npm/morocco-map@1.3.0/data/regions.json
  python scripts/make_regions_geojson.py regions.topo.json
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from common import DATA_DIR, load_regions  # noqa: E402

OUT = DATA_DIR / "regions.geojson"


def decode_arcs(topo: dict) -> list[list[list[float]]]:
    """Quantized, delta-encoded arcs -> lists of [lon, lat]."""
    (sx, sy), (tx, ty) = topo["transform"]["scale"], topo["transform"]["translate"]
    arcs = []
    for arc in topo["arcs"]:
        x = y = 0
        points = []
        for dx, dy in arc:
            x, y = x + dx, y + dy
            points.append([round(x * sx + tx, 6), round(y * sy + ty, 6)])
        arcs.append(points)
    return arcs


def ring(indexes: list[int], arcs: list) -> list[list[float]]:
    """Join arcs into a closed ring; a negative index ~i means arc i reversed."""
    points: list[list[float]] = []
    for i in indexes:
        arc = arcs[i] if i >= 0 else arcs[~i][::-1]
        points.extend(arc if not points else arc[1:])
    return points


def geometry(geom: dict, arcs: list) -> dict:
    if geom["type"] == "Polygon":
        coords = [ring(r, arcs) for r in geom["arcs"]]
    elif geom["type"] == "MultiPolygon":
        coords = [[ring(r, arcs) for r in poly] for poly in geom["arcs"]]
    else:
        raise ValueError(f"unexpected geometry type {geom['type']}")
    return {"type": geom["type"], "coordinates": coords}


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    topo = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    arcs = decode_arcs(topo)
    by_iso = {r["iso"]: r for r in load_regions()}

    features = []
    for geom in topo["objects"]["regions"]["geometries"]:
        region = by_iso.get(geom["id"])
        if region is None:
            sys.exit(f"unknown region id {geom['id']}")
        features.append({
            "type": "Feature",
            "properties": {"code": region["code"], "iso": region["iso"], "name": region["name"]},
            "geometry": geometry(geom, arcs),
        })
    missing = sorted(set(by_iso) - {f["properties"]["iso"] for f in features})
    if missing:
        sys.exit(f"regions missing from the source: {missing}")

    features.sort(key=lambda f: f["properties"]["iso"])
    OUT.write_text(json.dumps({"type": "FeatureCollection", "features": features}, ensure_ascii=False),
                   encoding="utf-8")
    print(f"Wrote {OUT} : {len(features)} regions, {OUT.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
