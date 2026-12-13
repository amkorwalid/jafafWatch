# Morocco Drought & Harvest Monitor — MVP specification

Dec 13, 2026 · @WALID

## Summary

The MVP flags drought in Morocco's 12 regions from satellite data, stored in two NoSQL databases: Apache HBase (column store) and Couchbase (document store). It is the smallest version of the project that still covers every graded part of the assignment: one dataset, two NoSQL types with a justification, two tools tested with CRUD queries, and knowledge extracted from them.

Compared with the full project, the MVP uses **3 data sources instead of 6** and answers **1 of the 5 questions**: an early drought warning. The season ranking, the farm-output forecast (nowcast), groundwater and night lights become stretch goals.

The design follows the team's project document (Walid Amkor, Alae Rahmouni, Doua Tayoubi, Nov 26, 2026), which is based on IMF Working Paper WP/26/108 (Hamed, June 2026).

## Scope

The MVP keeps the full design of both databases and all 22 test queries, and cuts the inputs and the analysis.

| Part | In the MVP | Later, if time allows |
| --- | --- | --- |
| Data sources | MODIS NDVI and ERA5-Land rain and temperature (via Earth Engine), FAO ASIS ASI and VHI | NASA GRACE-DA groundwater, VIIRS night lights, Landsat EVI, HCP farm output |
| Coverage | 12 regions × 10 seasons (2015–16 to 2024–25); cut to 5 seasons if short on time | 75 provinces or a pixel grid |
| Panel | 9 fields | All 15 fields |
| HBase | Table as designed, 4 column families; `water` stays empty | `water` filled with groundwater data |
| Couchbase | `regions` (12 docs, no map outlines) and `seasons` (120 docs) | GeoJSON outlines, national farm-output growth |
| CRUD tests | All 22 queries (H1–H10, C1–C12) | — |
| Knowledge | Early drought warning | Season ranking, rain-to-vegetation lag, groundwater trend, Random Forest nowcast |

## Data

The dataset is one table, `agri_panel.csv`: one row per region per 10-day period (a "dekad"), about 12 × 36 × 10 = 4,320 rows. No satellite images are analysed in the project: Earth Engine and the FAO return numbers averaged per region, and everything after that is tabular data.

### Sources

| Indicator | What it measures | Frequency | Source |
| --- | --- | --- | --- |
| NDVI | Greenness of vegetation | 16-day composite | MODIS via Google Earth Engine |
| ASI, VHI | Share of cropland under stress; vegetation health | 10 days | FAO ASIS (table download) |
| Rainfall, temperature at 2 m | Rain and heat | Daily | ERA5-Land (ECMWF) via Earth Engine |

MODIS replaces Landsat in the MVP because its composites have fewer cloud gaps in winter, which the project document lists as a limitation of Landsat.

### Panel fields

| Field | Type | Unit | Example |
| --- | --- | --- | --- |
| region\_code | text | — | SOU |
| region\_name | text | — | Souss-Massa |
| dekad\_start | date | YYYY-MM-DD | 2025-02-11 |
| ndvi | real | −1 to 1 | 0.41 |
| asi | real | % of cropland | 58 |
| vhi | real | 0 to 100 | 32 |
| precip\_mm | real | mm per 10 days | 12.5 |
| temp\_c | real | °C | 16.8 |
| quality\_flag | text | ok / cloudy / gap | ok |

Example values are illustrative, as in the project document, and will be replaced by the extracted values.

### Building the panel

1. Extract each indicator in Google Earth Engine (Python), averaged per administrative region; download the FAO ASIS tables.
2. Resample everything to 10-day periods: sum for rainfall, average for the other indicators.
3. Mark cloudy observations in `quality_flag` instead of deleting them.
4. Merge into `agri_panel.csv`, then aggregate by season (October to June) for the Couchbase documents.

## How it works

One Python script turns the 3 sources into a single table. Every 10-day row goes into HBase; the same rows summed per season go into Couchbase. The drought warning is then answered by querying both.

```mermaid
flowchart TD
    A["MODIS<br/>NDVI greenness · Earth Engine"] --> S
    B["ERA5-Land<br/>rain, temperature · Earth Engine"] --> S
    C["FAO ASIS<br/>ASI, VHI · table download"] --> S
    S["Python script · extract.py<br/>average per region, resample to 10 days<br/>flag cloudy readings, merge the sources"] --> P
    P["agri_panel.csv<br/>4,320 rows × 9 fields"]
    P -- "every row (put)" --> H
    P -- "per-season totals (upsert)" --> CB
    H["HBase · agri_indicators<br/>key SOU#2025-02-11 (region # date)<br/>families: veg · climate · water (empty) · meta<br/>H7: 10-day periods with ASI above 50%"]
    CB["Couchbase · bucket agri › scope monitor<br/>regions: 12 profiles · seasons: 120 docs<br/>C9: drought flag when season ASI max is above 50%"]
    H -- "stressed periods (H7)" --> W
    CB -- "names, drought flags (C5, C9)" --> W
    W["Early drought warning<br/>regions stressed in Jan–Mar, driest first<br/>first date of stress, seasons flagged as drought"]
```

