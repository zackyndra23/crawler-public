# EFS Crawler

## Overview
The **EFS Crawler** is a production-grade, Playwright-based automation system designed to crawl Malaysia’s **E-Filing System (EFS)** cause list data at scale. The project is built with reliability, resumability, and non-technical operability in mind.

The system supports:
- Parallel crawling with multiple isolated workers (Chromium instances)
- Robust job state management (`pending → running → done / interrupted`)
- Graceful interruption handling (Ctrl+C, browser close, system shutdown)
- Structured logging for auditability
- Automated progress extraction and Google Sheets synchronization
- A double-click launcher experience for non-technical operators

This document explains the project **end-to-end**, including configuration, architecture, runtime flow, and how to operate it for both developers and non-technical users.

---

## Project Structure

```
EFS_CRAWLER/
├─ crawler/                 # Core crawler logic
│  ├─ config.py             # Load .env, parse proxies, runtime flags
│  ├─ db.py                 # MongoDB connection helpers
│  ├─ jobs.py               # Job fetch/update (efs_jobs)
│  ├─ logger.py             # Structured logging (efs_logs)
│  └─ engine.py             # Single-job execution (Playwright)
│
├─ launcher/                # Windows launcher (non-technical users)
│  ├─ launcher.py
│  └─ build_launcher.bat
│
├─ progress_extraction/     # Post-run analytics & reporting
│  ├─ progress_service.py
│  ├─ google_sheet_sync.py
│  ├─ csv_export.py
│  └─ data_extraction/
│
├─ runtime/                 # Runtime-only state (ignored by git)
│  ├─ pids_slot*.json
│  └─ *.log
│
├─ dist/                    # Built executables (ignored by git)
│  ├─ EFSCrawler_01.exe
│  ├─ EFSCrawler_02.exe
│  └─ EFSCrawler_03.exe
│
├─ main.py                  # Worker entrypoint
├─ progress_extraction.py
├─ requirements.txt
├─ .env                     # Runtime configuration (not committed)
├─ .env.example             # Configuration template
└─ README.md
```

---

## 1. Environment Configuration (`.env`)

The crawler is fully driven by environment variables. Below is the **expected pattern** for `.env` (values are examples).

```env
# =========================
# MongoDB
# =========================
MONGO_URI=
MONGO_DB=
JOBS_COLLECTION=
LOGS_COLLECTION=
DATA_COLLECTION=

# =========================
# Playwright / Browser
# =========================
PLAYWRIGHT_DRIVER=chromium
HEADLESS=0

# =========================
# Proxy (optional)
# =========================
PROXIES={"http": "http://proxy:port", "https": "http://proxy:port"}

# =========================
# Worker Runtime
# =========================
WORKER_PYTHON=C:\\path\\to\\venv\\Scripts\\python.exe
WORKER_START_DELAY_S=0.5

# =========================
# Progress Extraction
# =========================
GOOGLE_SHEET_ID=your_google_sheet_id
GOOGLE_SHEET_CREDENTIALS=path/to/credentials.json
```

> **Important**: `.env` is intentionally excluded from Git. Always use `.env.example` as a reference for new developers.

---

## 2. End-to-End System Flow

### 2.1 Job Lifecycle

Jobs are stored in MongoDB (`efs_jobs`) and follow a strict lifecycle:

```
pending → running → done
                 ↘ interrupted → pending
```

- **pending**: Job is available to be picked up by a worker
- **running**: Job is currently being processed
- **done**: Job completed successfully
- **interrupted**: Job was stopped by user/system and safely returned to `pending`

This design guarantees **no stuck jobs** and supports safe retries.

---

### 2.2 Crawling & Parsing

Each worker executes the following steps:

1. Fetch one `pending` job atomically
2. Mark job as `running`
3. Launch a dedicated Chromium instance (Playwright)
4. Navigate to EFS Cause List URL
5. Handle possible captcha / empty result / dynamic rendering
6. Parse HTML tables into structured rows
7. Insert valid records into `efs_data_center3`
8. Update job status to `done`

**Important rule**:
- Rows such as `"No records to display"` are explicitly filtered and **never stored as data**

