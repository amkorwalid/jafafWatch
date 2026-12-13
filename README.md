# Morocco Drought & Harvest Monitor

A NoSQL course project that flags drought in Morocco's 12 regions from satellite data. A regional time series built from MODIS, ERA5-Land and FAO ASIS is stored in two NoSQL databases: **Apache HBase** (column store) and **Couchbase** (document store). Both are then queried to produce an **early drought warning**: which regions show crop stress between January and March, before the harvest.

This repository holds the **MVP**: 3 data sources, 12 regions × 10 seasons (2015–16 to 2024–25), all 22 CRUD test queries, and 1 analysis question. The full design, scope and plan are in [`docs/Morocco Drought and Harvest Monitor - MVP specification.md`](docs/Morocco%20Drought%20and%20Harvest%20Monitor%20-%20MVP%20specification.md). The project write-up, which is the draft report, is in [`docs/Morocco Drought and Harvest Monitor - Project write-up.md`](docs/Morocco%20Drought%20and%20Harvest%20Monitor%20-%20Project%20write-up.md).

Team: Walid Amkor, Alae Rahmouni, Doua Tayoubi. Based on IMF Working Paper WP/26/108 (Hamed, 2026).

## How it works

```
MODIS NDVI ─┐  (Earth Engine)
ERA5-Land  ─┼─► extract.py ─► data/agri_panel.csv ─► load.py ─┬─► HBase      agri_indicators       (every 10-day row)
FAO ASIS   ─┘  (tables)          4,320 rows × 9 fields        └─► Couchbase  agri.monitor.regions  (12 profiles)
                                                                              agri.monitor.seasons  (120 summaries)
                                                                                     │
                                       warning.py ◄── HBase H5 + H7, Couchbase C9 + C5
                                            │
                                            ▼
                               outputs/drought_warning.csv
```

A region is **stressed** when its ASI (Agricultural Stress Index) is above 50%, meaning more than half of its cropland is under stress.

| File | What it does |
| --- | --- |
| `extract.py` | Pulls NDVI and rain/temperature from Earth Engine, reads the FAO ASIS tables, resamples everything to dekads (10-day periods) and writes `data/agri_panel.csv` |
| `sample_panel.py` | Writes a **synthetic** panel for testing the databases before the real data exists |
| `load.py` | Writes every panel row to HBase (in batches of 500) and upserts the region profiles and season summaries into Couchbase |
| `warning.py` | Answers the early drought warning by querying both databases |
| `common.py` | Shared constants: panel fields, the stress threshold, dates, connection settings |
| `data/regions.json` | The 12 region profiles (Couchbase `regions` documents); climate zone and irrigated share measured by `scripts/region_profiles.py`, which writes its evidence to `data/region_profiles.csv` |
| `data/regions.geojson` | The 12 region boundaries used for the Earth Engine averages, built by `scripts/make_regions_geojson.py` |
| `hbase/` | `create_table.hbase` and the CRUD tests `queries.hbase` (H1–H10) |
| `couchbase/` | `init.sh` (cluster, bucket, scope, collections, indexes) and the CRUD tests `queries.sqlpp` (C1–C12) |
| `docker-compose.yml` | Both databases, started with one command |

## Requirements

- Docker Desktop (or Docker Engine with Compose v2), with about 3 GB of memory for the two containers
- Python 3.10 or later (tested with 3.14)
- For the real data only: a Google account registered for Earth Engine and a Google Cloud project with the Earth Engine API enabled

## Setup

### 1. Python environment

```bash
python -m venv .venv
# Windows PowerShell:  .venv\Scripts\Activate.ps1
# macOS / Linux / Git Bash:  source .venv/bin/activate   (Git Bash: .venv/Scripts/activate)
pip install -r requirements.txt
```

### 2. Start the databases

```bash
docker compose up -d
```

Couchbase answers at http://localhost:8091 after about 10–30 seconds. The HBase Master UI is at http://localhost:16010, and Python reaches HBase through Thrift on port 9090.

### 3. Create the Couchbase cluster, bucket, collections and indexes

```bash
docker compose exec couchbase sh /opt/queries/init.sh
```

> **Git Bash on Windows:** Git Bash rewrites `/opt/...` into a Windows path. Run `export MSYS_NO_PATHCONV=1` once per terminal before the `docker compose exec` commands. PowerShell and macOS/Linux shells don't need this.

This creates the cluster (user `Administrator`, password `password`; Couchbase Community Edition, so the bucket uses the couchstore backend with no replicas), the `agri` bucket, scope `monitor`, collections `regions` and `seasons`, and the indexes `idx_season` and `idx_region_code`. The script runs inside the container, so it works the same from PowerShell, Git Bash or a Unix shell. You can also do these steps by hand in the web console, then run `couchbase/setup.sqlpp` and `couchbase/indexes.sqlpp` in the Query Workbench. The script is safe to run again: it skips whatever already exists.

