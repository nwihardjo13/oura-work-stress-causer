"""Local Oura and work-context dashboard."""
from __future__ import annotations

import html
import json
import os
import random
import sqlite3
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st

import fetch_data
import work_connectors

ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "oura_work_stress.db"
SETTINGS_PATH = ROOT / "connection_settings.json"
TZ = ZoneInfo("Europe/London")

st.set_page_config(page_title="Signal | Oura workday", page_icon="◌", layout="wide")

st.markdown(
    """
    <style>
    :root { --ink:#e8eaf0; --muted:#9ba3b5; --panel:#11141c; --line:#2a3040; --cyan:#67e8f9; --violet:#a78bfa; --coral:#fb7185; }
    html, body, [class*="css"] { font-family: Inter, ui-sans-serif, system-ui, sans-serif; }
    .stApp { background: radial-gradient(ellipse at 82% 0%, rgba(124,58,237,.14), transparent 38%), linear-gradient(rgba(120,132,160,.035) 1px,transparent 1px), linear-gradient(90deg,rgba(120,132,160,.035) 1px,transparent 1px), linear-gradient(180deg,#080a0f,#0b0d14 55%,#080a0f); background-size:auto,36px 36px,36px 36px,auto; color:var(--ink); }
    [data-testid="stHeader"] { background:transparent; }
    [data-testid="stSidebar"] { background:#0b0e15; border-right:1px solid #222838; }
    [data-testid="stSidebar"] * { color:var(--ink); }
    .block-container { max-width:1420px; padding-top:2.1rem; padding-bottom:3rem; }
    h1,h2,h3 { letter-spacing:-.045em; color:var(--ink); }
    .eyebrow { color:var(--cyan); font:500 11px ui-monospace, SFMono-Regular, monospace; letter-spacing:.16em; text-transform:uppercase; }
    .hero-title { font-size:clamp(32px,4vw,54px); font-weight:700; line-height:1.05; letter-spacing:-.06em; margin:.45rem 0 .55rem; }
    .hero-copy { color:var(--muted); font-size:14px; max-width:650px; line-height:1.6; }
    .status-pill { display:inline-flex; align-items:center; gap:8px; border:1px solid #354056; background:#131824; border-radius:999px; padding:8px 12px; color:#d7dbea; font:11px ui-monospace, SFMono-Regular, monospace; }
    .status-dot { width:7px; height:7px; border-radius:50%; background:var(--cyan); box-shadow:0 0 12px #67e8f977; display:inline-block; }
    .section-kicker { color:#9ba3b5; font:500 11px ui-monospace, SFMono-Regular, monospace; letter-spacing:.12em; text-transform:uppercase; margin:1.1rem 0 .55rem; }
    [data-testid="stMetric"] { background:linear-gradient(145deg,#141924,#0e1119); border:1px solid #2a3040; border-radius:15px; padding:17px 19px; min-height:120px; }
    [data-testid="stMetricLabel"] { color:#a2abc0; font:11px ui-monospace, SFMono-Regular, monospace; text-transform:uppercase; letter-spacing:.09em; }
    [data-testid="stMetricValue"] { color:#eef0f7; letter-spacing:-.05em; font-weight:700; }
    [data-testid="stMetricDelta"] { font:11px ui-monospace, SFMono-Regular, monospace; }
    [data-testid="stVerticalBlockBorderWrapper"] { border-color:#2a3040 !important; border-radius:16px !important; background:rgba(15,18,27,.88); }
    div[data-testid="stButton"] button { border-radius:10px; border:1px solid #67e8f9; background:#67e8f9; color:#081016; font-weight:800; min-height:42px; }
    div[data-testid="stButton"] button:hover { background:#a5f3fc; border-color:#a5f3fc; color:#081016; }
    div[data-testid="stFormSubmitButton"] button { border-radius:9px; border:1px solid #67e8f9; background:#67e8f9; color:#081016; font-weight:800; }
    .stTabs [data-baseweb="tab-list"] { gap:8px; border-bottom:1px solid #2a3040; }
    .stTabs [data-baseweb="tab"] { color:#9ba3b5; font-size:13px; padding:12px 16px; }
    .stTabs [aria-selected="true"] { color:#67e8f9 !important; }
    .hint { color:#a0a8bb; font-size:12px; line-height:1.55; }
    .demo-banner { border:1px solid #55446f; background:#1c1728; color:#c4b5fd; padding:10px 14px; border-radius:10px; font:12px ui-monospace, SFMono-Regular, monospace; margin:12px 0 18px; }
    .source-row { display:flex; justify-content:space-between; align-items:center; padding:10px 0; border-bottom:1px solid #2a3040; font-size:12px; }
    .source-state { color:#a2abc0; font:10px ui-monospace, SFMono-Regular, monospace; }
    .stCaption { color:#9ba3b5 !important; }
    div[data-testid="stButton"] button:focus-visible, input:focus-visible { outline:2px solid #a78bfa; outline-offset:2px; }
    @media (max-width: 760px) { .block-container { padding:1.1rem 1rem 2rem; } .hero-title { font-size:36px; } }
    </style>
    """,
    unsafe_allow_html=True,
)


