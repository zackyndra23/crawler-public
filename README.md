# Resilient Web Crawler

> A fault-tolerant, human-in-the-loop crawler that turns a JavaScript-rendered, access-controlled public records portal into a clean, analysis-ready dataset.

---

## What it does (plain language)

Some public information lives on websites that are surprisingly hard to use at scale: pages render with JavaScript, the site shows interactive challenges (captchas) before it will let you see anything, there is no API, and the listing is paged across thousands of category-and-date combinations.

This crawler walks that kind of site for you, **carefully and resumably**:

- It opens a real browser, exactly as a person would.
- If the site shows a challenge, the crawler **pauses and lets an operator solve it manually** in the visible window, then continues.
- It saves clean rows to a database as it goes.
- If anything interrupts the work — a power cut, a closed window, a network blip — the unfinished job is automatically put back in the queue so the next run picks up where the last one left off. **No row of data is silently lost or silently duplicated.**
- A separate reporting step pushes a live progress snapshot to a Google Sheet so non-technical stakeholders can watch how the crawl is going without ever opening a terminal.
- Non-technical operators run the crawler by **double-clicking an icon**. There is no command line for them to learn.

The end result: a structured dataset that can be queried, filtered, exported, or fed into downstream analytics, built on top of a source that was never designed to be queried in bulk.

---

## Key features

- **Parallel workers, fully isolated** — each worker is its own process with its own Chromium instance. One crashing does not affect the others.
- **Atomic job queue** — workers claim jobs from MongoDB with `findOneAndUpdate`, so two workers can never grab the same job. Horizontal scaling needs no coordinator.
- **Fault tolerance and resume** — jobs move through `pending → running → done` (or back to `pending` on interruption). A job is never stranded in `running`.
- **Graceful interrupts** — Ctrl+C in the terminal, an operator closing the browser window, or a system shutdown all return the in-flight job cleanly to `pending` before the worker exits.
- **Human-in-the-loop captcha handling** — when an interactive challenge appears, the crawler waits (bounded) for an operator to solve it in the visible browser. It does not attempt to bypass the challenge.
- **Structured audit log** — every job emits a typed log document with timing, attempt count, worker identity, status transitions, and error details. Drives both debugging and stakeholder reporting.
- **Live progress to Google Sheets** — a separate process aggregates the job collection into a flat table and replaces the contents of a target tab. Non-technical stakeholders see live progress without touching the database.
- **One-click operator experience** — three execution modes: developer CLI, Windows launcher EXEs (one per worker slot), or a single-file EXE that bundles Python and Chromium together.

---

## Architecture

### Job lifecycle

```mermaid
stateDiagram-v2
    [*] --> pending
    pending --> running : worker claims atomically
    running --> done : parse + insert succeed
    running --> pending : retry (challenge timeout, transient error)
    running --> pending : interrupted (Ctrl+C, browser closed, crash)
    done --> [*]
```

A job is `pending` when it is waiting to be worked, `running` while a worker holds it, and `done` once its data has been written. The only escape from `running` is into `done` or back to `pending` — there is no terminal failure state that strands a job.

### End-to-end flow

```mermaid
flowchart LR
    subgraph Workers
        W1[Worker 1<br/>Chromium] -.atomic claim.-> Q
        W2[Worker 2<br/>Chromium] -.atomic claim.-> Q
        W3[Worker N<br/>Chromium] -.atomic claim.-> Q
    end

    Q[(MongoDB<br/>jobs collection)] -- pending → running --> ENG
    ENG[Engine:<br/>navigate + wait for challenge + parse] -- valid rows --> DATA[(MongoDB<br/>data collection)]
    ENG -- audit entry --> LOG[(MongoDB<br/>logs collection)]
    ENG -- status update --> Q

    Q --> AGG[progress_extraction.py]
    LOG --> AGG
    AGG -- snapshot rows --> SHEET[Google Sheet]
    AGG -- timestamped CSV --> CSV[(local CSV)]
```

Each worker grabs the next pending job atomically, renders it in its own browser, parses the result, writes the row(s) to the data collection, writes an audit entry, and updates the job status. The reporting process is decoupled — it reads the same collections at its own cadence and pushes progress to a Google Sheet plus a timestamped CSV.

---

## How it works

