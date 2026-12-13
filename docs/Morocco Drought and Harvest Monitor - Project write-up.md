# Morocco Drought & Harvest Monitor — project write-up

Draft, 13 December 2026 · Walid Amkor, Alae Rahmouni, Doua Tayoubi

> **Status of this draft.** The sections on context, design and method are written. The Earth Engine data (NDVI, rainfall, temperature) is extracted for all 10 seasons, and section 3.5 describes it. Still to come: the FAO ASIS data (ASI, VHI), the real load into both databases, the 22 query screenshots and the drought-warning results. Blocks marked **To complete** show where they go. All figures in this document come from the real extraction. None come from the synthetic test panel.

## 1. Introduction

Agriculture in Morocco is mostly rain-fed, so a dry winter shows up months later as a poor cereal harvest and slower growth. Official farm-output figures arrive quarterly and late. Satellite data arrives every few days. IMF Working Paper WP/26/108 (Hamed, 2026) shows that such non-traditional data can help nowcast Morocco's economy. The team's project document (26 November 2026) builds on that idea.

This project builds a **drought and harvest monitor** for Morocco's 12 regions. Vegetation and climate indicators from satellites are combined into one regional time series. The series is stored in **two NoSQL databases of different types**, and both are queried to extract one piece of knowledge: an **early drought warning**.

## 2. Objectives and scope

The assignment asks for one dataset, two NoSQL database types with a justification for each, two tools tested with CRUD queries, and knowledge extracted from them. The project delivers the smallest version that covers all four (the MVP):

| Requirement | How the project meets it |
| --- | --- |
| One dataset | `agri_panel.csv`: 12 regions × 360 dekads (10-day periods), October 2015 to September 2025, 9 fields |
| Two NoSQL types | Apache HBase (wide-column store) and Couchbase (document store) |
| CRUD tests | 22 queries: H1–H10 in the HBase Shell, C1–C12 in SQL++ |
| Knowledge | Early drought warning: which regions show crop stress from January to March, before the harvest |

The full project idea had 6 data sources and 5 questions. The MVP keeps 3 sources and 1 question. Groundwater (NASA GRACE-DA), night lights (VIIRS), Landsat EVI, farm-output data (HCP) and the other four questions are stretch goals.

## 3. Data

### 3.1 Sources

| Indicator | What it measures | Native frequency | Source |
| --- | --- | --- | --- |
| NDVI | Greenness of vegetation, −1 to 1 | 16-day composite, 250 m | MODIS MOD13Q1 v6.1, via Google Earth Engine |
| Rainfall | Total precipitation, mm | Daily, ~11 km | ERA5-Land (ECMWF), via Google Earth Engine |
| Temperature | Air temperature at 2 m, °C | Daily, ~11 km | ERA5-Land (ECMWF), via Google Earth Engine |
| ASI | Agricultural Stress Index: % of cropland under stress | Dekadal | FAO GIEWS ASIS (table download) |
| VHI | Vegetation Health Index, 0–100 | Dekadal | FAO GIEWS ASIS (table download) |

The project uses MODIS rather than Landsat because its 16-day composites have fewer cloud gaps in winter. The project document lists Landsat's cloud gaps as a limitation. No satellite image leaves Earth Engine: each indicator is averaged per region on Google's servers, and everything downstream is tabular data.

### 3.2 Study area and region boundaries

The study area is Morocco's 12 regions from the 2015 territorial reform. Getting boundaries for those 12 regions turned out to be the first real obstacle. Earth Engine's catalog of administrative boundaries follows the UN's treatment of Western Sahara, so none of its datasets holds the 12 regions:

| Dataset | What it gives for Morocco |
| --- | --- |
| geoBoundaries ADM1 | 11 regions: Laâyoune-Sakia El Hamra is cut short and Dakhla-Oued Ed-Dahab is missing |
| FAO GAUL 2015 | The 15 regions from before the 2015 reform |
| FAO GAUL 2024 and 2025 | The 10 northern regions; the south is a single "Western Sahara" unit |

The team chose to keep the 12 official regions. The boundaries come from the open `morocco-map` dataset: a TopoJSON of the 12 regions with ISO 3166-2 codes (MA-01 to MA-12), derived from OpenStreetMap under the ODbL licence. The project converts it to GeoJSON and checks it. Each test city falls in the right region (Agadir in Souss-Massa, Laâyoune in Laâyoune-Sakia El Hamra, Dakhla in Dakhla-Oued Ed-Dahab, and so on), and the 12 areas add up to about 684,000 km².

