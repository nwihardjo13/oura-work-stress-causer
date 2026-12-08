# API and database reference

This document describes the integrations and schema implemented in the current local dashboard. Google Calendar, GitHub/GHE, and Slack are shown as connection placeholders; their APIs are not called and their data is not stored yet.

## Oura API

The app uses Oura API v2 collection endpoints with OAuth 2.0 authorization-code flow and PKCE (S256).

| Purpose | Request | Parameters used |
| --- | --- | --- |
| Daily stress and recovery summaries | `GET https://api.ouraring.com/v2/usercollection/daily_stress` | `start_date`, `end_date` (inclusive, `YYYY-MM-DD`) |
| Timestamped heart-rate samples | `GET https://api.ouraring.com/v2/usercollection/heartrate` | `start_datetime`, `end_datetime` (ISO 8601) |

Requests use `Authorization: Bearer <access_token>`. Collection pages are accumulated using Oura's `next_token` query parameter until no next token is returned. Repeated pagination tokens and unsuccessful HTTP responses are treated as errors instead of silently accepting partial results. Sync inserts or replaces rows by their stable date or timestamp key.

### OAuth lifecycle

1. The dashboard saves the user's Oura client ID, client secret, callback URL, and scope preference in the ignored local file `connection_settings.json` (or reads the legacy `.env` values).
2. **Sync Oura now** opens `https://developer.ouraring.com/authorize` with `response_type=code`, a random `state`, and a PKCE S256 challenge. The local callback listener validates state before continuing.
3. The authorization code and PKCE verifier are exchanged at `https://api.ouraring.com/oauth/token`.
4. The access and refresh tokens are stored in `token.json`, excluded from Git. Expiring access tokens are refreshed at the same token endpoint; the replacement is saved immediately because refresh tokens are single-use. If refresh is rejected, the dashboard starts consent again.

The default local callback is `http://localhost:8765/callback`. Oura must have that exact callback registered on the OAuth application. The dashboard's `*` scope setting means “omit the `scope` parameter,” which asks Oura for all scopes available to that app/user; the literal asterisk is never sent. Use a narrower space-separated scope list if preferred. Data access is still subject to the scopes approved by Oura.

The command-line fetcher in `fetch_data.py` also exposes selected resource downloads. It writes response JSON to `data/`, which is ignored by Git. The dashboard itself currently syncs `daily_stress` and `heartrate`.

## SQLite schema

The app creates `oura_work_stress.db` in the repository directory. SQLite tables are created by `connect_db()` in `app.py`.

### `daily_stress`

| Column | SQLite type | Meaning |
| --- | --- | --- |
| `day` | `TEXT PRIMARY KEY` | Oura local calendar date in `YYYY-MM-DD` form |
| `stress_high` | `INTEGER` | Daily high-stress duration in minutes, nullable if absent |
| `recovery_high` | `INTEGER` | Daily high-recovery duration in minutes, nullable if absent |
| `day_summary` | `TEXT` | Oura's summary value, nullable |

### `heart_rate`

| Column | SQLite type | Meaning |
| --- | --- | --- |
| `timestamp` | `TEXT PRIMARY KEY` | Oura sample timestamp as ISO 8601 text (normally UTC with offset) |
| `bpm` | `REAL NOT NULL` | Beats per minute |
| `source` | `TEXT` | Oura sample source, nullable |

For display, timestamps are parsed as UTC and converted to `Europe/London`. The samples may have gaps; the app does not interpolate them.

### `meeting_context`

| Column | SQLite type | Meaning |
| --- | --- | --- |
| `id` | `INTEGER PRIMARY KEY AUTOINCREMENT` | Local row identifier |
| `start_at` | `TEXT NOT NULL` | Meeting start as ISO 8601 text with timezone offset |
| `end_at` | `TEXT NOT NULL` | Meeting end as ISO 8601 text with timezone offset |
| `people` | `TEXT NOT NULL DEFAULT ''` | User-entered attendee names or local aliases, comma-separated |
| `topic` | `TEXT NOT NULL DEFAULT ''` | User-entered meeting topic or feature label |

This table is currently populated by the dashboard's manual meeting-context form. No calendar attendee list is imported.

### `sync_meta`

| Column | SQLite type | Meaning |
| --- | --- | --- |
| `key` | `TEXT PRIMARY KEY` | Metadata key; currently `last_sync` |
| `value` | `TEXT NOT NULL` | Metadata value; `last_sync` is an ISO 8601 UTC timestamp |

## Connector roadmap and correlation model

The app currently correlates visually: heart-rate timestamps are plotted alongside manually entered meeting windows; daily Oura stress and recovery summaries are shown by date. There is no automated causal or statistical attribution.

When connectors are implemented, a practical next step is to normalize Calendar events, GitHub/GHE activity, and explicitly selected Slack metadata into source tables, then derive time-bounded context windows for comparison with Oura samples. Keep raw imported records and provider IDs so syncs can upsert without losing provenance. GHE should accept a configurable server base URL rather than assuming `github.com`. Limit Slack imports to approved channels and only the metadata needed for the user's analysis. Any new tables and OAuth credential handling should be documented here when implemented.

No API routes are currently exposed: Streamlit is the local UI, and the Python app calls Oura directly from the user's machine.
