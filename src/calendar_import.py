"""Import local iCalendar exports into the dashboard's work-context store."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from hashlib import sha256
from io import BytesIO
from pathlib import PurePosixPath
from zipfile import BadZipFile, ZipFile
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import recurring_ical_events
from icalendar import Calendar

from app_config import TZ

MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_ARCHIVE_BYTES = 40 * 1024 * 1024
MAX_CALENDAR_FILES = 20


class CalendarImportError(ValueError):
    """An uploaded calendar export could not be imported."""


def _calendar_files(filename: str, content: bytes) -> list[tuple[str, bytes]]:
    if len(content) > MAX_UPLOAD_BYTES:
        raise CalendarImportError("Calendar uploads must be 20 MB or smaller.")
    suffix = PurePosixPath(filename).suffix.lower()
    if suffix == ".ics":
        return [(filename, content)]
    if suffix != ".zip":
        raise CalendarImportError("Choose an .ics calendar file or a .zip export.")

    try:
        with ZipFile(BytesIO(content)) as archive:
            files = [item for item in archive.infolist() if not item.is_dir() and item.filename.lower().endswith(".ics")]
            if not files:
                raise CalendarImportError("That ZIP does not contain any .ics calendar files.")
            if len(files) > MAX_CALENDAR_FILES:
                raise CalendarImportError(f"A ZIP can contain up to {MAX_CALENDAR_FILES} calendar files.")
            if sum(item.file_size for item in files) > MAX_ARCHIVE_BYTES:
                raise CalendarImportError("The uncompressed calendar files in that ZIP exceed 40 MB.")
            return [(item.filename, archive.read(item)) for item in files]
    except BadZipFile as exc:
        raise CalendarImportError("That file is not a valid ZIP archive.") from exc


def _event_datetime(value: date | datetime, default_tz: ZoneInfo) -> datetime:
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=default_tz)
        return value.astimezone(TZ)
    return datetime.combine(value, time.min, TZ)


def _attendees(event) -> str:
    values = event.get("ATTENDEE", [])
    if not isinstance(values, list):
        values = [values]
    names = []
    for attendee in values:
        display_name = attendee.params.get("CN") if hasattr(attendee, "params") else None
        name = str(display_name or attendee).removeprefix("mailto:").strip()
        if name and name not in names:
            names.append(name)
    return ", ".join(names)


def _calendar_timezone(calendar) -> ZoneInfo:
    name = calendar.get("X-WR-TIMEZONE")
    if name:
        try:
            return ZoneInfo(str(name))
        except ZoneInfoNotFoundError:
            pass
    return TZ


def parse_calendar_export(
    filename: str,
    content: bytes,
    days: int,
    *,
    now: datetime | None = None,
) -> list[dict[str, str]]:
    """Return events in the selected past window as work-context records."""
    if days < 1:
        raise ValueError("The calendar window must be at least one day.")
    now_utc = now or datetime.now(timezone.utc)
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=timezone.utc)
    now_utc = now_utc.astimezone(timezone.utc)
    window_start = now_utc - timedelta(days=days)
    records = []

    for calendar_name, calendar_bytes in _calendar_files(filename, content):
        try:
            calendar = Calendar.from_ical(calendar_bytes)
            default_tz = _calendar_timezone(calendar)
            source_events = list(calendar.walk("VEVENT"))
            recurring_uids = {
                str(event.get("UID"))
                for event in source_events
                if event.get("UID") and any(event.get(key) for key in ("RRULE", "RDATE", "RECURRENCE-ID"))
            }
            occurrences = recurring_ical_events.of(calendar).between(window_start, now_utc)
        except Exception as exc:
            raise CalendarImportError(f"Could not read {calendar_name}: {exc}") from exc

        for event in occurrences:
            if str(event.get("STATUS", "")).upper() == "CANCELLED":
                continue
            start_property = event.get("DTSTART")
            if start_property is None:
                continue
            start_value = start_property.dt
            start_at = _event_datetime(start_value, default_tz)

            end_property = event.get("DTEND")
            if end_property is not None:
                end_at = _event_datetime(end_property.dt, default_tz)
            else:
                duration_property = event.get("DURATION")
                duration = duration_property.dt if duration_property is not None else None
                if duration is None:
                    duration = timedelta(days=1) if isinstance(start_value, date) and not isinstance(start_value, datetime) else timedelta(minutes=30)
                end_at = start_at + duration
            if end_at <= start_at:
                continue

            uid = str(event.get("UID") or sha256(event.to_ical()).hexdigest())
            external_id = f"{uid}:{start_at.isoformat()}" if uid in recurring_uids else uid
            title = str(event.get("SUMMARY") or "Calendar event").strip() or "Calendar event"
            url = str(event.get("URL", "")).strip()
            records.append({
                "provider": "google_ical",
                "external_id": external_id,
                "start_at": start_at.isoformat(),
                "end_at": end_at.isoformat(),
                "people": _attendees(event),
                "topic": title,
                "details": "",
                "url": url,
            })

    return records