This choice has a consequence. FAO ASIS publishes ASI and VHI on its GAUL units, so it has no values for Laâyoune-Sakia El Hamra or Dakhla-Oued Ed-Dahab. Those two regions keep NDVI, rainfall and temperature, but their ASI and VHI stay empty. Both are desert regions with little cropland, so they matter little for a crop-stress warning (section 8).

### 3.3 Building the panel

The panel has one row per region per **dekad**: the 1st–10th, 11th–20th and 21st to the end of each month, so 36 dekads a year. Building it takes four steps:

1. **Extract per region.** Earth Engine averages each indicator over each region's polygon. NDVI is computed at 1 km and ERA5-Land at its native ~11 km.
2. **Resample to dekads.** Rainfall is **summed** over each dekad and temperature **averaged**. Each MODIS composite covers 16 days, so its value is spread over those days and then averaged per dekad.
3. **Flag, never delete.** A row with a missing indicator is kept with `quality_flag = gap`. A row where more than half of the region's MODIS pixels were cloudy is flagged `cloudy`.
4. **Merge** all sources onto the full grid of 12 regions × 360 dekads.

A **season** (campaign) runs from 1 October to 30 September and is named like `2024-2025`. The Couchbase summaries use October to June, from sowing to harvest. Rainfall is summed from October to March, the rainy season.

#### Panel fields

| Field | Type | Unit | Example |
| --- | --- | --- | --- |
| region_code | text | — | SOU |
| region_name | text | — | Souss-Massa |
| dekad_start | date | YYYY-MM-DD | 2025-02-11 |
| ndvi | real | −1 to 1 | 0.41 |
| asi | real | % of cropland | 58 |
| vhi | real | 0 to 100 | 32 |
| precip_mm | real | mm per dekad | 12.5 |
| temp_c | real | °C | 16.8 |
| quality_flag | text | ok / cloudy / gap | ok |

### 3.4 A technical note on extraction

The first version asked Earth Engine for one regional average per date: 36 dekads a season. Earth Engine rejected it with HTTP 429, "Too many concurrent aggregations". The fix stacks all dates of a season as **bands of a single image**, so one `reduceRegions` call computes every date at once. A whole season now takes about 27 seconds, and all 10 seasons about 5 minutes.

### 3.5 What the Earth Engine data shows

The extraction is complete for NDVI, rainfall and temperature: 4,320 rows (12 regions × 360 dekads, 1 October 2015 to 30 September 2025), built from 231 MODIS composites. **No value is missing.** No dekad crossed the 50% cloud threshold, so no row is flagged `cloudy`.

**Rainfall varies sharply between regions and between years.** October–March rainfall, by region:

| Region | Mean Oct–Mar rain (mm) | Driest season (mm) | Wettest season (mm) | Mean peak NDVI | Correlation, rain vs peak NDVI |
| --- | --- | --- | --- | --- | --- |
| Tanger-Tétouan-Al Hoceïma (TTA) | 461 | 311 | 664 | 0.55 | 0.24 |
| Rabat-Salé-Kénitra (RSK) | 316 | 220 | 432 | 0.58 | 0.52 |
| Béni Mellal-Khénifra (BMK) | 279 | 218 | 381 | 0.40 | 0.82 |
| Fès-Meknès (FME) | 274 | 201 | 361 | 0.37 | 0.82 |
| Casablanca-Settat (CAS) | 210 | 121 | 294 | 0.55 | 0.58 |
| Marrakech-Safi (MSA) | 180 | 124 | 246 | 0.31 | 0.84 |
| L'Oriental (ORI) | 111 | 58 | 165 | 0.18 | 0.83 |
| Souss-Massa (SOU) | 94 | 44 | 167 | 0.17 | 0.82 |
| Drâa-Tafilalet (DRA) | 78 | 35 | 100 | 0.13 | 0.00 |
| Guelmim-Oued Noun (GON) | 46 | 15 | 77 | 0.12 | 0.75 |
| Laâyoune-Sakia El Hamra (LSH) | 27 | 5 | 69 | 0.11 | 0.97 |
| Dakhla-Oued Ed-Dahab (DOD) | 22 | 1 | 58 | 0.10 | 0.87 |

*Peak NDVI is taken over October to June. Correlations are across the 10 seasons of each region, so they are descriptive only: 10 points are not enough to test them.*

**What these numbers show:**

