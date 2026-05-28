from __future__ import annotations

import os
import ast
from dataclasses import dataclass, field
import json
from pathlib import Path
import sys

from dotenv import load_dotenv


def _detect_project_root() -> Path:
    frozen_base = getattr(sys, "_MEIPASS", None)
    if frozen_base:
        return Path(frozen_base)
    return Path(__file__).resolve().parents[1]


PROJECT_ROOT = _detect_project_root()
_MS_PLAYWRIGHT_DIR = PROJECT_ROOT / "ms-playwright"
if _MS_PLAYWRIGHT_DIR.exists():
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(_MS_PLAYWRIGHT_DIR))
_ENV_HINT = os.getenv("CRAWLER_ENV_FILE")
_ENV_CANDIDATES = []
if _ENV_HINT:
    _ENV_CANDIDATES.append(Path(_ENV_HINT))
_ENV_CANDIDATES.extend(
    [
        PROJECT_ROOT / "runtime" / ".env.private",
        PROJECT_ROOT / ".env",
    ]
)


def _load_first_env_file():
    """Load the first existing env file so secrets can live outside the root .env."""
    for env_path in _ENV_CANDIDATES:
        if env_path and env_path.exists():
            load_dotenv(dotenv_path=env_path, override=True)
            return env_path
    return None


ACTIVE_ENV_FILE = _load_first_env_file()


@dataclass
class Config:
    # Mongo
    MONGO_URI: str = os.getenv("MONGO_URI", "")
    MONGO_DB: str = os.getenv("MONGO_DB", "crawler")
    DATA_COLL: str = os.getenv("DATA_COLL", "crawler_data")
    JOBS_COLL: str = os.getenv("JOBS_COLL", "crawler_jobs")
    LOGS_COLL: str = os.getenv("LOGS_COLL", "crawler_logs")

    # Crawler behaviour
    PLAYWRIGHT_DRIVER: str = os.getenv("PLAYWRIGHT_DRIVER", "chromium")
    HEADLESS: bool = os.getenv("HEADLESS", "1") == "1"
    TZ: str = os.getenv("TZ", "UTC")

    # Interactive challenge handling (human-in-the-loop) & retry
    CAPTCHA_MAX_WAIT_SEC: int = int(os.getenv("CAPTCHA_MAX_WAIT_SEC", "120"))
    MAX_RETRIES: int = int(os.getenv("MAX_RETRIES", "0"))  # 0 = infinite

    # Proxy dictionary for requests / Playwright
    PROXIES: dict = field(default_factory=dict)

    def __post_init__(self):
        raw = os.getenv("PROXIES", "").strip()
        if raw:
            try:
                self.PROXIES = ast.literal_eval(raw)
            except Exception:
                # fallback: use HTTP_PROXY / HTTPS_PROXY if present
                http = os.getenv("HTTP_PROXY")
                https = os.getenv("HTTPS_PROXY")
                self.PROXIES = {}
                if http:
                    self.PROXIES["http"] = http
                if https:
                    self.PROXIES["https"] = https

        # === Google Sheet / Service Account ===
        raw_sa = os.getenv("GOOGLE_SERVICE_ACCOUNT")
        if raw_sa:
            try:
                # try literal_eval first (matches the .env serialization)
                self.GOOGLE_SERVICE_ACCOUNT = ast.literal_eval(raw_sa)
            except Exception:
                try:
                    self.GOOGLE_SERVICE_ACCOUNT = json.loads(raw_sa)
                except Exception:
                    self.GOOGLE_SERVICE_ACCOUNT = {}

        self.SA_CLIENT_EMAIL = os.getenv("SA_CLIENT_EMAIL", "")
        self.PROGRESS_SHEET_ID = os.getenv("PROGRESS_SHEET_ID", "")
        self.TABNAME_SHEET = os.getenv("TABNAME_SHEET", "").strip()

# global instance
cfg = Config()
