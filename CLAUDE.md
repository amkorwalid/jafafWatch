# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

This is a university NoSQL course project: the **Morocco Drought & Harvest Monitor**. It flags drought in Morocco's 12 regions from satellite data stored in HBase (column store) and Couchbase (document store). The source of truth for scope and design is `docs/Morocco Drought and Harvest Monitor - MVP specification.md`. `README.md` covers setup and the run order.

The work is graded on: one dataset, two NoSQL types with a justification for each, 22 CRUD test queries (H1–H10 for HBase, C1–C12 for Couchbase), each with a screenshot, and one piece of extracted knowledge (an early drought warning). Stay within MVP scope. Groundwater, night lights, Landsat EVI, the Random Forest nowcast, GeoJSON outlines and province-level data are stretch goals.

## Commands

```bash
python -m venv .venv && .venv/Scripts/python -m pip install -r requirements.txt   # Windows path
export MSYS_NO_PATHCONV=1                    # Git Bash only, before docker compose exec
docker compose up -d
docker compose exec couchbase sh /opt/queries/init.sh                       # cluster, bucket, scope, collections, indexes
docker compose exec hbase hbase shell -n /opt/queries/create_table.hbase    # HBase table

python sample_panel.py                       # SYNTHETIC panel -> data/agri_panel_sample.csv (testing only)
python extract.py --ee-project <project>     # real panel -> data/agri_panel.csv (needs earthengine authenticate)
python extract.py --from-cache               # rebuild the panel from data/raw/ee_*.csv without Earth Engine
python load.py [--panel PATH] [--only-region SOU] [--skip-hbase|--skip-couchbase]
python warning.py [--campaign 2024-2025] [--harvest 05-15]
streamlit run dashboard/app.py                # dashboard (dashboard/data.py = data layer, charts.py = Plotly figures)
```

There is no test suite or linter. To check the pure-pandas logic without the databases, call `extract.build_panel`, `extract.ndvi_to_dekads`, `extract.read_fao` and `load.season_documents` directly with small DataFrames.

## Architecture

`extract.py` → `data/agri_panel.csv` → `load.py` → HBase and Couchbase → `warning.py`. `common.py` holds the shared constants (panel columns, stress threshold, campaign dates) and connection settings, which come from env vars.