- **A strong north–south gradient.** Rainfall and greenness fall steadily from the Mediterranean north (TTA, RSK) to the Saharan south (LSH, DOD).
- **Rain drives greenness where crops depend on it.** In the rain-fed cereal regions (BMK, FME, MSA, ORI), a season's rainfall and its peak greenness move closely together (correlation about 0.8). The correlation is weaker in the wettest region (TTA, 0.24), where rain is rarely the limit, and in Drâa-Tafilalet (0.00), where farming depends on oases and irrigation rather than rain.
- **NDVI peaks in March and April.** In the 7 cereal regions, the greenness peak falls in March (25 of 70 region-seasons) or April (22). Stress seen from **January to March** therefore comes before the peak and well before the May–June harvest. This supports the warning window chosen in the project document.

**Drought seasons are visible in the national picture.** Mean over the 7 cereal regions (TTA, FME, RSK, BMK, CAS, MSA, ORI):

| Season | Oct–Mar rain (mm) | Peak NDVI |
| --- | --- | --- |
| 2015–16 | 207 | 0.363 |
| 2016–17 | 311 | 0.489 |
| 2017–18 | 357 | 0.474 |
| 2018–19 | 275 | 0.441 |
| 2019–20 | 221 | 0.423 |
| 2020–21 | 313 | 0.474 |
| 2021–22 | 197 | 0.378 |
| 2022–23 | 206 | 0.416 |
| 2023–24 | 252 | 0.363 |
| 2024–25 | 279 | 0.384 |

The three driest seasons are 2021–22 (197 mm), 2022–23 (206 mm) and 2015–16 (207 mm). Two of them, 2015–16 and 2021–22, also have two of the three lowest vegetation peaks. 2022–23 stays greener (0.416), and 2023–24 has one of the lowest peaks (0.363) despite average rainfall. Rainfall alone is therefore not the whole story: the timing of the rain and the heat matter too, and these are what ASI is designed to capture. 2017–18 is the wettest season and among the greenest. The ASI data will show whether the stress indicator agrees.

> **To complete:** add the ASI and VHI description once the FAO ASIS tables are loaded: coverage, missing dekads, and how many region-dekads exceed ASI 50%.

## 4. Architecture

One Python script turns the sources into a single table. Every dekad row goes into HBase. The same rows, summarised per season, go into Couchbase. The drought warning then queries both databases.

```mermaid
flowchart TD
    A["MODIS NDVI<br/>Earth Engine"] --> S
    B["ERA5-Land rain, temperature<br/>Earth Engine"] --> S
    C["FAO ASIS ASI, VHI<br/>table download"] --> S
    S["extract.py<br/>average per region · resample to dekads · flag gaps"] --> P
    P["agri_panel.csv<br/>4,320 rows × 9 fields"]
    P -- "every row (put)" --> H
    P -- "per-season summaries (upsert)" --> CB
    H["HBase · agri_indicators<br/>row key SOU#2025-02-11"]
    CB["Couchbase · agri.monitor<br/>regions (12) · seasons (120)"]
    H -- "stressed dekads (H5, H7)" --> W
    CB -- "names, rainfall, drought flags (C5, C9)" --> W
    W["warning.py<br/>early drought warning"]
```

| Component | Role |
| --- | --- |
| `extract.py` | Earth Engine and FAO data → `agri_panel.csv` |
| `load.py` | Panel → HBase (batches of 500 puts) and Couchbase (upserts) |
| `warning.py` | Queries both databases and writes `outputs/drought_warning.csv` |
| `docker-compose.yml` | Starts both databases with one command |

## 5. Why two NoSQL databases, and why these two

The data has two shapes. One is a **long, regular time series**: every region, every 10 days, the same few numbers. The other is a **small set of rich descriptions**: a profile for each region, and a summary for each region and season that the analysis filters, joins and ranks. Each shape fits a different family of NoSQL database.

### 5.1 HBase (wide-column store) for the time series

- **Sorted row keys make time ranges cheap.** The row key is `REGION#DATE` (`SOU#2025-02-11`). HBase stores rows sorted by key, so one region's history is contiguous on disk, and "Souss-Massa from January to March 2025" is a single range scan (H5) instead of a search.
- **Empty cells cost nothing.** HBase stores only the cells that exist. The `water` family for groundwater is created now and left empty until that stretch goal, and a missing satellite value is simply not written. Neither takes any space.
- **Corrections keep their history.** Satellite products get reprocessed. The `veg` family keeps 3 versions of each value, so a corrected NDVI does not erase the old one (H8).
- **It scales by adding rows.** More regions, provinces or a pixel grid would mean more rows under the same design.

### 5.2 Couchbase (document store) for context and summaries

