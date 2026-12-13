"""Morocco Drought & Harvest Monitor: Streamlit dashboard.

Run from the project root:
  streamlit run dashboard/app.py
"""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402

import charts  # noqa: E402
import data  # noqa: E402
from common import ASI_STRESS_THRESHOLD  # noqa: E402

st.set_page_config(page_title="Morocco Drought & Harvest Monitor", page_icon="🌾", layout="wide")

SOURCE_CSV = "CSV panel (data/agri_panel.csv)"
SOURCE_DB = "Live databases (HBase + Couchbase)"


# --------------------------------------------------------------------------
# Loading
# --------------------------------------------------------------------------

@st.cache_data(show_spinner="Reading the panel…")
def load_csv() -> pd.DataFrame:
    return data.panel_from_csv()


@st.cache_data(ttl=60, show_spinner="Scanning HBase and querying Couchbase…")
def load_databases() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    panel = data.panel_from_hbase()
    regions, seasons = data.couchbase_documents()
    return panel, regions, seasons


@st.cache_data
def load_geojson() -> dict:
    return data.regions_geojson()


def show_table(df: pd.DataFrame, label: str = "Show data") -> None:
    with st.expander(label):
        st.dataframe(df, hide_index=True, width="stretch")


# --------------------------------------------------------------------------
# Sidebar: settings
# --------------------------------------------------------------------------

with st.sidebar:
    st.header("Settings")
    source = st.radio("Data source", [SOURCE_CSV, SOURCE_DB],
                      help="The CSV is the real dataset. The databases show whatever was last loaded with load.py.")
    flag_window = st.selectbox(
        "Drought-season window for peak ASI", list(data.FLAG_WINDOWS),
        help="A season is flagged as a drought when its peak ASI over this window is above 50%. "
             "The project uses January–June (as load.py does); the original specification used October–June, "
             "which also catches high ASI at sowing (write-up, section 3.6).")
    harvest = st.date_input("Assumed harvest start", value=date(2025, 5, 15), format="DD/MM/YYYY",
                            help="Only the day and month are used, to count weeks of warning.")
    harvest_mmdd = harvest.strftime("%m-%d")
    st.divider()
    st.caption("A dekad is **stressed** when ASI (the share of cropland under stress) is above "
               f"{ASI_STRESS_THRESHOLD}%. The early warning looks for stress from January to March.")
    st.caption("Sources: MODIS NDVI and ERA5-Land via Google Earth Engine; © FAO - Agricultural Stress "
               "Index System (ASIS), CC BY 4.0; region boundaries © OpenStreetMap contributors (ODbL).")

db_regions = db_seasons = None
if source == SOURCE_DB:
    try:
        panel, db_regions, db_seasons = load_databases()
    except Exception as e:  # noqa: BLE001 - show any connection problem and fall back
        st.error(f"Could not read the databases ({type(e).__name__}: {e}). Showing the CSV panel instead. "
                 "Start them with `docker compose up -d` and load the panel with `python load.py`.")
        source, panel = SOURCE_CSV, load_csv()
else:
    panel = load_csv()

summary = data.season_summary(panel, flag_window)
national = data.national_by_season(summary)
fao_regions = summary.dropna(subset=["asi_jan_mar"])["region_code"].nunique()
seasons = data.campaigns(panel)

# --------------------------------------------------------------------------
# Header and the filter row
# --------------------------------------------------------------------------

st.title("Morocco Drought & Harvest Monitor")
st.caption(f"12 regions · {len(seasons)} seasons ({seasons[0]} to {seasons[-1]}) · "
           f"{len(panel):,} dekad rows · source: {source}")
if source == SOURCE_DB:
    st.info("Reading from the databases: the panel comes from an HBase scan, the region profiles and season "
            "documents from Couchbase (read-only). If they still hold the synthetic test data, the figures "
            "below are not real.")

season = st.selectbox("Season", seasons, index=len(seasons) - 1,
                      help="A season runs from 1 October to 30 September.")
sel = summary[summary["campaign"] == season]
nat_sel = national[national["campaign"] == season].iloc[0]

tab_overview, tab_warning, tab_region, tab_compare, tab_data = st.tabs(
    ["Overview", "Early warning", "Region explorer", "Seasons compared", "Data"])

