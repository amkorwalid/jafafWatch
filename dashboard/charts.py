"""Plotly figures for the dashboard.

Colors follow the dataviz reference palette: series slot 1 (blue) for the data,
slot 2 (orange) only to highlight the selected season, always with a visible
label; magnitudes use the one-hue blue ramp; status red marks the stress
threshold and is always labelled. One y-axis per chart: indicators with
different units are drawn as stacked small multiples, never on a second axis.
"""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from common import ASI_STRESS_THRESHOLD

SERIES_1 = "#257de0"  # blue
SERIES_2 = "#f47230"  # orange: the selected season (always labelled)
CRITICAL = "#dc3c3d"  # status: the stress threshold line (always labelled)
NO_DATA = "#c2c2c2"
SECONDARY_INK = "#666666"
BLUE_RAMP = ["#cce3fd", "#b6d5f8", "#9dc8f7", "#84b9f3", "#6aabf1", "#519ced", "#338ced",
             "#257de0", "#2370cd", "#1b64be", "#1757ac", "#0f4a96", "#0e3d7e"]
SEQUENTIAL = [[i / (len(BLUE_RAMP) - 1), c] for i, c in enumerate(BLUE_RAMP)]
FONT = dict(family='system-ui, -apple-system, "Segoe UI", sans-serif')


def _layout(fig: go.Figure, height: int, **kw) -> go.Figure:
    kw.setdefault("margin", dict(l=8, r=8, t=36, b=8))
    fig.update_layout(height=height, font=FONT, hoverlabel=dict(font=FONT), barcornerradius=4, **kw)
    return fig


def region_map(geojson: dict, summary: pd.DataFrame, metric: str, label: str, zrange: tuple) -> go.Figure:
    """Choropleth of one season. Regions without a value are drawn grey and named in the hover."""
    codes = [f["properties"]["code"] for f in geojson["features"]]
    names = {f["properties"]["code"]: f["properties"]["name"] for f in geojson["features"]}
    fig = go.Figure()
    fig.add_trace(go.Choropleth(  # base layer: every region, so missing ones still show
        geojson=geojson, featureidkey="properties.code", locations=codes, z=[0] * len(codes),
        colorscale=[[0, NO_DATA], [1, NO_DATA]], showscale=False, marker_line_color="white",
        marker_line_width=1, text=[names[c] for c in codes],
        hovertemplate="<b>%{text}</b><br>No data<extra></extra>"))
    s = summary.dropna(subset=[metric])
    fig.add_trace(go.Choropleth(
        geojson=geojson, featureidkey="properties.code", locations=s["region_code"], z=s[metric],
        zmin=zrange[0], zmax=zrange[1], colorscale=SEQUENTIAL, marker_line_color="white", marker_line_width=1,
        text=s["region_name"], colorbar=dict(title=dict(text=label, side="right"), thickness=12, len=0.8),
        hovertemplate="<b>%{text}</b><br>" + label + ": %{z:.1f}<extra></extra>"))
    fig.update_geos(fitbounds="locations", visible=False)
    return _layout(fig, 520, margin=dict(l=0, r=0, t=0, b=0))


def season_bars(national: pd.DataFrame, column: str, label: str, selected: str) -> go.Figure:
    """One bar per season; the selected season in orange with its value labelled."""
    colors = [SERIES_2 if c == selected else SERIES_1 for c in national["campaign"]]
    # Label the selected season, and zeros (an empty bar would look like missing data).
    text = [f"{v:.0f}" if pd.notna(v) and (c == selected or v == 0) else ""
            for c, v in zip(national["campaign"], national[column])]
    fig = go.Figure(go.Bar(x=national["campaign"], y=national[column], marker_color=colors, text=text,
                           textposition="outside", cliponaxis=False, textfont=dict(color=SECONDARY_INK),
                           hovertemplate="%{x}<br>" + label + ": %{y:.1f}<extra></extra>"))
    fig.update_yaxes(title_text=label, rangemode="tozero")
    fig.update_xaxes(title_text=None)
    return _layout(fig, 300, bargap=0.45, showlegend=False)