- **Documents fit varied, nested data.** A region profile holds a list of crops, and later its map outline. A season summary holds a dozen derived values. JSON documents store both without a fixed schema.
- **SQL++ handles the analysis.** Couchbase queries JSON with a SQL-like language that supports joins, `GROUP BY`, sorting and array predicates. The warning needs exactly these: join seasons to regions, rank by rainfall, count drought seasons (C5, C6, C8). HBase has no joins or aggregation.
- **Numeric filters are reliable.** HBase compares raw bytes, so a numeric filter only works on fixed-width values (section 6). Couchbase compares JSON numbers directly, so complex numeric conditions are easier there.

### 5.3 Why not one database for everything

A relational database could hold both shapes. But the assignment is about NoSQL, and the two shapes pull in different directions: the time series wants sorted, sparse, versioned storage, and the summaries want flexible documents and a query language. Splitting the data this way lets each database show what it does well.

## 6. HBase design

**Table** `agri_indicators` has one row per region per dekad: 4,320 rows.

| Column family | Columns | Versions kept | Why |
| --- | --- | --- | --- |
| veg | ndvi, vhi, asi | 3 | Satellite values can be corrected; keep the history |
| climate | precip_mm, temp_c | 1 | Reanalysis values, not revised |
| water | none in the MVP | 1 | Reserved for groundwater; shows sparse storage |
| meta | quality_flag | 1 | Data quality, kept apart from the measurements |

```
create 'agri_indicators', {NAME => 'veg', VERSIONS => 3}, {NAME => 'climate'}, {NAME => 'water'}, {NAME => 'meta'}
```

**ASI is stored on 3 digits** (`058`, not `58`). HBase compares raw bytes, not numbers. As bytes, `"9"` is greater than `"50"`, so an unpadded filter "ASI > 50" would wrongly select ASI = 9. Padded, `"009"` is correctly less than `"050"`. The filter is then:

```
SingleColumnValueFilter('veg', 'asi', >, 'binary:050', true, true)
```

On test data, this byte filter returned exactly the same 178 stressed dekads as the same rule computed numerically in pandas.

## 7. Couchbase design

Bucket `agri`, scope `monitor`, two collections:

| Collection | Documents | Key | Content |
| --- | --- | --- | --- |
| regions | 12 | `region::SOU` | name, ISO code, climate zone, main crops, irrigated share |
| seasons | 120 | `season::SOU::2024-2025` | Oct–Mar rainfall, NDVI peak and its dekad, ASI max (Oct–Jun), drought flag |

```json
{
  "type": "season",
  "region": "SOU",
  "campaign": "2024-2025",
  "rain_oct_mar_mm": 180,
  "ndvi_peak": 0.41,
  "ndvi_peak_dekad": "2025-02-21",
  "asi_max": 58,
  "drought_flag": false
}
```

*Example values for illustration.*

**Indexes:** a primary index on each collection, `idx_season` on `seasons(campaign, region, asi_max)`, and `idx_region_code` on `regions(code)` for the join.

`drought_flag` is loaded as `false`, and query C9 sets it to `true` where `asi_max > 50`. The flag is therefore set by an update inside the database, which gives the update test real work to do.

## 8. CRUD tests

All 22 queries run on the project's own data. Test writes use the code `TST`, and the delete queries remove them again, so the loaded data is not touched.

### 8.1 HBase (HBase Shell)

| # | Operation | What it does |
| --- | --- | --- |
| H1 | Create | Insert one dekad row, one `put` per cell |
| H2 | Create | Write into the empty `water` family: a new column with no schema change |
| H3 | Read | Get one row by key |
| H4 | Read | Get one column family of one row |
| H5 | Read | Range scan: Souss-Massa, January to March 2025 |
| H6 | Read | Count all rows |
| H7 | Read | Dekads with ASI > 50% (value filter) |
| H8 | Update | Correct an NDVI value twice, then show the 3 stored versions |
| H9 | Delete | Delete one column (`veg:evi`) |
| H10 | Delete | Delete a whole row |

### 8.2 Couchbase (SQL++)

| # | Operation | What it does |
| --- | --- | --- |
| C1 | Create | `INSERT` a season document |
| C2 | Create | `INSERT` a region profile |
| C3 | Create | `UPSERT`: insert, or replace if the key exists |
| C4 | Read | One document by key (`USE KEYS`) |
| C5 | Read | Driest regions of a season: seasons joined with regions |
| C6 | Read | Seasons ranked best to worst (`GROUP BY` campaign) |
| C7 | Read | Array filter: regions growing cereals (`ANY … SATISFIES`) |
| C8 | Read | Drought seasons counted per region |
| C9 | Update | Set `drought_flag` where `asi_max > 50` |
| C10 | Update | Complete a region profile, appending to an array |
| C11 | Delete | Delete documents by key |
| C12 | Delete | Delete with a condition, `RETURNING` the deleted ids |

