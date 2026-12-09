"""Authorize with Oura OAuth2 and fetch selected API v2 resources."""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import secrets
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.request import Request, urlopen

BASE_URL = "https://api.ouraring.com/v2/usercollection"
AUTHORIZE_URL = "https://developer.ouraring.com/authorize"
TOKEN_URL = "https://api.ouraring.com/oauth/token"
TOKEN_FILE = Path("token.json")


class OuraOAuthError(RuntimeError):
    """OAuth setup or token operation failed."""


class OuraReauthorizationRequired(OuraOAuthError):
    """The saved refresh token was rejected and consent must be renewed."""


def load_dotenv() -> None:
    """Load simple KEY=value entries from .env without overriding the shell."""
    env_file = Path(".env")
    if not env_file.exists():
        return
    for raw_line in env_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        os.environ.setdefault(key, value)


def request_json(url: str, *, data: dict | None = None, headers: dict | None = None) -> tuple[int, dict | str]:
    encoded = urlencode(data).encode() if data is not None else None
    request = Request(url, data=encoded, headers=headers or {})
    try:
        with urlopen(request, timeout=30) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        body = error.read().decode("utf-8", errors="replace")
        try:
            return error.code, json.loads(body)
        except json.JSONDecodeError:
            return error.code, body


def fetch_all_pages(url: str, params: dict[str, str], headers: dict[str, str]) -> tuple[int, dict | str]:
    """Fetch every page for a collection endpoint, preserving no partial result on errors."""
    rows: list[dict] = []
    seen_tokens: set[str] = set()
    while True:
        query = urlencode(params)
        page_url = f"{url}?{query}" if query else url
        status, payload = request_json(page_url, headers=headers)
        if status >= 400:
            return status, payload
        if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
            return 502, "Unexpected Oura collection response"
        rows.extend(payload["data"])
        next_token = payload.get("next_token")
        if not next_token:
            return status, {"data": rows}
        if next_token in seen_tokens:
            return 502, "Oura repeated a pagination token"
        seen_tokens.add(next_token)
        params = {**params, "next_token": next_token}


# True means the resource uses daily date parameters; False means no date filter.
RESOURCES = {
    "personal_info": False,
    "daily_sleep": True,
    "daily_readiness": True,
    "daily_activity": True,
    "daily_stress": True,
    "heartrate": "heartrate",
}


def save_token(token: dict) -> None:
    temporary = TOKEN_FILE.with_suffix(".tmp")
    temporary.write_text(json.dumps(token, indent=2) + "\n", encoding="utf-8")
    temporary.chmod(0o600)
    temporary.replace(TOKEN_FILE)


def authorize(client_id: str, client_secret: str, redirect_uri: str, scopes: str) -> None:
    parsed = urlparse(redirect_uri)
    if parsed.scheme != "http" or parsed.hostname not in {"localhost", "127.0.0.1"}:
        raise OuraOAuthError("OURA_REDIRECT_URI must use http://localhost or http://127.0.0.1")
    if not parsed.port or not parsed.path:
        raise OuraOAuthError("OURA_REDIRECT_URI must include a port and callback path")

    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    # Oura requests every available scope when `scope` is omitted; `*` is our
    # convenient local setting and must not be sent literally to the server.
    if scopes.strip() != "*":
        params["scope"] = scopes.strip()
    result: dict[str, str] = {}

    class CallbackHandler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            query = parse_qs(urlparse(self.path).query)
            result.update({key: values[0] for key, values in query.items() if values})
            if query.get("code"):
                body = b"Oura authorized. Return to your dashboard to finish syncing."
            else:
                body = b"Oura authorization did not complete. Return to your dashboard for details."
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):  # noqa: A002
            return

    server = HTTPServer((parsed.hostname, parsed.port), CallbackHandler)
    server.timeout = 180
    print("Opening Oura authorization in your browser...")
    threading.Timer(0.5, lambda: webbrowser.open(f"{AUTHORIZE_URL}?{urlencode(params)}")).start()
    server.handle_request()
    server.server_close()

    if result.get("state") != state:
        raise OuraOAuthError("OAuth state check failed or authorization timed out; try again.")
    if result.get("error"):
        raise OuraOAuthError(f"Oura authorization failed: {result['error']}")
    if not result.get("code"):
        raise OuraOAuthError("Oura did not return an authorization code.")

    status, token = request_json(
        TOKEN_URL,
        data={
            "grant_type": "authorization_code",
            "code": result["code"],
            "redirect_uri": redirect_uri,
            "client_id": client_id,
            "client_secret": client_secret,
            "code_verifier": verifier,
        },
    )
    if status >= 400:
        raise OuraOAuthError(f"OAuth token exchange failed (HTTP {status}): {token}")
    token["expires_at"] = int(time.time()) + int(token.get("expires_in", 0))
    save_token(token)
    print(f"OAuth tokens saved to {TOKEN_FILE} (excluded from Git).")


