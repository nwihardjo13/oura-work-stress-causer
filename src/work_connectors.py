"""Local OAuth and read-only work-context imports for Calendar, GitHub, and Slack."""
from __future__ import annotations

import json
import secrets
import threading
import time as time_module
import webbrowser
from datetime import date, datetime, time as datetime_time, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo


class ConnectorError(RuntimeError):
    pass


REDIRECTS = {
    "google": ("http://localhost:8766/google/callback", 8766),
    "github": ("http://localhost:8767/github/callback", 8767),
    # Slack requires HTTPS. A local HTTPS tunnel should forward this path to port 8768.
    "slack": ("https://YOUR-HTTPS-TUNNEL/slack/callback", 8768),
}
GOOGLE_SCOPE = "https://www.googleapis.com/auth/calendar.events.readonly"
SLACK_SCOPES = "channels:read,channels:history,groups:read,groups:history,users:read"


def _json_request(url: str, *, method: str = "GET", headers: dict | None = None, data: dict | None = None) -> dict | list:
    body = json.dumps(data).encode() if data is not None else None
    request = Request(url, data=body, method=method, headers={"Accept": "application/json", **(headers or {})})
    for attempt in range(5):
        try:
            with urlopen(request, timeout=45) as response:
                result = json.loads(response.read().decode("utf-8"))
            break
        except HTTPError as exc:
            if exc.code == 429 and attempt < 4:
                try:
                    delay = min(60, max(1, int(exc.headers.get("Retry-After", "2"))))
                except ValueError:
                    delay = 2
                time_module.sleep(delay)
                continue
            message = exc.read().decode("utf-8", errors="replace")
            raise ConnectorError(f"Provider API returned HTTP {exc.code}: {message[:500]}") from exc
        except (OSError, json.JSONDecodeError) as exc:
            raise ConnectorError(f"Provider request failed: {exc}") from exc
    if isinstance(result, dict) and result.get("ok") is False:
        raise ConnectorError(f"Slack API error: {result.get('error', 'unknown_error')}")
    return result


def _oauth_form(url: str, fields: dict[str, str]) -> dict:
    body = urlencode(fields).encode()
    request = Request(url, data=body, headers={"Accept": "application/json", "Content-Type": "application/x-www-form-urlencoded"})
    try:
        result = json.loads(urlopen(request, timeout=45).read().decode("utf-8"))
    except HTTPError as exc:
        message = exc.read().decode("utf-8", errors="replace")
        raise ConnectorError(f"OAuth exchange failed (HTTP {exc.code}): {message[:500]}") from exc
    except (OSError, json.JSONDecodeError) as exc:
        raise ConnectorError(f"OAuth exchange failed: {exc}") from exc
    if result.get("ok") is False or result.get("error"):
        raise ConnectorError(f"OAuth exchange failed: {result.get('error', 'unknown error')}")
    return result


def authorize(provider: str, config: dict[str, str]) -> dict:
    """Run an interactive local callback flow and return the provider token response."""
    default_uri, port = REDIRECTS[provider]
    redirect_uri = config.get("redirect_uri", default_uri).strip()
    parsed = urlparse(redirect_uri)
    if not parsed.path:
        raise ConnectorError("The callback URL must include a path.")
    if provider in {"google", "github"} and (parsed.scheme != "http" or parsed.hostname not in {"localhost", "127.0.0.1"}):
        raise ConnectorError("Use the local callback URL shown in the setup panel.")
    if provider in {"google", "github"} and parsed.port != port:
        raise ConnectorError(f"The local callback must use port {port}.")
    if provider == "slack" and (parsed.scheme != "https" or "YOUR-HTTPS-TUNNEL" in parsed.netloc):
        raise ConnectorError("Set the Slack callback to your HTTPS tunnel URL and forward it to localhost:8768.")

    client_id = config.get("client_id", "").strip()
    client_secret = config.get("client_secret", "").strip()
    if not client_id or not client_secret:
        raise ConnectorError("Save the client ID and secret first.")
    state = secrets.token_urlsafe(32)
    if provider == "google":
        auth_url = "https://accounts.google.com/o/oauth2/v2/auth"
        token_url = "https://oauth2.googleapis.com/token"
        params = {"response_type": "code", "client_id": client_id, "redirect_uri": redirect_uri,
                  "scope": GOOGLE_SCOPE, "state": state, "access_type": "offline", "prompt": "consent"}
    elif provider == "github":
        base = config.get("base_url", "").strip().rstrip("/")
        if not base.startswith(("https://", "http://")):
            raise ConnectorError("Enter the full GitHub Enterprise Server URL, including https://.")
        auth_url = f"{base}/login/oauth/authorize"
        token_url = f"{base}/login/oauth/access_token"
        params = {"response_type": "code", "client_id": client_id, "redirect_uri": redirect_uri, "state": state}
    else:
        auth_url = "https://slack.com/oauth/v2/authorize"
        token_url = "https://slack.com/api/oauth.v2.access"
        params = {"client_id": client_id, "redirect_uri": redirect_uri, "state": state, "scope": SLACK_SCOPES}

    result: dict[str, str] = {}

    class CallbackHandler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            request_url = urlparse(self.path)
            query = parse_qs(request_url.query)
            if request_url.path != parsed.path:
                self.send_error(404)
                return
            result.update({key: values[0] for key, values in query.items() if values})
            body = b"Authorization received. Return to the dashboard to finish connecting."
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):  # noqa: A002
            return

    try:
        server = HTTPServer(("127.0.0.1", port), CallbackHandler)
    except OSError as exc:
        raise ConnectorError(f"Could not open local callback port {port}: {exc}") from exc
    server.timeout = 240
    threading.Timer(0.5, lambda: webbrowser.open(f"{auth_url}?{urlencode(params)}")).start()
    server.handle_request()
    server.server_close()
    if result.get("state") != state:
        raise ConnectorError("Authorization timed out or the OAuth state check failed. Try again.")
    if result.get("error"):
        raise ConnectorError(f"Authorization failed: {result['error']}")
    code = result.get("code")
    if not code:
        raise ConnectorError("The provider did not return an authorization code.")
    fields = {"grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri,
              "client_id": client_id, "client_secret": client_secret}
    if provider == "google":
        fields["access_type"] = "offline"
    token = _oauth_form(token_url, fields)
    token["expires_at"] = int(time_module.time()) + int(token.get("expires_in", 0)) if token.get("expires_in") else 0
    return token


