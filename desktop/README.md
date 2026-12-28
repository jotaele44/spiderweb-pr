# Run Spiderweb as a desktop app

Double-click the launcher for your system in the repo root:

| System | File |
|---|---|
| macOS | `PRII-SPIDERWEB.command` or `PRII-SPIDERWEB.app` |
| Windows | `PRII-SPIDERWEB.bat` |
| Linux | `PRII-SPIDERWEB.sh` |

The **first run** needs an internet connection once: it creates a private
`.venv`, installs the desktop-scoped Python dependencies, and builds the
Vite single-page app under `server/frontend`. It requires
[Python 3.11+](https://www.python.org/downloads/) to be installed. Node.js
is needed for the build but does not have to be installed: setup uses a copy
it finds (on `PATH`, or under nvm, fnm, asdf, Volta, Homebrew) and otherwise
downloads the current Node 22 release from nodejs.org into a private `.node/`
folder in the checkout, after verifying its checksum. `git` is optional too —
without it the pinned `prii-desktop` runtime is installed from the same
commit's source archive. Every later run starts instantly and **works
offline** — the app serves its FastAPI backend and the built dashboard from a
local server and shows it in a native window.

Offline caveat: map basemap tiles come from the internet (OpenStreetMap), but
the app fetches them through its own backend (`/basemap`) and keeps each one in
the workspace (`cache/basemap/`, up to 300 MB by default). Areas and zoom levels
you have looked at while online are drawn again with no connection; anywhere
else the map background is blank while all other data, tables, and charts keep
working. Nothing is downloaded ahead of time: OpenStreetMap's tile usage policy
does not allow bulk pre-fetching. A similar rule holds for the
"Aerial imagery" layer on the Spatial map: its tiles are rendered on demand
from NOAA's public `noaa-eri-pds` bucket, so with no connection the flight
list still loads but the imagery and its footprints report an error. Tiles
you have already viewed, or pre-rendered with `scripts/prewarm_eri_tiles.py`,
are kept in the workspace (`cache/eri_imagery/`, up to 500 MB by default) and
still load offline.

The launcher also looks after the installation. When an update changes the
requirements it reinstalls before starting, and when a set-up app fails to
start it reinstalls once and tries again, showing the error if that does not
help. Nothing asks you to type a command. After updating to this launcher,
an existing installation runs setup once more on its next start.

## Launcher options and preferences

Every launcher accepts the same options (for example
`./PRII-SPIDERWEB.command --browser`); anything it does not recognise is
passed on to the app.

| Option | Effect |
|---|---|
| `--browser` | Open in the default browser instead of the app window |
| `--no-window` | Run the server only and print its address |
| `--reinstall` | Reinstall the components and rebuild the dashboard |
| `--reset` | Delete `.venv` and `.node` first, then set up again |
| `--offline` | Never use the network; start with what is installed |
| `--verbose` | Show the full output of every setup step |
| `--lang en` / `--lang es` | Language of the launcher's messages |
| `--version`, `--help` | Version information; the full list |

Messages are in English or Spanish, following the system language unless
`--lang`, the `PRII_LANG` environment variable or the preferences file says
otherwise. `PRII_OFFLINE=1` is the same as `--offline`.

Personal choices that should survive updates go in a `launcher.json`
preferences file, which is never committed (`--help` prints its exact path:
`~/Library/Application Support/PRII/spiderweb/` on macOS,
`%APPDATA%\PRII\spiderweb\` on Windows, `~/.config/prii/spiderweb/` on Linux):

```json
{
  "language": "es",
  "window": "browser",
  "data_home": "~/PRII-data",
  "check_on_start": false
}
```

`check_on_start: false` skips the "did the requirements change" check. An
unknown key is ignored and a value that is not allowed is reported and
skipped, so a typo never stops the app from starting.

## First launch

First launch also creates a writable workspace and prepares `server/priis.db`
for the live backend. It seeds the diagnostic dataset only when the database
is absent; existing user state is left untouched.

## The Launch Pad

`desktop/config.py` declares a **Launch Pad**: a screen the shared desktop
runtime shows after setup and before Spiderweb starts. On it you choose:

- **Guest or Operator.** Guest is read-only: you can explore every module and
  browse existing results. Starting/stopping pipeline jobs, running the Query
  model, rebuilding the index and rendering visualization products require
  Operator. Operator can be protected with a passphrase. The shared launcher
  supplies a producer-local session credential; a Guest cannot invoke these
  operations even if a shell credential is inherited.
- **Launch option**: an optional Hugging Face token for the Query module's
  local language model. It is used for that session and never saved, and only
  matters in a source checkout with the RAG extras installed.

There is one starting page, the Command Center: the six modules are tabs, not
separate addresses. The Launch Pad also reports readiness: how many contracts,
sites and anomalies are in the workspace database (a fresh workspace holds the
diagnostic seed dataset), and whether the map layer catalog is present. Use the
**Launch Pad** button beside the gear to come back and change the mode; the app
restarts on the page. "Don't show this again" on the Launch Pad, or starting
with `--skip-launchpad`, opens straight into the Command Center with the last
choices; `--launchpad` shows it again.

Guest mode keeps a shared desktop tidy. It does not stop someone who can already
run programs under your account. The five execution endpoints also enforce
backend admission independently of the desktop wrapper. Unmanaged API starts
are read-only for execution unless the operator explicitly configures
`SPIDERWEB_WRITE_TOKEN` (32–256 URL-safe characters; generate a random value) and
sends it as `Authorization: Bearer …`. This token is distinct from TheHub
credentials. For browser/desktop operator sessions the existing launcher
provides the token; the SPA removes the launch parameter and retains it only
in the current tab session or memory if session storage is unavailable.
Use the explicit Operator launch path after closing a session.
The visualization export HTTP GET downloads already-validated bytes without
creating server-side publication copies; explicit CLI export retains its file
output. This does not authorize publication or provide general read access
certification for protected sources.

`requirements-desktop.txt` pins a `prii-desktop` that includes the Launch Pad
(0.3.0). If you set the app up before that pin moved, run
`python desktop/setup.py --reinstall` once to install the newer runtime (the
launcher now does this by itself when the pin changes).

## How it works

- `desktop/config.py` — the only per-repo file (window title, branding,
  paths, the dotted import path of the FastAPI app object, and the settings
  the shared setup reads, such as `MIN_PYTHON` and `EXTRA_BUILD_ENV`). Also flags
  `ATTACH_FRONTEND = True` so the shared runtime serves the built SPA on top
  of the API.
- `desktop/app_server.py` — the thin Spiderweb adapter that mounts the real
  FastAPI backend (and `/outputs`) for the shared runtime to attach the SPA
  to.
- `desktop/launch.py` — a thin adapter that hands `desktop/config.py` to the
  shared `prii_desktop` runtime, which picks a free port, starts uvicorn,
  and opens a native [pywebview](https://pywebview.flowrl.com/) window
  (falls back to the default browser).
- `desktop/setup.py` — the shared launcher logic, rendered from
  `thehub-pr/federation-templates/desktop/setup.py` and not edited here:
  setup, start, repair, options, preferences and languages. The launchers
  only find a Python and run it. It installs only the FastAPI-scoped
  dependencies declared in `requirements-desktop.txt` (`fastapi`, `uvicorn`,
  `pywebview`, `sse-starlette`, `aiosqlite`, plus the shared `prii-desktop`
  runtime) — not the full data-pipeline extras (`airspace`/`rag`/`earthgpt`)
  from the root `requirements.txt`, which the desktop app doesn't need to
  launch.

Native setup, repair, diagnostics, the per-user lock, and the pywebview
lifecycle itself live in the shared `thehub-pr/packages/prii_desktop`
runtime that `desktop/launch.py` and `desktop/setup.py` depend on.

## Command line

```bash
python3 desktop/setup.py          # set up if needed (does not start the app)
python3 desktop/setup.py --launch # set up if needed, then start
python3 desktop/setup.py --help   # every option
.venv/bin/python desktop/launch.py            # native window
.venv/bin/python desktop/launch.py --browser  # browser tab instead
.venv/bin/python desktop/launch.py --no-window  # server only
```

## macOS app icon

`PRII-SPIDERWEB.app` is a double-click macOS app (Apple-silicon and Intel).
Double-click it in Finder and the dashboard opens in its own window. The
first launch runs the same one-time setup described above: the app opens a
Terminal window that shows the setup's progress and then reopens the app by
itself — there is nothing to type. After that it starts straight away, with
no Terminal, and works offline.

Because the app is a small self-locating wrapper around `desktop/launch.py`,
it must stay at the repo root (it finds the repo from its own location).
Release CI (`desktop-build.yml`) separately builds and smokes a frozen,
no-Python-required standalone app on macOS, Windows, and Linux and packages
the macOS build as a `.dmg` attached to `desktop-v*` releases — that's an
alternative distribution channel, not a requirement for running the app from
this checkout.

## If macOS blocks the first open

The app is safe — it's an open-source launcher script you can read in
`Contents/MacOS/`. macOS blocks it only because it isn't signed with a paid
Apple Developer ID or notarized by Apple, so the first open may show *"cannot
be opened because Apple cannot check it for malicious software"* or an
*"unidentified developer"* notice. That's macOS quarantining files downloaded
from the internet (it happens especially with GitHub's **Download ZIP**). Any
one of the following clears it — you only do this once per download:

- **Easiest — run the helper.** Double-click **`Fix-Gatekeeper.command`** in
  the repo root, then open the app normally. If the helper is itself
  blocked, right-click it → **Open** to run it once.
- **Terminal (always works).** Paste this into Terminal (pasting a command is
  never blocked), then press Return:
  ```bash
  xattr -dr com.apple.quarantine "/path/to/spiderweb-pr/PRII-SPIDERWEB.app"
  ```
  Tip: type `xattr -dr com.apple.quarantine ` (with a trailing space) and
  drag the app onto the Terminal window to fill in its path.
- **System Settings.** Double-click the app, let macOS block it, then open
  **System Settings → Privacy & Security**, scroll to the message naming the
  app, and click **Open Anyway**. On macOS Sequoia 15 and later this replaces
  the old right-click → **Open** trick.

## If first-run setup does not finish

The setup window never asks for a command. If a step fails — usually no
internet connection — it names the cause, shows the last lines of the output,
and waits; press Return in that window to try again. The full output is
saved to `~/Library/Logs/PRII/spiderweb-pr/setup.log` when started from the
`.app`, and otherwise to `~/Library/Logs/PRII/spiderweb/` (macOS),
`%LOCALAPPDATA%\PRII\spiderweb\Logs` (Windows) or
`~/.local/state/prii/spiderweb/` (Linux).

The one thing it cannot install is Python itself: when no Python 3.11+ is
found it says so and opens the python.org download page.

## If the app does not start

When a set-up checkout fails to start, the launcher does not fail silently.
It keeps the output in `launch.log` beside `setup.log`, reinstalls the
components, and starts the app again; from the `.app` it opens the setup
window to do this, so that a second failure is shown there. A normal quit, a
force quit, or a stop after the app has been running for a couple of minutes
does not trigger this.

## If the app says it is running from a temporary copy

Opening `PRII-SPIDERWEB.app` straight out of an unzipped download makes
macOS run it from a throwaway read-only copy under
`/private/var/folders/…/AppTranslocation/…`, where the rest of the checkout
is not present and no `.venv` can be written. Move the folder somewhere else
(your home folder is fine), double-click `Fix-Gatekeeper.command` once, then
open the app again. Running `PRII-SPIDERWEB.command` instead also avoids it —
only `.app` bundles are translocated.
