from __future__ import annotations

from datetime import datetime, timezone
from typing import List, Dict, Any

from zoneinfo import ZoneInfo

from crawler.db import jobs_coll
from crawler.config import cfg


TZ_JAKARTA = ZoneInfo("Asia/Jakarta")


def load_jobs_snapshot() -> List[Dict[str, Any]]:
    """
    Ambil snapshot semua jobs dari collection JOBS_COLL (efs_jobs3),
    diurutkan Date ASC, CourtName ASC.
    """
    coll = jobs_coll()

    cursor = coll.find({}).sort(
        [
            ("date", 1),
            ("court_name", 1),
            ("_id", 1),
        ]
    )
    jobs = list(cursor)
    return jobs


def _format_updated_time(updated_at) -> str:
    """
    Convert updated_at (Mongo datetime) ke format:
    '17 December 2025 16:16:46'
    """
    if not updated_at:
        return ""

    if isinstance(updated_at, datetime):
        dt = updated_at
    else:
        # jika datang sebagai string ISO
        try:
            dt = datetime.fromisoformat(str(updated_at).replace("Z", "+00:00"))
        except Exception:
            return str(updated_at)

    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)

    dt_local = dt.astimezone(TZ_JAKARTA)
    return dt_local.strftime("%d %B %Y %H:%M:%S")

def map_time_to_bucket(dt: datetime) -> str:
    """
    Mapping waktu ke bucket jam kerja.
    Input: datetime (sudah timezone Asia/Jakarta)
    Output: label time_hours
    """
    if not dt:
        return ""

    hm = dt.hour * 60 + dt.minute  # menit sejak 00:00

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

def normalize_worker_identity(worker_ip: str, worker_alias: str) -> tuple[str, str]:
    """
    Samakan variasi identity worker agar konsisten untuk analisis.
    - 127.0.0.1 dianggap sama dengan 10.30.116.182
    - INTCOMP081@127.0.0.1 dianggap sama dengan Mas Fazri
    """
    worker_ip = (worker_ip or "").strip()
    worker_alias = (worker_alias or "").strip()

    # Rule 1: IP local -> IP real (seragam)
    if worker_ip == "127.0.0.1":
        worker_ip = "10.30.116.182"

    if worker_ip == "10.30.112.54":
        worker_ip = "10.30.116.206"

    if worker_ip == "10.30.112.69":
        worker_ip = "10.30.116.152"

    # Rule 2: alias aneh -> alias seragam
    if worker_alias == "INTCOMP081@127.0.0.1":
        worker_alias = "Mas Fazri"

    if worker_alias == "INTCOMP092@127.0.0.1":
        worker_alias = "Mas Fazri"

    if worker_alias == "INTCOMP167@10.30.112.69":
        worker_alias = "Mas Auzan"

    if worker_alias == "INTCOMP146@10.30.112.54":
        worker_alias = "Mas Rhino"

    return worker_ip, worker_alias

def build_progress_rows(jobs: List[Dict[str, Any]]) -> List[List[Any]]:
    """
    Susun baris-baris yang siap dikirim ke Google Sheet dan CSV.

    Kolom:
    1. No
    2. WorkerIP
    3. WorkerName
    4. WorkerAlias
    5. JobsID
    6. CourtName
    7. Date
    8. Status
    9. NumOfData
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
        "court_name",
        "date",
        "status",
        "num_of_data",
        "progress",
        "time",
        "time_hours",
        "url",
    ]

    rows: List[List[Any]] = [header]

    done_so_far = 0  # progres kumulatif

    for idx, job in enumerate(jobs, start=1):
        last_log = job.get("last_log_meta") or {}
        timeline = last_log.get("timeline") or {}
        url_meta = job.get("url_meta") or {}

        worker_ip = last_log.get("worker_ip") or ""
        worker_name = last_log.get("worker_name") or ""
        worker_alias = last_log.get("worker_alias") or ""

        # --- normalize worker identity for analytics ---
        worker_ip, worker_alias = normalize_worker_identity(worker_ip, worker_alias)

        job_id = job.get("job_id") or str(job.get("_id"))
        court_name = job.get("court_name") or ""
        date_str = job.get("date") or ""
        status = job.get("status") or ""

        # --- NumOfData: hanya diisi kalau job sudah DONE ---
        raw_num_data = last_log.get("data_inserted")
        if status == "done" and raw_num_data is not None:
            num_data_cell = raw_num_data
        else:
            num_data_cell = ""

        # --- Progress(%): kumulatif, hanya untuk job DONE ---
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
            dt_local = dt.astimezone(TZ_JAKARTA)
            time_hours = map_time_to_bucket(dt_local)

        url = url_meta.get("url") or ""

        row = [
            idx,            # No
            worker_ip,      # WorkerIP
            worker_name,    # WorkerName
            worker_alias,   # WorkerAlias
            job_id,         # JobsID
            court_name,     # CourtName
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