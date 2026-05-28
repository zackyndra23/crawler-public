# Sanitization Report

Audit of the repository performed prior to public portfolio release.

- **Public project name**: `Resilient Web Crawler`
- **Generic target**: `a JavaScript-rendered, access-controlled public records portal`
- **Generic entity**: `Acme Services`
- **Code language policy**: Indonesian comments translated to English; Malay column-name heuristics replaced with generic English placeholders.

Two categories of findings:
- **TRACKED** — present in commits `5800696` and `3f8947f`. These require both working-tree sanitization **and** a git-history reset before publication.
- **WORKING TREE ONLY** — present on disk but already covered by `.gitignore`. Not in commits. Listed here so the operator confirms they remain unpublished.

---

## 1. Target-identifying strings (TRACKED)

| Location | Issue | Action |
| --- | --- | --- |
| `crawler/engine.py:34` | Hardcoded URL `https://efs.kehakiman.gov.my/efsweb/CauseList/Window/SearchResultByHearingDate.aspx?CourtID={...}&Date={...}` | Replace with `https://example.com/portal/SearchByDate.aspx?CategoryID={...}&Date={...}` and add a comment noting the URL pattern is illustrative. |
| `crawler/engine.py:185-244` | Malay column-name heuristics (`No Kes`, `Tarikh Pendengaran`, `Pemohon / Perayu`, `Mahkamah`, `Origin`, `Lokasi`, `Kandungan Permohonan`, `Jenis Pendengaran`, `Didengar / Didepan`, `Responden`) | Replace heuristic vocab and key labels with English placeholders (`CaseNo`, `HearingDate`, `Applicant`, `Category`, `Source`, `Location`, `Petition`, `HearingType`, `HearingBefore`, `Respondent`). |
| `crawler/engine.py:260-267` | No-data sentinel includes Malay `"tiada rekod"` | Keep the English `"no records to display"` / `"no record"` checks; drop the Malay phrase. |
| `crawler/config.py:53-57` | Defaults `MONGO_DB="efs_jobs"`, `DATA_COLL="efs_data_center"`, `JOBS_COLL="efs_jobs_090226_13h14"`, `LOGS_COLL="efs_logs"` — the `JOBS_COLL` literal also leaks a timestamped operational collection name | Generic defaults: `crawler`, `crawler_data`, `crawler_jobs`, `crawler_logs`. Remove the timestamped collection literal. |
| `crawler/config.py:24` | Environment variable name `EFS_ENV_FILE` | Rename to `CRAWLER_ENV_FILE`. |
| `crawler/logger.py:44-69` | Docstring references collection name `efs_logs` | Generic name in docstring. |
| `progress_extraction/progress_service.py:16-20` | Docstring references `JOBS_COLL (efs_jobs3)` | Generic reference. |
| `main.py:25` | `print("[INFO] EFS Crawler starting...")` | `print("[INFO] Resilient Web Crawler starting...")`. |
| `launcher/launcher.py:122-127` | Auto-detect venv candidate list begins with `efs_crawler/Scripts/python.exe` | Replace with `.venv/` first; drop `efs_crawler` name. |
| `launcher/build_launcher.bat:71-92` | Build emits `EFSCrawler_01/02/03.exe`; references `assets\efs.ico` | Build emits `Crawler_01/02/03.exe`; reference `assets\app.ico`. |
| `scripts/build_single_exe.ps1:2,82-83,117-123` | `$OutputName = "EFSCrawler"`, `assets\efs.ico` default, `CompanyName 'Aranea'`, `ProductName 'EFSCrawler'` | `$OutputName = "ResilientCrawler"`, `assets\app.ico`, `CompanyName 'Acme Services'`, `ProductName 'ResilientCrawler'`. |
| `scripts/package_release.ps1:14,33` | Release folder prefix `efs-crawler_`, exe glob `EFSCrawler_0*.exe` | Prefix `resilient-crawler_`, glob `Crawler_0*.exe`. |
| `README.MD` (entire file) | "Malaysia's E-Filing System (EFS)", "cause list", "court name", "Mahkamah" references | Full rewrite per Phase 4 spec. |
| `assets/efs.ico` (binary) | Filename leaks `efs`; binary content may carry target branding | **Delete from the tracked tree.** README will note operators can drop their own neutral `assets/app.ico`. |

---

## 2. Internal identity / PII (TRACKED) — most sensitive

