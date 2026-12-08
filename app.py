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
import streamlit as st

import fetch_data

ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "oura_work_stress.db"
SETTINGS_PATH = ROOT / "connection_settings.json"
TZ = ZoneInfo("Europe/London")

st.set_page_config(page_title="Signal | Oura workday", page_icon="◌", layout="wide")

st.markdown(
    """
    <style>
    :root { --ink:#e8eee9; --muted:#95a39b; --panel:#151d19; --line:#26352d; --lime:#c4f16b; --mint:#70d8b0; --amber:#f2a96e; }
    html, body, [class*="css"] { font-family: Inter, ui-sans-serif, system-ui, sans-serif; }
    .stApp { background: radial-gradient(ellipse at 78% 0%, rgba(75,116,79,.16), transparent 34%), #0c110e; color:var(--ink); }
    [data-testid="stHeader"] { background:transparent; }
    [data-testid="stSidebar"] { background:#101713; border-right:1px solid #223028; }
    [data-testid="stSidebar"] * { color:var(--ink); }
    .block-container { max-width:1420px; padding-top:2.1rem; padding-bottom:3rem; }
    h1,h2,h3 { letter-spacing:-.045em; color:var(--ink); }
    .eyebrow { color:var(--lime); font:500 11px ui-monospace, SFMono-Regular, monospace; letter-spacing:.16em; text-transform:uppercase; }
    .hero-title { font-size:clamp(32px,4vw,54px); font-weight:700; line-height:1.05; letter-spacing:-.06em; margin:.45rem 0 .55rem; }
    .hero-copy { color:var(--muted); font-size:14px; max-width:650px; line-height:1.6; }
    .status-pill { display:inline-flex; align-items:center; gap:8px; border:1px solid #34473a; background:#15221a; border-radius:999px; padding:8px 12px; color:#c9d7cc; font:11px ui-monospace, SFMono-Regular, monospace; }
    .status-dot { width:7px; height:7px; border-radius:50%; background:var(--lime); box-shadow:0 0 12px #c4f16b77; display:inline-block; }
    .section-kicker { color:#92a198; font:500 11px ui-monospace, SFMono-Regular, monospace; letter-spacing:.12em; text-transform:uppercase; margin:1.1rem 0 .55rem; }
    [data-testid="stMetric"] { background:linear-gradient(145deg,#17211b,#121a15); border:1px solid #28372e; border-radius:15px; padding:17px 19px; min-height:120px; }
    [data-testid="stMetricLabel"] { color:#9dac9f; font:11px ui-monospace, SFMono-Regular, monospace; text-transform:uppercase; letter-spacing:.09em; }
    [data-testid="stMetricValue"] { color:#eef3ed; letter-spacing:-.05em; font-weight:700; }
    [data-testid="stMetricDelta"] { font:11px ui-monospace, SFMono-Regular, monospace; }
    [data-testid="stVerticalBlockBorderWrapper"] { border-color:#28372e !important; border-radius:16px !important; background:rgba(19,27,22,.76); }
    div[data-testid="stButton"] button { border-radius:10px; border:1px solid #b7e95f; background:#c4f16b; color:#10170f; font-weight:800; min-height:42px; }
    div[data-testid="stButton"] button:hover { background:#d3ff85; border-color:#d3ff85; color:#10170f; }
    div[data-testid="stFormSubmitButton"] button { border-radius:9px; border:1px solid #b7e95f; background:#c4f16b; color:#10170f; font-weight:800; }
    .stTabs [data-baseweb="tab-list"] { gap:8px; border-bottom:1px solid #26352d; }
    .stTabs [data-baseweb="tab"] { color:#95a39b; font-size:13px; padding:12px 16px; }
    .stTabs [aria-selected="true"] { color:#d5f58e !important; }
    .hint { color:#95a39b; font-size:12px; line-height:1.55; }
    .demo-banner { border:1px solid #5b482c; background:#2b2115; color:#f2c083; padding:10px 14px; border-radius:10px; font:12px ui-monospace, SFMono-Regular, monospace; margin:12px 0 18px; }
    .source-row { display:flex; justify-content:space-between; align-items:center; padding:10px 0; border-bottom:1px solid #26352d; font-size:12px; }
    .source-state { color:#9dac9f; font:10px ui-monospace, SFMono-Regular, monospace; }
    .stCaption { color:#8d9b92 !important; }
    @media (max-width: 760px) { .block-container { padding:1.1rem 1rem 2rem; } .hero-title { font-size:36px; } }
    </style>
    """,
    unsafe_allow_html=True,
)