### 4. Create the HBase table

```bash
docker compose exec hbase hbase shell -n /opt/queries/create_table.hbase
```

## Test the pipeline with synthetic data

Do this while the real extraction is still running. It checks the databases, the load and the queries end to end.

```bash
python sample_panel.py                                   # data/agri_panel_sample.csv (made-up values)
python load.py --panel data/agri_panel_sample.csv --only-region SOU   # one region first
python load.py --panel data/agri_panel_sample.csv        # then all 12
python warning.py
```

> The sample values are invented. Never use them in the report. Before the real load, clear them out: recreate the HBase table (`disable 'agri_indicators'`, `drop 'agri_indicators'`, then step 4 again), and overwrite the Couchbase documents with the real load (same keys).

## Build the real dataset

### Earth Engine (NDVI, rainfall, temperature)

```bash
earthengine authenticate                 # once, in a browser
python extract.py --ee-project YOUR_CLOUD_PROJECT
```

`extract.py`:

1. Loads the 12 region boundaries from `data/regions.geojson` (see [Region boundaries](#region-boundaries)). The script stops and lists the names it found if a boundary source doesn't match all 12 regions.
2. Averages MODIS MOD13Q1 NDVI per region for each 16-day composite, along with the share of cloudy pixels.
3. Sums ERA5-Land rainfall (mm) and averages 2 m temperature (°C) per region and dekad.
4. Caches the raw extracts as `data/raw/ee_ndvi.csv` and `data/raw/ee_era5.csv`. `python extract.py --from-cache` rebuilds the panel without calling Earth Engine again.

A full 10-season run takes about 5 minutes. If it takes much longer, use `--campaigns 5` (the spec's fallback). Earth Engine rate limits (HTTP 429) are retried automatically.

### Region boundaries

The boundary sets in the Earth Engine catalog don't contain Morocco's 12 regions. They follow the UN's treatment of Western Sahara:

| Dataset | Morocco |
| --- | --- |
| geoBoundaries ADM1 | 11 regions; Laâyoune-Sakia El Hamra cut short, Dakhla-Oued Ed-Dahab missing |
| FAO GAUL 2015 | The 15 regions from before 2015 |
| FAO GAUL 2024 / 2025 | The 10 northern regions; the south is one "Western Sahara" unit |

The team chose to keep the 12 official regions. `data/regions.geojson` is built from the [`morocco-map`](https://github.com/yousfiSaad/morocco-map) TopoJSON: 12 regions with ISO 3166-2 ids, derived from OpenStreetMap, under the ODbL licence. To rebuild it:

```bash
curl -L -o regions.topo.json https://cdn.jsdelivr.net/npm/morocco-map@1.3.0/data/regions.json
python scripts/make_regions_geojson.py regions.topo.json
```

To use an Earth Engine asset instead, set `EE_REGIONS_ASSET`, `EE_REGIONS_NAME_PROP` (the property with the region name) and optionally `EE_REGIONS_FILTER=property=value`.

FAO ASIS publishes ASI and VHI on its GAUL units, so it has no values for Laâyoune-Sakia El Hamra and Dakhla-Oued Ed-Dahab. Those two regions keep NDVI, rainfall and temperature, but their ASI and VHI stay empty, and their rows are flagged `gap`. Both are desert regions with very little cropland, so they matter little for a crop-stress warning. The report should still state this limitation.

### FAO ASIS (ASI and VHI)

FAO publishes dekadal ASI and cropland-weighted VHI for Morocco as public CSV files, linked from its [Morocco country page](https://www.fao.org/giews/earthobservation/country/index.jsp?code=MAR&lang=en). No login is needed. Morocco has one growing season, so only the Season 1 files exist.

```bash
python scripts/fao_asis_to_tidy.py      # downloads the files if missing, writes data/raw/fao_asis/asis.csv
python extract.py --from-cache          # rebuilds data/agri_panel.csv with ASI and VHI
```

FAO reports on Morocco's **15 regions from before 2015** (FAO GAUL 2015), so the script maps them onto the 12 regions:

- Each region gets the **cropland-weighted mean** of the FAO units it overlaps. The weights are in `data/fao_region_weights.csv`: cropland from MODIS MCD12Q1 (2020) in each overlap of an old unit and a new region, computed by `scripts/fao_region_weights.py --ee-project <project>`.
- FAO leaves out off-season dekads. If units covering less than half of a region's cropland have a value for a dekad, the region gets no value for it, so a small sliver of a neighbouring unit never stands in for the whole region.
- VHI is rescaled from 0–1 to 0–100.
- Laâyoune-Sakia El Hamra and Dakhla-Oued Ed-Dahab get no ASI or VHI, because FAO has no cropland units there (see [Region boundaries](#region-boundaries)).

The ASIS data is © FAO - Agricultural Stress Index System (ASIS), CC BY 4.0.

You can also add your own tables to `data/raw/fao_asis/`, as CSVs with columns `region` (name or code), `date`, `asi` and/or `vhi`. `extract.py` reads every CSV in that folder and averages rows for the same region and dekad.

### Region profiles

`data/regions.json` holds the 12 profiles loaded into the Couchbase `regions` collection. Two fields are measured from satellite maps in Earth Engine:

```bash
python scripts/region_profiles.py --ee-project <project>   # updates data/regions.json, writes data/region_profiles.csv
```

- `climate_zone`: UNEP aridity class of the region's median aridity index (Global Aridity Index v3).
- `irrigated_share`: irrigated / all cropland in USGS GFSAD1000 (about 2010, 1 km). It is `null` where the map finds less than 500 km² of cropland (Guelmim-Oued Noun and the two Saharan regions), because it misses small oasis plots there.
- `main_crops` is written by hand, and the script leaves it alone. `cereals` is listed for the 5 regions holding at least 5% of Morocco's winter cereal area in ESA WorldCereal 2021 (the `share_of_national_cereals` column of `data/region_profiles.csv`).

After changing the profiles, run `python load.py --skip-hbase` and then `python warning.py`: the load rewrites the season documents with `drought_flag: false`, and the warning sets the flags again.

### The panel

`data/agri_panel.csv` has one row per region per dekad, with these 9 fields: `region_code, region_name, dekad_start, ndvi, asi, vhi, precip_mm, temp_c, quality_flag`. Rows are never dropped. `quality_flag` is:

- `gap` if any indicator is missing (ASI and VHI are missing outside the growing season, from about May to October, so most off-season rows are `gap`)
- `cloudy` if more than 50% of the region's MODIS pixels were cloudy
- `ok` otherwise

Then load it:

```bash
python load.py
```

## Database design

### HBase: `agri_indicators`

- **Row key** `SOU#2025-02-11` (region code # dekad start), so one region's history is contiguous and "Souss-Massa from January to March" is a single range scan.
- **Column families:** `veg` (ndvi, vhi, asi; keeps 3 versions), `climate` (precip_mm, temp_c), `water` (left empty: groundwater is a stretch goal), `meta` (quality_flag).
- **ASI is stored at a fixed width with one decimal** (`058.0`, `050.5`; never `58`). HBase compares raw bytes, so the filter "ASI > 50" (`binary:050.0`) is only correct when every value has the same width. The decimal is kept: whole numbers would store 50.5 as `050`, which is not above 50.
- A missing value gets no cell at all, because HBase storage is sparse.

### Couchbase: bucket `agri`, scope `monitor`

| Collection | Key | Content |
| --- | --- | --- |
| `regions` | `region::SOU` | name, climate zone, main crops, irrigated share |
| `seasons` | `season::SOU::2024-2025` | rainfall Oct–Mar, NDVI peak and its dekad (Oct–Jun), ASI max (Jan–Jun), drought flag |

A season (campaign) runs from 1 October to 30 September. The season documents summarise October to June, except `asi_max`, which is taken from **January to June**. The specification used October–June, but ASI is often above 50% at sowing in October, which flagged wet seasons as droughts. The team adopted January–June (write-up, section 3.6). `drought_flag` is loaded as `false`; query C9 sets it to `true` where `asi_max > 50`.

## CRUD tests (H1–H10, C1–C12)

Run each query and take a screenshot of the result for the report.

- **HBase:** `docker compose exec hbase hbase shell`, then the queries in `hbase/queries.hbase`.
- **Couchbase:** in the Query Workbench (http://localhost:8091 → Query), the queries in `couchbase/queries.sqlpp`.

The test writes use the code `TST`, so loaded data is not touched, and the delete queries remove them again.

By default, Couchbase queries don't wait for the index to catch up with documents written a moment earlier. So C9 run right after C1–C3 can miss the new `TST` seasons. Wait a second before running it, or set *Scan Consistency* to `request_plus` in the Workbench's run settings. The query files are drafts written from the MVP spec: check their numbering against the team's project document.

### Screenshots of the queries

The figures in the write-up (`docs/screenshots/`) come from three scripts, which run the queries on the loaded data:

```bash
pip install docker playwright                   # only for these scripts; not in requirements.txt
python scripts/screenshots/capture_hbase.py      # H1-H10 in one interactive HBase shell -> hbase/H01.txt ...
python scripts/screenshots/render_hbase.py       # transcripts -> hbase/H01.png ...
python scripts/screenshots/capture_couchbase.py  # C1-C12 in the Query Workbench (headless Edge) -> couchbase/C01.png ...
```

A full run leaves the data as it was, because H10, C11 and C12 delete the test writes. The Couchbase script sets scan consistency to `request_plus` in the Workbench preferences. Each figure has its full output next to it (`.txt` for HBase, the query service's `.json` response for Couchbase).

## Dashboard

```bash
streamlit run dashboard/app.py
```

It opens at http://localhost:8501. A filter row at the top selects the season, and the five tabs are:

- **Overview:** headline figures, a map of the 12 regions (ASI, rainfall or peak NDVI), and season-by-season bars.
- **Early warning:** the stressed regions from January to March, with weeks of warning before the harvest. It also compares the two drought-flag windows (October–June from the spec, or January–June).
- **Region explorer:** ASI, VHI, NDVI, rainfall and temperature for one region, as stacked charts.
- **Seasons compared:** a heatmap of regions × seasons, and rainfall against peak NDVI.
- **Data:** the panel, the season summaries and a CSV download.

The sidebar switches the data source between the CSV panel and the **live databases**, which read the panel by scanning HBase and the documents from Couchbase. The dashboard only reads from the databases. It computes the warning with the same rule as `warning.py`, but never runs the C9 update. Every chart has a *Show data* table.

## Early drought warning

```bash
python warning.py                        # all 10 seasons
python warning.py --campaign 2024-2025   # one season
python warning.py --harvest 06-01        # another assumed harvest date
```

For each season, it lists the regions with ASI above 50% between January and March. It gives the first date stress appeared, the number of stressed dekads, the number of weeks before the assumed harvest date (15 May by default), the October–March rainfall (driest first), and whether the season is flagged as a drought. It writes `outputs/drought_warning.csv`.

## Configuration

Environment variables, all optional:

| Variable | Default |
| --- | --- |
| `EE_PROJECT` | (none; or pass `--ee-project`) |
| `EE_REGIONS_ASSET`, `EE_REGIONS_NAME_PROP`, `EE_REGIONS_FILTER` | (none: `data/regions.geojson` is used), `shapeName`, (none) |
| `HBASE_HOST`, `HBASE_THRIFT_PORT`, `HBASE_TABLE` | `localhost`, `9090`, `agri_indicators` |
| `CB_CONNSTR`, `CB_USERNAME`, `CB_PASSWORD` | `couchbase://localhost`, `Administrator`, `password` |
| `CB_BUCKET`, `CB_SCOPE` | `agri`, `monitor` |

## Troubleshooting

- **`load.py` cannot reach HBase on port 9090:** the Thrift server is not running. Start it with `docker compose exec -d hbase hbase thrift start`.
- **The HBase image does not start:** `harisekhon/hbase` is a community image (HBase 2.x, last published about 6 years ago). It runs HBase, ZooKeeper and Thrift in one container and worked on Docker 29 in December 2026. If it fails, use HBase's standalone download instead and start Thrift with `bin/hbase thrift start`.
- **"ASI > 50" returns odd rows in HBase:** a value was written without the fixed width. Every ASI cell must look like `000.0` to `100.0`; write it through `common.asi_cell`.
- **Couchbase index creation fails right after `init.sh` creates the collections:** run `couchbase/indexes.sqlpp` again in the Query Workbench.
- **Start over:** `docker compose down -v` deletes both containers and the Couchbase volume.

## Sources

- Amkor, Rahmouni, Tayoubi. *Projet NoSQL — Morocco Drought & Harvest Monitor*, 26 November 2026.
- Hamed, D. (2026). *Leveraging Non-traditional Data for Macroeconomic Nowcasting: The Case of Morocco*. IMF Working Paper WP/26/108.
- MODIS MOD13Q1 v6.1, ERA5-Land (ECMWF), MODIS MCD12Q1 (cropland weights).
- Region profiles: USGS GFSAD1000 (irrigated cropland), Global Aridity Index v3 (Zomer, Xu & Trabucco 2022), ESA WorldCereal 2021 (winter cereals).
- © FAO - Agricultural Stress Index System (ASIS), https://www.fao.org/giews/earthobservation/, accessed 13 December 2026. CC BY 4.0.
- Region boundaries: [`morocco-map`](https://github.com/yousfiSaad/morocco-map) by Yousfi Saad, © OpenStreetMap contributors, ODbL 1.0.
