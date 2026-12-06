#!/usr/bin/env python3
"""
Plex -> Sonarr watched-episode cleanup (batch version).

For every TV episode you have WATCHED in Plex, this sets
monitored = False for that episode in Sonarr.

Why: a monitored episode whose file you deleted gets downloaded
again by Sonarr (it sits in Wanted -> Missing). An unmonitored
one does not. This is the TV twin of plex-radarr-cleanup.py -
e.g. it stops old Flash seasons from coming back.

What it NEVER does:
  - Never deletes an episode file, anywhere.
  - Never deletes a series or episode entry from Sonarr.
  - Never touches unwatched episodes, or unmonitors a whole
    season/series - watched episodes only, one by one.

Safety: runs in DRY-RUN mode by default - it only prints what it
would do. Add --live when you are happy with the list it prints.

Reads watched status straight from your own Plex server and uses
your Sonarr API key from the shared config.json:
    "sonarr_url": "http://localhost:8989",
    "sonarr_api_key": "..."   (Sonarr -> Settings -> General)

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
LOG_FILE = HERE / "plex-sonarr-cleanup.log"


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


def norm_title(text):
    return " ".join(str(text or "").casefold().split())


def guid_id(item, scheme):
    for g in item.get("Guid") or []:
        gid = g.get("id", "")
        if gid.startswith(scheme + "://"):
            try:
                return int(gid.split("://", 1)[1])
            except ValueError:
                return None
    return None


def plex_section_items(cfg, headers, key, type_id):
    """All items of one type (2=show, 4=episode) in a library section."""
    base = cfg["plex_url"].rstrip("/")
    out, start, size = [], 0, 500
    while True:
        page_headers = dict(headers)
        page_headers["X-Plex-Container-Start"] = str(start)
        page_headers["X-Plex-Container-Size"] = str(size)
        data = http_json("GET", base + f"/library/sections/{key}/all"
                                       f"?type={type_id}&includeGuids=1",
                         headers=page_headers)
        container = data.get("MediaContainer", {})
        items = container.get("Metadata", [])
        out.extend(items)
        total = int(container.get("totalSize", len(items)))
        start += len(items)
        if not items or start >= total:
            return out


def plex_watched_episodes(cfg):
    """Watched episodes, each tagged with its show's title + TVDB id."""
    headers = {"X-Plex-Token": cfg["plex_token"]}
    base = cfg["plex_url"].rstrip("/")
    sections = http_json("GET", base + "/library/sections", headers=headers)
    directories = sections.get("MediaContainer", {}).get("Directory", [])

    watched = []
    for section in directories:
        if section.get("type") != "show":
            continue
        key = section["key"]
        shows = {}
        for show in plex_section_items(cfg, headers, key, 2):
            shows[str(show.get("ratingKey"))] = {
                "title": show.get("title", ""),
                "tvdb": guid_id(show, "tvdb"),
            }
        for ep in plex_section_items(cfg, headers, key, 4):
            if int(ep.get("viewCount", 0)) <= 0:
                continue
            show = shows.get(str(ep.get("grandparentRatingKey")), {})
            watched.append({
                "show_title": show.get("title") or ep.get("grandparentTitle", ""),
                "show_tvdb": show.get("tvdb"),
                "season": ep.get("parentIndex"),
                "number": ep.get("index"),
                "title": ep.get("title", "?"),
                "tvdb": guid_id(ep, "tvdb"),
            })
    return watched


def sonarr_unmonitor(cfg, episode_ids):
    base = cfg["sonarr_url"].rstrip("/")
    headers = {"X-Api-Key": cfg["sonarr_api_key"]}
    for i in range(0, len(episode_ids), 500):
        chunk = episode_ids[i:i + 500]
        try:
            http_json("POST", base + "/api/v3/episode/monitor",
                      headers=headers,
                      body={"episodeIds": chunk, "monitored": False})
        except Exception:
            # Fallback for Sonarr builds without the bulk endpoint:
            # update one episode at a time.
            for ep_id in chunk:
                episodes = http_json("GET", base + f"/api/v3/episode/{ep_id}",
                                     headers=headers)
                episodes["monitored"] = False
                http_json("PUT", base + "/api/v3/episode",
                          headers=headers, body=episodes)


def main():
    live = "--live" in sys.argv
    cfg = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    if not cfg.get("sonarr_api_key") or not cfg.get("sonarr_url"):
        log("Sonarr is not in config.json yet. Add sonarr_url and "
            "sonarr_api_key (Sonarr -> Settings -> General) and re-run.")
        return

    watched = plex_watched_episodes(cfg)
    log(f"Watched episodes in Plex: {len(watched)}")

    s_headers = {"X-Api-Key": cfg["sonarr_api_key"]}
    s_base = cfg["sonarr_url"].rstrip("/")
    series_list = http_json("GET", s_base + "/api/v3/series", headers=s_headers)
    log(f"Series in Sonarr: {len(series_list)}")
    by_tvdb, by_title = {}, {}
    for s in series_list:
        if s.get("tvdbId"):
            by_tvdb[s["tvdbId"]] = s
        names = [s.get("title", "")] + [a.get("title", "")
                                        for a in s.get("alternateTitles", [])]
        for n in names:
            by_title.setdefault(norm_title(n), s)

    # Group watched episodes by their Sonarr series.
    per_series = {}
    unmatched_shows = set()
    for ep in watched:
        series = None
        if ep["show_tvdb"]:
            series = by_tvdb.get(ep["show_tvdb"])
        if series is None:
            series = by_title.get(norm_title(ep["show_title"]))
        if series is None:
            unmatched_shows.add(ep["show_title"])
            continue
        per_series.setdefault(series["id"], (series, []))[1].append(ep)
    for name in sorted(unmatched_shows):
        log(f"  Show not in Sonarr, skipped: {name}")

    targets = []  # (label, episode_id)
    matched = 0
    for series, eps in per_series.values():
        s_eps = http_json("GET", s_base + f"/api/v3/episode?seriesId={series['id']}",
                          headers=s_headers)
        by_ep_tvdb = {e["tvdbId"]: e for e in s_eps if e.get("tvdbId")}
        by_s_e = {(e.get("seasonNumber"), e.get("episodeNumber")): e for e in s_eps}
        for ep in eps:
            match = None
            if ep["tvdb"]:
                match = by_ep_tvdb.get(ep["tvdb"])
            if match is None:
                match = by_s_e.get((ep["season"], ep["number"]))
            if match is None:
                continue
            matched += 1
            if not match.get("monitored"):
                continue
            label = (f"{series.get('title', '?')} "
                     f"S{ep['season']:02d}E{ep['number']:02d} - {ep['title']}")
            targets.append((label, match["id"]))
    log(f"Matched in Sonarr: {matched}; still monitored: {len(targets)}")

    if not live:
        log("DRY RUN - nothing will be changed. Re-run with --live to apply.")
    for label, _ in targets:
        log(f"  {'unmonitored' if live else 'would unmonitor'} in Sonarr: {label}")
    if live and targets:
        sonarr_unmonitor(cfg, [ep_id for _, ep_id in targets])
    log(f"Done. Unmonitored: {len(targets) if live else 0}.")


if __name__ == "__main__":
    main()
