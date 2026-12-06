# Setup Guide — plex-arr-unmonitor

Complete step-by-step setup, in order. Everything runs on the one
Windows PC that hosts Plex, Radarr and Sonarr. Times and paths below
use the real working setup (`C:\HAOS\scripts`) — adjust the folder
name if you put the scripts somewhere else.

**The rule the whole system follows:** watched items get
*unmonitored* — never deleted, neither the file nor the Radarr/Sonarr
entry. You delete files yourself whenever you like; unmonitored items
are never downloaded again.

---

## Part 1 — What you need

- Plex Media Server, Radarr and Sonarr running (same PC is easiest).
- **Plex Pass** (required for Plex webhooks).
- Python 3 (free) — installed in Part 3.
- The files from this repo:
  `plex-radarr-webhook.py`, `plex-radarr-cleanup.py`,
  `plex-sonarr-cleanup.py`, `config-example.json`.

## Part 2 — Create the folder and copy the files

1. Create a folder, e.g. `C:\HAOS\scripts`.
2. Copy the three `.py` files and `config-example.json` into it.

## Part 3 — Install Python

1. Download Python from https://www.python.org/downloads/ and run
   the installer.
2. **Tick "Add python.exe to PATH"** on the installer's first screen
   — the scripts won't run from the command line without it.
3. Open a *new* Command Prompt and check: `python --version`
   should print a version number.

## Part 4 — Create config.json (all secrets live here, nowhere else)

1. In the scripts folder, copy `config-example.json` and rename the
   copy to exactly `config.json`.
2. Open it in Notepad and fill in the values:

| Field | Where to get it |
| --- | --- |
| `plex_url` | `http://localhost:32400` (default) |
| `plex_token` | Plex Web → play any item → ⋯ → **Get Info** → **View XML** → copy the token from the **address bar** (after `X-Plex-Token=`). It is *not* inside the XML text. Treat it like a password. |
| `radarr_url` | `http://localhost:7878` (default) |
| `radarr_api_key` | Radarr → **Settings → General → Security → API Key** |
| `sonarr_url` | `http://localhost:8989` (default) |
| `sonarr_api_key` | Sonarr → **Settings → General → Security → API Key** |

3. Save with Notepad's "Save as type" set to **All Files**, so it
   doesn't become `config.json.txt`.
4. Never paste the token or keys into chat, email or this repo —
   `config.json` is already covered by `.gitignore`.

## Part 5 — Batch cleanup #1: movies (Radarr)

1. Command Prompt → `cd C:\HAOS\scripts`
2. Dry run (changes nothing, just reports):
   `python plex-radarr-cleanup.py`
3. Read the output: watched movies seen in Plex, how many matched in
   Radarr, and a "would unmonitor" line per movie. Sanity-check the
   list — only movies you have watched should appear.
4. Apply it: `python plex-radarr-cleanup.py --live`
5. Spot-check in Radarr: one listed movie's monitored "eye" is off.

## Part 6 — Batch cleanup #2: episodes (Sonarr)

Same pattern:

1. `python plex-sonarr-cleanup.py` (dry run — check the list,
   especially any series that kept re-downloading)
2. `python plex-sonarr-cleanup.py --live`

Only watched *episodes* are unmonitored. Seasons and series stay
monitored, so new episodes keep downloading.

## Part 7 — The webhook listener (the instant path)

1. Start it manually first:
   `python plex-radarr-webhook.py`
   It prints `Listening on http://127.0.0.1:12000 ...`
   Leave this window open while testing (closing it stops it).
2. Tell Plex where to send: Plex Web → **Settings → Webhooks →
   Add Webhook** → paste exactly `http://localhost:12000` → Add.
   **Confirm the URL is sitting in the list before leaving the page**
   — if it isn't saved there, Plex sends nothing and every test is
   silently empty.