- **Panel:** one row per region per dekad (starts on the 1st, 11th and 21st). It has 9 fields: `region_code, region_name, dekad_start, ndvi, asi, vhi, precip_mm, temp_c, quality_flag`. `build_panel` left-joins every source onto the full region × dekad grid, so rows are flagged (`gap`/`cloudy`), never dropped. Rainfall is summed per dekad; everything else is averaged. MODIS 16-day composites are spread over their days, then averaged per dekad.
- **Campaign/season** runs from 1 October to 30 September (36 dekads) and is named `2024-2025` (`common.campaign_of`). Season documents summarise October to June; rainfall covers October to March only.
- **Region boundaries:** `data/regions.geojson` holds all 12 regions, built by `scripts/make_regions_geojson.py` from OSM-derived TopoJSON. Earth Engine catalog sets (GAUL, geoBoundaries) put the two southern regions in "Western Sahara", so don't switch back to them. FAO ASIS has no ASI/VHI for LSH and DOD, so their rows are `gap`; this is expected.
- **FAO ASIS:** `scripts/fao_asis_to_tidy.py` downloads FAO's public Morocco CSVs (Latin-1, the VHI file repeats every row, and VHI is on a 0–1 scale). It maps the 15 pre-2015 GAUL units to the 12 regions with the cropland weights in `data/fao_region_weights.csv`, and leaves a value empty when less than 50% of the region's weight has data. ASI/VHI are missing off-season (May–Oct) by design. FAO's GCS bucket and the `projects/UNFAO/ASIS` Earth Engine assets need access granted by FAO: don't use them.
- **Earth Engine requests:** stack all dates of a campaign as bands of one image and run a single `reduceRegions` (`_stacked_means`). One `reduceRegions` per date hits HTTP 429 "Too many concurrent aggregations".
- **Region matching:** boundary files and FAO tables spell names differently. `extract.norm` plus `ALIASES` maps them to the codes in `data/regions.json`. FAO units can also be mapped with `data/raw/fao_asis/region_map.csv`. A source that doesn't match all 12 regions makes the script stop with an error rather than load partial data.
- **`asi_max` window = January–June** (`load.ASI_MAX_MONTHS`, matching the dashboard's default `FLAG_WINDOWS` entry). The team changed it from the spec's October–June because ASI is high at sowing; keep the two in step.
- **"Stressed" = ASI > 50** (`ASI_STRESS_THRESHOLD`). It is used by HBase H7 and `warning.STRESS_FILTER`, and by Couchbase C9.

### HBase invariants

- Row key: `REGION#YYYY-MM-DD` (`common.hbase_row_key`). Families: `veg` (VERSIONS 3), `climate`, `water` (intentionally empty), `meta`.
- **ASI must be written as fixed-width text with one decimal** (`058.0`, `050.5`) through `common.asi_cell`. HBase compares bytes, so the `binary:050.0` filter is only correct with a fixed width. Don't round to whole numbers: that stored 50.5 as `050` (round-half-even) and lost a stressed dekad.
- Missing values get no cell (sparse storage); never write `"nan"`.
- Python uses `happybase` over Thrift on port 9090.

### Couchbase invariants

- Bucket `agri`, scope `monitor`. In collection `regions`, keys are `region::CODE` and the field `code` is used for joins. In collection `seasons`, keys are `season::CODE::YYYY-YYYY`.
- `load.py` writes `drought_flag: false`. Query C9 (also run by `warning.py`) sets it to `true` where `asi_max > 50`, so C9 has something to update.

### CRUD query files

`hbase/queries.hbase` and `couchbase/queries.sqlpp` are drafts written from the spec. The team's project document is the reference for the H/C numbering. Test writes use the code `TST` and are deleted by H10, C11 and C12, so loaded data is not touched.

## Gotchas

- `hbase/` and `couchbase/` are mounted read-only at `/opt/queries` in the containers. `.gitattributes` forces LF on `*.sh`, `*.hbase` and `*.sqlpp` because they run inside Linux.
- In Git Bash, `docker compose exec ... /opt/queries/...` needs `MSYS_NO_PATHCONV=1`. Without it, the path is rewritten to `C:/Program Files/Git/opt/...`.
- `cbq` exits 0 even when a statement fails. `couchbase/init.sh` greps its output for `"errors"`, so keep that check if you change the script.
- Couchbase CE: buckets need `--storage-backend couchstore --bucket-replica 0` (Magma is Enterprise-only).
- Couchbase queries default to `not_bounded` consistency. Python code that reads right after writing must pass `QueryScanConsistency.REQUEST_PLUS`, as `warning.py` does.
- The dashboard must stay read-only on the databases: compute in pandas (`dashboard/data.py`), and never call `warning.season_context`, which runs the C9 UPDATE. Charts follow the dataviz rules: one y-axis per chart (small multiples instead), blue for data, orange only for the labelled selected season. Test with `streamlit.testing.v1.AppTest`.
- `docs/screenshots/` holds the 22 query figures used in the write-up, made by `scripts/screenshots/` (extra packages `docker` and `playwright`, not in requirements; Playwright uses the installed Edge). Retake them after changing a query or the data, running all of H1–H10 and C1–C12 in order so the test writes are cleaned up.
- `data/agri_panel_sample.csv` is made-up data. Never let it reach the report or `data/agri_panel.csv`.
- `data/regions.json`: `climate_zone` and `irrigated_share` are written by `scripts/region_profiles.py` (Earth Engine). `irrigated_share` is `null` on purpose for GON, LSH and DOD, where there is too little cropland to measure. `main_crops` is hand-written, and the script never touches it. `cereals` is listed for exactly the 5 regions with at least 5% of national winter cereal area (WorldCereal). Climate zones use UNEP aridity class names, and `sample_panel.ZONE_WETNESS` is keyed on them.
