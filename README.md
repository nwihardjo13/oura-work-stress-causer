# Oura Work Stress Causer

A whimsical local detective board for Oura stress and heart rate: line up meetings, people, and feature lore to find recurring workplace stress suspects. The body has plenty of plot twists. Data stays in a local SQLite database on your computer.

## Try the dashboard

You need Python 3.10 or newer. From the repository folder, run one of these launchers:

- macOS / Linux: `./start.sh`
- Windows: double-click `start.bat` (or run it from a terminal)

The first launch creates a `.venv` and installs the dashboard packages. Open [http://localhost:8501](http://localhost:8501) if your browser does not open automatically. Choose **Sample dashboard** to explore a clearly labelled fictional dataset without setting up any accounts.

## Connect your Oura account

1. Register an OAuth application in the [Oura developer portal](https://developer.ouraring.com/).
2. Add this exact redirect URI to the application: `http://localhost:8765/callback`.
3. Copy `.env.example` to `.env` and fill in `OURA_CLIENT_ID` and `OURA_CLIENT_SECRET`. The example requests all scopes Oura offers; you can narrow `OURA_SCOPES` if preferred.
4. Start the dashboard and choose **My Oura data**, then click **Sync Oura now**. The first click opens Oura consent in your browser, saves tokens locally, and syncs your data when you return. Later clicks just sync. Choose a window from 7 to 90 days. The dashboard fetches daily stress summaries and timestamped heart-rate samples.

The dashboard launcher installs packages inside `.venv`. The OAuth fetcher itself uses only the Python standard library. You can still run its standalone CLI authorization with `python3 fetch_data.py --auth` (`py fetch_data.py --auth` on Windows); run `python3 fetch_data.py --help` for fetch options. For example:

```bash
python3 fetch_data.py --start-date 2026-12-01 --end-date 2026-12-07
python3 fetch_data.py --resources heartrate --start-datetime 2026-12-08T09:00:00Z --end-datetime 2026-12-08T17:00:00Z
```

## What is connected

The first dashboard version reads Oura daily stress and timestamped heart rate. Until calendar integration is added, you can label meeting times, attendee names or aliases, and feature/topic manually. Google Calendar, GitHub/GHE, and Slack are not connected yet; their status is shown in the dashboard so sample/manual context is not mistaken for imported data.

Oura heart-rate samples are timestamped, but may have gaps and should not be treated as a continuous clinical signal. Oura stress is a daily summary, not an hourly stress score.

## Local data and privacy

The app binds to `127.0.0.1` and saves its dashboard database as `oura_work_stress.db` in this folder. OAuth credentials (`.env`), tokens (`token.json`), the SQLite database, and downloaded API responses (`data/`) are excluded from Git. The database may contain health data and names or work topics you enter, so keep it on a device you trust. No app account or hosted backend is involved.

## Stack

- Python + Streamlit for the local dashboard
- SQLite for local Oura samples and meeting context
- Pandas + Plotly for charts

## API references

- [Oura API v2 docs](https://api.ouraring.com/v2/docs)
- [Oura OAuth authentication guide](https://cloud.ouraring.com/docs/authentication)
