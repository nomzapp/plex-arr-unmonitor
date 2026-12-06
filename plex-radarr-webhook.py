#!/usr/bin/env python3
"""
Plex -> Radarr webhook listener (Plex Pass required for webhooks).

The moment a movie is watched in Plex - played past the watched
threshold OR manually marked as watched - Plex fires a
"media.scrobble" webhook. This listener catches it and, within
seconds, sets monitored = False for that movie in Radarr.

It NEVER deletes a file and NEVER deletes the movie from Radarr.
TV episodes are handled too: when an episode is watched in Plex,
that single episode is unmonitored in Sonarr - the rest of the
season and series stay monitored, so new episodes still download.
(Sonarr needs "sonarr_url" and "sonarr_api_key" in config.json;
without them, episodes are simply skipped.)
No Trakt account or API key is involved anywhere.

It listens on 127.0.0.1 only, so nothing is exposed to your network
or the internet. Plex runs on this same PC, so that is all it needs.

Uses only the Python standard library. No pip installs needed.

Setup:
  1. Put this file in the SAME folder as config.json (shared with
     plex-radarr-cleanup.py).
  2. Start this script:  python plex-radarr-webhook.py
  3. In Plex: Settings -> Webhooks -> Add Webhook ->
        http://localhost:12000
     (use the port from config.json if you changed it)
  4. Test: mark a watched movie as unwatched, then watched again,
     in Plex, and watch this script's log.
  5. Happy? Run it forever with Task Scheduler (At startup) using
     pythonw.exe so it runs silently with no console window.
"""

import json
import threading
import time
import urllib.request
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONFIG_FILE = HERE / "config.json"
LOG_FILE = HERE / "plex-radarr-webhook.log"
_lock = threading.Lock()


def log(msg):
    line = time.strftime("%Y-%m-%d %H:%M:%S") + "  " + msg
    print(line, flush=True)
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def load_config():
    return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))


def http_json(method, url, headers=None, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req) as resp:
            raw = resp.read().decode()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raw = e.read().decode(errors="replace")
        raise RuntimeError(f"HTTP {e.code} on {method} {url}: {raw}") from e


# ------------------------------------------------------------------- Radarr

def radarr_unmonitor(cfg, tmdb_id, imdb_id, title):
    base = cfg["radarr_url"].rstrip("/")
    headers = {"X-Api-Key": cfg["radarr_api_key"]}
    movies = http_json("GET", base + "/api/v3/movie", headers=headers)
    match = None
    for m in movies:
        if tmdb_id and m.get("tmdbId") == tmdb_id:
            match = m
            break
        if imdb_id and m.get("imdbId") == imdb_id:
            match = m
            break
    if match is None:
        log(f"  Not in Radarr, nothing to unmonitor: {title}")
        return
    if not match.get("monitored"):
        log(f"  Already unmonitored in Radarr: {title}")
        return
    match["monitored"] = False
    http_json("PUT", base + f"/api/v3/movie/{match['id']}", headers=headers, body=match)
    log(f"  Unmonitored in Radarr: {title}")


# ------------------------------------------------------------------ Sonarr

_series_cache = {"at": 0.0, "data": None}


def _norm_title(text):
    return " ".join(str(text or "").casefold().split())


def extract_tvdb_id(metadata):
    for g in metadata.get("Guid") or []:
        gid = g.get("id", "")
        if gid.startswith("tvdb://"):
            try:
                return int(gid.split("://", 1)[1])
            except ValueError:
                return None
    return None


def sonarr_series_list(cfg):
    now = time.time()
    if _series_cache["data"] is None or now - _series_cache["at"] > 600:
        base = cfg["sonarr_url"].rstrip("/")
        headers = {"X-Api-Key": cfg["sonarr_api_key"]}
        _series_cache["data"] = http_json("GET", base + "/api/v3/series",
                                           headers=headers)
        _series_cache["at"] = now
    return _series_cache["data"]