*MVP data flow · 3 sources, 2 databases, 1 question*

HBase finds which 10-day periods were stressed; Couchbase adds region names and rainfall, and flags whole drought seasons.

## HBase design

HBase holds the detailed time series: table `agri_indicators`, one row per region per 10-day period, 4,320 rows. It is chosen because empty cells cost nothing, a region's history is stored sorted and contiguous, and corrected satellite values keep their older versions.

**Row key:** `SOU#2025-02-11`, the region code followed by the start of the 10-day period. "Souss-Massa from January to March" is then a single range scan.

| Column family | Columns in the MVP | Versions kept |
| --- | --- | --- |
| veg | ndvi, vhi, asi | 3 |
| climate | precip\_mm, temp\_c | 1 |
| water | none yet (groundwater comes later) | 1 |
| meta | quality\_flag | 1 |

The `water` family is created but left empty. This shows HBase's sparse storage, and query H2 can still write a test value into it.

```
create 'agri_indicators', {NAME => 'veg', VERSIONS => 3}, {NAME => 'climate'}, {NAME => 'water'}, {NAME => 'meta'}
```

ASI is stored on 3 digits (`058`, not `58`). HBase compares raw bytes, so a fixed width is needed for the filter "ASI > 50" to be correct.

## Couchbase design

Couchbase holds the context and the season summaries as JSON documents, queried with SQL++ (joins, GROUP BY, filters). Bucket `agri`, scope `monitor`, two collections:

| Collection | Documents | Key | Content |
| --- | --- | --- | --- |
| regions | 12, one per region | `region::SOU` | name, main crops, irrigated share, climate zone |
| seasons | 120, one per region and season | `season::SOU::2024-2025` | rainfall Oct–Mar, NDVI peak and its date, ASI max, drought flag |

The region profiles are typed by hand; the MVP leaves out the GeoJSON map outlines. The season documents are computed from the panel by the load script.

```json
{
  "type": "season",
  "region": "SOU",
  "campaign": "2024-2025",
  "rain_oct_mar_mm": 180,
  "ndvi_peak": 0.41,
  "ndvi_peak_dekad": "2025-02-21",
  "asi_max": 58,
  "drought_flag": true
}
```

Indexes: a primary index on each collection, `idx_season` on `(campaign, region, asi_max)`, and `idx_region_code` on `regions(code)` for the joins.

## CRUD tests

The MVP runs all 22 queries from the project document: 10 in the HBase Shell and 12 in SQL++ in the Couchbase console. They all work on MVP data, so none is cut. Each one goes in the report with a screenshot of its result.

| Operation | HBase | Couchbase | Total |
| --- | --- | --- | --- |
| Insert (Create) | 2 (H1, H2) | 3 (C1–C3) | 5 |
| Display (Read) | 5 (H3–H7) | 5 (C4–C8) | 10 |
| Modify (Update) | 1 + check (H8) | 2 (C9, C10) | 3 |
| Delete | 2 (H9, H10) | 2 (C11, C12) | 4 |

The queries that matter most for the drought warning:

- **H5** scans one region over a date range, for example Souss-Massa from January to March 2025.
- **H7** finds 10-day periods where ASI is above 50%: `SingleColumnValueFilter('veg', 'asi', >, 'binary:050')`.
- **H8** writes a corrected NDVI value and shows the 3 stored versions.
- **C5** joins seasons with regions to rank the driest regions of a season.
- **C9** sets `drought_flag = true` on every season where `asi_max > 50`.

H9 deletes `veg:evi`, a column the MVP does not load. Insert a test value with H1-style `put` first, so the delete has something to remove.

## Knowledge extraction

The MVP answers one question, the early drought warning, by querying both databases. It rests on one rule: a region is **stressed** when ASI is above 50%, meaning more than half its cropland is under stress. This is a rule applied to the data, not a forecast.

### Early drought warning

**Question:** which regions show crop stress early in the season, from January to March, before the harvest?

1. HBase H7 finds the 10-day periods with ASI above 50%; H5 restricts a region to January–March.
2. Couchbase C5 adds each region's name and its October–March rainfall, ranked driest first.
3. Couchbase C9 flags each season whose peak ASI went above 50% as a drought season.