def access_token(provider: str, config: dict[str, str]) -> str:
    token = config.get("token") or {}
    access = token.get("access_token")
    expires_at = int(token.get("expires_at") or 0)
    if not access:
        raise ConnectorError("Connect this service from the dashboard first.")
    if expires_at and expires_at <= int(time_module.time()) + 60:
        refresh = token.get("refresh_token")
        if not refresh:
            raise ConnectorError("The saved token expired. Use Connect again to reauthorize.")
        client_id, client_secret = config["client_id"], config["client_secret"]
        if provider == "google":
            url = "https://oauth2.googleapis.com/token"
        elif provider == "github":
            url = f"{config['base_url'].rstrip('/')}/login/oauth/access_token"
        else:
            url = "https://slack.com/api/oauth.v2.access"
        new_token = _oauth_form(url, {"grant_type": "refresh_token", "refresh_token": refresh,
                                      "client_id": client_id, "client_secret": client_secret})
        if not new_token.get("refresh_token"):
            new_token["refresh_token"] = refresh
        new_token["expires_at"] = int(time_module.time()) + int(new_token.get("expires_in", 0)) if new_token.get("expires_in") else 0
        config["token"] = new_token
        access = new_token.get("access_token")
    return access


def _api(url: str, token: str, *, params: dict | None = None, github: bool = False) -> dict | list:
    if params:
        url += ("&" if "?" in url else "?") + urlencode(params)
    headers = {"Authorization": f"Bearer {token}"}
    if github:
        headers.update({"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"})
    return _json_request(url, headers=headers)


def _pages(url: str, token: str, params: dict, *, github: bool = False, key: str = "items") -> list[dict]:
    rows = []
    while True:
        page = _api(url, token, params=params, github=github)
        batch = page if isinstance(page, list) else page.get(key, [])
        rows.extend(batch)
        if len(batch) < int(params.get("per_page", 100)) or len(rows) >= 5000:
            return rows
        params = {**params, "page": int(params.get("page", 1)) + 1}


def sync_google(token: str, days: int) -> list[dict]:
    start = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat().replace("+00:00", "Z")
    end = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    url = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
    rows, page_token = [], None
    while True:
        params = {"timeMin": start, "timeMax": end, "singleEvents": "true", "orderBy": "startTime", "maxResults": 2500}
        if page_token:
            params["pageToken"] = page_token
        page = _api(url, token, params=params)
        rows.extend(page.get("items", []))
        page_token = page.get("nextPageToken")
        if not page_token:
            break
    output = []
    for event in rows:
        start_value = event.get("start", {}).get("dateTime") or event.get("start", {}).get("date")
        end_value = event.get("end", {}).get("dateTime") or event.get("end", {}).get("date")
        if not start_value or not end_value or event.get("status") == "cancelled":
            continue
        if len(start_value) == 10:
            local_tz = ZoneInfo("Europe/London")
            start_value = datetime.combine(date.fromisoformat(start_value), datetime_time.min, local_tz).isoformat()
            end_value = datetime.combine(date.fromisoformat(end_value), datetime_time.min, local_tz).isoformat()
        attendees = [a.get("displayName") or a.get("email") for a in event.get("attendees", []) if a.get("displayName") or a.get("email")]
        output.append({"provider": "google", "external_id": event.get("id", ""), "start_at": start_value,
                       "end_at": end_value, "people": ", ".join(attendees), "topic": event.get("summary") or "Calendar event",
                       "details": "", "url": event.get("htmlLink", "")})
    return output


def github_api_root(config: dict[str, str]) -> str:
    base = config["base_url"].rstrip("/")
    return base if base.endswith("/api/v3") else base + "/api/v3"