---

### 2.3 Interruption Handling (Critical Feature)

The crawler is designed to survive **real-world operator behavior**:

| Scenario | Behavior |
|--------|----------|
| Ctrl+C in worker terminal | Job reset to `pending`, logged as `interrupted` |
| Chromium closed by user | Job reset to `pending`, logged as `interrupted_browser` |
| Launcher closed | Worker receives interrupt, cleans up safely |
| System shutdown | Incomplete jobs naturally return to `pending` on next run |

No job is ever left in a permanent `running` state.

---

### 2.4 Logging & Audit Trail

Every job execution produces a structured log entry in `efs_logs`, including:

- Job ID
- Court name
- Date
- Worker IP / PID
- Initial & final status
- Duration
- Error or interruption reason
- Timeline metadata

This enables:
- Operational monitoring
- Failure analysis
- Compliance & audit reporting

---

### 2.5 Progress Extraction & Google Sheets

After (or during) crawling, the system supports automated reporting:

1. Aggregate job & data statistics from MongoDB
2. Export progress snapshots to CSV
3. Sync summarized metrics to Google Sheets

Typical use cases:
- Daily crawl completion tracking
- Gap analysis per court/date
- Stakeholder dashboards (non-technical)

---

## 3. How to Run the System

### 3.1 Developer Mode (Technical Users)

For developers or engineers:

```bash
# create venv
python -m venv efs_crawler

# activate
source efs_crawler/bin/activate  # Linux/Mac
# or
.\\efs_crawler\\Scripts\\activate  # Windows

# install dependencies
pip install -r requirements.txt

# install playwright browser
playwright install chromium

# run a single worker
python main.py
```

Multiple workers can be started manually by running `main.py` in multiple terminals.

#### Build Windows Launchers (EFSCrawler_01 / EFSCrawler_02 / EFSCrawler_03)

> The `build/` and `dist/` directories are intentionally excluded from Git.
> Developers must generate the Windows launcher executables locally.

These launcher executables are required for non-technical operators who run the crawler by double-clicking an icon instead of using the command line.

# Build Windows Launchers (EFSCrawler_01 / EFSCrawler_02 / EFSCrawler_03)

> This document explains how developers generate the Windows launcher executables locally.
> The `build/` and `dist/` directories are intentionally excluded from Git.

The launcher executables allow **non-technical operators** to run the crawler by **double-clicking an icon**, without using the command line.

---

## Prerequisites

* Windows OS
* Python installed (recommended: Python 3.12.x)
* Repository cloned locally

---

## Build Steps (Windows Only)

Follow these steps **in order**.

### 1. Create and activate a virtual environment

```bat
python -m venv efs_crawler
.\efs_crawler\Scripts\activate
```

---

### 2. Install runtime and development dependencies

```bat
pip install -r requirements.txt
pip install -r requirements-dev.txt
```

---

### 3. Install Playwright browser binaries

```bat
python -m playwright install chromium
```

---

### 4. Build the launcher executables

```bat
launcher\build_launcher.bat
```

---

## Output

After a successful build, the following executables will be generated:

```
dist/
├─ EFSCrawler_01.exe
├─ EFSCrawler_02.exe
└─ EFSCrawler_03.exe
```

Each executable represents **one isolated crawler worker**:

* **1 executable = 1 terminal window**
* **1 executable = 1 Chromium instance**
* Workers are fully independent and do not interfere with each other

---

## Notes

* These `.exe` files are **not committed to Git** and must be rebuilt on each developer or operator machine.
* To control which Python environment the launcher uses, set `WORKER_PYTHON` in the `.env` file.
* If the executables already exist and are unchanged, this build step can be skipped.

---

## Intended Usage

* Developers: generate the executables once per machine or environment change
* Operators: only use the generated `.exe` files (no Python or CLI knowledge required)

---

### 3.2 Non-Technical Mode (Double-Click Executables)

For operators or analysts with **no Python knowledge**:

1. Build launchers (one-time, developer only):
   ```bat
   launcher\\build_launcher.bat
   ```

