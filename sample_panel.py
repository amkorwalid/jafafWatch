"""Write a SYNTHETIC panel to data/agri_panel_sample.csv.

The values are made up. They exist only so the databases, load.py, the
queries and warning.py can be tested before the real extraction is done.
Never put them in the report.

Usage:
  python sample_panel.py [--campaigns 10] [--seed 42]
  python load.py --panel data/agri_panel_sample.csv
"""

from __future__ import annotations

import argparse
import math

import numpy as np
import pandas as pd

from common import PANEL_COLUMNS, SAMPLE_PANEL_PATH, campaign_bounds, campaign_of, dekad_starts, load_regions

# Rough wetness of each climate zone: scales rain and greenness.
ZONE_WETNESS = {"humid": 1.0, "dry sub-humid": 1.0, "semi-arid": 0.6, "arid": 0.3, "hyper-arid": 0.1}  # UNEP aridity classes


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--campaigns", type=int, default=10)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    rng = np.random.default_rng(args.seed)
    start, end = campaign_bounds(args.campaigns)
    dekads = dekad_starts(start, end)
    campaigns = sorted({campaign_of(d) for d in dekads})
    # Each campaign gets a national dryness factor; a few are droughts.
    dryness = {c: rng.uniform(0.4, 1.3) for c in campaigns}

    rows = []
    for region in load_regions():
        wet = ZONE_WETNESS[region["climate_zone"]]
        for d in dekads:
            c = campaign_of(d)
            season = math.cos(2 * math.pi * (d.month - 1) / 12)  # peaks in January
            rain_season = max(0.0, 0.25 + 0.75 * math.cos(2 * math.pi * (d.month - 12.5) / 12))
            precip = max(0.0, rng.gamma(2.0, 9.0) * rain_season * wet * dryness[c])
            temp = 19 - 7 * season + rng.normal(0, 1.5) - 3 * wet
            ndvi = 0.08 + 0.35 * wet * dryness[c] * max(0.0, 0.5 + 0.5 * season) + rng.normal(0, 0.02)
            stress = (1.3 - dryness[c]) * 60 / math.sqrt(max(wet, 0.3)) * max(0.0, 0.3 + 0.7 * season)
            asi = float(np.clip(stress + rng.normal(0, 8), 0, 100))
            vhi = float(np.clip(70 - 0.5 * asi + rng.normal(0, 5), 0, 100))
            flag = "ok"
            if rng.random() < 0.03:
                flag, ndvi = "gap", float("nan")
            elif rng.random() < 0.05:
                flag = "cloudy"
            rows.append((region["code"], region["name"], str(d), round(ndvi, 4), round(asi, 1),
                         round(vhi, 1), round(precip, 1), round(temp, 1), flag))

    panel = pd.DataFrame(rows, columns=PANEL_COLUMNS)
    SAMPLE_PANEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    panel.to_csv(SAMPLE_PANEL_PATH, index=False)
    print(f"Wrote {SAMPLE_PANEL_PATH} : {len(panel)} SYNTHETIC rows (testing only)")


if __name__ == "__main__":
    main()
