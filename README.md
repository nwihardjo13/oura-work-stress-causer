# Oura Work Stress Causer

A local Python playground for exploring the Oura Cloud API v2 with your own data. It uses Oura's OAuth2 authorization code flow with PKCE, keeps credentials and tokens on your machine, refreshes access tokens when needed, and saves API responses as JSON.

## Setup

1. Register an OAuth application in the [Oura developer portal](https://developer.ouraring.com/).
2. Add this exact redirect URI to the application: `http://localhost:8765/callback`.
3. Copy `.env.example` to `.env` and fill in `OURA_CLIENT_ID` and `OURA_CLIENT_SECRET`.
4. Run the authorization flow:

   ```bash
   python3 fetch_data.py --auth
   ```

   A browser opens for Oura consent. The local callback listens on localhost; tokens are stored in `token.json`.

5. Fetch the default resources:

   ```bash
   python3 fetch_data.py --start-date 2026-12-01 --end-date 2026-12-07
   ```

The script uses only the Python standard library. It does not require pip packages or a virtual environment. Use `--resources daily_sleep daily_activity` to select resources, or `--resources` with no values to list available resources. Date bounds are inclusive.

## OAuth scopes

The example config uses `OURA_SCOPES=*`. This makes the authorization request omit the `scope` parameter, which Oura documents as requesting all scopes available to the app. Oura users can still choose which requested scopes to grant. Set a space-separated list such as `daily personal` to request only selected scopes. If you change scopes, run authorization again:

```bash
python3 fetch_data.py --auth
```

## Credentials and data

`.env`, `token.json`, and downloaded files under `data/` are excluded from Git. Keep them private because they include OAuth credentials, access to health data, or personal health data. Oura refresh tokens are single-use; the script saves each replacement after refreshing.

## API references

- [Oura API v2 docs](https://api.ouraring.com/v2/docs)
- [Oura OAuth authentication guide](https://cloud.ouraring.com/docs/authentication)