### `crawler/config.py`
Loads environment variables from (in order) `$CRAWLER_ENV_FILE`, `runtime/.env.private`, or the project root's `.env`. Exposes a single `cfg` dataclass with strongly-typed defaults. Parses `PROXIES` as either a Python-dict literal or falls back to `HTTP_PROXY`/`HTTPS_PROXY`. Parses `GOOGLE_SERVICE_ACCOUNT` as either a Python-dict literal or JSON.

### `crawler/db.py`
Thin MongoDB connection helpers. A single `MongoClient` is created lazily and reused, with one helper per collection (`jobs_coll`, `data_coll`, `logs_coll`). No connection pool tuning is exposed; the PyMongo defaults are sufficient for the worker counts the project targets.

### `crawler/jobs.py`
Owns the job state machine. The hot path is `claim_next_job()`, which uses `find_one_and_update` with `ReturnDocument.BEFORE` to atomically flip a single `pending` job to `running` and unset stale fields. Returns the pre-update document, the original status, and the freshly-set current status, so the worker can log the transition cleanly. Helpers (`mark_job_success`, `mark_job_retry`, `mark_job_error`, `reset_single_job_to_pending`, `reset_running_to_pending`) cover every other transition.

### `crawler/engine.py`
The Playwright-backed render-and-parse engine.

1. **Render**: launches Chromium with `handle_sigint=False` so the Python process keeps control of Ctrl+C. Passes a proxy if one is configured. Closes the browser in a `finally` block so we never leak processes.
2. **Interactive-challenge handling**: probes the live DOM for a visible hCaptcha widget. If absent, parses immediately. If present, waits up to `CAPTCHA_MAX_WAIT_SEC` seconds while a human resolves the challenge in the visible browser, polling every 2 seconds. If the user closes the window mid-wait, raises `BrowserClosedError` so `main.py` can reset the job cleanly.
3. **Parse**: locates the listing table via header heuristics (e.g. headers containing "case" + "no" or "hearing" + "date"), maps columns to a stable schema, and skips "no records to display" sentinel rows so they never enter the data collection.
4. **Outcome**: returns `("success", n)`, `("no-data", 0)`, `("retry", 0)`, or `("error", 0)`.

### `crawler/logger.py`
Writes one structured log document per job state transition into the logs collection: initial and current status, last step, attempt count, error list, rows inserted, worker host identity, and a timeline sub-document (`last_running`, `last_error`, `updated_at`, `duration_s`, `heartbeat_last`). Returns the `log_meta` dict so callers can pin it onto the job document as `last_log_meta`.

### `main.py`
The worker entry point. An infinite loop that:
1. Claims one job, computes its next attempt count.
2. Logs the `pending → running` transition.
3. Calls `engine.run_single_job(...)`.
4. Maps the engine's result onto a status transition (`done` / back to `pending` / error) and writes a closing log entry.
5. Cleans up in `finally` so worker-local state never leaks between jobs.

Wraps the loop in three layered exception handlers:

- `BrowserClosedError` — operator closed the window. Job back to `pending`, logged as `interrupted_browser`, loop continues.
- `KeyboardInterrupt` — Ctrl+C. Job back to `pending`, logged as `interrupted_ctrlc`, the loop exits cleanly.
- `Exception` — unexpected bug. Job back to `pending`, logged as `exception`, loop continues.

The invariant is: **after this worker exits, no job is left in `running`**.

### `launcher/`
A small helper that wraps `main.py` so non-technical operators can start workers by double-clicking an icon.

- `launcher.py` — picks the right Python interpreter (`WORKER_PYTHON` env var if set, otherwise auto-detects `.venv/`, `venv/`, `env/`, or falls back to `python` on `PATH`), spawns `main.py` in its own console with `CREATE_NEW_CONSOLE | CREATE_NEW_PROCESS_GROUP`, persists the PID to `runtime/pids_slot{N}.json`, refuses to start a second worker for the same slot.
- `build_launcher.bat` — calls PyInstaller in `--onefile` mode to produce `dist/Crawler_01.exe`, `dist/Crawler_02.exe`, `dist/Crawler_03.exe`. Three slots are built so an operator can run three independent workers on one machine.

### `progress_extraction/`
A reporting layer that reads the same MongoDB collections the workers write to.