def github_repositories(token: str, config: dict[str, str]) -> list[dict]:
    root = github_api_root(config)
    return _pages(f"{root}/user/repos", token, {"per_page": 100, "page": 1, "sort": "pushed", "affiliation": "owner,collaborator,organization_member"}, github=True)


def sync_github(token: str, config: dict[str, str], days: int, selected_repos: list[str]) -> list[dict]:
    root = github_api_root(config)
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat().replace("+00:00", "Z")
    until = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    output = []
    for repo in selected_repos:
        owner, name = repo.split("/", 1)
        url = f"{root}/repos/{owner}/{name}/commits"
        commits = _pages(url, token, {"per_page": 100, "page": 1, "since": since, "until": until}, github=True, key="")
        for commit in commits:
            inner = commit.get("commit", {})
            author = commit.get("author") or {}
            timestamp = (inner.get("author") or inner.get("committer") or {}).get("date")
            if not timestamp:
                continue
            output.append({"provider": "github", "external_id": f"{repo}:{commit.get('sha')}",
                           "start_at": timestamp, "end_at": timestamp, "people": author.get("login", ""),
                           "topic": f"{repo}: {(inner.get('message') or 'Commit').splitlines()[0][:180]}",
                           "details": (inner.get("message") or "")[:2000], "url": commit.get("html_url", "")})
    return output


def slack_channels(token: str) -> list[dict]:
    rows, cursor = [], None
    while True:
        params = {"limit": 200, "types": "public_channel,private_channel"}
        if cursor:
            params["cursor"] = cursor
        page = _api("https://slack.com/api/conversations.list", token, params=params)
        rows.extend(page.get("channels", []))
        cursor = (page.get("response_metadata") or {}).get("next_cursor")
        if not cursor:
            return rows


def sync_slack(token: str, days: int, channels: list[dict]) -> list[dict]:
    oldest = str((datetime.now(timezone.utc) - timedelta(days=days)).timestamp())
    latest = str(datetime.now(timezone.utc).timestamp())
    output, user_names = [], {}
    users, cursor = [], None
    while True:
        params = {"limit": 200}
        if cursor:
            params["cursor"] = cursor
        page = _api("https://slack.com/api/users.list", token, params=params)
        users.extend(page.get("members", []))
        cursor = (page.get("response_metadata") or {}).get("next_cursor")
        if not cursor:
            break
    for user in users:
        user_names[user.get("id", "")] = user.get("real_name") or user.get("name") or user.get("id", "")
    for channel in channels:
        channel_id, channel_name = channel["id"], channel["name"]
        messages, cursor = [], None
        while True:
            params = {"channel": channel_id, "oldest": oldest, "latest": latest, "inclusive": "true", "limit": 200}
            if cursor:
                params["cursor"] = cursor
            page = _api("https://slack.com/api/conversations.history", token, params=params)
            messages.extend(page.get("messages", []))
            cursor = (page.get("response_metadata") or {}).get("next_cursor")
            if not cursor:
                break
        expanded = {m.get("ts"): m for m in messages if m.get("ts")}
        for parent in messages:
            if parent.get("reply_count", 0) <= 0 or not parent.get("ts"):
                continue
            replies, cursor = [], None
            while True:
                params = {"channel": channel_id, "ts": parent["ts"], "limit": 200}
                if cursor:
                    params["cursor"] = cursor
                page = _api("https://slack.com/api/conversations.replies", token, params=params)
                replies.extend(page.get("messages", []))
                cursor = (page.get("response_metadata") or {}).get("next_cursor")
                if not cursor:
                    break
            expanded.update({m.get("ts"): m for m in replies if m.get("ts")})
        for message in expanded.values():
            try:
                timestamp = datetime.fromtimestamp(float(message["ts"]), timezone.utc)
            except (KeyError, ValueError, OSError):
                continue
            if not message.get("user") or timestamp.timestamp() < float(oldest):
                continue
            text = (message.get("text") or "").strip()
            output.append({"provider": "slack", "external_id": f"{channel_id}:{message['ts']}",
                           "start_at": timestamp.isoformat(), "end_at": (timestamp + timedelta(minutes=1)).isoformat(),
                           "people": user_names.get(message.get("user", ""), message.get("user", "")),
                           "topic": f"#{channel_name}: {text[:180] or 'Slack reply'}", "details": text[:4000],
                           "url": f"https://slack.com/archives/{channel_id}/p{message['ts'].replace('.', '')}"})
    return output


def store_records(conn, records: list[dict]) -> int:
    conn.executemany("""INSERT INTO work_context(provider, external_id, start_at, end_at, people, topic, details, url, synced_at)
        VALUES(:provider,:external_id,:start_at,:end_at,:people,:topic,:details,:url,:synced_at)
        ON CONFLICT(provider, external_id) DO UPDATE SET start_at=excluded.start_at,end_at=excluded.end_at,
        people=excluded.people,topic=excluded.topic,details=excluded.details,url=excluded.url,synced_at=excluded.synced_at""",
        [{**row, "synced_at": datetime.now(timezone.utc).isoformat()} for row in records])
    return len(records)
