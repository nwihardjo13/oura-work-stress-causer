"""Local Oura and work-context dashboard."""
from __future__ import annotations

import html
import json
import os
from datetime import datetime, time

import pandas as pd
import streamlit as st

import fetch_data
import work_connectors
from calendar_import import CalendarImportError, parse_calendar_export
from app_config import SETTINGS_PATH, TZ
from dashboard_charts import as_local, format_minutes, make_hr_chart, make_stress_chart, metric_delta
from data_store import connect_db, load_records, sample_data, sync_oura

st.set_page_config(page_title="The Workday Whodunit", page_icon="◌", layout="wide")
PLOTLY_ZOOM_CONFIG = {
    "displayModeBar": True,
    "displaylogo": False,
    "modeBarButtons": [["zoomOut2d", "resetScale2d"]],
    "scrollZoom": False,
}

st.markdown(
    """
    <style>
    :root { --ink:#e8eaf0; --muted:#9ba3b5; --panel:#11141c; --line:#2a3040; --cyan:#67e8f9; --violet:#a78bfa; --coral:#fb7185; --action:#2f6972; --action-hover:#377780; }
    html, body, [class*="css"] { font-family: Inter, ui-sans-serif, system-ui, sans-serif; }
    .stApp { background: radial-gradient(ellipse at 82% 0%, rgba(124,58,237,.14), transparent 38%), linear-gradient(rgba(120,132,160,.035) 1px,transparent 1px), linear-gradient(90deg,rgba(120,132,160,.035) 1px,transparent 1px), linear-gradient(180deg,#080a0f,#0b0d14 55%,#080a0f); background-size:auto,36px 36px,36px 36px,auto; color:var(--ink); }
    [data-testid="stHeader"] { background:transparent !important; background-color:transparent !important; backdrop-filter:none !important; border-bottom:1px solid transparent; transition:background .2s ease, backdrop-filter .2s ease, border-color .2s ease; z-index:1000; }
    html.has-scrolled [data-testid="stHeader"], [data-testid="stHeader"].workday-has-scrolled { background:rgba(8,10,15,.94) !important; background-color:rgba(8,10,15,.94) !important; backdrop-filter:blur(14px) !important; border-bottom-color:rgba(42,48,64,.75); }
    [data-testid="stSidebar"] { background:#0b0e15; border-right:1px solid #222838; }
    [data-testid="stSidebar"] * { color:var(--ink); }
    .block-container { max-width:1420px; padding-top:4.25rem; padding-bottom:3rem; }
    h1,h2,h3 { letter-spacing:-.045em; color:var(--ink); }
    .eyebrow { color:var(--cyan); font:500 11px ui-monospace, SFMono-Regular, monospace; letter-spacing:.16em; text-transform:uppercase; }
    .hero-title { font-size:clamp(32px,4vw,54px); font-weight:700; line-height:1.05; letter-spacing:-.06em; margin:.45rem 0 .55rem; }
    .hero-copy { color:var(--muted); font-size:14px; max-width:650px; line-height:1.6; }
    .dashboard-hero { display:grid; grid-template-columns:minmax(0,1fr) minmax(190px,auto); align-items:start; gap:24px; margin-bottom:20px; }
    .hero-main, .hero-meta { min-width:0; }
    .hero-meta { display:flex; justify-content:flex-end; padding-top:8px; }
    .status-pill { display:inline-flex; align-items:center; gap:8px; max-width:100%; box-sizing:border-box; border:1px solid #354056; background:#131824; border-radius:999px; padding:8px 12px; color:#d7dbea; font:11px ui-monospace, SFMono-Regular, monospace; line-height:1.4; white-space:normal; overflow-wrap:anywhere; }
    .status-dot { width:7px; height:7px; border-radius:50%; background:var(--cyan); box-shadow:0 0 12px #67e8f977; display:inline-block; }
    .section-kicker { color:#9ba3b5; font:500 11px ui-monospace, SFMono-Regular, monospace; letter-spacing:.12em; text-transform:uppercase; margin:1.1rem 0 .55rem; }
    [data-testid="stMetric"] { background:linear-gradient(145deg,#141924,#0e1119); border:1px solid #2a3040; border-radius:15px; padding:17px 19px; min-height:120px; }
    [data-testid="stMetricLabel"] { color:#a2abc0; font:11px ui-monospace, SFMono-Regular, monospace; text-transform:uppercase; letter-spacing:.09em; }
    [data-testid="stMetricValue"] { color:#eef0f7; letter-spacing:-.05em; font-weight:700; }
    [data-testid="stMetricDelta"] { font:11px ui-monospace, SFMono-Regular, monospace; }
    [data-testid="stVerticalBlockBorderWrapper"] { border-color:#2a3040 !important; border-radius:16px !important; background:rgba(15,18,27,.88); }
    div[data-testid="stButton"] button { border-radius:10px; border:1px solid var(--action) !important; background:var(--action) !important; color:#f2f5f6 !important; font-weight:800; min-height:42px; }
    div[data-testid="stButton"] button:hover { background:var(--action-hover) !important; border-color:var(--action-hover) !important; color:#f2f5f6 !important; }
    div[data-testid="stFormSubmitButton"] button { border-radius:9px; border:1px solid var(--action) !important; background:var(--action) !important; color:#f2f5f6 !important; font-weight:800; }
    div[data-testid="stFormSubmitButton"] button:hover { background:var(--action-hover) !important; border-color:var(--action-hover) !important; color:#f2f5f6 !important; }
    .stTabs [data-baseweb="tab-list"] { gap:8px; border-bottom:1px solid #2a3040; }
    .stTabs [data-baseweb="tab"] { color:#9ba3b5; font-size:13px; padding:12px 16px; }
    .stTabs [aria-selected="true"] { color:#67e8f9 !important; }
    .hint { color:#a0a8bb; font-size:12px; line-height:1.55; }
    .demo-banner { border:1px solid #55446f; background:#1c1728; color:#c4b5fd; padding:10px 14px; border-radius:10px; font:12px ui-monospace, SFMono-Regular, monospace; margin:12px 0 18px; }
    [data-testid="stExpander"] summary [data-testid="stMarkdownContainer"] { flex:1; min-width:0; }
    [data-testid="stExpander"] summary [data-testid="stMarkdownContainer"] p:has(code) { display:flex; align-items:center; justify-content:space-between; gap:10px; width:100%; margin:0; }
    [data-testid="stExpander"] summary [data-testid="stMarkdownContainer"] code { flex:0 0 auto; color:#a2abc0; background:transparent; border:0; padding:0; font:10px ui-monospace, SFMono-Regular, monospace; white-space:nowrap; }
    .stCaption { color:#9ba3b5 !important; }
    [data-testid="stRadio"] label[data-baseweb="radio"] { align-items:center !important; gap:10px !important; }
    [data-testid="stRadio"] label[data-baseweb="radio"] > div:first-child { width:20px !important; height:20px !important; flex:0 0 20px !important; display:flex !important; align-items:center !important; justify-content:center !important; }
    div[data-testid="stButton"] button:focus-visible, input:focus-visible { outline:2px solid #a78bfa; outline-offset:2px; }
    @media (max-width: 760px) {
      .block-container { padding:4rem 1rem 2rem; }
      .hero-title { font-size:36px; }
      .dashboard-hero { grid-template-columns:minmax(0,1fr); gap:12px; }
      .hero-meta { justify-content:flex-start; padding-top:0; }
      .status-pill { border-radius:12px; }
      [data-testid="stPlotlyChart"] { min-width:0; max-width:100%; }
    }
    </style>
    """,
    unsafe_allow_html=True,
)