- `progress_service.py` — loads all jobs, builds a flat table (one row per job) with worker identity, status, row count, cumulative completion percentage, formatted local time, and the source URL.
- `google_sheet_sync.py` — authenticates with a Google Service Account, opens the spreadsheet by ID, finds or creates the configured tab, clears it, and writes the rows starting at `A1`.
- `csv_export.py` — also writes a timestamped CSV under `progress_extraction/data_extraction/` for local archiving.
- `progress_extraction.py` (entry point at the project root) — runs all three end-to-end.

### `scripts/`
Two PowerShell packaging scripts for releasing to non-technical operators:

- `package_release.ps1` — builds the three launcher EXEs, gathers `crawler/`, `progress_extraction/`, `main.py`, `progress_extraction.py`, `README.md`, and the operator's `.env` into a hidden `runtime/.env.private` file inside `release/resilient-crawler_<timestamp>/`. Optionally zips it.
- `build_single_exe.ps1` — produces a single-file `dist/ResilientCrawler.exe` that bundles Python, the crawler code, the Playwright Chromium binary, and the operator's `.env` (as a hidden file inside the bundle). Useful when the target environment can run exactly one executable and nothing else.

---

## Engineering highlights

These are what I'd actually point at in a code walkthrough:

1. **Atomic job claim with `find_one_and_update`** — the simplest possible coordinator for horizontal scaling. No leader election, no leases, no Redis lock; just an atomic Mongo operation that flips one document. Workers can be added and removed at will. ([`crawler/jobs.py:17`](crawler/jobs.py))

2. **The "no stranded job" invariant** — three layered exception handlers in `main.py` plus disabled signal handling on the Playwright browser launch (`handle_sigint=False`) cooperate to guarantee that *every* path out of the `running` state — success, retry, browser close, Ctrl+C, segfault — lands the job back on `pending` (or `done`). The audit log makes this auditable after the fact. ([`main.py`](main.py), [`crawler/engine.py:68`](crawler/engine.py))

3. **Human-in-the-loop instead of automation theatre** — the design choice to pause on captcha and let an operator solve it manually is deliberate. The alternative — automated solving — is technically possible, but it is hostile to the source, brittle against the captcha vendor's countermeasures, and ethically questionable. Pausing is robust, respectful, and survives any change to the challenge UI.

4. **Separation of concerns** — `crawler/` (worker engine), `launcher/` (operator experience), `progress_extraction/` (analytics/reporting), `scripts/` (packaging). Each can be modified or replaced without touching the others.

5. **Three execution modes from the same codebase** — the same `main.py` powers (a) developer-mode `python main.py`, (b) double-click launcher EXEs that spawn slot-numbered workers, and (c) a single-file frozen EXE for environments where deploying a Python interpreter is not an option. The packaging logic — including embedding a hidden env file via PyInstaller `--add-data` — lives entirely in PowerShell scripts that the worker code knows nothing about.

6. **Structured logs that are also stakeholder-ready** — the same MongoDB documents that drive debugging are aggregated into a Google Sheet that a non-technical manager refreshes once a day. One source of truth, two audiences.

---

## Tech stack

- **Python 3.12**
- **Playwright** (Chromium) for JavaScript-rendered DOMs
- **BeautifulSoup 4** for HTML parsing
- **MongoDB** (via `pymongo`) for jobs, data, and logs
- **gspread** + **google-auth** for the Google Sheets export
- **PyInstaller** to produce single-file EXEs
- **python-dotenv** for environment loading
- **pandas**, **plotly**, **dash** (declared but kept light — present in `requirements.txt` for downstream analytics scripts that share this venv)
- **FastAPI**, **uvicorn**, **aiohttp** (also declared for future companion services — not exercised by the worker itself)
- **Docker** for headless containerized runs

---

## Project structure