2. Distribute the following files/folders:
   - `EFSCrawler_01.exe`
   - `EFSCrawler_02.exe`
   - `EFSCrawler_03.exe`
   - `.env`
   - `crawler/`, `main.py`

3. Usage:

| Action | Operator Step |
|------|---------------|
| Start worker 1 | Double-click `EFSCrawler_01.exe` |
| Start worker 2 | Double-click `EFSCrawler_02.exe` |
| Start worker 3 | Double-click `EFSCrawler_03.exe` |
| Stop a worker | Press `Ctrl + C` in its terminal |

Each executable:
- Launches **exactly one worker**
- Opens **one Chromium instance**
- Has its **own terminal and PID**

Workers are fully isolated and never interfere with each other.

### 3.3 Packaged Local Bundle (Hidden `.env`)

If you want to hand the crawler to an operator without exposing or editing `.env`, ship a pre-built bundle instead:

1. Keep your canonical secrets in a secure `.env` (not committed to Git).
2. Run the helper script from the repo root:
   ```powershell
   .\scripts\package_release.ps1 -EnvFile C:\secure\efs.env
   ```
   - The script calls `launcher\build_launcher.bat`, copies `crawler/`, `main.py`, `progress_extraction/`, and drops the PyInstaller EXEs into `release\efs-crawler_YYYYMMDD_hhmmss\workers`.
   - Your secrets are copied to `release\...\runtime\.env.private`, marked as a hidden file so operators do not see or edit it.
   - Pass `-SkipBuild` to reuse existing EXEs or `-NoZip` to skip the auto-generated `.zip` archive.
3. Distribute the zip/folder under `release\...` to your user. They just unzip and double-click `workers\EFSCrawler_01.exe` (etc.).

`crawler/config.py` now automatically loads environment variables from `runtime\.env.private`, the `EFS_ENV_FILE` override, or the root `.env`, so both developers and packaged builds use the same code without exposing secrets.

> **Launcher icon**: Drop a `.ico` file at `assets\efs.ico` (or set `LAUNCHER_ICON=C:\path\to\icon.ico` before running `launcher\build_launcher.bat`) and the generated `EFSCrawler_0X.exe` files will use that logo.

### 3.4 Single-File Worker EXE

If you truly need to hand out **only one `.exe`** (no folders, no `.env`), build the frozen worker instead:

1. Prepare your secrets in an `.env` file that stays on the build machine.
2. Run:
   ```powershell
   .\scripts\build_single_exe.ps1 -EnvFile C:\secure\efs.env -OutputName EFSCrawler -Version 1.0.0
   ```
   This script:
   - Reuses `.venv` (creates it if missing) and installs `requirements.txt`.
   - Downloads the Playwright Chromium bundle into `ms-playwright/` so the browser ships inside the EXE.
   - Copies your `.env` into `runtime\.env.private` and hides it.
   - Calls PyInstaller (optionally embedding version info and icons) to bundle `main.py`, all crawler modules, the hidden env file, and the Playwright binaries into `dist\EFSCrawler.exe`.
3. Share only `dist\EFSCrawler.exe`. Operators double-click it to start a crawler worker; run it again whenever they need another session.

> **Single EXE metadata**  
> - `-IconPath C:\logo\efs.ico` (or drop `assets\efs.ico`) brands the executable.  
> - `-Version 1.2.3` stamps the FileVersion/ProductVersion fields in the Properties dialog.  

Notes:
- The EXE contains your secrets and browser binaries, so expect a few hundred megabytes.
- No additional files are required on the user machine; everything unpacks to a temporary folder each time it runs.
- If you update `.env` or the crawler code, rebuild the EXE so the embedded payload stays in sync.

---

## Design Philosophy

- **Fail-safe by default**: interruptions are expected, not exceptional
- **Human-in-the-loop friendly**: browser visibility and manual intervention supported
- **Operational clarity**: clear logs, explicit states, predictable behavior
- **Separation of concerns**: crawler core ≠ launcher ≠ analytics

---

## Final Notes

This project is designed and maintained with the mindset of a **Data Scientist & AI Engineer**, prioritizing:
- Data correctness
- Reproducibility
- Operational robustness
- Scalability for regional and multi-court expansion