st.html("""<script>
(() => {
  if (window.__workdayHeaderScrollV2) {
    window.__workdayHeaderScrollV2();
    return;
  }
  const scrollTargets = new Set();
  const updateHeader = () => {
    const top = Math.max(
      window.scrollY || 0,
      document.scrollingElement?.scrollTop || 0,
      ...Array.from(scrollTargets, (node) => node.scrollTop || 0),
    );
    const scrolled = top > 12;
    document.documentElement.classList.toggle('has-scrolled', scrolled);
    document.querySelectorAll('[data-testid="stHeader"]').forEach((header) => {
      header.classList.toggle('workday-has-scrolled', scrolled);
    });
  };
  const attachScrollTargets = () => {
    const nodes = document.querySelectorAll('body, body *');
    nodes.forEach((node) => {
      const style = window.getComputedStyle(node);
      const isScrollContainer = ['auto', 'scroll', 'overlay'].includes(style.overflowY)
        || ['stMain', 'stAppViewContainer', 'stSidebar'].includes(node.getAttribute('data-testid'));
      if (isScrollContainer && !scrollTargets.has(node)) {
        scrollTargets.add(node);
        node.addEventListener('scroll', updateHeader, { passive: true });
      }
    });
    updateHeader();
  };
  window.__workdayHeaderScrollV2 = attachScrollTargets;
  window.addEventListener('scroll', updateHeader, { passive: true });
  document.addEventListener('scroll', updateHeader, { passive: true, capture: true });
  new MutationObserver(attachScrollTargets).observe(document.documentElement, { childList: true, subtree: true });
  attachScrollTargets();
})();
</script>""", unsafe_allow_javascript=True)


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