```
.
├── crawler/                        # Core crawler logic
│   ├── config.py                   # Loads .env, parses proxies, exposes cfg
│   ├── db.py                       # MongoDB connection helpers
│   ├── jobs.py                     # Atomic job state machine
│   ├── engine.py                   # Playwright render + HTML parse
│   └── logger.py                   # Structured audit logging
│
├── launcher/                       # Operator-facing launcher
│   ├── launcher.py                 # Spawns one worker per slot
│   └── build_launcher.bat          # Builds Crawler_01/02/03.exe
│
├── progress_extraction/            # Reporting layer
│   ├── progress_service.py         # Aggregates jobs into a flat table
│   ├── google_sheet_sync.py        # Pushes rows to Google Sheets
│   ├── csv_export.py               # Writes timestamped local CSV
│   └── data_extraction/            # CSV outputs (gitignored)
│
├── scripts/                        # Release packaging
│   ├── build_single_exe.ps1        # Single-file EXE with embedded env
│   └── package_release.ps1         # Multi-EXE release bundle
│
├── runtime/                        # Worker PID files, build logs (gitignored)
├── dist/, build/                   # PyInstaller output (gitignored)
├── ms-playwright/                  # Bundled Chromium (gitignored)
│
├── main.py                         # Worker entry point
├── progress_extraction.py          # Reporting entry point
├── Dockerfile                      # Headless container build
├── docker-compose.yml              # Single-service compose file
├── requirements.txt
├── requirements-dev.txt
├── .env.example                    # Config template (commit this)
├── .env                            # Real secrets (NEVER commit)
└── README.md
```

---

## Setup & run

### Configuration

The project is fully driven by environment variables. Copy `.env.example` to `.env` and fill in:

```bash
cp .env.example .env
# then edit .env
```

The keys break down into MongoDB connection + collection names, Playwright/browser behaviour (driver, headless flag, captcha wait), optional outbound proxy, worker runtime knobs, and the Google Sheets target (spreadsheet ID, tab name, service account JSON).

**Environment file precedence** — `crawler/config.py` loads the first file it finds, in this order:

1. The path in `$CRAWLER_ENV_FILE` (set this if you want a custom location)
2. `runtime/.env.private` (used by the packaged release bundle — operators never edit this)
3. `.env` in the project root (default for development)

### Mode 1 — Developer (CLI)

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows
# source .venv/bin/activate    # macOS / Linux

pip install -r requirements.txt
python -m playwright install chromium

python main.py                 # start one worker
python progress_extraction.py  # run reporting once
```

To run multiple workers, open multiple terminals and run `python main.py` in each. Atomic job claiming means there is no extra coordination to set up.

### Mode 2 — Windows launcher (double-click)

For operators with no Python knowledge.

1. (Developer, one-time per machine) Build the launcher EXEs:
   ```cmd
   launcher\build_launcher.bat
   ```
   Produces `dist\Crawler_01.exe`, `dist\Crawler_02.exe`, `dist\Crawler_03.exe`.

2. Operator usage:

   | Action | Step |
   |---|---|
   | Start worker slot 1 | Double-click `Crawler_01.exe` |
   | Start worker slot 2 | Double-click `Crawler_02.exe` |
   | Start worker slot 3 | Double-click `Crawler_03.exe` |
   | Stop a worker | Press `Ctrl+C` in its terminal window |

   Each `.exe` opens its own console and Chromium. The slots are independent.

### Mode 3 — Single-file EXE (packaged release)

When the target environment can run exactly one self-contained executable:

```powershell
.\scripts\build_single_exe.ps1 `
    -EnvFile C:\path\to\secure\.env `
    -OutputName ResilientCrawler `
    -Version 1.0.0
```

This produces `dist\ResilientCrawler.exe` containing Python, the crawler code, the Playwright Chromium binary, and the operator's `.env` as a hidden bundled file. Distribute only that one `.exe`.

> **The single-file EXE embeds the contents of the `.env` you pass it.** Treat the resulting binary as a secret. Do not publish it publicly under any circumstances.

### Mode 4 — Docker (headless)

```bash
docker compose up --build
```

The compose file mounts `.env` via `env_file:` and overrides `HEADLESS=1` and `WORKER_PYTHON` so the container uses its own Python. Headless mode means there is no visible browser for an operator to clear a challenge in; use Docker mode only for sources that do not present interactive challenges, or in combination with an external challenge-resolution path that you provide.

---

## Responsible use

This project demonstrates an engineering approach to extracting data from a JavaScript-rendered, access-controlled public records portal. Whether you should run it against any particular site is a question this code cannot answer for you. Some guidelines I built into the design and would expect any operator to keep:

