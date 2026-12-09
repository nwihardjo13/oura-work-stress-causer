"""Shared local paths and timezone settings."""
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "oura_work_stress.db"
SETTINGS_PATH = ROOT / "connection_settings.json"
TZ = ZoneInfo("Europe/London")