def region_series(df: pd.DataFrame, region_name: str) -> go.Figure:
    """Small multiples for one region: ASI, VHI, NDVI, rainfall, temperature."""
    panels = [("asi", "ASI (% of cropland)"), ("vhi", "VHI (0–100)"), ("ndvi", "NDVI"),
              ("precip_mm", "Rainfall (mm / dekad)"), ("temp_c", "Temperature (°C)")]
    fig = make_subplots(rows=len(panels), cols=1, shared_xaxes=True, vertical_spacing=0.04,
                        subplot_titles=[t for _, t in panels])
    for i, (col, title) in enumerate(panels, start=1):
        hover = "%{x|%d %b %Y}<br>" + title + ": %{y:.2f}<extra></extra>"
        if col == "precip_mm":
            fig.add_trace(go.Bar(x=df["date"], y=df[col], marker_color=SERIES_1, hovertemplate=hover), row=i, col=1)
        else:
            fig.add_trace(go.Scatter(x=df["date"], y=df[col], mode="lines", line=dict(color=SERIES_1, width=2),
                                     connectgaps=False, hovertemplate=hover), row=i, col=1)
    fig.add_hline(y=ASI_STRESS_THRESHOLD, line=dict(color=CRITICAL, width=1.5), row=1, col=1,
                  annotation_text="Stress threshold 50%", annotation_position="top left",
                  annotation_font=dict(color=SECONDARY_INK, size=11))
    fig.update_yaxes(range=[0, 105], row=1, col=1)
    fig.update_annotations(font_size=12, selector=dict(textangle=None))
    fig.update_layout(title=dict(text=region_name, x=0, font=dict(size=14)), hovermode="x unified")
    return _layout(fig, 900, showlegend=False, bargap=0.1)


def heatmap(summary: pd.DataFrame, column: str, label: str, zrange: tuple) -> go.Figure:
    """Regions × seasons, one-hue ramp; empty cells mean no data."""
    m = summary.pivot(index="region_name", columns="campaign", values=column).dropna(how="all")
    m = m.loc[m.mean(axis=1).sort_values(ascending=False).index]
    fig = go.Figure(go.Heatmap(
        z=m.values, x=m.columns, y=m.index, zmin=zrange[0], zmax=zrange[1], colorscale=SEQUENTIAL,
        xgap=2, ygap=2, colorbar=dict(title=dict(text=label, side="right"), thickness=12),
        hovertemplate="%{y}<br>%{x}<br>" + label + ": %{z:.1f}<extra></extra>"))
    fig.update_yaxes(autorange="reversed")
    return _layout(fig, 460)


def rain_vs_ndvi(summary: pd.DataFrame, selected: str) -> go.Figure:
    """Each dot is one region-season; the selected season in orange, labelled by region code."""
    d = summary.dropna(subset=["rain_oct_mar_mm", "ndvi_peak"])
    other, sel = d[d["campaign"] != selected], d[d["campaign"] == selected]
    hover = ("<b>%{customdata[0]}</b> %{customdata[1]}<br>Rain Oct–Mar: %{x:.0f} mm"
             "<br>Peak NDVI: %{y:.3f}<extra></extra>")
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=other["rain_oct_mar_mm"], y=other["ndvi_peak"], mode="markers", name="Other seasons",
                             marker=dict(color=SERIES_1, size=9, opacity=0.55, line=dict(color="white", width=2)),
                             customdata=other[["region_name", "campaign"]].values, hovertemplate=hover))
    fig.add_trace(go.Scatter(x=sel["rain_oct_mar_mm"], y=sel["ndvi_peak"], mode="markers+text", name=selected,
                             marker=dict(color=SERIES_2, size=11, line=dict(color="white", width=2)),
                             # The driest points sit on top of each other: leave them to the tooltip and table.
                             text=sel["region_code"].where(sel["rain_oct_mar_mm"] >= 30, ""),
                             customdata=sel[["region_name", "campaign"]].values,
                             textposition="top center", textfont=dict(color=SECONDARY_INK, size=11),
                             hovertemplate=hover))
    fig.update_xaxes(title_text="Rainfall, October–March (mm)", rangemode="tozero")
    fig.update_yaxes(title_text="Peak NDVI, October–June")
    return _layout(fig, 460, legend=dict(orientation="h", y=1.08, x=0))