def get_access_token(client_id: str, client_secret: str) -> str:
    if not TOKEN_FILE.exists():
        raise OuraOAuthError("No OAuth token found. Connect Oura from the dashboard first.")
    token = json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
    if int(token.get("expires_at", 0)) <= int(time.time()) + 60:
        status, refreshed = request_json(
            TOKEN_URL,
            data={
                "grant_type": "refresh_token",
                "refresh_token": token["refresh_token"],
                "client_id": client_id,
                "client_secret": client_secret,
            },
        )
        if status in (400, 401):
            raise OuraReauthorizationRequired(f"Oura rejected the saved refresh token (HTTP {status}); authorize again.")
        if status >= 400:
            raise OuraOAuthError(f"OAuth token refresh failed (HTTP {status}): {refreshed}")
        token = refreshed
        token["expires_at"] = int(time.time()) + int(token.get("expires_in", 0))
        # Oura refresh tokens are single-use, so persist the replacement promptly.
        save_token(token)
    return token["access_token"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--auth", action="store_true", help="Run Oura OAuth2 authorization")
    parser.add_argument("--start-date", help="Inclusive date, YYYY-MM-DD")
    parser.add_argument("--end-date", help="Inclusive date, YYYY-MM-DD")
    parser.add_argument("--start-datetime", help="Heart-rate start timestamp, ISO 8601")
    parser.add_argument("--end-datetime", help="Heart-rate end timestamp, ISO 8601")
    parser.add_argument(
        "--resources", nargs="*", choices=RESOURCES,
        default=["personal_info", "daily_sleep", "daily_readiness", "daily_activity", "daily_stress"],
        help="Resources to fetch (default: all listed resources)",
    )
    parser.add_argument("--output-dir", default="data", help="Where to save JSON (default: data)")
    args = parser.parse_args()
    if args.resources == [] and not args.auth:
        print("Available resources:\n" + "\n".join(f"  {name}" for name in RESOURCES))
        return 0

    load_dotenv()
    client_id = os.getenv("OURA_CLIENT_ID", "")
    client_secret = os.getenv("OURA_CLIENT_SECRET", "")
    if not client_id or not client_secret or "replace_me" in (client_id, client_secret):
        parser.error("Set OURA_CLIENT_ID and OURA_CLIENT_SECRET in .env (see .env.example)")
    if args.auth:
        try:
            authorize(
                client_id, client_secret,
                os.getenv("OURA_REDIRECT_URI", "http://localhost:8765/callback"),
                os.getenv("OURA_SCOPES", "*"),
            )
        except OuraOAuthError as exc:
            parser.exit(1, f"Error: {exc}\n")
        return 0

    try:
        access_token = get_access_token(client_id, client_secret)
    except OuraOAuthError as exc:
        parser.exit(1, f"Error: {exc}\n")
    date_params = {key: value for key, value in (
        ("start_date", args.start_date), ("end_date", args.end_date)
    ) if value}
    datetime_params = {key: value for key, value in (
        ("start_datetime", args.start_datetime), ("end_datetime", args.end_datetime)
    ) if value}
    if "heartrate" in args.resources and not {"start_datetime", "end_datetime"} <= datetime_params.keys():
        parser.error("heartrate requires both --start-datetime and --end-datetime")
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    headers = {"Authorization": f"Bearer {access_token}", "User-Agent": "OuraWorkStressCauser/0.1"}
    failed = False
    for resource in args.resources:
        if resource == "heartrate":
            params = datetime_params
        else:
            params = date_params if RESOURCES[resource] is True else {}
        url = f"{BASE_URL}/{resource}"
        if resource == "personal_info":
            query = urlencode(params)
            personal_info_url = f"{url}?{query}" if query else url
            status, payload = request_json(personal_info_url, headers=headers)
        else:
            status, payload = fetch_all_pages(url, params, headers)
        if status >= 400:
            print(f"{resource}: HTTP {status}: {str(payload)[:500]}")
            failed = True
            continue
        destination = output_dir / f"{resource}.json"
        destination.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        print(f"{resource}: saved {destination}")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