# --------------------------------------------------------------------------
# Overview
# --------------------------------------------------------------------------

with tab_overview:
    avg = national.mean(numeric_only=True)
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Regions stressed, Jan–Mar", f"{int(nat_sel['regions_stressed'])} of {fao_regions}",
              help="Regions with at least one dekad of ASI above 50% from January to March.")
    c2.metric("Stressed dekads, Jan–Mar", f"{nat_sel['stressed_dekads']:.0f}",
              help=f"Out of {fao_regions * 9} region-dekads.")
    c3.metric("Mean ASI, Jan–Mar", f"{nat_sel['mean_asi_jan_mar']:.1f}%",
              delta=f"{nat_sel['mean_asi_jan_mar'] - avg['mean_asi_jan_mar']:+.1f} pts vs 10-season mean",
              delta_color="inverse")
    c4.metric("Mean rainfall, Oct–Mar", f"{nat_sel['mean_rain_oct_mar_mm']:.0f} mm",
              delta=f"{nat_sel['mean_rain_oct_mar_mm'] - avg['mean_rain_oct_mar_mm']:+.0f} mm vs 10-season mean",
              help="Mean over the 12 regions, including the dry south.")

    left, right = st.columns([3, 2])
    with left:
        metrics = {
            "Mean ASI, January–March (%)": ("asi_jan_mar", (0, 100)),
            "Rainfall, October–March (mm)": ("rain_oct_mar_mm", (0, float(summary["rain_oct_mar_mm"].max()))),
            "Peak NDVI, October–June": ("ndvi_peak", (0, float(summary["ndvi_peak"].max()))),
        }
        label = st.radio("Map", list(metrics), horizontal=True)
        column, zrange = metrics[label]
        st.plotly_chart(charts.region_map(load_geojson(), sel, column, label, zrange), width="stretch")
        st.caption("Grey: no data. FAO publishes no ASI for Laâyoune-Sakia El Hamra or Dakhla-Oued Ed-Dahab.")
    with right:
        st.subheader("Regions stressed, January–March")
        st.plotly_chart(charts.season_bars(national, "regions_stressed", "Regions stressed", season),
                        width="stretch")
        st.subheader("Mean ASI, January–March")
        st.plotly_chart(charts.season_bars(national, "mean_asi_jan_mar", "Mean ASI (%)", season),
                        width="stretch")
    show_table(national.round(1), "Show the season table")

# --------------------------------------------------------------------------
# Early warning
# --------------------------------------------------------------------------

with tab_warning:
    st.subheader(f"Early drought warning, {season}")
    st.write("Regions with ASI above 50% between January and March, driest first. This is the same rule "
             "as `warning.py` (HBase H5 + H7, Couchbase C5), computed here without writing to the databases.")
    warning = data.early_warning(panel, summary, harvest_mmdd)
    w = warning[warning["campaign"] == season].drop(columns="campaign").copy()
    if w.empty:
        st.success(f"No region was stressed between January and March {season[-4:]}.", icon="✅")
    else:
        st.warning(f"{len(w)} region(s) stressed between January and March {season[-4:]}.", icon="⚠️")
        w["drought_flag"] = w["drought_flag"].map({True: "⚠️ Drought season", False: "Not flagged"})
        st.dataframe(w.rename(columns={
            "region_code": "Code", "region_name": "Region", "first_stress": "First stressed dekad",
            "stressed_dekads": "Stressed dekads (of 9)", "weeks_before_harvest": "Weeks before harvest",
            "rain_oct_mar_mm": "Rain Oct–Mar (mm)", "asi_max": "Peak ASI (%)", "drought_flag": "Season flag"}),
            hide_index=True, width="stretch",
            column_config={"Rain Oct–Mar (mm)": st.column_config.NumberColumn(format="%.0f"),
                           "Peak ASI (%)": st.column_config.NumberColumn(format="%.1f")})

    st.subheader("Drought seasons by window")
    st.write("Region-seasons flagged as drought (peak ASI above 50%) with each window. "
             "October–June also catches high ASI at sowing, before the rains settle.")
    compare = pd.DataFrame({
        "Season": seasons,
        **{name: [int(data.season_summary(panel, name).query("campaign == @c")["drought_flag"].sum())
                  for c in seasons] for name in data.FLAG_WINDOWS},
        "Regions stressed Jan–Mar": national["regions_stressed"].astype(int).tolist(),
    })
    st.dataframe(compare, hide_index=True, width="stretch")
    show_table(warning, "Show the warning for every season")