def save_provider_config(provider: str, config: dict) -> None:
    settings = load_connection_settings()
    settings[provider] = config
    save_connection_settings(settings)


def render_provider_connector(provider: str, label: str, days: int) -> None:
    config = load_connection_settings().get(provider, {})
    default_redirect, _ = work_connectors.REDIRECTS[provider]
    connected = bool((config.get("token") or {}).get("access_token"))
    credentials_ready = bool(config.get("client_id") and config.get("client_secret"))
    file_imported = False
    if provider == "google":
        with connect_db() as conn:
            file_imported = conn.execute("SELECT 1 FROM work_context WHERE provider='google_ical' LIMIT 1").fetchone() is not None
    state = "CONNECTED" if connected else "FILE IMPORTED" if file_imported else "READY TO CONNECT" if credentials_ready else "NOT CONNECTED"
    with st.expander(f"{label}  `{state}`"):
        if provider == "google":
            st.markdown("**Import a calendar file**")
            st.caption(f"Upload an `.ics` export or Google Takeout `.zip`. It imports the past {days} days and does not need OAuth.")
            import_notice = st.session_state.pop("_google_calendar_import_notice", None)
            if import_notice:
                st.success(import_notice)
            calendar_file = st.file_uploader("Calendar export", type=["ics", "zip"], max_upload_size=20, key="google_calendar_file")
            import_file = st.button("Import calendar export", key="google_calendar_file_import", disabled=calendar_file is None, width="stretch")
            if import_file and calendar_file is not None:
                try:
                    calendar_records = parse_calendar_export(calendar_file.name, calendar_file.getvalue(), days)
                    if not calendar_records:
                        st.info(f"No calendar events found in the past {days} days.")
                    else:
                        with connect_db() as conn:
                            imported = work_connectors.store_records(conn, calendar_records)
                        st.session_state["_google_calendar_import_notice"] = f"Imported {imported:,} calendar events. Re-importing the same export updates existing events."
                        st.rerun()
                except CalendarImportError as exc:
                    st.error(str(exc))
                except Exception as exc:
                    st.error(f"Calendar import failed: {exc}")

            st.caption("OAuth option: enable Calendar API and create a web client in Google Cloud. Add this exact redirect URI: http://localhost:8766/google/callback. Requests read-only event access.")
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
    st.markdown('<div class="eyebrow">LOCAL DASHBOARD</div>', unsafe_allow_html=True)
    st.markdown("### Your connections")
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
    oura_state = "CONNECTED" if token_exists else "READY TO CONNECT" if credentials_ready else "NOT CONNECTED"
    with st.expander(f"Oura Ring  `{oura_state}`"):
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

    sync_options = [7, 14, 30, 60, 90]
    sync_days = int(st.session_state.get("sync_days", 30))
    for provider, label in (("google", "Google Calendar"), ("github", "GitHub / GHE"), ("slack", "Slack")):
        render_provider_connector(provider, label, sync_days)
    sync_days = st.selectbox("Sync window", sync_options, index=sync_options.index(sync_days),
                             format_func=lambda n: f"Last {n} days", key="sync_days")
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
label = "SAMPLE MODE · FICTIONAL DATA"
if view != "Sample dashboard":
    if last_sync:
        synced_at = datetime.fromisoformat(last_sync.replace("Z", "+00:00")).astimezone(TZ)
        label = f"SYNCED · {synced_at:%d %b · %H:%M}"
    else:
        label = "YOUR DATA · NOT SYNCED YET"