- **Public information only.** This is intended for data that is already published publicly — court hearings listed for public attendance, regulatory filings, public statistical releases. It is not intended for, and should not be pointed at, gated, paywalled, or personal data.
- **Respect the source's stated rules.** Read the site's robots.txt, terms of service, and any rate-limit guidance before deploying. If the source publishes an API or bulk-download endpoint, prefer that.
- **Rate limit yourself.** The worker model defaults to a small number of concurrent browsers — three slots, one job at a time per slot. That is a deliberate ceiling, not an accidental one. Resist the urge to run twenty parallel browsers against a single source.
- **Pause on challenges; do not bypass them.** When the source shows an interactive challenge, the crawler stops and waits for a human to resolve it. It does not attempt automated solving, captcha-farm services, or any other bypass. Treat the challenge as the source's explicit "slow down" signal and honor it.
- **Identify yourself if appropriate.** Playwright lets you set the user agent. Identifying your crawl honestly is usually the right default.
- **Crawl off-peak.** Schedule the crawl when the source is least loaded. If you don't know when that is, pick the small hours of the source's local timezone.
- **No PII, no resale.** The default downstream pipeline writes to a private MongoDB instance and a private Google Sheet. If your specific crawl yields personal data, that is your responsibility to handle under the applicable privacy regime — not a problem the crawler architecture solves for you.

The captcha-and-proxy mechanics in this codebase exist because the original deployment ran against a source that legitimately presented those obstacles to good-faith users. They are framed here as engineering features for fault tolerance and stable egress, not as evasion tooling.

---

## What I built / skills demonstrated

I was the lead developer on this system, end to end:

- **System architecture** — picked the atomic-claim-on-Mongo pattern over a heavier queue (Celery, Redis Streams) because the simpler primitive is strictly stronger here: there is no scheduler to keep alive, no broker to recover, and horizontal scaling is "start another worker."
- **Fault tolerance design** — defined the `pending → running → done` invariant, mapped every failure mode (browser close, Ctrl+C, network blip, hung challenge, unhandled exception) onto a status transition, and made sure each one is observable in the log collection.
- **Browser automation under hostile rendering** — Playwright over a JavaScript-rendered DOM with an interactive challenge layer in front of the content, handling tab-close and target-close exceptions cleanly enough that the worker never leaves a half-finished job behind.
- **Operator UX for non-technical users** — three execution modes from one codebase (CLI, launcher EXEs, single-file frozen EXE), each driven by the same `main.py`. The launcher detects whether it is frozen, picks the right Python, and writes a PID file so double-clicking the same icon twice does not start two workers.
- **Cross-team reporting** — the same logs that drive debugging are aggregated into a Google Sheet that non-technical stakeholders watch. One source of truth, two audiences, no extra service.
- **Packaging and release engineering** — PowerShell scripts that build, embed secrets into a hidden bundled file via PyInstaller, version-stamp the executable's metadata, and either copy or zip the release. Operators run a one-line script; developers don't manage build environments by hand.

The system was deployed and ran daily in production, claimed jobs without conflict across multiple workers and multiple physical machines, and survived Ctrl+C, closed browsers, and full system restarts without losing or duplicating data.

---

## Disclaimer

This is the **portfolio-sanitized version** of a production codebase. To make it publishable:

- The original target system has been generalized to "a JavaScript-rendered, access-controlled public records portal." The example URL pattern in `crawler/engine.py` is illustrative; the original host has been removed.
- Collection names, environment variable names, and internal project names have been replaced with neutral equivalents.
- The original code contained internal-network identity normalization (mapping LAN IPs and machine hostnames back to specific human operators). That code has been removed entirely; worker identity now passes through as whatever the host reports, with no internal mapping table baked into the source.
- All crawl results have been removed; the `progress_extraction/data_extraction/` directory exists only as a destination for the operator's own future CSV exports.
- All real secrets — MongoDB credentials, Google Service Account JSON, outbound proxy endpoints — have been moved to environment variables and replaced in templates with placeholders. The real `.env` is gitignored.
- Build artifacts (PyInstaller output, bundled Chromium) are gitignored and not shipped.

The engineering shape — the state machine, the atomic claim, the layered interrupt handlers, the launcher/worker split, the reporting pipeline, the packaging modes — is faithful to the original.
