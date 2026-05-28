from __future__ import annotations

from datetime import datetime, timezone
from typing import List, Dict, Any

from zoneinfo import ZoneInfo

from crawler.db import jobs_coll
from crawler.config import cfg


TZ_DISPLAY = ZoneInfo(cfg.TZ if cfg.TZ else "UTC")


def load_jobs_snapshot() -> List[Dict[str, Any]]:
    """
    Pull a full snapshot of jobs from the configured jobs collection,
    sorted by date ASC then category ASC.
    """
    coll = jobs_coll()

    cursor = coll.find({}).sort(
        [
            ("date", 1),
            ("category_name", 1),
            ("_id", 1),
        ]
    )
    jobs = list(cursor)
    return jobs


def _format_updated_time(updated_at) -> str:
    """
    Convert a Mongo datetime to a human-readable string in the display
    timezone, e.g. '17 December 2025 16:16:46'.
    """
    if not updated_at:
        return ""

    if isinstance(updated_at, datetime):
        dt = updated_at
    else:
        # may arrive as an ISO string
        try:
            dt = datetime.fromisoformat(str(updated_at).replace("Z", "+00:00"))
        except Exception:
            return str(updated_at)

    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)

    dt_local = dt.astimezone(TZ_DISPLAY)
    return dt_local.strftime("%d %B %Y %H:%M:%S")

def map_time_to_bucket(dt: datetime) -> str:
    """
    Map a datetime (already in the display timezone) to a working-hours bucket.
    """
    if not dt:
        return ""

    hm = dt.hour * 60 + dt.minute  # minutes since 00:00

    if 8*60 <= hm < 9*60+30:
        return "08:00 - 09:30"
    elif 9*60+30 <= hm < 10*60+30:
        return "09:30 - 10:30"
    elif 10*60+30 <= hm < 11*60+30:
        return "10:30 - 11:30"
    elif 11*60+30 <= hm < 13*60+30:
        return "11:30 - 13:30"
    elif 13*60+30 <= hm < 14*60+30:
        return "13:30 - 14:30"
    elif 14*60+30 <= hm < 15*60+30:
        return "14:30 - 15:30"
    elif 15*60+30 <= hm < 16*60+30:
        return "15:30 - 16:30"
    elif 16*60+30 <= hm < 18*60:
        return "16:30 - 18:00"
    else:
        return ""


def build_progress_rows(jobs: List[Dict[str, Any]]) -> List[List[Any]]:
    """
    Build rows ready to push to Google Sheets and CSV.

    Columns:
    1.  No
    2.  WorkerIP
    3.  WorkerName
    4.  WorkerAlias
    5.  JobsID
    6.  CategoryName
    7.  Date
    8.  Status
    9.  NumOfData
    10. Progress(%)
    11. Time
    12. Time Hours
    13. URL
    """
    total_jobs = len(jobs)

    header = [
        "no",
        "worker_ip",
        "worker_name",
        "worker_alias",
        "jobs_id",
        "category_name",
        "date",
        "status",
        "num_of_data",
        "progress",
        "time",
        "time_hours",
        "url",
    ]

    rows: List[List[Any]] = [header]

    done_so_far = 0  # cumulative completion counter

    for idx, job in enumerate(jobs, start=1):
        last_log = job.get("last_log_meta") or {}
        timeline = last_log.get("timeline") or {}
        url_meta = job.get("url_meta") or {}

        worker_ip = last_log.get("worker_ip") or ""
        worker_name = last_log.get("worker_name") or ""
        worker_alias = last_log.get("worker_alias") or ""

        job_id = job.get("job_id") or str(job.get("_id"))
        category_name = job.get("category_name") or ""
        date_str = job.get("date") or ""
        status = job.get("status") or ""

        # --- NumOfData: only populated for jobs that reached DONE ---
        raw_num_data = last_log.get("data_inserted")
        if status == "done" and raw_num_data is not None:
            num_data_cell = raw_num_data
        else:
            num_data_cell = ""

        # --- Progress(%): cumulative, only counts DONE jobs ---
        if status == "done" and total_jobs > 0:
            done_so_far += 1
            progress_pct = done_so_far / total_jobs * 100
            progress_cell = f"{progress_pct:.2f}"
        else:
            progress_cell = ""

        updated_at = timeline.get("updated_at")
        time_str = _format_updated_time(updated_at)

        # --- time_hours ---
        time_hours = ""
        if isinstance(updated_at, datetime):
            dt = updated_at
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            dt_local = dt.astimezone(TZ_DISPLAY)
            time_hours = map_time_to_bucket(dt_local)

        url = url_meta.get("url") or ""

        row = [
            idx,            # No
            worker_ip,      # WorkerIP
            worker_name,    # WorkerName
            worker_alias,   # WorkerAlias
            job_id,         # JobsID
            category_name,  # CategoryName
            date_str,       # Date
            status,         # Status
            num_data_cell,  # NumOfData
            progress_cell,  # Progress(%)
            time_str,       # Time
            time_hours,     # Time Hours
            url,            # URL
        ]
        rows.append(row)

    return rows