st.markdown(
f"""<div class="dashboard-hero">
  <div class="hero-main">
    <div class="eyebrow">PERSONAL WORKDAY SIGNALS</div>
    <div class="hero-title">The Workday Whodunit</div>
    <div class="hero-copy">Which calendar gremlins keep showing up when your pulse gets dramatic? Line up Oura clues with meetings, people and feature lore. Every workday leaves clues; let’s see who keeps making a cameo.</div>
  </div>
  <div class="hero-meta"><span class="status-pill"><i class="status-dot"></i>{html.escape(label)}</span></div>
</div>""",
unsafe_allow_html=True,
)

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
        st.plotly_chart(make_stress_chart(daily.tail(21)), width="stretch", theme=None, config=PLOTLY_ZOOM_CONFIG)

    st.markdown('<div class="section-kicker">A DAY, UP CLOSE</div>', unsafe_allow_html=True)
    chart_col, note_col = st.columns([2.1, 1], gap="large")
    with chart_col:
        with st.container(border=True):
            choices = sorted(hr["timestamp"].dt.date.unique(), reverse=True) if not hr.empty else [latest_day]
            day_default = choices[0]
            selected_day = st.date_input("Choose a day", value=day_default, key="hr_day")
            st.plotly_chart(
                make_hr_chart(hr, meetings, selected_day),
                width="stretch",
                theme=None,
                config=PLOTLY_ZOOM_CONFIG,
            )
    with note_col:
        with st.container(border=True):
            st.markdown("#### The pulse plot thickens")
            st.markdown("A spike could be a meeting, a sprint to the kettle, or your body freelancing. Cyan shading marks meetings; cyan ticks mark GHE pushes, coral ticks mark Slack replies.")
            st.markdown(f"<div class='section-kicker'>TODAY'S SUSPECTS · {selected_day:%b %d}</div>", unsafe_allow_html=True)
            selected_meetings = meetings[meetings["start_at"].dt.date == selected_day] if not meetings.empty else pd.DataFrame()
            if selected_meetings.empty:
                st.markdown("<div class='hint'>No suspects booked for this day. Add a meeting below and see whether it makes a cameo in the pulse plot.</div>", unsafe_allow_html=True)
            else:
                ordered = selected_meetings.sort_values("start_at")
                for _, row in ordered.head(8).iterrows():
                    topic_text = html.escape(str(row['topic'] or 'Meeting'))
                    people_text = html.escape(str(row['people'] or 'No attendees listed'))
                    provider_label = {"google": "Calendar", "google_ical": "Calendar file", "github": "GHE", "slack": "Slack", "manual": "Manual", "sample": "Sample"}.get(row.get("provider", "manual"), "Context")
                    st.markdown(f"**{topic_text}**  <span class='hint'>{as_local(row['start_at']).strftime('%H:%M')} · {provider_label} · {people_text}</span>", unsafe_allow_html=True)
                if len(ordered) > 8:
                    st.caption(f"Plus {len(ordered) - 8} more clues for this day.")
            st.markdown("<div style='height:24px'></div>", unsafe_allow_html=True)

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

st.markdown("<div style='height:28px'></div><div class='hint' style='font-family:ui-monospace,SFMono-Regular,monospace'>PRIVATE BY DEFAULT · BUILT FOR EXPLORATION</div>", unsafe_allow_html=True)
