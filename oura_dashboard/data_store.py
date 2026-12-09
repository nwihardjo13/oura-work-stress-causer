"""Local persistence, sample fixtures, and Oura data synchronization."""
from __future__ import annotations

import random
import sqlite3
from datetime import datetime, time, timedelta, timezone

import pandas as pd

from . import fetch_data
from .app_config import DB_PATH, TZ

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
    # Previous dashboard versions stored Oura's raw seconds in minute-labelled columns.
    migration = conn.execute("SELECT value FROM sync_meta WHERE key='stress_units_seconds_to_minutes_v1'").fetchone()
    if migration is None:
        conn.execute("UPDATE daily_stress SET stress_high=ROUND(stress_high / 60.0) WHERE stress_high IS NOT NULL")
        conn.execute("UPDATE daily_stress SET recovery_high=ROUND(recovery_high / 60.0) WHERE recovery_high IS NOT NULL")
        conn.execute("INSERT INTO sync_meta(key,value) VALUES('stress_units_seconds_to_minutes_v1','done')")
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

def oura_duration_minutes(seconds: int | float | None) -> int | None:
    if seconds is None:
        return None
    value = float(seconds)
    if not 0 <= value <= 86_400:
        raise ValueError(f"Oura returned an invalid daily duration: {seconds!r} seconds")
    return round(value / 60)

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
            [(r.get("day"), oura_duration_minutes(r.get("stress_high")), oura_duration_minutes(r.get("recovery_high")), r.get("day_summary")) for r in daily_rows if r.get("day")],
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