def sonarr_unmonitor_episode(cfg, metadata):
    if not cfg.get("sonarr_api_key") or not cfg.get("sonarr_url"):
        log("  Sonarr is not set up in config.json yet - episode skipped.")
        return
    base = cfg["sonarr_url"].rstrip("/")
    headers = {"X-Api-Key": cfg["sonarr_api_key"]}
    show_title = metadata.get("grandparentTitle", "")
    season = metadata.get("parentIndex")
    number = metadata.get("index")
    ep_title = metadata.get("title", "?")
    if isinstance(season, int) and isinstance(number, int):
        label = f"{show_title} S{season:02d}E{number:02d} - {ep_title}"
    else:
        label = f"{show_title} - {ep_title}"
    series = None
    for s in sonarr_series_list(cfg):
        names = [s.get("title", "")] + [a.get("title", "")
                                        for a in s.get("alternateTitles", [])]
        if _norm_title(show_title) in {_norm_title(n) for n in names}:
            series = s
            break
    if series is None:
        log(f"  Series not found in Sonarr: {show_title}")
        return
    episodes = http_json("GET", base + f"/api/v3/episode?seriesId={series['id']}",
                         headers=headers)
    tvdb_id = extract_tvdb_id(metadata)
    ep = None
    if tvdb_id:
        ep = next((e for e in episodes if e.get("tvdbId") == tvdb_id), None)
    if ep is None:
        ep = next((e for e in episodes
                   if e.get("seasonNumber") == season
                   and e.get("episodeNumber") == number), None)
    if ep is None:
        log(f"  Episode not found in Sonarr: {label}")
        return
    if not ep.get("monitored"):
        log(f"  Already unmonitored in Sonarr: {label}")
        return
    try:
        http_json("POST", base + "/api/v3/episode/monitor", headers=headers,
                  body={"episodeIds": [ep["id"]], "monitored": False})
    except Exception:
        ep["monitored"] = False
        http_json("PUT", base + "/api/v3/episode", headers=headers, body=ep)
    log(f"  Unmonitored in Sonarr: {label}")


# ------------------------------------------------------------------- Plex

def extract_payload(body):
    """Plex sends multipart/form-data; the JSON payload is inside it."""
    text = body.decode("utf-8", errors="replace")
    decoder = json.JSONDecoder()
    idx = text.find("{")
    while idx != -1:
        try:
            obj, _ = decoder.raw_decode(text[idx:])
            if isinstance(obj, dict) and "event" in obj:
                return obj
        except json.JSONDecodeError:
            pass
        idx = text.find("{", idx + 1)
    return None


def extract_ids(metadata):
    tmdb_id = imdb_id = None
    for g in metadata.get("Guid") or []:
        gid = g.get("id", "")
        if gid.startswith("tmdb://"):
            try:
                tmdb_id = int(gid.split("://", 1)[1])
            except ValueError:
                pass
        elif gid.startswith("imdb://"):
            imdb_id = gid.split("://", 1)[1]
    if tmdb_id is None and not imdb_id:
        guid = metadata.get("guid", "")
        if "imdb" in guid and "tt" in guid:
            imdb_id = "tt" + guid.split("tt", 1)[1].split("?")[0].split("/")[0]
    return tmdb_id, imdb_id


def handle_body(body):
    payload = extract_payload(body)
    if payload is None:
        log("Webhook received but could not be read - ignored.")
        return
    if payload.get("event") != "media.scrobble":
        log(f"Webhook received: {payload.get('event', '?')} - not a watched event, ignored.")
        return  # play / pause / stop etc. - not our event
    metadata = payload.get("Metadata") or {}
    cfg = load_config()
    if metadata.get("type") == "episode":
        show = metadata.get("grandparentTitle", "?")
        season = metadata.get("parentIndex")
        number = metadata.get("index")
        ep_title = metadata.get("title", "?")
        if isinstance(season, int) and isinstance(number, int):
            label = f"{show} S{season:02d}E{number:02d} - {ep_title}"
        else:
            label = f"{show} - {ep_title}"
        with _lock:
            log(f"Watched episode: {label}")
            try:
                sonarr_unmonitor_episode(cfg, metadata)
            except Exception as e:
                log(f"  Sonarr step failed: {e}")
        return
    if metadata.get("type") != "movie":
        return  # movies and episodes only
    wanted_library = str(cfg.get("movie_library", "")).strip()
    if wanted_library and metadata.get("librarySectionTitle") != wanted_library:
        return
    title = metadata.get("title", "?")
    year = metadata.get("year", "")
    tmdb_id, imdb_id = extract_ids(metadata)
    if tmdb_id is None and not imdb_id:
        log(f"Watched: {title} ({year}) - no TMDb/IMDb ID in the webhook, skipped.")
        return
    with _lock:
        log(f"Watched: {title} ({year})")
        try:
            radarr_unmonitor(cfg, tmdb_id, imdb_id, title)
        except Exception as e:
            log(f"  Radarr step failed: {e}")


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        self.send_response(200)
        self.end_headers()
        threading.Thread(target=handle_body, args=(body,), daemon=True).start()

    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"Plex-Radarr webhook listener is running.")

    def log_message(self, *args):
        pass


def main():
    cfg = load_config()
    port = int(cfg.get("webhook_port", 12000))
    bind = str(cfg.get("bind_address", "127.0.0.1"))
    server = ThreadingHTTPServer((bind, port), Handler)
    log(f"Listening on http://{bind}:{port} - add http://localhost:{port} "
        "as a webhook in Plex (Settings -> Webhooks).")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
