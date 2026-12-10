# Oura Work Stress Causer

A whimsical local detective board for Oura stress and heart rate: line up meetings, people, and feature lore to find recurring workplace stress suspects. The body has plenty of plot twists. Data stays in a local SQLite database on your computer.

![The Workday Whodunit sample dashboard](docs/dashboard-preview.png)

## Try the dashboard

You need Python 3.10 or newer. From the repository folder, run one of these launchers:

- macOS / Linux: `./start.sh`
- Windows: double-click `start.bat` (or run it from a terminal)

The first launch creates a `.venv` and installs the dashboard packages. Open [http://localhost:8501](http://localhost:8501) if your browser does not open automatically. Choose **Sample dashboard** to explore a clearly labelled fictional dataset without setting up any accounts.

The dashboard code lives directly in `src/`, with `src/app.py` as its Streamlit entry point. The root `app.py` remains a small compatibility launcher.

## Connect your Oura account

1. Register an OAuth application in the [Oura developer portal](https://developer.ouraring.com/).
2. Set the callback URL to `http://localhost:8765/callback`.
3. Start the dashboard and open **Set up Oura once** in the sidebar. Enter the client ID and secret, then save. Oura app credentials are required once; you do not need to edit `.env` or use a terminal for the dashboard flow.
4. Choose **My Oura data** and click **Sync Oura now**. The first click opens Oura consent in your browser, saves tokens locally, then syncs when you return. Later clicks just sync. Choose a window from 7 to 90 days.

The dashboard launcher installs packages inside `.venv`. The standalone OAuth fetcher also remains available for command-line use. Run `python3 src/fetch_data.py --help` for options. For example:

```bash
python3 src/fetch_data.py --start-date 2026-12-01 --end-date 2026-12-07
python3 src/fetch_data.py --resources heartrate --start-datetime 2026-12-08T09:00:00Z --end-datetime 2026-12-08T17:00:00Z
```

## Connect work context

Connections live in the dashboard sidebar. For each provider, save its app credentials once, click **Connect / reauthorize**, approve access in the browser, choose the repositories or Slack channels you want, and click **Sync**. The sync window is shared with Oura and can be set from 7 to 90 days. Imports run only when you click; there is no background service.

### Google Calendar

1. In Google Cloud, enable the Calendar API and create an OAuth client for a web application. Add this exact authorized redirect URI: `http://localhost:8766/google/callback`.
2. If Google's consent screen is in testing mode, add your Google account as a test user.
3. Expand **Google Calendar** in the dashboard, enter the client ID and secret, save, then connect and sync. The app reads events from your primary calendar using the read-only `calendar.events.readonly` scope, including attendee names where supplied.

To import without OAuth, export a calendar as an `.ics` file or use Google Takeout to download a `.zip`. Expand **Google Calendar**, upload the export under **Import a calendar file**, and click **Import calendar export**. This imports events from the selected past sync window; uploading the same export again updates them.

### GitHub Enterprise Server

1. On your GHE instance, create a GitHub App. Set its callback URL to `http://localhost:8767/github/callback`. Give it **Metadata: read-only** and **Contents: read-only** repository permissions, then install it only on repositories you want included.
2. In the dashboard's **GitHub / GHE** panel, enter your instance URL, app client ID and client secret, and the callback. Save and connect.
3. Load accessible repositories, select the repositories to include, save that selection, and sync. Commit summaries, author names, timestamps, and links are imported. The API is called on your configured instance at `/api/v3`, not github.com.

### Slack

1. Create a Slack app for your workspace. Add these **bot token scopes**: `channels:read`, `channels:history`, `groups:read`, `groups:history`, and `users:read`. Install the app to the workspace.
2. Slack requires an HTTPS redirect. Start an HTTPS tunnel forwarding to `http://localhost:8768` (for example, with Cloudflare Tunnel: `cloudflared tunnel --url http://localhost:8768`). Add the tunnel URL ending in `/slack/callback` to the Slack app's Redirect URLs, and enter that same URL in the dashboard.
3. Save the Slack client ID and secret, connect, then load channels. Invite the bot to each desired channel, select only those channels in the dashboard, and sync.

Slack sync stores message text, author, channel, timestamps, thread replies, and links in the local database. Only selected channels the bot can access are imported. Your workspace admin may need to approve the app or its scopes. Keep the tunnel running while connecting; its temporary URL may change between tunnel sessions.

Google Calendar, GHE, and Slack imports are read-only. The dashboard places imported context beside heart-rate samples; it does not calculate causal attribution. Oura heart-rate samples can have gaps, and Oura stress remains a daily summary.

## Local data and privacy

The app binds to `127.0.0.1` and saves its dashboard database as `oura_work_stress.db` in this folder. Connection credentials and Google/GHE/Slack tokens (`connection_settings.json`), Oura tokens (`token.json`), the SQLite database, and downloaded API responses (`data/`) are excluded from Git. The database may contain health data and names or work topics you enter, so keep it on a device you trust. No app account or hosted backend is involved.

## Stack

- Python + Streamlit for the local dashboard
- SQLite for local Oura samples, meetings, and imported work context
- Pandas + Plotly for charts

## API references

- [Oura API v2 docs](https://api.ouraring.com/v2/docs)
- [Oura OAuth authentication guide](https://cloud.ouraring.com/docs/authentication)
- [Current API and database schema](docs/api-and-database.md)
- [Google OAuth web-server flow](https://developers.google.com/identity/protocols/oauth2/web-server)
- [GitHub Enterprise app setup](https://docs.github.com/en/enterprise-server%403.19/apps/oauth-apps/building-oauth-apps)
- [Slack OAuth installation flow](https://docs.slack.dev/authentication/installing-with-oauth/)