# --------------------------------------------------------------------------
# Region explorer
# --------------------------------------------------------------------------

with tab_region:
    names = data.regions_frame().set_index("code")["name"].to_dict()
    c1, c2 = st.columns([1, 2])
    code = c1.selectbox("Region", list(names), index=list(names).index("CAS"), format_func=lambda c: names[c])
    span = c2.select_slider("Seasons", options=seasons, value=(seasons[-3], seasons[-1]))
    i0, i1 = seasons.index(span[0]), seasons.index(span[1])
    df = panel[(panel["region_code"] == code) & panel["campaign"].isin(seasons[i0:i1 + 1])].sort_values("date")
    st.plotly_chart(charts.region_series(df, names[code]), width="stretch")
    flags = df["quality_flag"].value_counts().to_dict()
    st.caption(f"Quality flags in this range: {flags}. ASI and VHI are missing outside the growing season "
               "(about May to October), and those rows are flagged `gap`.")
    show_table(df[[c for c in df.columns if c not in ("date", "month")]])

# --------------------------------------------------------------------------
# Seasons compared
# --------------------------------------------------------------------------

with tab_compare:
    heat = {
        "Mean ASI, January–March (%)": ("asi_jan_mar", (0, 100)),
        "Stressed dekads, January–March (of 9)": ("stressed_dekads", (0, 9)),
        "Rainfall, October–March (mm)": ("rain_oct_mar_mm", (0, float(summary["rain_oct_mar_mm"].max()))),
        "Peak NDVI, October–June": ("ndvi_peak", (0, float(summary["ndvi_peak"].max()))),
    }
    label = st.selectbox("Heatmap", list(heat))
    column, zrange = heat[label]
    st.plotly_chart(charts.heatmap(summary, column, label, zrange), width="stretch")
    if summary.groupby("region_code")[column].apply(lambda x: x.isna().all()).any():
        st.caption("Regions without any value are left out: FAO publishes no ASI for Laâyoune-Sakia El Hamra "
                   "or Dakhla-Oued Ed-Dahab.")
    show_table(summary.pivot(index="region_name", columns="campaign", values=column).round(2).reset_index())

    st.subheader("Rainfall and greenness")
    st.write("Each dot is one region in one season. In the rain-fed cereal regions, a wetter winter "
             f"gives a greener peak. The selected season ({season}) is labelled.")
    st.plotly_chart(charts.rain_vs_ndvi(summary, season), width="stretch")
    show_table(summary[["campaign", "region_code", "region_name", "rain_oct_mar_mm", "ndvi_peak"]].round(3))

# --------------------------------------------------------------------------
# Data
# --------------------------------------------------------------------------

with tab_data:
    st.subheader("Panel")
    cols = [c for c in panel.columns if c not in ("date", "month")]
    st.dataframe(panel[cols], hide_index=True, width="stretch", height=360)
    st.download_button("Download the panel (CSV)", panel[cols].to_csv(index=False).encode("utf-8"),
                       file_name="agri_panel.csv", mime="text/csv")
    q = panel["quality_flag"].value_counts().rename_axis("quality_flag").reset_index(name="rows")
    st.dataframe(q, hide_index=True)

    st.subheader("Season summaries")
    st.caption(f"One row per region and season, as in the Couchbase `seasons` documents "
               f"(peak ASI window: {flag_window}).")
    st.dataframe(summary.round(3), hide_index=True, width="stretch", height=300)

    if db_seasons is not None:
        st.subheader("Couchbase documents")
        st.caption(f"{len(db_regions)} region profiles and {len(db_seasons)} season documents, as stored.")
        st.dataframe(db_seasons, hide_index=True, width="stretch", height=300)
        st.dataframe(db_regions, hide_index=True, width="stretch")