**Result:** a list of stressed regions per season, with the first date stress appeared and how many weeks that is before the harvest, plus the seasons flagged as drought.

The project document lists four more questions (season ranking, rain-to-vegetation lag, groundwater trend, farm-output nowcast); they are stretch goals.

## Setup and running it

Both databases run from one Docker Compose file, so all three team members get the same setup with one command. Couchbase has an official image; HBase has none, so the MVP uses a community standalone image such as `harisekhon/hbase` (check it is still maintained before relying on it) or HBase's standalone download, as in the project document.

```yaml
services:
  couchbase:
    image: couchbase:community
    ports: ["8091-8096:8091-8096", "11210:11210"]
  hbase:
    image: harisekhon/hbase
    ports: ["16010:16010", "9090:9090", "2181:2181"]
```

Port 9090 is HBase's Thrift server, which Python reaches through `happybase`. If the image does not start Thrift itself, run `hbase thrift start` inside the container.

**Python packages:** `earthengine-api`, `pandas`, `happybase`, `couchbase`.

### Run order

1. `docker compose up -d`
2. Couchbase console (http://localhost:8091): create the cluster and the `agri` bucket, then run the SQL++ that creates scope `monitor`, collections `regions` and `seasons`, and the indexes.
3. HBase shell: run the `create 'agri_indicators' …` command.
4. `extract.py`: pulls the 3 sources and writes `agri_panel.csv`.
5. `load.py`: writes every row to HBase in batches of 500, builds the 120 season documents and upserts them with the 12 region profiles into Couchbase.
6. Run queries H1–H10 and C1–C12, take a screenshot of each result, then the drought warning.

## Plan, roles and timeline

The MVP should take about 2 weeks for 3 people working part-time. This is an estimate, not a figure from the project document. Database setup runs in parallel with data extraction, which is the step most likely to run over.

| Member | Responsibility | Deliverables |
| --- | --- | --- |
| Member 1 | Data extraction (Earth Engine, FAO ASIS) and the analysis | `extract.py`, `agri_panel.csv`, the drought-warning findings |
| Member 2 | HBase: setup, schema, loading | Table `agri_indicators`, queries H1–H10 with screenshots |
| Member 3 | Couchbase: setup, documents, loading | Collections `regions` and `seasons`, queries C1–C12 with screenshots |

The members are not yet named in the project document.

### Phases

1. **Days 1–3:** Docker Compose running for everyone; Earth Engine extraction script started.
2. **Days 4–7:** `agri_panel.csv` complete; HBase table and Couchbase collections created; load script tested on one region.
3. **Days 8–10:** full load; all 22 queries run and captured.
4. **Days 11–14:** the drought warning answered; report written.

## Done criteria, risks and stretch goals

### The MVP is done when

- [ ] Both databases start from one `docker compose up`.
- [ ] `agri_panel.csv` holds 12 regions × 10 seasons of 10-day rows with the 9 fields.
- [ ] HBase holds every panel row; Couchbase holds 12 region profiles and 120 season documents.
- [ ] All 22 CRUD queries run, each with a screenshot in the report.
- [ ] The report gives the early-warning list, with the choice of the two NoSQL types justified.

### Risks

| Risk | Effect | Fallback |
| --- | --- | --- |
| Earth Engine extraction takes longer than planned | Panel late, everything waits | Start with 5 seasons; load one region first to test the databases |
| Cloud gaps in vegetation data | Missing NDVI values | MODIS composites; keep and flag gaps rather than delete them |
| HBase compares bytes, not numbers | Wrong results for "ASI > 50" | Store ASI on 3 digits; do complex numeric filters in Couchbase |
| Community HBase image unmaintained | Setup fails on some machines | HBase standalone download, as in the project document |

### Stretch goals

1. Season ranking: the 10 seasons ranked best to worst and drought seasons counted per region (C6, C8). It needs no new data, so it is the cheapest to add.
2. Random Forest nowcast of farm output against ARIMA (needs HCP quarterly data; about 40 quarters, so a demonstration only).
3. Groundwater from NASA GRACE-DA in the `water` family, and its trend.
4. Rain-to-vegetation lag per region, rain-fed vs irrigated.
5. VIIRS night lights, Landsat EVI and GeoJSON region outlines.

## Sources

- Amkor, Rahmouni, Tayoubi. *Projet NoSQL — Morocco Drought & Harvest Monitor*, Nov 26, 2026 (the team's project document).
- Hamed, D. (2026). *Leveraging Non-traditional Data for Macroeconomic Nowcasting: The Case of Morocco*. IMF Working Paper WP/26/108.