3. Test with a movie:
   - Pick a movie that is monitored in Radarr → ⋯ → **Mark as
     Unwatched**.
   - **Play** it, drag the progress bar to ~95%, and let it play to
     the end (don't press stop). Marking watched by hand does *not*
     reliably fire the event; playing to the end does.
   - The listener window should print:
     `Watched: <title>` then `Unmonitored in Radarr: <title>`.
   - Confirm in Radarr: the movie's eye is off.
4. Test with an episode the same way (mark unwatched → play to the
   end). Expect:
   `Watched episode: <Show> S01E01 - <title>` then
   `Unmonitored in Sonarr: ...`.
5. Sanity check any time: open `http://localhost:12000` in a browser
   — it answers "Plex-Radarr webhook listener is running."

Notes:
- The listener only accepts connections from this PC (127.0.0.1) —
  nothing is exposed to the network.
- It logs every event Plex sends to `plex-radarr-webhook.log` in the
  scripts folder; non-watched events (play/pause/stop) are logged as
  "not a watched event, ignored" — handy for proving the pipe works.

## Part 8 — Make it permanent: Task Scheduler

Use **Create Task** (not Create Basic Task — the basic wizard can't
set "run whether logged on or not").

### Task 1: the listener (runs forever)

- **General:** name `Plex Radarr Webhook`; select **Run whether user
  is logged on or not** (it will ask for your Windows account
  password — the *local* account password, not a Microsoft account
  password). "Run with highest privileges" stays unticked.
- **Triggers:** New → **At startup**. No delay.
- **Actions:** New → Start a program:
  - Program/script: the **full path** to `pythonw.exe`, e.g.
    `C:\Users\<you>\AppData\Local\Programs\Python\Python315\pythonw.exe`
    (find yours by running `where pythonw` in Command Prompt — a
    bare `pythonw.exe` fails in tasks with "The system cannot find
    the file specified").
  - Add arguments: `"C:\HAOS\scripts\plex-radarr-webhook.py"`
  - Start in: `C:\HAOS\scripts`
- **Conditions:** untick anything about AC power / battery.
- **Settings:** ✓ Allow task to be run on demand;
  ✓ If the task fails, restart every 1 minute (3 attempts);
  **untick "Stop the task if it runs longer than"** (its 3-day
  default would silently kill the listener);
  "If the task is already running" → **Do not start a new instance**.
- **Start it now:** close the manual listener window first (it owns
  port 12000), then right-click the task → **Run**. Status should
  show **Running**, and the browser check from Part 7 should answer.

### Task 2: nightly Radarr cleanup (safety net)

- **General:** name `Plex Radarr Cleanup`; Run whether user is
  logged on or not.
- **Triggers:** **Daily, 3:00 AM**.
- **Actions:** Start a program — same full Python path (python.exe or
  pythonw.exe), arguments:
  `"C:\HAOS\scripts\plex-radarr-cleanup.py" --live`,
  Start in `C:\HAOS\scripts`.
- **Settings:** ✓ **Run task as soon as possible after a scheduled
  start is missed** (covers the PC being off at 3 AM);
  Do not start a new instance.

### Task 3: nightly Sonarr cleanup

Duplicate Task 2 instead of starting over: right-click Task 2 →
**Export** (save the .xml) → right-click **Task Scheduler Library**
→ **Import Task** → open the file → change only:
- Name → `Plex Sonarr Cleanup`
- Arguments → `"C:\HAOS\scripts\plex-sonarr-cleanup.py" --live`

### First-night check

The next morning, open `plex-radarr-cleanup.log` and
`plex-sonarr-cleanup.log` in the scripts folder — each shows what the
3 AM run unmonitored. Or just look in Radarr/Sonarr: yesterday's
watched items should all show unmonitored.

## Part 9 — Day-to-day use

There is nothing to do. Watch something → it unmonitors itself →
delete the file from Plex whenever → it never comes back.

- Want a deleted movie back? Re-monitor it in Radarr and Radarr will
  fetch it again.
- **Don't delete watched entries from Radarr** if they came from a
  list (e.g. Trakt): the next list sync re-adds them *monitored* and
  the downloads start again. Unmonitored is the stable end state.
  (Deleting works only if you also remove it from the list.)

## Part 10 — Troubleshooting

| Symptom | Cause / fix |
| --- | --- |
| Cleanup says "Watched: 0" but you have watched movies | The script version predates the `includeGuids=1` fix — Plex hides the TMDb/IMDb/TVDB IDs in listings unless asked. Use the current files from this repo. |
| Listener window totally silent during tests | The webhook was never saved in Plex. Check **Settings → Webhooks** — `http://localhost:12000` must be in the list. |
| Only play/pause/stop lines, never "Watched" | The test didn't cross the watched threshold. Mark the item **unwatched first**, then play it to the very end without pressing stop. An already-watched item fires nothing — there is no new event. |
| Listener says "Listening on http://127.0.0.2" or a different address | `bind_address` in config.json must be exactly `127.0.0.1` to match the `localhost` URL in Plex. |
| Task fails with "The system cannot find the file specified" | The action uses bare `pythonw.exe`. Replace it with the full path from `where pythonw`. |
| Task "has not run yet" right after creating it | Normal — an At-startup task first fires at the next boot. Right-click → **Run** to start it immediately (close any manual listener first, port 12000 can only be held once). |
| Listener died after ~3 days | "Stop the task if it runs longer than" was left ticked. Untick it (Part 8, Task 1). |
| Saving a task asks for a password you don't remember | The task runs under your **local** Windows account. A Microsoft account password won't work unless the task's account is the Microsoft account. |
| A watched episode didn't unmonitor in Sonarr | Check the webhook log: "Series not found in Sonarr" means the Plex show title doesn't match Sonarr's (check alternate titles in Sonarr); "not set up in config.json" means the `sonarr_` lines are missing. The 3 AM cleanup will still catch it by TVDB ID. |