All 22 queries were run successfully on test data. During testing, C9 missed two documents inserted milliseconds earlier. By default, Couchbase queries don't wait for the index to catch up with the latest writes. `warning.py` asks for `request_plus` consistency, and the screenshots should be taken the same way.

> **To complete:** add one screenshot per query, taken on the real data, with a sentence on each result.

## 9. Knowledge extraction: early drought warning

**Question:** which regions show crop stress early in the season, from January to March, before the harvest?

**Rule:** a region is **stressed** in a dekad when its ASI is above 50%, meaning more than half of its cropland is under stress. This is a rule applied to observed data, not a forecast.

**Method**, using both databases:

1. **HBase, H5 and H7:** for each region and season, scan January to March and keep the dekads where ASI > 50.
2. **Couchbase, C9:** flag every season whose peak ASI went above 50% as a drought season.
3. **Couchbase, C5:** join each stressed region to its profile, add its October–March rainfall, and rank the regions driest first.

**Output:** for each season, the stressed regions, the first dekad of stress, the number of stressed dekads, the weeks of warning before the harvest, the rainfall, and the drought flag. The harvest is assumed to start on **15 May**, which is only used to count weeks of warning.

Section 3.5 already points the same way. In the cereal regions, vegetation peaks in March and April, and seasons with little rain have low peaks. Stress seen from January to March is therefore an early signal.

> **To complete:** results table from `warning.py` on the real data. Compare the flagged seasons with the dry seasons in section 3.5 (2015–16, 2019–20, 2021–22, 2022–23), and note any region flagged as stressed despite normal rain, or the reverse.

## 10. Limitations

- **Southern regions without ASI and VHI.** FAO ASIS has no values for Laâyoune-Sakia El Hamra or Dakhla-Oued Ed-Dahab (section 3.2), so the warning cannot flag them. Both have very little cropland.
- **Boundaries from OpenStreetMap.** The 12 region outlines come from volunteer-mapped data, not an official Moroccan source. They are checked against known cities, not against official surveys.
- **Regional averages hide detail.** One number per region mixes cropland with mountains and desert, especially in large regions like Drâa-Tafilalet. NDVI is not masked to cropland; ASI and VHI already focus on cropland.
- **Cloud flag.** Averaged over a whole region, cloud never covered more than half of the pixels, so no row is flagged `cloudy`. A lower threshold or a pixel-level mask would be more sensitive.
- **Few seasons.** Ten seasons give 10 points per region, enough to describe patterns, not to test them statistically.
- **Byte comparison in HBase.** Numeric filters depend on fixed-width values (section 6). Complex numeric conditions are done in Couchbase.
- **Community HBase image.** The Docker image `harisekhon/hbase` works, but it was last published about six years ago. The fallback is HBase's standalone download.

## 11. Reproducing the project

```bash
pip install -r requirements.txt
docker compose up -d
docker compose exec couchbase sh /opt/queries/init.sh
docker compose exec hbase hbase shell -n /opt/queries/create_table.hbase
python extract.py --ee-project <project>      # or --from-cache
python load.py
python warning.py
```

The repository README gives the full steps.

## 12. Next steps

| Step | Status |
| --- | --- |
| Database setup, schemas, load and query scripts | Done, tested end to end on synthetic data |
| Region boundaries for the 12 regions | Done |
| Earth Engine extraction (NDVI, rainfall, temperature), 10 seasons | Done |
| FAO ASIS tables (ASI, VHI) | To do |
| Final panel, real load, 22 screenshots | To do |
| Drought-warning results and discussion | To do |

Stretch goals, cheapest first: season ranking (C6, C8; no new data needed), rain-to-vegetation lag, groundwater (GRACE-DA), a Random Forest nowcast of farm output.

## References

- Amkor, W., Rahmouni, A., Tayoubi, D. *Projet NoSQL — Morocco Drought & Harvest Monitor*. Project document, 26 November 2026.
- Hamed, D. (2026). *Leveraging Non-traditional Data for Macroeconomic Nowcasting: The Case of Morocco*. IMF Working Paper WP/26/108.
- Didan, K. MODIS/Terra Vegetation Indices 16-Day L3 Global 250 m (MOD13Q1), Version 6.1. NASA LP DAAC.
- Muñoz Sabater, J. ERA5-Land reanalysis. Copernicus Climate Change Service (C3S), ECMWF.
- FAO GIEWS. Agricultural Stress Index System (ASIS).
- Yousfi, S. *morocco-map*: TopoJSON of Morocco's regions. © OpenStreetMap contributors, ODbL 1.0. https://github.com/yousfiSaad/morocco-map
