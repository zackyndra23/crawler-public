from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, Any, Literal

from pymongo import ReturnDocument
from bson import ObjectId

from .db import jobs_coll

JobStatus = Literal[
    "pending",
    "running",
    "done",
]

def claim_next_job() -> dict | None:
    """
    Ambil 1 job dengan status 'pending' paling awal (date ASC, court_name ASC),
    dan SEKALIGUS ubah status-nya menjadi 'running' (atomic).

    Return:
        - dict dokumen job setelah di-update (status=running)
        - atau None kalau sudah tidak ada job pending.
    """
    coll = jobs_coll()

    now = datetime.now(timezone.utc)

    doc_before = coll.find_one_and_update(
        {"status": "pending"},
        {
            "$set": {
                "status": "running",
            },
            "$unset": {
                "attempts": "",
                "last_step": "",
                "updated_at": "",
            },
        },
        sort=[("date", 1), ("court_name", 1), ("_id", 1)],
        return_document=ReturnDocument.BEFORE,
    )

    if not doc_before:
        return None, None, None

    initial_status = doc_before.get("status", "pending")

    job_id = doc_before["_id"]
    doc_after = coll.find_one({"_id": job_id}) or doc_before
    current_status = doc_after.get("status", "running")
    return doc_after, initial_status, current_status

def _update_status(job_id: ObjectId, status: JobStatus, **extra_fields) -> dict:
    coll = jobs_coll()
    update = {
        "$set": {
            "status": status,
            **extra_fields,  #  tanpa updated_at
        }
    }
    return coll.find_one_and_update(
        {"_id": job_id},
        update,
        return_document=ReturnDocument.AFTER,
    )

def mark_job_success(job_doc: dict, inserted: int) -> dict:
    """
    Kalau inserted > 0 → progres selesai (100%)
    Kalau inserted = 0 → tetap done tapi inserted=0
    """
    return _update_status(
        job_doc["_id"],
        "done",
    )

def mark_job_retry(job_doc: dict, error_msg: str | None = None) -> dict:
    """
    Retry = balikin ke pending supaya bisa diambil lagi.
    Detail error ada di last_log_meta & efs_logs.
    """
    return _update_status(job_doc["_id"], "pending")

def mark_job_error(job_doc: dict, error_msg: str) -> dict:
    """
    Error fatal:
    - status di DB dikembalikan ke 'pending'
    - detail error hanya di log_meta & efs_logs
    """
    return _update_status(job_doc["_id"], "pending")


def reset_running_to_pending() -> int:
    coll = jobs_coll()
    res = coll.update_many(
        {"status": "running"},
        {"$set": {"status": "pending"}},
    )
    return res.modified_count


def reset_single_job_to_pending(job_doc: dict, reason: str | None = None) -> dict:
    """
    Dipakai saat ctrl+C di tengah proses 1 job.
    """
    return _update_status(job_doc["_id"], "pending")

def attach_last_log_meta(job_doc: dict, log_meta: dict) -> dict:
    """
    Menempelkan log_meta terakhir (biasanya saat status 'done')
    ke dokumen job di efs_jobs.

    Field yang dipakai: last_log_meta
    """
    coll = jobs_coll()
    job_id = job_doc.get("_id")
    return coll.find_one_and_update(
        {"_id": job_id},
        {"$set": {"last_log_meta": log_meta}},
        return_document=ReturnDocument.AFTER,
    )