def load_connection_settings() -> dict:
    if not SETTINGS_PATH.exists():
        return {}
    try:
        value = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_connection_settings(settings: dict) -> None:
    temporary = SETTINGS_PATH.with_suffix(".tmp")
    temporary.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    temporary.chmod(0o600)
    temporary.replace(SETTINGS_PATH)


def connect_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS daily_stress (
            day TEXT PRIMARY KEY, stress_high INTEGER, recovery_high INTEGER, day_summary TEXT
        );
        CREATE TABLE IF NOT EXISTS heart_rate (
            timestamp TEXT PRIMARY KEY, bpm REAL NOT NULL, source TEXT
        );
        CREATE TABLE IF NOT EXISTS meeting_context (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            start_at TEXT NOT NULL, end_at TEXT NOT NULL,
            people TEXT NOT NULL DEFAULT '', topic TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS work_context (
            provider TEXT NOT NULL, external_id TEXT NOT NULL,
            start_at TEXT NOT NULL, end_at TEXT NOT NULL,
            people TEXT NOT NULL DEFAULT '', topic TEXT NOT NULL DEFAULT '',
            details TEXT NOT NULL DEFAULT '', url TEXT NOT NULL DEFAULT '', synced_at TEXT NOT NULL,
            PRIMARY KEY(provider, external_id)
        );
        CREATE TABLE IF NOT EXISTS sync_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        """
    )
    conn.commit()
    return conn


def load_records() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, str | None]:
    with connect_db() as conn:
        daily = pd.read_sql_query("SELECT * FROM daily_stress ORDER BY day", conn)
        hr = pd.read_sql_query("SELECT * FROM heart_rate ORDER BY timestamp", conn)
        manual = pd.read_sql_query("SELECT 'manual' AS provider, CAST(id AS TEXT) AS external_id, start_at, end_at, people, topic, '' AS details, '' AS url FROM meeting_context", conn)
        imported = pd.read_sql_query("SELECT provider, external_id, start_at, end_at, people, topic, details, url FROM work_context", conn)
        meetings = pd.concat([manual, imported], ignore_index=True).sort_values("start_at") if not manual.empty or not imported.empty else pd.DataFrame(columns=["provider", "external_id", "start_at", "end_at", "people", "topic", "details", "url"])
        row = conn.execute("SELECT value FROM sync_meta WHERE key='last_sync'").fetchone()
    if not daily.empty:
        daily["day"] = pd.to_datetime(daily["day"])
    if not hr.empty:
        hr["timestamp"] = pd.to_datetime(hr["timestamp"], utc=True).dt.tz_convert(TZ)
    if not meetings.empty:
        meetings["start_at"] = pd.to_datetime(meetings["start_at"], utc=True).dt.tz_convert(TZ)
        meetings["end_at"] = pd.to_datetime(meetings["end_at"], utc=True).dt.tz_convert(TZ)
    return daily, hr, meetings, row["value"] if row else None


def fetch_all_pages(resource: str, params: dict[str, str], headers: dict[str, str]) -> list[dict]:
    url = f"{fetch_data.BASE_URL}/{resource}"
    status, payload = fetch_data.fetch_all_pages(url, params, headers)
    if status >= 400:
        detail = payload.get("detail", payload) if isinstance(payload, dict) else payload
        raise RuntimeError(f"{resource}: HTTP {status} — {detail}")
    return payload["data"]


def sync_oura(days: int, client_id: str, client_secret: str) -> tuple[int, int]:
    if not client_id or not client_secret:
        raise RuntimeError("Add OURA_CLIENT_ID and OURA_CLIENT_SECRET to .env first.")
    token = fetch_data.get_access_token(client_id, client_secret)
    headers = {"Authorization": f"Bearer {token}", "User-Agent": "OuraWorkStressCauser/0.1"}
    today = datetime.now(TZ).date()
    start_day = today - timedelta(days=days - 1)
    daily_rows = fetch_all_pages("daily_stress", {"start_date": start_day.isoformat(), "end_date": today.isoformat()}, headers)
    start_dt = datetime.now(timezone.utc) - timedelta(days=days)
    end_dt = datetime.now(timezone.utc)
    hr_rows = fetch_all_pages("heartrate", {"start_datetime": start_dt.isoformat(), "end_datetime": end_dt.isoformat()}, headers)
    stamp = datetime.now(timezone.utc).isoformat()
    with connect_db() as conn:
        conn.executemany(
            "INSERT OR REPLACE INTO daily_stress(day, stress_high, recovery_high, day_summary) VALUES(?,?,?,?)",
            [(r.get("day"), r.get("stress_high"), r.get("recovery_high"), r.get("day_summary")) for r in daily_rows if r.get("day")],
        )
        conn.executemany(
            "INSERT OR REPLACE INTO heart_rate(timestamp, bpm, source) VALUES(?,?,?)",
            [(r.get("timestamp"), r.get("bpm"), r.get("source")) for r in hr_rows if r.get("timestamp") and r.get("bpm") is not None],
        )
        conn.execute("INSERT OR REPLACE INTO sync_meta(key,value) VALUES('last_sync',?)", (stamp,))
    return len(daily_rows), len(hr_rows)


def sample_data() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    today = datetime.now(TZ).date()
    rng = random.Random(19)
    day_rows = []
    for offset in range(20, -1, -1):
        day = today - timedelta(days=offset)
        day_rows.append({"day": pd.Timestamp(day), "stress_high": 35 + rng.randint(0, 85), "recovery_high": 90 + rng.randint(0, 130), "day_summary": "restored"})
    day_rows[-1]["stress_high"] = 72
    day_rows[-1]["recovery_high"] = 118

    events = []
    today_events = [
        (time(9, 30), time(10, 0), "Maya, Chris", "Roadmap review"),
        (time(11, 0), time(11, 45), "Jordan", "Release planning"),
        (time(14, 0), time(14, 30), "Maya, Lee", "Feature: onboarding"),
    ]
    for offset in [3, 1, 0]:
        day = today - timedelta(days=offset)
        for start, end, people, topic in today_events:
            events.append({"id": len(events) + 1, "provider": "sample", "start_at": datetime.combine(day, start, TZ), "end_at": datetime.combine(day, end, TZ), "people": people, "topic": topic})
    hr_rows = []
    for i in range(24 * 12):
        ts = datetime.combine(today, time.min, TZ) + timedelta(minutes=i * 5)
        hour = ts.hour + ts.minute / 60
        baseline = 62 + 4 * (hour / 24) + rng.uniform(-3.5, 3.5)
        for start, end, _, _ in today_events:
            if datetime.combine(today, start, TZ) <= ts <= datetime.combine(today, end, TZ):
                baseline += 13 + rng.uniform(-2, 5)
        hr_rows.append({"timestamp": ts, "bpm": round(baseline, 1), "source": "awake"})
    return pd.DataFrame(day_rows), pd.DataFrame(hr_rows), pd.DataFrame(events)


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
    max_minutes = max(60, int(max_value) if pd.notna(max_value) else 0)
    # Keep the y-axis to about five labels so long durations stay legible.
    tick_step = max(30, ((max_minutes + 149) // 150) * 30)
    tick_values = list(range(0, max_minutes + tick_step, tick_step))
    tick_labels = []
    for value in tick_values:
        hours, minutes = divmod(value, 60)
        tick_labels.append("0" if value == 0 else f"{value}m" if hours == 0 else f"{hours}h" + (f" {minutes}m" if minutes else ""))
    fig.update_layout(
        barmode="group", height=315, autosize=True, margin=dict(l=58, r=10, t=18, b=5),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color="#adb5c8", family="Inter, system-ui, sans-serif", size=11),
        legend=dict(orientation="h", y=1.13, x=0, bgcolor="rgba(0,0,0,0)"),
        xaxis=dict(showgrid=False, linecolor="#31384b", tickformat="%b %-d"),
        yaxis=dict(title="duration", tickmode="array", tickvals=tick_values, ticktext=tick_labels,
                   automargin=True, tickfont=dict(size=10), gridcolor="#282f40", zeroline=False),
        bargap=.28,
    )
    return fig


def make_hr_chart(hr: pd.DataFrame, meetings: pd.DataFrame, selected: date) -> go.Figure:
    # Keep pulse and work context aligned, while giving events their own tidy timeline lanes.
    day_start = datetime.combine(selected, time(7, 0), TZ)
    day_end = datetime.combine(selected, time(19, 0), TZ)
    subset = hr[(hr["timestamp"] >= day_start) & (hr["timestamp"] < day_end)]
    if subset.empty:
        bpm_range = [40, 120]
    else:
        bpm_min, bpm_max = float(subset["bpm"].min()), float(subset["bpm"].max())
        bpm_padding = max(6, (bpm_max - bpm_min) * .15)
        bpm_range = [max(30, bpm_min - bpm_padding), bpm_max + bpm_padding]
    day_events = meetings[(meetings["start_at"] < day_end) & (meetings["end_at"] > day_start)] if not meetings.empty else meetings
    fig = make_subplots(
        rows=2, cols=1, shared_xaxes=True, vertical_spacing=.025,
        row_heights=[.78, .22],
    )
    if not subset.empty:
        fig.add_trace(go.Scatter(
            x=subset["timestamp"], y=subset["bpm"], mode="lines",
            line=dict(color="#a78bfa", width=2.4), name="Heart rate",
            fill="tozeroy", fillcolor="rgba(167,139,250,.10)",
            hovertemplate="%{x|%H:%M}<br>%{y:.0f} bpm<extra></extra>",
        ), row=1, col=1)

    colors = {"calendar": "#67e8f9", "github": "#a78bfa", "slack": "#fb7185"}
    lanes = {"calendar": 0, "github": 1, "slack": 2}
    activity = {"calendar": [], "github": [], "slack": []}
    for lane, tint in ((0, "rgba(103,232,249,.035)"), (1, "rgba(167,139,250,.035)"), (2, "rgba(251,113,133,.035)")):
        fig.add_hrect(y0=lane - .5, y1=lane + .5, fillcolor=tint, line_width=0, layer="below", row=2, col=1)
    for _, event in day_events.iterrows():
        provider = str(event.get("provider", "manual"))
        lane = provider if provider in {"github", "slack"} else "calendar"
        start = max(event["start_at"], day_start)
        end = min(event["end_at"], day_end)
        title = str(event.get("topic") or ("Calendar event" if lane == "calendar" else "Activity"))
        people = str(event.get("people") or "No people listed")
        activity[lane].append((start, end, title, people))

    # Meetings are quiet duration bars; commits and replies are distinct time-stamped marks.
    for start, end, title, people in activity["calendar"]:
        fig.add_trace(go.Scatter(
            x=[start, end], y=[lanes["calendar"]] * 2, mode="lines",
            line=dict(color=colors["calendar"], width=8), name="Calendar",
            customdata=[[title, people], [title, people]],
            hovertemplate="<b>%{customdata[0]}</b><br>%{x|%H:%M}<br>%{customdata[1]}<extra>Calendar</extra>",
            showlegend=False,
        ), row=2, col=1)

    for provider, symbol, name in (("github", "diamond", "GHE"), ("slack", "circle", "Slack")):
        items = activity[provider]
        if items:
            times = [item[0] for item in items]
            offsets = [((index % 5) - 2) * .065 for index in range(len(items))]
            fig.add_trace(go.Scatter(
                x=times, y=[lanes[provider] + offset for offset in offsets], mode="markers", name=name,
                marker=dict(color=colors[provider], size=10, symbol=symbol,
                            line=dict(color="#0b0d14", width=2)),
                customdata=[[item[2], item[3]] for item in items],
                hovertemplate="<b>%{customdata[0]}</b><br>%{x|%H:%M}<br>%{customdata[1]}<extra>" + name + "</extra>",
                showlegend=False,
            ), row=2, col=1)

    fig.update_layout(
        height=370, autosize=True, margin=dict(l=82, r=8, t=12, b=12),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color="#adb5c8", family="Inter, system-ui, sans-serif", size=11),
        hoverlabel=dict(bgcolor="#151925", bordercolor="#343b4f", font_color="#e8eaf0"),
        xaxis=dict(range=[day_start, day_end], showticklabels=False, showgrid=False, zeroline=False),
        xaxis2=dict(range=[day_start, day_end], tickformat="%H:%M", dtick=7_200_000,
                    automargin=True, showgrid=False, linecolor="#31384b", tickfont=dict(size=10)),
        yaxis=dict(title="bpm", range=bpm_range, gridcolor="#282f40", zeroline=False, automargin=True),
        yaxis2=dict(range=[-.55, 2.55], tickmode="array", tickvals=[0, 1, 2],
                    ticktext=["CALENDAR", "GHE", "SLACK"], tickfont=dict(size=9, color="#9ba3b5"),
                    showgrid=False, zeroline=False, showline=False, fixedrange=True),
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


def save_provider_config(provider: str, config: dict) -> None:
    settings = load_connection_settings()
    settings[provider] = config
    save_connection_settings(settings)


def render_provider_connector(provider: str, label: str, days: int) -> None:
    config = load_connection_settings().get(provider, {})
    default_redirect, _ = work_connectors.REDIRECTS[provider]
    connected = bool((config.get("token") or {}).get("access_token"))
    with st.popover(f"{label} · {'CONNECTED' if connected else 'NOT CONNECTED'}"):
        if provider == "google":
            st.caption("In Google Cloud, enable Calendar API and create an OAuth web client. Add this exact redirect URI: http://localhost:8766/google/callback. Requests read-only event access.")
        elif provider == "github":
            st.caption("Create a GitHub App on your GHE instance. Set the callback below, grant Repository Metadata: read-only and Contents: read-only, then install it only on the repositories you want to inspect.")
        else:
            st.caption("Create a Slack app with bot scopes: channels:read, channels:history, groups:read, groups:history, users:read. Slack requires HTTPS: start a tunnel forwarding localhost:8768, add its URL ending /slack/callback to Slack Redirect URLs, then paste that same URL below. Invite the installed bot to channels you want it to read.")

        with st.form(f"{provider}_connection_setup"):
            base_url = ""
            if provider == "github":
                base_url = st.text_input("GitHub Enterprise Server URL", value=config.get("base_url", "https://github.example.com"), placeholder="https://github.company.com")
            client_id = st.text_input("OAuth client ID", value=config.get("client_id", ""))
            client_secret = st.text_input("OAuth client secret", value=config.get("client_secret", ""), type="password")
            redirect_uri = st.text_input("OAuth callback URL", value=config.get("redirect_uri", default_redirect))
            save_setup = st.form_submit_button(f"Save {label} setup")
        if save_setup:
            if not client_id.strip() or not client_secret.strip():
                st.error("Enter the client ID and secret first.")
            elif provider == "github" and not base_url.strip().startswith("https://"):
                st.error("Enter the full secure GHE URL, including https://.")
            elif provider == "slack" and not redirect_uri.strip().startswith("https://"):
                st.error("Slack callback URLs must use HTTPS.")
            else:
                config.update({"client_id": client_id.strip(), "client_secret": client_secret.strip(), "redirect_uri": redirect_uri.strip()})
                if provider == "github":
                    config["base_url"] = base_url.strip().rstrip("/")
                save_provider_config(provider, config)
                st.success(f"{label} setup saved locally.")
                st.rerun()

        config = load_connection_settings().get(provider, {})
        credentials_ready = bool(config.get("client_id") and config.get("client_secret"))
        if st.button("Connect / reauthorize", key=f"{provider}_connect", disabled=not credentials_ready, width="stretch"):
            try:
                with st.spinner(f"Opening {label} authorization…"):
                    token = work_connectors.authorize(provider, config)
                config["token"] = token
                save_provider_config(provider, config)
                st.success(f"{label} connected on this computer.")
                st.rerun()
            except Exception as exc:
                st.error(str(exc))

        connected = bool((config.get("token") or {}).get("access_token"))
        if connected and provider == "github":
            if st.button("Load my accessible repositories", key="github_load_repos"):
                try:
                    access = work_connectors.access_token(provider, config)
                    repositories = work_connectors.github_repositories(access, config)
                    options = [r.get("full_name") for r in repositories if r.get("full_name")]
                    config["repositories_cache"] = options
                    save_provider_config(provider, config)
                    st.session_state["github_repo_options"] = options
                    st.session_state["github_selected_repos"] = [r for r in config.get("selected_repos", []) if r in options]
                except Exception as exc:
                    st.error(str(exc))
            options = st.session_state.get("github_repo_options", [])
            if not options and config.get("repositories_cache"):
                options = config["repositories_cache"]
            if options:
                selected = st.multiselect("Repositories to include", options, default=[r for r in config.get("selected_repos", []) if r in options], key="github_selected_repos")
                if st.button("Save repository selection", key="github_save_repos"):
                    config["selected_repos"] = selected
                    save_provider_config(provider, config)
                    st.success(f"Selected {len(selected)} repositories.")
            elif not config.get("repositories_cache"):
                st.caption("Load repositories after connecting, then choose which ones to sync.")
        elif connected and provider == "slack":
            if st.button("Load channels the app can see", key="slack_load_channels"):
                try:
                    access = work_connectors.access_token(provider, config)
                    available = work_connectors.slack_channels(access)
                    config["channels_cache"] = [{"id": c["id"], "name": c["name"]} for c in available if c.get("is_member")]
                    save_provider_config(provider, config)
                    st.session_state["slack_channel_options"] = config["channels_cache"]
                    selected_ids = {c["id"] for c in config.get("selected_channels", [])}
                    st.session_state["slack_selected_channels"] = [f"#{c['name']}" for c in config["channels_cache"] if c["id"] in selected_ids]
                except Exception as exc:
                    st.error(str(exc))
            options = st.session_state.get("slack_channel_options", config.get("channels_cache", []))
            if options:
                option_names = {f"#{c['name']}": c for c in options}
                saved_names = [f"#{c['name']}" for c in config.get("selected_channels", []) if f"#{c['name']}" in option_names]
                selected_names = st.multiselect("Channels to include", list(option_names), default=saved_names, key="slack_selected_channels")
                if st.button("Save channel selection", key="slack_save_channels"):
                    config["selected_channels"] = [option_names[name] for name in selected_names]
                    save_provider_config(provider, config)
                    st.success(f"Selected {len(selected_names)} channels.")
            elif not config.get("channels_cache"):
                st.caption("After connecting, load channels and select only the ones you want included. The bot must be invited to each channel.")

        if connected and st.button(f"Sync {label} now", key=f"{provider}_sync", width="stretch"):
            try:
                with st.spinner(f"Collecting {label} context…"):
                    access = work_connectors.access_token(provider, config)
                    if provider == "google":
                        records = work_connectors.sync_google(access, days)
                    elif provider == "github":
                        selected_repos = config.get("selected_repos", [])
                        if not selected_repos:
                            raise work_connectors.ConnectorError("Select at least one repository first.")
                        records = work_connectors.sync_github(access, config, days, selected_repos)
                    else:
                        selected_channels = config.get("selected_channels", [])
                        if not selected_channels:
                            raise work_connectors.ConnectorError("Select at least one Slack channel first.")
                        records = work_connectors.sync_slack(access, days, selected_channels)
                    with connect_db() as conn:
                        imported = work_connectors.store_records(conn, records)
                    save_provider_config(provider, config)
                st.success(f"Imported {imported:,} {label} context records.")
            except Exception as exc:
                st.error(str(exc))


# Sidebar: simple launchpad and local-only controls.
with st.sidebar:
    st.markdown('<div class="eyebrow">SIGNAL / LOCAL</div>', unsafe_allow_html=True)
    st.markdown("### Your data, in context")
    st.markdown('<div class="section-kicker">Connections</div>', unsafe_allow_html=True)
    fetch_data.load_dotenv()
    local_settings = load_connection_settings()
    token_exists = fetch_data.TOKEN_FILE.exists()
    client_id = local_settings.get("oura_client_id") or os.getenv("OURA_CLIENT_ID", "")
    client_secret = local_settings.get("oura_client_secret") or os.getenv("OURA_CLIENT_SECRET", "")
    redirect_uri = local_settings.get("oura_redirect_uri") or os.getenv("OURA_REDIRECT_URI", "http://localhost:8765/callback")
    scopes = local_settings.get("oura_scopes") or os.getenv("OURA_SCOPES", "*")
    credentials_ready = bool(client_id and client_secret and "replace_me" not in (client_id.lower(), client_secret.lower()))
    if st.session_state.pop("_select_oura_after_setup", False):
        st.session_state.pop("dashboard_view", None)
    view = st.radio(
        "View", ["Sample dashboard", "My Oura data"],
        index=1 if credentials_ready else 0, key="dashboard_view", label_visibility="collapsed",
    )
    with st.popover(f"Oura Ring · {'CONNECTED' if token_exists else 'NOT CONNECTED'}"):
        st.markdown("Create an OAuth app in the [Oura developer portal](https://developer.ouraring.com/) and set its callback to `http://localhost:8765/callback`.")
        with st.form("oura_connection_setup"):
            entered_client_id = st.text_input("Oura client ID", value=client_id)
            entered_client_secret = st.text_input("Oura client secret", value=client_secret, type="password")
            entered_redirect = st.text_input("Callback URL", value=redirect_uri)
            entered_scopes = st.text_input("Scopes (`*` requests all)", value=scopes)
            save_settings = st.form_submit_button("Save Oura setup")
        if save_settings:
            if not entered_client_id.strip() or not entered_client_secret.strip() or "replace_me" in (entered_client_id.lower(), entered_client_secret.lower()):
                st.error("Enter your Oura client ID and secret first.")
            else:
                updated_settings = load_connection_settings()
                updated_settings.update({
                    "oura_client_id": entered_client_id.strip(),
                    "oura_client_secret": entered_client_secret.strip(),
                    "oura_redirect_uri": entered_redirect.strip(),
                    "oura_scopes": entered_scopes.strip() or "*",
                })
                save_connection_settings(updated_settings)
                st.session_state["_select_oura_after_setup"] = True
                st.success("Oura setup saved on this computer.")
                st.rerun()
        st.caption("Credentials are stored in a private local file, excluded from Git. Oura still requires you to create the OAuth app once.")

    sync_days = st.selectbox("Sync window", [7, 14, 30, 60, 90], index=2, format_func=lambda n: f"Last {n} days")
    for provider, label in (("google", "Google Calendar"), ("github", "GitHub / GHE"), ("slack", "Slack")):
        render_provider_connector(provider, label, sync_days)
    sync_clicked = st.button("Sync Oura now", width="stretch", disabled=not credentials_ready)
    if not credentials_ready:
        st.caption("Save your Oura setup above to enable sync.")
    elif not token_exists:
        st.caption("First sync opens Oura so you can authorize access, then loads your data.")

if sync_clicked:
    try:
        def authorize_oura() -> None:
            fetch_data.authorize(
                client_id,
                client_secret,
                redirect_uri,
                scopes,
            )

        if not token_exists:
            with st.spinner("Opening Oura authorization… finish the consent step in your browser."):
                authorize_oura()

        try:
            with st.spinner("Syncing Oura stress and heart-rate samples…"):
                daily_count, hr_count = sync_oura(sync_days, client_id, client_secret)
        except fetch_data.OuraReauthorizationRequired:
            with st.spinner("Oura needs you to authorize again…"):
                authorize_oura()
            with st.spinner("Syncing Oura stress and heart-rate samples…"):
                daily_count, hr_count = sync_oura(sync_days, client_id, client_secret)

        st.success(f"Synced {daily_count} daily summaries and {hr_count:,} heart-rate samples.")
        st.rerun()
    except Exception as exc:
        st.error(str(exc))

if view == "Sample dashboard":
    daily, hr, meetings = sample_data()
    last_sync = None
else:
    daily, hr, meetings, last_sync = load_records()

# Header
left, right = st.columns([3, 1])
with left:
    st.markdown('<div class="eyebrow">PERSONAL WORKDAY SIGNALS</div>', unsafe_allow_html=True)
    st.markdown('<div class="hero-title">The Workday Whodunit</div>', unsafe_allow_html=True)
    st.markdown('<div class="hero-copy">Which calendar gremlins keep showing up when your pulse gets dramatic? Line up Oura clues with meetings, people and feature lore. Every workday leaves clues; let’s see who keeps making a cameo.</div>', unsafe_allow_html=True)
with right:
    st.markdown("<div style='height:20px'></div>", unsafe_allow_html=True)
    label = "SAMPLE MODE · FICTIONAL DATA" if view == "Sample dashboard" else (f"SYNCED · {last_sync[:16].replace('T',' ')} UTC" if last_sync else "YOUR DATA · NOT SYNCED YET")
    st.markdown(f'<div style="text-align:right"><span class="status-pill"><i class="status-dot"></i>{label}</span></div>', unsafe_allow_html=True)

if view == "Sample dashboard":
    st.markdown('<div class="demo-banner">PREVIEW DATA — readings, meetings and attendees below are fictional. Connect Oura to see your own physiology.</div>', unsafe_allow_html=True)
elif daily.empty and hr.empty:
    st.info("Your local dashboard is ready. Choose **Sync Oura now** in the sidebar to load your stress and heart-rate data.")

if not daily.empty:
    latest = daily.iloc[-1]
    latest_day = pd.Timestamp(latest["day"]).date()
    st.markdown(f'<div class="section-kicker">LATEST OURA DAY · {latest_day:%b %d}</div>', unsafe_allow_html=True)
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("High stress", format_minutes(latest["stress_high"]), metric_delta(daily, "stress_high"))
    k2.metric("High recovery", format_minutes(latest["recovery_high"]), metric_delta(daily, "recovery_high"))
    today_hr = hr[hr["timestamp"].dt.date == latest_day] if not hr.empty and "timestamp" in hr else pd.DataFrame()
    k3.metric("Heart-rate samples", f"{len(today_hr):,}", "5-minute series · gaps possible")
    today_meetings = meetings[meetings["start_at"].dt.date == latest_day] if not meetings.empty else pd.DataFrame()
    k4.metric("Workday clues", f"{len(today_meetings)}", "meetings, commits & replies" if view != "Sample dashboard" else "sample context")

    st.markdown('<div class="section-kicker">THE LAST THREE WEEKS</div>', unsafe_allow_html=True)
    with st.container(border=True):
        st.plotly_chart(make_stress_chart(daily.tail(21)), use_container_width=True, config={"displayModeBar": False})

    st.markdown('<div class="section-kicker">A DAY, UP CLOSE</div>', unsafe_allow_html=True)
    chart_col, note_col = st.columns([2.1, 1], gap="large")
    with chart_col:
        with st.container(border=True):
            choices = sorted(hr["timestamp"].dt.date.unique(), reverse=True) if not hr.empty else [latest_day]
            day_default = choices[0]
            selected_day = st.date_input("Choose a day", value=day_default, key="hr_day")
            st.plotly_chart(make_hr_chart(hr, meetings, selected_day), use_container_width=True, config={"displayModeBar": False})
    with note_col:
        with st.container(border=True):
            st.markdown("#### The pulse plot thickens")
            st.markdown("A spike could be a meeting, a sprint to the kettle, or your body freelancing. The little timeline pins meetings, commits, and replies to the same clock. Hover a mark for its details.")
            st.markdown(f"<div class='section-kicker'>TODAY'S SUSPECTS · {selected_day:%b %d}</div>", unsafe_allow_html=True)
            selected_meetings = meetings[meetings["start_at"].dt.date == selected_day] if not meetings.empty else pd.DataFrame()
            if selected_meetings.empty:
                st.markdown("<div class='hint'>No suspects booked for this day. Add a meeting below and see whether it makes a cameo in the pulse plot.</div>", unsafe_allow_html=True)
            else:
                ordered = selected_meetings.sort_values("start_at")
                for _, row in ordered.head(8).iterrows():
                    topic_text = html.escape(str(row['topic'] or 'Meeting'))
                    people_text = html.escape(str(row['people'] or 'No attendees listed'))
                    provider_label = {"google": "Calendar", "github": "GHE", "slack": "Slack", "manual": "Manual", "sample": "Sample"}.get(row.get("provider", "manual"), "Context")
                    st.markdown(f"**{topic_text}**  <span class='hint'>{as_local(row['start_at']).strftime('%H:%M')} · {provider_label} · {people_text}</span>", unsafe_allow_html=True)
                if len(ordered) > 8:
                    st.caption(f"Plus {len(ordered) - 8} more clues for this day.")

    # This form adds lightweight, private context until calendar sync is configured.
    st.markdown('<div class="section-kicker">ADD A MEETING CONTEXT</div>', unsafe_allow_html=True)
    with st.expander("Label a meeting by people and topic", expanded=(view == "My Oura data")):
        with st.form("meeting_context"):
            c1, c2, c3 = st.columns(3)
            meeting_day = c1.date_input("Date", value=datetime.now(TZ).date())
            start_time = c2.time_input("Start", value=time(10, 0))
            end_time = c3.time_input("End", value=time(10, 30))
            people = st.text_input("People (comma-separated)", placeholder="Names or local aliases")
            topic = st.text_input("Topic / feature", placeholder="e.g. onboarding redesign")
            submitted = st.form_submit_button("Save meeting context")
            if submitted:
                start_at = datetime.combine(meeting_day, start_time, TZ)
                end_at = datetime.combine(meeting_day, end_time, TZ)
                if end_at <= start_at:
                    st.error("End time must be after start time.")
                else:
                    with connect_db() as conn:
                        conn.execute("INSERT INTO meeting_context(start_at,end_at,people,topic) VALUES(?,?,?,?)", (start_at.isoformat(), end_at.isoformat(), people.strip(), topic.strip()))
                    st.success("Meeting context saved locally.")
                    st.rerun()

    st.markdown("<div class='hint'>Exploratory associations only · imported context and Oura samples stay in this local SQLite database.</div>", unsafe_allow_html=True)
else:
    with st.container(border=True):
        st.markdown("### Your dashboard is ready for data")
        st.markdown("Use **Sync Oura now** in the sidebar. You can explore the layout first with **Sample dashboard**.")

st.markdown("<div style='height:28px'></div><div class='hint' style='font-family:ui-monospace,SFMono-Regular,monospace'>SIGNAL · PRIVATE BY DEFAULT · BUILT FOR EXPLORATION</div>", unsafe_allow_html=True)
