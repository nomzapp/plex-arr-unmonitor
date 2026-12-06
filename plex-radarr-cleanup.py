#!/usr/bin/env python3
"""
Plex -> Radarr watched-movie cleanup (batch version).

For every movie you have WATCHED in Plex, this sets
monitored = False for it in Radarr.

Why: a monitored movie whose file you deleted (e.g. from Plex)
gets downloaded again by Radarr. An unmonitored one does not.

What it NEVER does:
  - Never deletes a movie file, anywhere.
  - Never deletes the movie entry from Radarr.
  - Never touches unwatched movies.

Safety: runs in DRY-RUN mode by default - it only prints what it
would do. Add --live when you are happy with the list it prints.

No Trakt account, API app, or token is needed. It reads watched
status straight from your own Plex server with your Plex token.

Uses only the Python standard library. No pip installs needed.
"""

import json
import sys
import time
import urllib.request
import urllib.error
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONFIG_FILE = HERE / "config.json"
LOG_FILE = HERE / "plex-radarr-cleanup.log"


def log(msg):
    line = time.strftime("%Y-%m-%d %H:%M:%S") + "  " + msg
    print(line)
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def http_json(method, url, headers=None, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    req.add_header("Accept", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req) as resp:
            raw = resp.read().decode()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raw = e.read().decode(errors="replace")
        raise RuntimeError(f"HTTP {e.code} on {method} {url}: {raw}") from e


def extract_ids(item):
    """Pull (tmdb_id, imdb_id) out of a Plex library item."""
    tmdb_id = imdb_id = None
    for g in item.get("Guid") or []:
        gid = g.get("id", "")
        if gid.startswith("tmdb://"):
            try:
                tmdb_id = int(gid.split("://", 1)[1])
            except ValueError:
                pass
        elif gid.startswith("imdb://"):
            imdb_id = gid.split("://", 1)[1]
    if tmdb_id is None and not imdb_id:
        guid = item.get("guid", "")
        if "imdb" in guid and "tt" in guid:
            imdb_id = "tt" + guid.split("tt", 1)[1].split("?")[0].split("/")[0]
    return tmdb_id, imdb_id


def plex_item_ids(cfg, headers, item):
    """IDs for one item; if the listing hid them, fetch the item itself.
    Plex library listings only include the Guid list when asked, and
    even then some items need the full metadata fetch."""
    tmdb_id, imdb_id = extract_ids(item)
    if tmdb_id is None and not imdb_id and item.get("ratingKey"):
        base = cfg["plex_url"].rstrip("/")
        data = http_json("GET", base + f"/library/metadata/{item['ratingKey']}",
                         headers=headers)
        full = data.get("MediaContainer", {}).get("Metadata", [])
        if full:
            tmdb_id, imdb_id = extract_ids(full[0])
    return tmdb_id, imdb_id


def plex_watched_movies(cfg):
    """Return ({tmdb_id: title}, {imdb_ids}, total_watched_seen)."""
    base = cfg["plex_url"].rstrip("/")
    headers = {"X-Plex-Token": cfg["plex_token"]}
    sections = http_json("GET", base + "/library/sections", headers=headers)
    directories = sections.get("MediaContainer", {}).get("Directory", [])

    watched_tmdb, watched_imdb = {}, set()
    watched_seen = 0
    for section in directories:
        if section.get("type") != "movie":
            continue
        key = section["key"]
        start, size = 0, 500
        while True:
            page_headers = dict(headers)
            page_headers["X-Plex-Container-Start"] = str(start)
            page_headers["X-Plex-Container-Size"] = str(size)
            # includeGuids=1 is required, otherwise Plex leaves the
            # TMDb/IMDb Guid list out of library listings entirely.
            data = http_json("GET", base + f"/library/sections/{key}/all?includeGuids=1",
                             headers=page_headers)
            container = data.get("MediaContainer", {})
            items = container.get("Metadata", [])
            for item in items:
                if int(item.get("viewCount", 0)) > 0:
                    watched_seen += 1
                    tmdb_id, imdb_id = plex_item_ids(cfg, headers, item)
                    title = item.get("title", "?")
                    if tmdb_id:
                        watched_tmdb[tmdb_id] = title
                    if imdb_id:
                        watched_imdb.add(imdb_id)
            total = int(container.get("totalSize", len(items)))
            start += len(items)
            if not items or start >= total:
                break
    return watched_tmdb, watched_imdb, watched_seen


def main():
    live = "--live" in sys.argv
    cfg = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))

    watched_tmdb, watched_imdb, watched_seen = plex_watched_movies(cfg)
    log(f"Watched movies in Plex: {watched_seen} seen, "
        f"{len(watched_tmdb)} matched by TMDb, {len(watched_imdb)} by IMDb")

    r_headers = {"X-Api-Key": cfg["radarr_api_key"]}
    radarr_movies = http_json("GET", cfg["radarr_url"].rstrip("/") + "/api/v3/movie",
                              headers=r_headers)
    log(f"Movies in Radarr: {len(radarr_movies)}")

    if not live:
        log("DRY RUN - nothing will be changed. Re-run with --live to apply.")

    unmonitored = 0
    for movie in radarr_movies:
        if not movie.get("monitored"):
            continue
        is_watched = (movie.get("tmdbId") in watched_tmdb
                      or movie.get("imdbId") in watched_imdb)
        if not is_watched:
            continue
        title = movie.get("title", str(movie.get("tmdbId")))
        if live:
            movie["monitored"] = False
            http_json("PUT", cfg["radarr_url"].rstrip("/") + f"/api/v3/movie/{movie['id']}",
                      headers=r_headers, body=movie)
            unmonitored += 1
            log(f"  unmonitored in Radarr: {title}")
        else:
            log(f"  would unmonitor in Radarr: {title}")

    log(f"Done. Unmonitored: {unmonitored}.")


if __name__ == "__main__":
    main()
