from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path
from typing import List, Any

from zoneinfo import ZoneInfo

from crawler.config import cfg


TZ_DISPLAY = ZoneInfo(cfg.TZ if cfg.TZ else "UTC")


def export_progress_csv(rows: List[List[Any]]) -> Path:
    """
    Save rows to a timestamped CSV at:
    progress_extraction/data_extraction/progress_extraction_<timestamp>.csv

    Example filename: progress_extraction_16November2025_161646.csv
    """
    base_dir = Path(__file__).resolve().parent
    out_dir = base_dir / "data_extraction"
    out_dir.mkdir(parents=True, exist_ok=True)

    now = datetime.now(TZ_DISPLAY)
    ts_label = now.strftime("%d%B%Y_%H%M%S")  # 16November2025_161646

    filename = f"progress_extraction_{ts_label}.csv"
    out_path = out_dir / filename

    with out_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        for row in rows:
            writer.writerow(row)

    return out_path
