# Morocco Drought & Harvest Monitor — project write-up

13 December 2026 · Walid Amkor, Alae Rahmouni, Doua Tayoubi

*All figures and query results in this report come from the real data: 10 seasons of satellite indicators for Morocco's 12 regions, October 2015 to September 2025. None come from the synthetic panel used to test the databases.*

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
| ASI | Agricultural Stress Index: % of cropland under stress | Dekadal, per FAO unit | FAO GIEWS ASIS, public CSV |
| VHI | Vegetation Health Index of cropland (FAO's weighted mean VHI), rescaled from 0–1 to 0–100 | Dekadal, per FAO unit | FAO GIEWS ASIS, public CSV |

The project uses MODIS rather than Landsat because its 16-day composites have fewer cloud gaps in winter. The project document lists Landsat's cloud gaps as a limitation. No satellite image leaves Earth Engine: each indicator is averaged per region on Google's servers, and everything downstream is tabular data.

### 3.2 Study area and region boundaries

The study area is Morocco's 12 regions from the 2015 territorial reform. Getting boundaries for those 12 regions turned out to be the first real obstacle. Earth Engine's catalog of administrative boundaries follows the UN's treatment of Western Sahara, so none of its datasets holds the 12 regions:

| Dataset | What it gives for Morocco |
| --- | --- |
| geoBoundaries ADM1 | 11 regions: Laâyoune-Sakia El Hamra is cut short and Dakhla-Oued Ed-Dahab is missing |
| FAO GAUL 2015 | The 15 regions from before the 2015 reform |
| FAO GAUL 2024 and 2025 | The 10 northern regions; the south is a single "Western Sahara" unit |

The team chose to keep the 12 official regions. The boundaries come from the open `morocco-map` dataset: a TopoJSON of the 12 regions with ISO 3166-2 codes (MA-01 to MA-12), derived from OpenStreetMap under the ODbL licence. The project converts it to GeoJSON and checks it. Each test city falls in the right region (Agadir in Souss-Massa, Laâyoune in Laâyoune-Sakia El Hamra, Dakhla in Dakhla-Oued Ed-Dahab, and so on), and the 12 areas add up to about 684,000 km².

This choice has a consequence. FAO ASIS publishes ASI and VHI on its own GAUL units, and has no cropland units for Laâyoune-Sakia El Hamra or Dakhla-Oued Ed-Dahab. Those two regions keep NDVI, rainfall and temperature, but their ASI and VHI stay empty. Both are desert regions with little cropland, so they matter little for a crop-stress warning (section 12).

### 3.3 Building the panel

The panel has one row per region per **dekad**: the 1st–10th, 11th–20th and 21st to the end of each month, so 36 dekads a year. Building it takes four steps:

1. **Extract per region.** Earth Engine averages each indicator over each region's polygon. NDVI is computed at 1 km and ERA5-Land at its native ~11 km.
2. **Resample to dekads.** Rainfall is **summed** over each dekad and temperature **averaged**. Each MODIS composite covers 16 days, so its value is spread over those days and then averaged per dekad.
3. **Flag, never delete.** A row with a missing indicator is kept with `quality_flag = gap`. A row where more than half of the region's MODIS pixels were cloudy is flagged `cloudy`.
4. **Merge** all sources onto the full grid of 12 regions × 360 dekads.

A **season** (campaign) runs from 1 October to 30 September and is named like `2024-2025`. The Couchbase summaries use October to June, from sowing to harvest, except the peak ASI, which is taken from January to June (section 3.6). Rainfall is summed from October to March, the rainy season.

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

The three driest seasons are 2021–22 (197 mm), 2022–23 (206 mm) and 2015–16 (207 mm). Two of them, 2015–16 and 2021–22, also have two of the three lowest vegetation peaks. 2022–23 stays greener (0.416), and 2023–24 has one of the lowest peaks (0.363) despite average rainfall. Rainfall alone is therefore not the whole story: the timing of the rain and the heat matter too, and these are what ASI is designed to capture. 2017–18 is the wettest season and among the greenest. Section 3.6 shows that the stress indicator agrees.

### 3.6 ASI and VHI from FAO ASIS

**Source.** FAO publishes two public CSV files for Morocco, linked from its GIEWS country page: dekadal ASI, and the dekadal weighted mean VHI of cropland. Both run from 1984 to December 2026. Morocco has a single growing season, so only the Season 1 files exist. The data is licensed CC BY 4.0.

**From 15 old regions to 12 new ones.** FAO reports on the **15 regions from before the 2015 reform** (FAO GAUL 2015), and several of them were split between new regions. Souss-Massa-Draâ, for example, went to Souss-Massa and Drâa-Tafilalet. ASI is a share of cropland, so each new region gets the **cropland-weighted mean** of the old regions it overlaps:

- The weights come from MODIS land cover (MCD12Q1, 2020, the two cropland classes), measured in Earth Engine for each overlap between an old region and a new one: 36 overlaps, about 68,000 km² of cropland.
- The weights follow the reform. Casablanca-Settat draws 56% of its cropland from Chaouia-Ouardigha and 41% from Doukkala-Abda. Béni Mellal-Khénifra combines Tadla-Azilal (46%), part of Chaouia (Khouribga, 33%) and part of Meknès-Tafilalet (Khénifra, 20%).
- FAO leaves out dekads outside the growing season. A region gets a value only when old regions holding **at least half of its cropland** have data for that dekad. Without this rule, Casablanca-Settat would have taken the value of a 0.1% sliver of Marrakech in 150 dekads.
- The method assumes that ASI is even within each old region.

**Coverage.** For the 10 regions with FAO data, 3,119 of 3,600 dekads have ASI and VHI. The data is complete from November to April, the heart of the growing season. It thins out from May to October (60–83% of dekads), when FAO does not compute ASI. With the two southern regions, 1,201 panel rows are flagged `gap`.

**ASI from January to March**, the warning window. A dekad is stressed when ASI is above 50%.

| Season | Stressed dekads | Regions stressed | Mean ASI (%) | Mean VHI |
| --- | --- | --- | --- | --- |
| 2015–16 | 56 | 7 | 53.7 | 32.6 |
| 2016–17 | 0 | 0 | 0.9 | 59.0 |
| 2017–18 | 0 | 0 | 10.0 | 50.6 |
| 2018–19 | 0 | 0 | 8.6 | 52.2 |
| 2019–20 | 19 | 3 | 28.7 | 43.6 |
| 2020–21 | 0 | 0 | 15.6 | 50.5 |
| 2021–22 | 64 | 8 | 62.9 | 30.2 |
| 2022–23 | 47 | 10 | 50.0 | 35.3 |
| 2023–24 | 77 | 9 | 74.8 | 24.9 |
| 2024–25 | 79 | 9 | 71.8 | 27.7 |

*10 regions; LSH and DOD have no FAO data. At most 90 stressed dekads per season (10 regions × 9 dekads).*

**What the ASI data shows:**

- **The seasons split cleanly.** Four seasons (2016–17, 2017–18, 2018–19, 2020–21) have no stressed dekad at all from January to March. Five have stress in 7 to 10 regions: 2015–16, 2021–22, 2022–23, 2023–24 and 2024–25. 2019–20 falls in between.
- **ASI follows vegetation more closely than rainfall.** Over the 10 seasons, January–March ASI in the 7 cereal regions correlates at −0.93 with the season's peak NDVI, but only at −0.58 with October–March rainfall. 2024–25 shows why: its rainfall was above average (279 mm), yet ASI was the second highest of the decade (71.8%), and greenness peaked low (0.384). A warning based on rainfall alone would have missed it.
- **The stress indicators agree.** ASI and VHI correlate at −0.94 across all rows. This is expected, because FAO builds ASI from VHI, and it confirms that the region mapping keeps both indicators consistent.
- **Regions differ.** Tanger-Tétouan-Al Hoceïma, the wettest region, shows January–March stress in only 1 of the 10 seasons. Marrakech-Safi shows it in 6, and most other regions in 5.
- **Stress is usually there from the start of the window.** In 40 of the 46 region-seasons with stress from January to March, the first stressed dekad is 1 January. The warning therefore comes about 19 weeks before a mid-May harvest.

**A finding on the drought flag (query C9).** The specification flags a season as a drought when its peak ASI from **October to June** is above 50%. On the real data, that rule flags 64 of 100 region-seasons, including 7 regions in the wet season 2020–21. The reason is that ASI often goes above 50% in October, at sowing, before the rains settle. Measuring the peak from **January to June** instead flags 50 region-seasons. It removes the false alarms in wet seasons (2020–21: 7 → 0, 2018–19: 2 → 0, 2017–18: 5 → 2) and keeps every drought season (2015–16: 7, 2021–22: 9, 2022–23: 10, 2023–24: 9, 2024–25: 9). **The team adopted January–June.** `asi_max` in the season documents now covers January to June, and the CRUD queries are unchanged.

### 3.7 Region profiles

Each region has a profile document in Couchbase (section 7) with its climate zone, main crops and irrigated share. The first two fields are measured from satellite maps by `scripts/region_profiles.py`, which also writes the measurements to `data/region_profiles.csv`.

- **Climate zone:** the UNEP aridity class of the region's median **aridity index** (rainfall divided by potential evapotranspiration, 1970–2000), from the Global Aridity Index v3. The classes are hyper-arid (below 0.05), arid (0.05–0.20), semi-arid (0.20–0.50), dry sub-humid (0.50–0.65) and humid.
- **Irrigated share:** irrigated cropland divided by all cropland, from the USGS GFSAD1000 cropland map (nominal 2010, 1 km), which separates irrigated from rainfed cropland. Nationally it gives 15% irrigated. Where the map finds less than 500 km² of cropland, the share is left empty: at 1 km it misses the small oasis plots that make up most farming in the Saharan regions.
- **Main crops** are written by hand. No satellite map covers olives, citrus, dates or the other tree crops. Cereals is the exception: it is listed for the regions that hold at least 5% of Morocco's winter cereal area in ESA WorldCereal 2021 (10 m). WorldCereal maps 4.4 Mha of winter cereals in Morocco. Five regions hold 94% of it, and they are the ones listed below. The other regions grow some cereals too, but cereals do not define their farming.

| Region | Aridity index | Climate zone | Irrigated share | Share of national cereals | Main crops |
| --- | --- | --- | --- | --- | --- |
| Tanger-Tétouan-Al Hoceïma | 0.45 | semi-arid | 9% | 1.5% | olives, berries, legumes |
| L'Oriental | 0.13 | arid | 21% | 1.0% | olives, citrus |
| Fès-Meknès | 0.23 | semi-arid | 12% | 12.8% | cereals, olives, fruit trees |
| Rabat-Salé-Kénitra | 0.30 | semi-arid | 7% | 13.5% | cereals, sugar crops, citrus, berries |
| Béni Mellal-Khénifra | 0.24 | semi-arid | 16% | 17.2% | cereals, sugar beet, olives |
| Casablanca-Settat | 0.21 | semi-arid | 13% | 23.9% | cereals, legumes, sugar beet |
| Marrakech-Safi | 0.17 | arid | 26% | 27.1% | cereals, olives |
| Drâa-Tafilalet | 0.05 | arid | 39% | 0.5% | date palms, alfalfa, apples |
| Souss-Massa | 0.09 | arid | 48% | 2.1% | citrus, early vegetables, date palms |
| Guelmim-Oued Noun | 0.03 | hyper-arid | — | 0.5% | date palms, cactus pear |
| Laâyoune-Sakia El Hamra | 0.01 | hyper-arid | — | 0% | livestock grazing |
| Dakhla-Oued Ed-Dahab | 0.01 | hyper-arid | — | 0% | greenhouse tomatoes, melons |

Two things follow for the warning. The five cereal regions are all semi-arid or arid and mostly rainfed (7–26% irrigated), so their crops depend on the rain of the current season: they are the regions where an early ASI signal matters most for the harvest. The regions with the most irrigation, Souss-Massa and Drâa-Tafilalet, grow tree crops and vegetables that draw on dams and groundwater, so a stressed ASI there says more about rangeland and rainfed patches than about their main production.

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

**ASI is stored as fixed-width text** (`058.0`, not `58`). HBase compares raw bytes, not numbers. As bytes, `"9"` is greater than `"50"`, so an unpadded filter "ASI > 50" would wrongly select ASI = 9. With a fixed width, `"009.0"` is correctly less than `"050.0"`. The filter is then:

```
SingleColumnValueFilter('veg', 'asi', >, 'binary:050.0', true, true)
```

The specification stored ASI as 3 whole digits (`058`). Loading the real data showed why the decimal matters. Drâa-Tafilalet had an ASI of exactly 50.5 on 11 March 2023, which rounds to `050` (Python rounds halves to the even number), so HBase did not count it as above 50. Keeping one decimal, from `000.0` to `100.0`, keeps the fixed width and the exact value. The HBase result then matched the same rule computed numerically in pandas on every one of the 46 stressed region-seasons (section 9).

## 7. Couchbase design

Bucket `agri`, scope `monitor`, two collections:

| Collection | Documents | Key | Content |
| --- | --- | --- | --- |
| regions | 12 | `region::SOU` | name, ISO code, climate zone, main crops, irrigated share |
| seasons | 120 | `season::SOU::2024-2025` | Oct–Mar rainfall, NDVI peak and its dekad (Oct–Jun), ASI max (Jan–Jun), drought flag |

```json
{
  "type": "season",
  "region": "SOU",
  "campaign": "2024-2025",
  "rain_oct_mar_mm": 70.3,
  "ndvi_peak": 0.1467,
  "ndvi_peak_dekad": "2025-04-11",
  "asi_max": 90.8,
  "drought_flag": true
}
```

*The Souss-Massa season document for 2024–25, as returned by query C4. A region document looks like this:*

```json
{
  "type": "region",
  "code": "SOU",
  "iso": "MA-09",
  "name": "Souss-Massa",
  "climate_zone": "arid",
  "main_crops": ["citrus", "early vegetables", "date palms"],
  "irrigated_share": 0.48
}
```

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

The HBase queries were run in order, in one interactive HBase Shell session (`docker compose exec hbase hbase shell`), on the loaded data. The session was recorded through a terminal (TTY) connection, and each figure shows its text as printed: the prompt, the command and the output. `scripts/screenshots/` holds the scripts that run the session and draw the figures. The full output of each query is saved next to its figure, in `docs/screenshots/hbase/`.

**H1. Create: insert one dekad row.** Six `put` commands create the test row `TST#2025-02-11`, one cell at a time, in the `veg`, `climate` and `meta` families. Each write takes a few milliseconds.

![H1: Create: insert one dekad row](screenshots/hbase/H01.png)

**H2. Create: write into the empty `water` family.** One `put` adds the column `water:gws_mm`. The `water` family held no data until now, and no schema change was needed: in HBase a column exists as soon as a cell is written to it.

![H2: Create: write into the empty `water` family](screenshots/hbase/H02.png)

**H3. Read: one row by key.** `get` returns the six cells of Souss-Massa for the dekad of 11 February 2025: ASI `090.8` (91% of cropland under stress), NDVI 0.14, VHI 19.3, 2.6 mm of rain and 13.8 °C. This is a dekad from the 2024–25 drought.

![H3: Read: one row by key](screenshots/hbase/H03.png)

**H4. Read: one column family of one row.** Asking for the `climate` family only returns rainfall and temperature. HBase stores each family separately, so it reads only what was asked for.

![H4: Read: one column family of one row](screenshots/hbase/H04.png)

**H5. Read: range scan.** The scan from `SOU#2025-01-01` up to `SOU#2025-04-01` (the stop row is excluded) returns the 9 dekads of January–March 2025 for Souss-Massa. They are read as one contiguous range because rows are sorted by key. The shell wraps one long value onto a second line.

![H5: Read: range scan](screenshots/hbase/H05.png)

**H6. Read: count all rows.** `count` finds 4,321 rows: the 4,320 rows of the panel plus the test row.

![H6: Read: count all rows](screenshots/hbase/H06.png)

**H7. Read: value filter, ASI > 50%.** The `SingleColumnValueFilter` returns 785 rows: the 784 stressed dekads of the panel plus the test row (`058.0`). The same rule computed numerically in pandas also gives 784, so the byte comparison on fixed-width text is exact (section 6). The figure shows the first and last 15 rows; the full output is in `screenshots/hbase/H07.txt`.

![H7: Read: value filter, ASI > 50%](screenshots/hbase/H07.png)

**H8. Update: correct a value and keep its history.** Two more `put` commands change the test row's NDVI to 0.43 and then 0.44. `get` with `VERSIONS => 3` shows all three values, newest first, because the `veg` family keeps 3 versions.

![H8: Update: correct a value and keep its history](screenshots/hbase/H08.png)

**H9. Delete: one column.** `veg:evi` is written and then deleted. The `get` that follows shows the row without it, while the other 7 cells stay.

![H9: Delete: one column](screenshots/hbase/H09.png)

**H10. Delete: a whole row.** `deleteall` removes the test row, and `get` then returns 0 rows. The table is back to the 4,320 loaded rows.

![H10: Delete: a whole row](screenshots/hbase/H10.png)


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

The Couchbase queries were run in order in the Query Workbench of the Couchbase Web Console. Each figure shows the query, its status line (time, documents returned or mutations) and the result, as a table for reads and as JSON for writes. Scan consistency was set to `request_plus` in the Workbench preferences. By default, Couchbase queries do not wait for the indexes to catch up with the latest writes. During the tests on synthetic data, C9 missed two documents inserted milliseconds earlier for that reason. The query service's full response is saved next to each figure, in `docs/screenshots/couchbase/`.

**C1. Create: `INSERT` a season document.** The test season `season::TST::2024-2025` is created: 1 mutation. `INSERT` fails if the key already exists, which is what sets it apart from C3.

![C1: Create: `INSERT` a season document](screenshots/couchbase/C01.png)

**C2. Create: `INSERT` a region profile.** The test region `region::TST` is created: 1 mutation.

![C2: Create: `INSERT` a region profile](screenshots/couchbase/C02.png)

**C3. Create: `UPSERT`.** `season::TST::2023-2024` is written: 1 mutation. Run again, the same statement would replace the document instead of failing.

![C3: Create: `UPSERT`](screenshots/couchbase/C03.png)

**C4. Read: one document by key.** `USE KEYS` fetches `season::SOU::2024-2025` directly, without an index: 70.3 mm of rain from October to March, an NDVI peak of 0.147 on 11 April 2025, a peak ASI of 90.8% and `drought_flag: true`.

![C4: Read: one document by key](screenshots/couchbase/C04.png)

**C5. Read: join seasons with region profiles.** The join returns the 2024–25 season of every region with its name, driest first: 13 rows, the 12 regions plus the test region. Every stressed region is flagged. Tanger-Tétouan-Al Hoceïma, the wettest (522 mm), is the only region with ASI data that is not flagged. The two Saharan regions have no ASI (`null`).

![C5: Read: join seasons with region profiles](screenshots/couchbase/C05.png)

**C6. Read: seasons ranked with `GROUP BY`.** The 10 seasons are ranked by their mean peak ASI across regions, from 2016–17 (15.8%) to 2023–24 (80.6%). The five drought seasons of section 9 are the five at the bottom of the ranking.

![C6: Read: seasons ranked with `GROUP BY`](screenshots/couchbase/C06.png)

**C7. Read: filter on an array.** `ANY … SATISFIES` finds the profiles whose `main_crops` array contains `cereals`: the five cereal regions of section 3.7 (Béni Mellal-Khénifra, Casablanca-Settat, Fès-Meknès, Marrakech-Safi and Rabat-Salé-Kénitra) plus the test region.

![C7: Read: filter on an array](screenshots/couchbase/C07.png)

**C8. Read: drought seasons per region.** Counting the flagged seasons per region gives 10 regions, from 6 drought seasons (Souss-Massa, Guelmim-Oued Noun, Marrakech-Safi, Rabat-Salé-Kénitra) down to 1 (Tanger-Tétouan-Al Hoceïma, in 2022–23). `ARRAY_AGG` lists the seasons of each region. The flags were set when `warning.py` ran C9 after the load, which is why C8 can run before C9 here.

![C8: Read: drought seasons per region](screenshots/couchbase/C08.png)

**C9. Update: flag drought seasons.** The `UPDATE` sets `drought_flag = true` on 52 documents: the 50 region-seasons whose peak ASI from January to June is above 50%, plus the two test seasons (peak ASI 58 and 71). `RETURNING` lists each document's key and peak ASI.

![C9: Update: flag drought seasons](screenshots/couchbase/C09.png)

**C10. Update: complete a region profile.** The test region gets `irrigated_share = 0.35`, and `ARRAY_APPEND` adds `olives` to its crops. `RETURNING r.*` shows the updated document.

![C10: Update: complete a region profile](screenshots/couchbase/C10.png)

**C11. Delete: documents by key.** The two test seasons are deleted by key: 2 mutations, and `RETURNING` lists their ids.

![C11: Delete: documents by key](screenshots/couchbase/C11.png)

**C12. Delete: with a condition.** `DELETE … WHERE r.code = "TST"` finds the test region through the `idx_region_code` index and deletes it. Couchbase is back to its 12 region and 120 season documents.

![C12: Delete: with a condition](screenshots/couchbase/C12.png)


**All 22 queries ran successfully on the real data**, and the test writes were removed by H10, C11 and C12. Two results also confirm the design choices: H7 matches the numeric rule exactly, so storing ASI as fixed-width text works, and C9 flags exactly the 50 drought region-seasons found by the analysis, plus the two test seasons.

## 9. Knowledge extraction: early drought warning

**Question:** which regions show crop stress early in the season, from January to March, before the harvest?

**Rule:** a region is **stressed** in a dekad when its ASI is above 50%, meaning more than half of its cropland is under stress. This is a rule applied to observed data, not a forecast.

**Method**, using both databases:

1. **HBase, H5 and H7:** for each region and season, scan January to March and keep the dekads where ASI > 50.
2. **Couchbase, C9:** flag every season whose peak ASI from January to June went above 50% as a drought season (section 3.6).
3. **Couchbase, C5:** join each stressed region to its profile, add its October–March rainfall, and rank the regions driest first.

**Output:** for each season, the stressed regions, the first dekad of stress, the number of stressed dekads, the weeks of warning before the harvest, the rainfall, and the drought flag. The harvest is assumed to start on **15 May**, which is only used to count weeks of warning.

Section 3.5 already points the same way. In the cereal regions, vegetation peaks in March and April, and seasons with little rain have low peaks. Stress seen from January to March is therefore an early signal.

### 9.1 Results

`warning.py` was run on the real data loaded in both databases. Its output, `outputs/drought_warning.csv`, matches the same rule computed directly on the panel in pandas, row for row. Over the 10 seasons, **46 region-seasons** show stress from January to March, with **342 stressed dekads** in total.

| Season | Regions stressed, Jan–Mar | Stressed dekads | Driest stressed region | Drought seasons (C9) |
| --- | --- | --- | --- | --- |
| 2015–16 | 7 | 56 | Drâa-Tafilalet | 7 |
| 2016–17 | 0 | 0 | — | 0 |
| 2017–18 | 0 | 0 | — | 2 |
| 2018–19 | 0 | 0 | — | 0 |
| 2019–20 | 3 | 19 | Guelmim-Oued Noun | 4 |
| 2020–21 | 0 | 0 | — | 0 |
| 2021–22 | 8 | 64 | Guelmim-Oued Noun | 9 |
| 2022–23 | 10 | 47 | Guelmim-Oued Noun | 10 |
| 2023–24 | 9 | 77 | Guelmim-Oued Noun | 9 |
| 2024–25 | 9 | 79 | Guelmim-Oued Noun | 9 |

*10 regions have ASI data; at most 90 stressed dekads per season. Drought seasons: regions whose peak ASI from January to June went above 50%.*

The warning for 2023–24, the season with the highest mean ASI, driest first:

| Region | First stressed dekad | Stressed dekads (of 9) | Weeks before harvest | Rain Oct–Mar (mm) | Peak ASI (%) |
| --- | --- | --- | --- | --- | --- |
| Guelmim-Oued Noun | 1 Jan 2024 | 9 | 19 | 15 | 96.8 |
| Drâa-Tafilalet | 1 Jan 2024 | 9 | 19 | 35 | 84.2 |
| Souss-Massa | 1 Jan 2024 | 9 | 19 | 44 | 96.8 |
| L'Oriental | 1 Jan 2024 | 9 | 19 | 58 | 92.0 |
| Marrakech-Safi | 1 Jan 2024 | 9 | 19 | 143 | 88.4 |
| Casablanca-Settat | 1 Jan 2024 | 9 | 19 | 205 | 99.8 |
| Béni Mellal-Khénifra | 1 Jan 2024 | 9 | 19 | 246 | 87.0 |
| Fès-Meknès | 1 Jan 2024 | 8 | 19 | 264 | 75.5 |
| Rabat-Salé-Kénitra | 11 Jan 2024 | 6 | 17 | 326 | 64.2 |

Only Tanger-Tétouan-Al Hoceïma escaped stress that season.

### 9.2 What the warning shows

**The warning separates drought seasons from normal ones.** Five seasons (2015–16, 2021–22, 2022–23, 2023–24 and 2024–25) show stress in 7 to 10 of the 10 regions, and four seasons show none at all. 2019–20 is a partial drought, limited to 3 regions. This agrees with section 3.5: the three driest seasons (2021–22, 2022–23 and 2015–16) are all among the five drought seasons.

**The warning comes early.** In 40 of the 46 stressed region-seasons, stress is already there on 1 January, the first dekad looked at. That is 19 weeks before a harvest starting in mid-May. In 30 of them, stress lasts all 9 dekads from January to March. The latest first signal is 7 weeks before the harvest. A first stressed dekad of 1 January means stress was already present when the window opened. A warning window starting earlier would give an even earlier signal, but section 3.6 shows that ASI before January also picks up stress at sowing, which is not drought.

**Stress usually follows low rainfall, but not always.** Of the region-seasons with below-average October–March rainfall for their region, 73% show stress. Of those with above-average rainfall, 21% do. The exceptions are informative:

- **Stressed despite normal rainfall.** In 2024–25, Béni Mellal-Khénifra, Casablanca-Settat, Fès-Meknès and Rabat-Salé-Kénitra received average or above-average rain (up to 13% above their mean), yet all were stressed. The timing explains it. In the 7 cereal regions, 47% of that season's October–March rain fell in **March**, after the period when stress builds, against 8–17% in the wet seasons 2016–17, 2018–19 and 2020–21. 2021–22 (47% in March) and 2023–24 (44%) show the same late-rain pattern. A warning based on rainfall totals alone would have missed 2024–25.
- **Not stressed despite low rainfall.** Tanger-Tétouan-Al Hoceïma in 2015–16 and 2021–22 got about 30% less rain than its average and was still not stressed, because its average (461 mm) is high enough that a dry year still covers crop needs. Casablanca-Settat and Rabat-Salé-Kénitra in 2019–20 were 43% and 25% below their averages without stress. Their rain fell early (59% of the cereal regions' rain came in October–December that season), when crops were establishing.

**The drought flag (C9) and the January–March warning agree.** Every region-season stressed from January to March is also flagged as a drought season. Four flagged region-seasons have no stress from January to March, only later in the season: Guelmim-Oued Noun and Souss-Massa in 2017–18, Rabat-Salé-Kénitra in 2019–20 and 2021–22. Their peak ASI (53–55%) is just above the threshold. They are late-season stress events that an early warning cannot catch by design.

**The southern and arid regions lead the list.** Guelmim-Oued Noun is the driest stressed region in five of the six stressed seasons. Its ASI covers very little cropland (section 3.6), so for agriculture the stressed cereal regions matter more: Marrakech-Safi, Casablanca-Settat, Béni Mellal-Khénifra and Fès-Meknès. Ranking stressed regions by cropland area, or weighting them by cereal output, would make the warning more useful for harvest forecasts. That is a natural next step towards the farm-output nowcast in the stretch goals.

## 10. Dashboard

A Streamlit dashboard (`streamlit run dashboard/app.py`) presents the panel and the warning for people who do not write queries. It can read the CSV panel or the live databases: it scans the HBase table and reads the Couchbase documents with `SELECT` only. It never writes to either database. Everything shown, including the warning, is computed in pandas with the same rules as `warning.py`, and it gives the same results (section 9.1).

The sidebar picks the data source, the window for the drought flag (January–June, as adopted, or October–June, from the specification, for comparison) and the assumed harvest date. A season selector drives five tabs:

| Tab | What it shows |
| --- | --- |
| Overview | Key figures for the season, a map of the regions, and the number of stressed regions and the mean ASI from January to March in each season |
| Early warning | The warning table of section 9, and the drought seasons under both flag windows |
| Region explorer | One region over several seasons: ASI with the 50% threshold, VHI, NDVI, rainfall and temperature, one small chart each |
| Seasons compared | A heatmap of regions × seasons, and rainfall against peak NDVI |
| Data | The panel rows and the season summaries, with a CSV download; with the live databases, also the Couchbase documents |

Every chart has a "Show data" table under it. Colours follow one rule: blue for data, orange only for the selected season, red for the stress threshold.

![Dashboard, Overview tab, season 2024–25](screenshots/dashboard/overview.png)

![Dashboard, Early warning tab, season 2024–25](screenshots/dashboard/early_warning.png)

![Dashboard, Region explorer tab: Casablanca-Settat, 2022–23 to 2024–25](screenshots/dashboard/region_explorer.png)

## 11. Changes from the specification

The project follows the MVP specification. The real data led to six changes, each explained in the section given:

| Specification | What the project does | Why | Section |
| --- | --- | --- | --- |
| Indicators averaged "per administrative region" | 12 regions, with boundaries from OpenStreetMap (`morocco-map`) | No boundary set in Earth Engine holds the 12 regions of the 2015 reform | 3.2 |
| FAO ASIS tables, per region | FAO's public CSVs on its 15 pre-2015 units, mapped to the 12 regions with cropland weights | FAO reports on the old regions; its Earth Engine assets need access granted by FAO | 3.6 |
| `asi_max` over October–June | `asi_max` over January–June | ASI is often above 50% at sowing, which flagged wet seasons as droughts | 3.6 |
| ASI stored on 3 digits (`058`) | ASI stored as fixed-width text with one decimal (`058.0`) | Rounding stored 50.5 as `050`, and HBase missed a stressed dekad | 6 |
| Region profile fields listed | Climate zone and irrigated share measured from satellite maps; cereals checked against WorldCereal | Values with a source, which can be reproduced | 3.7 |
| — | A read-only dashboard | Shows the warning to readers who do not write queries | 10 |

The databases, the 22 queries and the drought-warning rule are as specified.

## 12. Limitations

- **FAO data on old regions.** ASI and VHI come per pre-2015 region and are spread onto the new regions by cropland weights, which assumes stress is even within each old region. The cropland map (MODIS, 500 m) also misses small oases, which matters for Drâa-Tafilalet and Guelmim-Oued Noun.
- **Early-season ASI.** ASI is often above 50% in October, before the rains settle, so a season-wide peak overstates drought (section 3.6).
- **Southern regions without ASI and VHI.** FAO ASIS has no values for Laâyoune-Sakia El Hamra or Dakhla-Oued Ed-Dahab (section 3.2), so the warning cannot flag them. Both have very little cropland.
- **Region profiles.** Irrigated shares come from a cropland map from around 2010 at 1 km. It misses small plots, so it likely understates irrigation in the oasis regions (Drâa-Tafilalet, Souss-Massa), and it predates recent irrigation projects. The crops other than cereals are written by hand, not measured.
- **Boundaries from OpenStreetMap.** The 12 region outlines come from volunteer-mapped data, not an official Moroccan source. They are checked against known cities, not against official surveys.
- **Regional averages hide detail.** One number per region mixes cropland with mountains and desert, especially in large regions like Drâa-Tafilalet. NDVI is not masked to cropland; ASI and VHI already focus on cropland.
- **Cloud flag.** Averaged over a whole region, cloud never covered more than half of the pixels, so no row is flagged `cloudy`. A lower threshold or a pixel-level mask would be more sensitive.
- **Few seasons.** Ten seasons give 10 points per region, enough to describe patterns, not to test them statistically.
- **Byte comparison in HBase.** Numeric filters depend on fixed-width values (section 6). Complex numeric conditions are done in Couchbase.
- **Community HBase image.** The Docker image `harisekhon/hbase` works, but it was last published about six years ago. The fallback is HBase's standalone download.

## 13. Reproducing the project

```bash
pip install -r requirements.txt
docker compose up -d
docker compose exec couchbase sh /opt/queries/init.sh
docker compose exec hbase hbase shell -n /opt/queries/create_table.hbase
python extract.py --ee-project <project>      # or --from-cache; data/agri_panel.csv is also in the repository
python load.py
python warning.py                             # runs C9, writes outputs/drought_warning.csv
streamlit run dashboard/app.py                # the dashboard
```

The figures in section 8 can be taken again with the three scripts in `scripts/screenshots/` (they need `pip install docker playwright`). The repository README gives the full steps, including how the FAO data and the region profiles are rebuilt.

## 14. Conclusion

The project meets the four requirements of the assignment:

| Requirement | Delivered |
| --- | --- |
| One dataset | `agri_panel.csv`: 4,320 rows, 12 regions × 360 dekads from October 2015 to September 2025, built from MODIS, ERA5-Land and FAO ASIS |
| Two NoSQL types, each justified | HBase for the regular, sparse, versioned time series; Couchbase for profiles and season summaries that are filtered, joined and ranked (section 5) |
| CRUD tests | 22 queries, H1–H10 and C1–C12, all run on the real data, with a figure each (section 8) |
| Knowledge | An early drought warning built from both databases (section 9) |

The warning works. From January to March it separates the five drought seasons of the decade from the normal ones, and in most cases the stress is visible about 19 weeks before a mid-May harvest. It also shows something rainfall alone cannot: in 2024–25 several cereal regions had normal rainfall, but the rain came late, and their crops were stressed all winter.

**Possible extensions**, cheapest first:

- Weight the warning by cropland or cereal area, so that the cereal regions rank above the arid south (section 9.2).
- Rank seasons from the existing documents (queries C6 and C8 already do most of it).
- Measure the lag between rainfall and vegetation in each region, rain-fed against irrigated.
- Add groundwater (NASA GRACE-DA) to the empty `water` family in HBase.
- Nowcast farm output with a Random Forest on these indicators, following Hamed (2026).

## References

- Amkor, W., Rahmouni, A., Tayoubi, D. *Projet NoSQL — Morocco Drought & Harvest Monitor*. Project document, 26 November 2026.
- Hamed, D. (2026). *Leveraging Non-traditional Data for Macroeconomic Nowcasting: The Case of Morocco*. IMF Working Paper WP/26/108.
- Didan, K. MODIS/Terra Vegetation Indices 16-Day L3 Global 250 m (MOD13Q1), Version 6.1. NASA LP DAAC.
- Muñoz Sabater, J. ERA5-Land reanalysis. Copernicus Climate Change Service (C3S), ECMWF.
- © FAO - Agricultural Stress Index System (ASIS), https://www.fao.org/giews/earthobservation/, accessed 13 December 2026. CC BY 4.0.
- Friedl, M., Sulla-Menashe, D. MODIS/Terra+Aqua Land Cover Type Yearly L3 Global 500 m (MCD12Q1), Version 6.1. NASA LP DAAC.
- Teluguntla, P., Thenkabail, P. S., et al. Global Food Security Support Analysis Data at nominal 1 km (GFSAD1km). USGS; Earth Engine asset `USGS/GFSAD1000_V1`.
- Zomer, R. J., Xu, J., Trabucco, A. (2022). Version 3 of the Global Aridity Index and Potential Evapotranspiration Database. *Scientific Data* 9, 409.
- Van Tricht, K., et al. (2023). WorldCereal: a dynamic open-source system for global-scale, seasonal, and reproducible crop and irrigation mapping. *Earth System Science Data* 15, 5491–5515.
- Yousfi, S. *morocco-map*: TopoJSON of Morocco's regions. © OpenStreetMap contributors, ODbL 1.0. https://github.com/yousfiSaad/morocco-map
