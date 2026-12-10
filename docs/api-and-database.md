# API and database reference

This document describes the provider flows and schema implemented in the local dashboard. Google Calendar, GitHub Enterprise Server, and Slack OAuth credentials and tokens are saved in the private, Git-ignored `connection_settings.json`. Oura tokens remain in `token.json`. All imports are manual, started with dashboard buttons; there is no hosted backend or background worker.

## Oura API

The app uses Oura API v2 collection endpoints with OAuth 2.0 authorization-code flow and PKCE (S256).

| Purpose | Request | Parameters used |
| --- | --- | --- |
| Daily stress and recovery summaries | `GET https://api.ouraring.com/v2/usercollection/daily_stress` | `start_date`, `end_date` (inclusive, `YYYY-MM-DD`) |
| Timestamped heart-rate samples | `GET https://api.ouraring.com/v2/usercollection/heartrate` | `start_datetime`, `end_datetime` (ISO 8601) |

Requests use `Authorization: Bearer <access_token>`. Collection pages are accumulated using Oura's `next_token` query parameter until no next token is returned. Repeated pagination tokens and unsuccessful HTTP responses are treated as errors instead of silently accepting partial results. Oura's `stress_high` and `recovery_high` fields are durations in seconds; the dashboard converts them to rounded minutes before writing the local database. A one-time migration converts existing rows from the previous seconds-as-minutes storage bug. Sync inserts or replaces rows by their stable date or timestamp key.

### Oura OAuth lifecycle

1. The dashboard saves the user's Oura client ID, client secret, callback URL, and scope preference in `connection_settings.json` (or reads the legacy `.env` values).
2. **Sync Oura now** opens `https://developer.ouraring.com/authorize` with `response_type=code`, a random `state`, and a PKCE S256 challenge. The local callback listener validates state before continuing.
3. The authorization code and PKCE verifier are exchanged at `https://api.ouraring.com/oauth/token`.
4. Expiring access tokens are refreshed at the same token endpoint; the replacement is saved immediately because refresh tokens are single-use. If refresh is rejected, the dashboard starts consent again.

The default callback is `http://localhost:8765/callback`. Oura must have that exact callback registered. The dashboard's `*` scope setting means “omit the `scope` parameter,” which asks Oura for all scopes available to that app/user; the literal asterisk is never sent.

## Work-context APIs

OAuth-backed connectors use a local authorization-code callback, validate OAuth `state`, exchange the authorization code from the user's browser, and store the resulting token with app credentials in `connection_settings.json`. Manual Google Calendar file imports do not use OAuth. Credentials and provider content remain on the local computer.

| Provider | Authorization and API | Callback / access requested | Imported data |
| --- | --- | --- | --- |
| Google Calendar API | Google OAuth; `GET https://www.googleapis.com/calendar/v3/calendars/primary/events` | `http://localhost:8766/google/callback`; `calendar.events.readonly` | Primary calendar event title, time window, attendee names/emails, and link |
| Google Calendar file | Local `.ics` or Google Takeout `.zip` upload | None; no OAuth needed | Events in the selected past sync window, including title, time, attendees, and link when present |
| GitHub Enterprise Server | Instance OAuth; REST API at `{instance}/api/v3` | `http://localhost:8767/github/callback`; GitHub App with repository Metadata and Contents read-only permissions, installed only on selected repos | Selected repositories' commit message, author, timestamp, SHA-derived ID, and URL |
| Slack | Slack OAuth v2; `conversations.list`, `conversations.history`, `conversations.replies`, `users.list` | Public HTTPS redirect ending `/slack/callback`, forwarded to local port 8768; bot scopes `channels:read`, `channels:history`, `groups:read`, `groups:history`, `users:read` | Only selected channels the bot has joined; message text, author, channel, timestamp, thread replies, and permalink |

Google Calendar sync reads the primary calendar for the selected 7–90 day window. Google must have Calendar API enabled and the OAuth callback registered. For a consent screen in testing mode, add the account as a test user.

