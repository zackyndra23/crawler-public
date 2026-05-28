from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterable, Dict, Optional

from bson import ObjectId
from .db import logs_coll
import socket


# Ditentukan sekali per worker (PC / container)
try:
    WORKER_NAME = socket.gethostname()
except Exception:
    WORKER_NAME = "unknown"

try:
    WORKER_IP = socket.gethostbyname(socket.gethostname())
except Exception:
    WORKER_IP = "unknown"


def _ensure_error_list(error: Any | Iterable[Any] | None) -> list:
    if error is None:
        return []
    if isinstance(error, (list, tuple, set)):
        return [str(e) for e in error]
    return [str(error)]


def log_event(
    job_doc: dict,
    *,
    initial_status: str,
    current_status: str,
    last_step: str | None = None,
    attempts: int | None = None,
    error: Any | Iterable[Any] | None = None,
    data_inserted: int | None = None,
    timeline: Optional[Dict[str, Any]] = None,
    extra: dict | None = None,
) -> Dict[str, Any]:
    """
    Struktur efs_logs:

    {
      job_id: ObjectId / str,
      url_meta: {...},   # biasanya job_doc["meta"]
      log_meta: {
        initial_status: "...",
        current_status: "...",
        last_step: "...",
        attempts: <int|null>,
        error: [...],
        data_inserted: <int|null>,
        worker_ip: "...",
        timeline: {
          last_running: <datetime|null>,
          last_error: <datetime|null>,
          updated_at: <datetime>,
          duration_s: <float|null>,
          heartbeat_last: <datetime>
        }
      },
      extra: {...},
      created_at: <UTC datetime>
    }

    Fungsi ini sekarang mengembalikan log_meta (dict) supaya bisa
    ditempel ke efs_jobs sebagai last_log_meta kalau perlu.
    """
    lc = logs_coll()

    job_id = job_doc.get("_id")
    if isinstance(job_id, str):
        try:
            job_id = ObjectId(job_id)
        except Exception:
            pass

    # cari meta di beberapa kemungkinan field
    url_meta = (
        job_doc.get("url_meta")
        or job_doc.get("meta")
        or {}
    )
    error_list = _ensure_error_list(error)
    timeline = timeline or {}

    log_meta = {
        "initial_status": initial_status,
        "current_status": current_status,
        "last_step": last_step,
        "attempts": attempts,
        "error": error_list,
        "data_inserted": data_inserted,
        "worker_ip": WORKER_IP,
        "worker_name": WORKER_NAME,
        "timeline": timeline,
    }

    log_doc = {
        "job_id": job_id,
        "url_meta": url_meta,
        "log_meta": log_meta,
        "extra": extra or {},
        "created_at": datetime.now(timezone.utc),
    }

    lc.insert_one(log_doc)
    return log_meta