def load_connection_settings() -> dict[str, str]:
    if not SETTINGS_PATH.exists():
        return {}
    try:
        value = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_connection_settings(settings: dict[str, str]) -> None:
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
        CREATE TABLE IF NOT EXISTS sync_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        """
    )
    conn.commit()
    return conn


def load_records() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, str | None]:
    with connect_db() as conn:
        daily = pd.read_sql_query("SELECT * FROM daily_stress ORDER BY day", conn)
        hr = pd.read_sql_query("SELECT * FROM heart_rate ORDER BY timestamp", conn)
        meetings = pd.read_sql_query("SELECT * FROM meeting_context ORDER BY start_at", conn)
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
            events.append({"id": len(events) + 1, "start_at": datetime.combine(day, start, TZ), "end_at": datetime.combine(day, end, TZ), "people": people, "topic": topic})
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
    fig.add_bar(x=daily["day"], y=daily["stress_high"], name="High stress", marker_color="#f0a36a", opacity=.92,
                 hovertemplate="%{x|%b %d}<br>High stress · %{customdata}<extra></extra>",
                 customdata=[format_minutes(v) for v in daily["stress_high"]])
    fig.add_bar(x=daily["day"], y=daily["recovery_high"], name="High recovery", marker_color="#75d3ad", opacity=.9,
                 hovertemplate="%{x|%b %d}<br>High recovery · %{customdata}<extra></extra>",
                 customdata=[format_minutes(v) for v in daily["recovery_high"]])
    max_value = pd.concat([daily["stress_high"], daily["recovery_high"]]).max(skipna=True)
    max_minutes = max(60, int(max_value) if pd.notna(max_value) else 0)
    tick_step = 15 if max_minutes <= 60 else 30 if max_minutes <= 240 else 60 if max_minutes <= 720 else 120
    tick_values = list(range(0, max_minutes + tick_step, tick_step))
    fig.update_layout(
        barmode="group", height=315, margin=dict(l=10, r=10, t=18, b=5),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color="#aab7ae", family="Inter, system-ui, sans-serif", size=11),
        legend=dict(orientation="h", y=1.13, x=0, bgcolor="rgba(0,0,0,0)"),
        xaxis=dict(showgrid=False, linecolor="#2a382f", tickformat="%b %-d"),
        yaxis=dict(title="time", tickmode="array", tickvals=tick_values,
                   ticktext=[format_minutes(value) for value in tick_values], gridcolor="#25332b", zeroline=False),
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
            line=dict(color="#c7f16d", width=2.4), name="Heart rate",
            fill="tozeroy", fillcolor="rgba(196,241,107,.08)",
            hovertemplate="%{x|%H:%M}<br>%{y:.0f} bpm<extra></extra>",
        ))
    day_meetings = meetings[(meetings["start_at"] < day_end) & (meetings["end_at"] > day_start)] if not meetings.empty else meetings
    for _, meeting in day_meetings.iterrows():
        start, end = max(meeting["start_at"], day_start), min(meeting["end_at"], day_end)
        title = html.escape(str(meeting.get("topic") or "Meeting"))
        fig.add_vrect(x0=start, x1=end, fillcolor="#f0a36a", opacity=.12, line_width=0,
                      annotation_text=title, annotation_position="top left", annotation_font_color="#f0b78d")
    fig.update_layout(
        height=330, autosize=True, margin=dict(l=8, r=8, t=30, b=8),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color="#aab7ae", family="Inter, system-ui, sans-serif", size=11),
        xaxis=dict(range=[day_start, day_end], tickformat="%H:%M", dtick=7_200_000, automargin=True,
                   showgrid=False, linecolor="#2a382f", tickfont=dict(size=10)),
        yaxis=dict(title="bpm", gridcolor="#25332b", zeroline=False),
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


def source_badge(label: str, state: str) -> None:
    st.markdown(f'<div class="source-row"><span>{label}</span><span class="source-state">{state}</span></div>', unsafe_allow_html=True)


# Sidebar: simple launchpad and local-only controls.
with st.sidebar:
    st.markdown('<div class="eyebrow">SIGNAL / LOCAL</div>', unsafe_allow_html=True)
    st.markdown("### Your data, in context")
    view = st.radio("View", ["Sample dashboard", "My Oura data"], label_visibility="collapsed")
    st.markdown('<div class="section-kicker">Connections</div>', unsafe_allow_html=True)
    fetch_data.load_dotenv()
    local_settings = load_connection_settings()
    token_exists = fetch_data.TOKEN_FILE.exists()
    client_id = local_settings.get("oura_client_id") or os.getenv("OURA_CLIENT_ID", "")
    client_secret = local_settings.get("oura_client_secret") or os.getenv("OURA_CLIENT_SECRET", "")
    redirect_uri = local_settings.get("oura_redirect_uri") or os.getenv("OURA_REDIRECT_URI", "http://localhost:8765/callback")
    scopes = local_settings.get("oura_scopes") or os.getenv("OURA_SCOPES", "*")
    credentials_ready = bool(client_id and client_secret and "replace_me" not in (client_id.lower(), client_secret.lower()))
    source_badge("Oura Ring", "TOKEN SAVED" if token_exists else "READY TO CONNECT" if credentials_ready else "SETUP NEEDED")
    source_badge("Google Calendar", "NOT CONNECTED")
    source_badge("GitHub / GHE", "NOT CONNECTED")
    source_badge("Slack", "NOT CONNECTED")

    with st.expander("Set up Oura once", expanded=not credentials_ready):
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
                save_connection_settings({
                    "oura_client_id": entered_client_id.strip(),
                    "oura_client_secret": entered_client_secret.strip(),
                    "oura_redirect_uri": entered_redirect.strip(),
                    "oura_scopes": entered_scopes.strip() or "*",
                })
                st.success("Oura setup saved on this computer.")
                st.rerun()
        st.caption("Credentials are stored in a private local file, excluded from Git. Oura still requires you to create the OAuth app once.")

    st.markdown("<div class='section-kicker'>OTHER CONNECTIONS</div>", unsafe_allow_html=True)
    st.caption("Calendar, GHE and Slack setup will live here too. Their OAuth apps and any required workplace approval still come from those providers.")
    st.markdown("<br>", unsafe_allow_html=True)
    sync_days = st.selectbox("Sync window", [7, 14, 30, 60, 90], index=2, format_func=lambda n: f"Last {n} days")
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
    k4.metric("Meetings in view", f"{len(today_meetings)}", "manual context" if view != "Sample dashboard" else "sample context")

    st.markdown('<div class="section-kicker">THE LAST THREE WEEKS</div>', unsafe_allow_html=True)
    with st.container(border=True):
        st.plotly_chart(make_stress_chart(daily.tail(21)), width="stretch", config={"displayModeBar": False})

    st.markdown('<div class="section-kicker">A DAY, UP CLOSE</div>', unsafe_allow_html=True)
    chart_col, note_col = st.columns([2.1, 1], gap="large")
    with chart_col:
        with st.container(border=True):
            choices = sorted(hr["timestamp"].dt.date.unique(), reverse=True) if not hr.empty else [latest_day]
            day_default = choices[0]
            selected_day = st.date_input("Choose a day", value=day_default, key="hr_day")
            st.plotly_chart(make_hr_chart(hr, meetings, selected_day), width="stretch", config={"displayModeBar": False})
    with note_col:
        with st.container(border=True):
            st.markdown("#### The pulse plot thickens")
            st.markdown("A spike could be a meeting, a sprint to the kettle, or your body freelancing. Shaded blocks show calendar cameos; compare the timestamps and inspect the suspects.")
            st.markdown(f"<div class='section-kicker'>TODAY'S SUSPECTS · {selected_day:%b %d}</div>", unsafe_allow_html=True)
            selected_meetings = meetings[meetings["start_at"].dt.date == selected_day] if not meetings.empty else pd.DataFrame()
            if selected_meetings.empty:
                st.markdown("<div class='hint'>No suspects booked for this day. Add a meeting below and see whether it makes a cameo in the pulse plot.</div>", unsafe_allow_html=True)
            else:
                for _, row in selected_meetings.iterrows():
                    topic_text = html.escape(str(row['topic'] or 'Meeting'))
                    people_text = html.escape(str(row['people'] or 'No attendees listed'))
                    st.markdown(f"**{topic_text}**  <span class='hint'>{as_local(row['start_at']).strftime('%H:%M')}–{as_local(row['end_at']).strftime('%H:%M')} · {people_text}</span>", unsafe_allow_html=True)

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

    st.markdown("<div class='hint'>Exploratory associations only · data stays in this local SQLite database · no calendar, Slack, or GitHub content is connected yet.</div>", unsafe_allow_html=True)
else:
    with st.container(border=True):
        st.markdown("### Your dashboard is ready for data")
        st.markdown("Use **Sync Oura now** in the sidebar. You can explore the layout first with **Sample dashboard**.")

st.markdown("<div style='height:28px'></div><div class='hint' style='font-family:ui-monospace,SFMono-Regular,monospace'>SIGNAL · PRIVATE BY DEFAULT · BUILT FOR EXPLORATION</div>", unsafe_allow_html=True)