Manual calendar import accepts `.ics` files and `.zip` archives containing `.ics` files. Recurring events are expanded only within the selected past window. Records are saved to `work_context` with provider `google_ical`; stable event keys make repeat uploads update existing records.

For GHE, enter the instance origin (for example `https://ghe.example.com`). The dashboard lists repositories accessible to the GitHub App user token; the user selects which repositories are synced. GitHub App repository permissions should remain read-only.

Slack requires an HTTPS redirect URL. Run an HTTPS tunnel that forwards to `http://localhost:8768`, register its full URL ending `/slack/callback` in Slack, and enter the same URL in the dashboard. Keep the tunnel running during authorization. Slack workspace policy may require admin approval. Invite the bot to each channel before loading/selecting channels. Message text can be sensitive; select only channels needed for the analysis.

Access tokens that include expiry and refresh tokens are refreshed before API calls. APIs are called from the local Python process; no application API routes are exposed. The separate `src/fetch_data.py` Oura CLI writes response JSON to ignored `data/`.

## SQLite schema

The app creates `oura_work_stress.db` in the repository directory. Tables are created by `connect_db()` in `src/data_store.py`.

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

For display, timestamps are parsed as UTC and converted to `Europe/London`. Samples can have gaps; the app does not interpolate them.

### `meeting_context`

| Column | SQLite type | Meaning |
| --- | --- | --- |
| `id` | `INTEGER PRIMARY KEY AUTOINCREMENT` | Local row identifier |
| `start_at` | `TEXT NOT NULL` | Meeting start as ISO 8601 text with timezone offset |
| `end_at` | `TEXT NOT NULL` | Meeting end as ISO 8601 text with timezone offset |
| `people` | `TEXT NOT NULL DEFAULT ''` | User-entered attendee names or local aliases, comma-separated |
| `topic` | `TEXT NOT NULL DEFAULT ''` | User-entered meeting topic or feature label |

This is populated by the dashboard's manual meeting-context form.

### `work_context`

| Column | SQLite type | Meaning |
| --- | --- | --- |
| `provider` | `TEXT NOT NULL` | Source: `google`, `google_ical`, `github`, or `slack` |
| `external_id` | `TEXT NOT NULL` | Provider-derived stable record key |
| `start_at` | `TEXT NOT NULL` | Event/activity time as ISO 8601 text |
| `end_at` | `TEXT NOT NULL` | Event end time; point activities use a short display window |
| `people` | `TEXT NOT NULL DEFAULT ''` | Attendee, commit author, or Slack author |
| `topic` | `TEXT NOT NULL DEFAULT ''` | Event title, repository + commit subject, or channel + message excerpt |
| `details` | `TEXT NOT NULL DEFAULT ''` | Additional local context; Slack message body is retained here |
| `url` | `TEXT NOT NULL DEFAULT ''` | Provider link, when available |
| `synced_at` | `TEXT NOT NULL` | Import timestamp in UTC |

The composite primary key is `(provider, external_id)`, allowing later syncs to update a record in place.

### `sync_meta`

| Column | SQLite type | Meaning |
| --- | --- | --- |
| `key` | `TEXT PRIMARY KEY` | Metadata key; currently `last_sync` for Oura |
| `value` | `TEXT NOT NULL` | Metadata value; Oura `last_sync` is an ISO 8601 UTC timestamp |

## Correlation model

The dashboard overlays Calendar event windows and point-in-time GitHub/Slack activity against Oura heart-rate samples. Daily Oura stress and recovery are shown by date. It does not make causal or statistical attributions. Keep provider records local and choose narrow repository/channel selections.

## Provider documentation

- [Google OAuth web-server flow](https://developers.google.com/identity/protocols/oauth2/web-server) and [Calendar authorization scopes](https://developers.google.com/workspace/calendar/api/auth)
- [GitHub Enterprise Server OAuth apps and GitHub Apps](https://docs.github.com/en/enterprise-server%403.19/apps/oauth-apps/building-oauth-apps)
- [Slack OAuth installation flow](https://docs.slack.dev/authentication/installing-with-oauth/)