| Location | Issue | Action |
| --- | --- | --- |
| `progress_extraction/progress_service.py:86-118` (`normalize_worker_identity`) | Hardcoded **real internal IPs** (`127.0.0.1`→`10.30.116.182`, `10.30.112.54`→`10.30.116.206`, `10.30.112.69`→`10.30.116.152`), **real internal hostnames** (`INTCOMP081`, `INTCOMP092`, `INTCOMP167`, `INTCOMP146`), **real coworker names** (`Mas Fazri`, `Mas Auzan`, `Mas Rhino`) | **Delete the function entirely** and the call site at line 171. Worker identity fields pass through unchanged downstream. |
| `crawler/logger.py:11-21` | Worker IP captured via `socket.gethostbyname(socket.gethostname())` then written to every log entry | Keep the mechanism (it's how the original system attributes logs), but document neutrally in README — the captured value is whatever the deployer's host reports; no internal IPs are baked in. |

---

## 3. Indonesian comments, docstrings, prints (TRACKED)

Bahasa Indonesia text appears in:
- `crawler/config.py` — `# Proxy dictionary untuk requests / Playwright`, `# fallback: gunakan HTTP_PROXY ...`, `# coba literal_eval dulu ...`, etc.
- `crawler/jobs.py` — docstrings: `"Ambil 1 job dengan status 'pending' ..."`, `"Retry = balikin ke pending ..."`, `"Dipakai saat ctrl+C ..."`, `"Menempelkan log_meta terakhir ..."`
- `crawler/engine.py` — many inline comments: `# Buka Chromium (HEADLESS=0 di .env biar kelihatan)`, `# proxy rotation checking`, `# Cek di DOM apakah masih ada widget ...`, etc.
- `crawler/logger.py` — `# Ditentukan sekali per worker (PC / container)`
- `main.py` — inline comments and `print("...")` statements with mixed-language tags
- `progress_extraction/*.py` — docstrings and inline comments
- `progress_extraction.py` (root) — `print("[WARN] Tidak ada job di collection. Tidak ada data untuk diexport.")`

**Action**: translate to English while preserving meaning. Keep `print(...)` log tags (`[INFO]`, `[BROWSER]`, etc.) — they're language-neutral.

---

## 4. Secrets in working tree (NOT TRACKED — confirm gitignored)

Already covered by `.gitignore` line 4 (`.env`) but listed for operator verification:

- `.env` (root, 5743 bytes) contains:
  - `MONGO_URI=mongodb://admin_zack_int521:%40France521@127.0.0.1:27017/?authSource=admin`
  - A second commented `MONGO_URI` pointing at `10.30.40.100:27017` (internal host)
  - **Two full Google Service Account JSONs** with PEM `private_key` blobs (projects `chatbot-faq-automation` and `protean-mind-466905-i3`)
  - `SA_CLIENT_EMAIL=calendar-sync-service@protean-mind-466905-i3.iam.gserviceaccount.com`
  - `PROGRESS_SHEET_ID=1U1k6oP4C3QvDbhtXlxP6LMLFXody94HMTurY1zxFTZQ`
  - `TABNAME_SHEET=Crawler_Gap_Dec2025`
  - `PROXIES={"http": "http://10.30.40.69:3128", ...}` — internal proxy host
  - `WORKER_PYTHON=C:\Users\zaki\Jack Works\Crawler\EFS_CRAWLER\efs_crawler\Scripts\python.exe` — leaks OS username and original project path
  - `EFS_ENV_FILE=C:\Users\zaki\Jack Works\Crawler\EFS_CRAWLER\.env` — same path leak

**Action**: do not modify `.env` (it's the operator's working file). Verify `.gitignore` keeps it excluded. **Critical post-publication step**: revoke the two service-account keys and rotate the MongoDB credentials — the keys exist on disk and may have been previously shared during development.

---

## 5. Build artifacts (NOT TRACKED — verify gitignored)

- `build/` — PyInstaller intermediate work for `EFSCrawler_01/02/03` and `single_exe/`. Gitignored via `.gitignore` line 23.
- `dist/EFSCrawler.exe`, `dist/EFSCrawler_01.exe`, `dist/EFSCrawler_02.exe`, `dist/EFSCrawler_03.exe` — gitignored via line 24. **The single-file `EFSCrawler.exe` embeds `runtime/.env.private` (the secret bundle) via PyInstaller `--add-data`. Never distribute these built artifacts publicly under any circumstances.**
- `ms-playwright/` — Chromium binaries, gitignored via line 37.
- `efs_crawler/` — Python virtual environment, gitignored via line 14.

**Action**: leave on disk (operator's working tree). Confirm none are committed. Recommendation: also delete `dist/*.exe` locally if the operator no longer needs the built bundle for distribution, to remove the embedded-secret artifact from disk entirely.

---

## 6. Crawl data exports (NOT TRACKED — verify gitignored)

`progress_extraction/data_extraction/` contains 26 CSV files spanning Feb 2026 – May 2026. Sampled `progress_extraction_22May2026_083456.csv`:

- Contains internal IPs: `10.30.116.181`, `10.30.116.182`, `10.30.116.184`, `10.30.116.185`
- Contains internal hostnames: `INTCOMP041`, `INTCOMP043`, `INTCOMP081`, `INTCOMP092`
- Contains real full names of coworkers: `Rolus Fransisko Sitanggang`, `Auzan Marrio Mardhianto`, `Muhammad Fazri Fernanda`, `Rino Ardiansyah`
- Contains real Malaysian court names: `Kompleks Sultan Salahuddin Abdul Aziz Shah - Mahkamah Majistret/Sesyen Jenayah`, `Mahkamah Johor Bahru`, `Kompleks Mahkamah Ipoh`, `Kompleks Mahkamah Kuala Lumpur`
- Contains live URLs with real `CourtID` UUIDs against `efs.kehakiman.gov.my`

`.gitignore` lines 59-60 already exclude `progress_extraction/data_extraction/` and `*.csv`.

**Action**: never publish these. The `.gitignore` will hold; the operator's job is to verify no `--force` or new `!` rule overrides this.

---

## 7. Path leaks (NOT TRACKED — `.env` only)

`.env` contains absolute paths embedding the OS username and original project name (`C:\Users\zaki\Jack Works\Crawler\EFS_CRAWLER\...`). Not in commits. No other tracked file contains comparable paths.

---

## 8. Captcha / proxy framing

`crawler/engine.py` includes hCaptcha-aware code (DOM probing for `iframe[src*="hcaptcha.com"]`, etc.) and accepts a proxy from environment.

**Action**: keep both as engineering features but frame them in README under "Engineering highlights" and "Responsible use" as:
- **Captcha**: a human-in-the-loop pattern — the crawler pauses when the target presents an interactive challenge so an operator can resolve it manually in the visible browser. The crawler does not attempt to bypass or solve challenges automatically.
- **Proxy**: optional, environment-driven, used at the engineering level for stable network egress. Not bundled, not documented for evasion.

No hardcoded proxy endpoints appear in source. The `.env` proxy is not committed.

---

## 9. Docker

`Dockerfile` and `docker-compose.yml` are generic (no internal registry, no hardcoded hosts). `docker-compose.yml` references `.env` via `env_file` — fine as long as the operator does not commit `.env`. No change required other than confirming the `WORKER_PYTHON` override line still makes sense after the venv-rename.

---

## 10. Git history

Working-tree sanitization **does not** rewrite history. Commits `5800696` (Initial commit) and `3f8947f` (Initial public release (sanitized portfolio version)) currently contain all the TRACKED leaks listed above. Two recommended remediation paths, both documented in the final report — operator picks one before pushing:

1. **Orphan branch** (`git checkout --orphan public/main` → `git add -A` → single commit → either replace `main` or push as the new public-facing branch). Preserves the local repository.
2. **Fresh `git init`** in a sibling directory, copy the sanitized working tree only, single initial commit. Guarantees zero residual refs/objects.

---

## Summary of planned working-tree changes

- **Edit**: `crawler/config.py`, `crawler/engine.py`, `crawler/jobs.py`, `crawler/logger.py`, `crawler/__init__.py`, `main.py`, `progress_extraction.py`, `progress_extraction/__init__.py`, `progress_extraction/progress_service.py`, `progress_extraction/google_sheet_sync.py`, `progress_extraction/csv_export.py`, `launcher/launcher.py`, `launcher/build_launcher.bat`, `scripts/build_single_exe.ps1`, `scripts/package_release.ps1`, `docker-compose.yml`, `Dockerfile`, `.gitignore`
- **Replace**: `README.MD` (full rewrite)
- **Create**: `.env.example`, `SANITIZATION_REPORT.md` (this file)
- **Delete from tracked tree**: `assets/efs.ico`
