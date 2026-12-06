# plex-arr-unmonitor

Stop Radarr and Sonarr from re-downloading movies and TV episodes you
already watched in Plex.

**The problem:** Radarr/Sonarr keep watched items *monitored*. Delete a
watched movie's file (e.g. from Plex) and Radarr downloads it again.
Same for a watched episode in Sonarr — it sits in Wanted → Missing
until it comes back.

**The fix:** the moment something is marked watched in Plex, unmonitor
it in Radarr/Sonarr. Unmonitored items are never re-grabbed, even when
their files are gone.

**Safety rule, everywhere in this project:** unmonitor ONLY. Nothing
here ever deletes a file, and nothing deletes an entry from
Radarr/Sonarr. You delete files yourself, on your own schedule.

## How it works

Two layers, sharing one `config.json`:

1. **Webhook listener** (`plex-radarr-webhook.py`) — the instant path.
   Plex (Plex Pass) fires a `media.scrobble` webhook when a movie or
   episode finishes. The listener unmonitors it in Radarr (movies) or
   Sonarr (that single episode) within seconds. Series/seasons stay
   monitored, so new episodes still download.

2. **Nightly cleanups** (the safety net) — batch scripts that scan
   Plex for everything watched and unmonitor it in bulk:
   - `plex-radarr-cleanup.py` — movies → Radarr
   - `plex-sonarr-cleanup.py` — episodes → Sonarr
   
   Both are **dry-run by default**; pass `--live` to apply.

## Without Plex Pass

Only layer 1 needs Plex Pass — webhooks are a Pass feature, and
without it the listener simply never receives anything.

The cleanup scripts (layer 2) work fine without Pass: they read
Plex's local API with your token and use the Radarr/Sonarr API keys,
none of which check for Pass. If you don't have Pass, skip the
listener and schedule the cleanups **hourly** instead of nightly —
watched items then get unmonitored within the hour, and you delete
files after the next sweep.

## Files

| File | Purpose |
| --- | --- |
| `plex-radarr-webhook.py` | Always-on listener (movies + episodes) |
| `plex-radarr-cleanup.py` | Batch cleanup, movies |
| `plex-sonarr-cleanup.py` | Batch cleanup, episodes |
| `config-example.json` | Template for `config.json` |

Pure Python standard library — no pip installs. Built for the case
where Plex, Radarr and Sonarr all run on the same Windows PC.

## Setup

1. Copy `config-example.json` to `config.json` and fill it in:
   - `plex_token` — from Plex Web: play any item → ⋯ → Get Info →
     View XML → copy the token from the address bar. Treat it like a
     password; it never leaves your PC.
   - `radarr_api_key` — Radarr → Settings → General → Security.
   - `sonarr_api_key` — Sonarr → Settings → General → Security.
   - Ports default to Plex 32400, Radarr 7878, Sonarr 8989.
2. Put all scripts and `config.json` in one folder.
3. Run each cleanup once without `--live`, read the list, then with
   `--live`.
4. Start the listener: `python plex-radarr-webhook.py`, then in Plex:
   Settings → Webhooks → Add Webhook → `http://localhost:12000`.
5. Make it permanent with Task Scheduler (Windows):
   - Listener: At startup, `pythonw.exe` with the **full path** to
     Python (scheduled tasks can't find bare `pythonw.exe`), arguments
     = the webhook script path, "Run whether user is logged on or not",
     and **untick** "Stop the task if it runs longer than".
   - Cleanups: Daily ~3:00 AM, arguments = script path + `--live`,
     "Run task as soon as possible after a scheduled start is missed".

## Notes / gotchas learned the hard way

- Plex library listings omit the TMDb/IMDb/TVDB ID list unless the
  request passes `includeGuids=1` — without it, watched items can't be
  matched to Radarr/Sonarr and look like "0 watched".
- A webhook that was never actually saved in Plex (Settings →
  Webhooks) fails silently: playback events simply never arrive.
  Verify the URL is in the list.
- Marking a movie watched by hand doesn't reliably fire the scrobble;
  playing it to the end does.
- Don't delete watched entries from Radarr if they came from a list
  (e.g. Trakt): the next list sync re-adds them *monitored* and the
  downloads start again. Unmonitored is the stable end state.

## Credentials

No secrets live in this repo. All keys/tokens sit in `config.json`,
which is listed in `.gitignore` — keep it that way.
