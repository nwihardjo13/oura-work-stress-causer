"""Plotly figures and display formatting for the dashboard."""
from __future__ import annotations

from datetime import date, datetime, time

import pandas as pd
import plotly.graph_objects as go

from .app_config import TZ

def as_local(ts: pd.Timestamp | datetime) -> datetime:
    value = pd.Timestamp(ts).to_pydatetime()
    if value.tzinfo is None:
        return value.replace(tzinfo=TZ)
    return value.astimezone(TZ)

def make_stress_chart(daily: pd.DataFrame) -> go.Figure:
    fig = go.Figure()
    fig.add_bar(x=daily["day"], y=daily["stress_high"], name="High stress", marker_color="#fb7185", opacity=.92,
                 hovertemplate="%{x|%b %d}<br>High stress · %{customdata}<extra></extra>",
                 customdata=[format_minutes(v) for v in daily["stress_high"]])
    fig.add_bar(x=daily["day"], y=daily["recovery_high"], name="High recovery", marker_color="#67e8f9", opacity=.9,
                 hovertemplate="%{x|%b %d}<br>High recovery · %{customdata}<extra></extra>",
                 customdata=[format_minutes(v) for v in daily["recovery_high"]])
    max_value = pd.concat([daily["stress_high"], daily["recovery_high"]]).max(skipna=True)
    # Each Oura daily duration is bounded by one day; cap the scale defensively.
    max_minutes = min(24 * 60, max(60, int(max_value) if pd.notna(max_value) else 0))
    # Use tidy 15–120 minute steps so labels stay useful and never end on odd values.
    nice_steps = [15, 30, 45, 60, 90, 120, 180, 240, 360, 480, 720]
    target_step = max_minutes / 5
    tick_step = next((step for step in nice_steps if step >= target_step), 720)
    axis_max = min(24 * 60, ((max_minutes + tick_step - 1) // tick_step) * tick_step)
    tick_values = list(range(0, axis_max + 1, tick_step))
    tick_labels = []
    for value in tick_values:
        hours, minutes = divmod(value, 60)
        tick_labels.append("0" if value == 0 else f"{value}m" if hours == 0 else f"{hours}h" + (f" {minutes}m" if minutes else ""))
    fig.update_layout(
        barmode="group", height=300, autosize=True, margin=dict(l=58, r=10, t=18, b=12),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color="#adb5c8", family="Inter, system-ui, sans-serif", size=11),
        legend=dict(orientation="h", y=1.13, x=0, bgcolor="rgba(0,0,0,0)"),
        xaxis=dict(showgrid=False, linecolor="#31384b", tickformat="%b %-d", tickmode="auto", nticks=6, automargin=True),
        yaxis=dict(title="duration", range=[0, axis_max], tickmode="array", tickvals=tick_values, ticktext=tick_labels,
                   automargin=True, tickfont=dict(size=10), gridcolor="#282f40", zeroline=False),
        bargap=.28,
    )
    return fig

def make_hr_chart(hr: pd.DataFrame, meetings: pd.DataFrame, selected: date) -> go.Figure:
    # Keep this focused on the workday; users can still choose the date above.
    day_start = datetime.combine(selected, time(7, 0), TZ)
    day_end = datetime.combine(selected, time(19, 0), TZ)
    subset = hr[(hr["timestamp"] >= day_start) & (hr["timestamp"] < day_end)]
    fig = go.Figure()
    if not subset.empty:
        fig.add_trace(go.Scatter(
            x=subset["timestamp"], y=subset["bpm"], mode="lines",
            line=dict(color="#a78bfa", width=2.4), name="Heart rate",
            fill="tozeroy", fillcolor="rgba(167,139,250,.10)",
            hovertemplate="%{x|%H:%M}<br>%{y:.0f} bpm<extra></extra>",
        ))
    day_meetings = meetings[(meetings["start_at"] < day_end) & (meetings["end_at"] > day_start)] if not meetings.empty else meetings
    for index, (_, meeting) in enumerate(day_meetings.iterrows()):
        start, end = max(meeting["start_at"], day_start), min(meeting["end_at"], day_end)
        provider = meeting.get("provider", "manual")
        if provider in {"github", "slack"}:
            if index < 16:
                fig.add_vline(x=start, line_color="#fb7185" if provider == "slack" else "#67e8f9",
                              line_dash="dot", opacity=.55, line_width=1)
            continue
        fig.add_vrect(x0=start, x1=end, fillcolor="#67e8f9", opacity=.12, line_width=0)
    fig.update_layout(
        height=330, autosize=True, margin=dict(l=62, r=8, t=34, b=12),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color="#adb5c8", family="Inter, system-ui, sans-serif", size=11),
        xaxis=dict(range=[day_start, day_end], tickformat="%H:%M", tickmode="auto", nticks=6, automargin=True,
                   showgrid=False, linecolor="#31384b", tickfont=dict(size=10)),
        yaxis=dict(title=dict(text="bpm", standoff=10), automargin=True, gridcolor="#282f40", zeroline=False),
        showlegend=False,
    )
    return fig

def format_minutes(value: float | int | None) -> str:
    if value is None or pd.isna(value):
        return "—"
    minutes = round(float(value))
    if abs(minutes) <= 60:
        return f"{minutes} min"
    hours, remainder = divmod(abs(minutes), 60)
    sign = "-" if minutes < 0 else ""
    return f"{sign}{hours}h" + (f" {remainder}m" if remainder else "")

def metric_delta(daily: pd.DataFrame, column: str) -> str | None:
    if len(daily) < 2:
        return None
    current, previous = daily.iloc[-1][column], daily.iloc[-2][column]
    if pd.isna(current) or pd.isna(previous):
        return None
    change = round(float(current - previous))
    formatted = format_minutes(abs(change))
    if change < 0:
        formatted = f"-{formatted}"
    elif change > 0:
        formatted = f"+{formatted}"
    return f"{formatted} vs prior day"
