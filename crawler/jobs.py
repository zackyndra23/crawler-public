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
    Atomically claim the earliest 'pending' job (sorted by date ASC, category ASC)
    and flip its status to 'running' in a single operation.

    Returns:
        - the updated job document (status='running'), the initial status, and the current status
        - or (None, None, None) when no pending job exists.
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
        sort=[("date", 1), ("category_name", 1), ("_id", 1)],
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
            **extra_fields,
        }
    }
    return coll.find_one_and_update(
        {"_id": job_id},
        update,
        return_document=ReturnDocument.AFTER,
    )

def mark_job_success(job_doc: dict, inserted: int) -> dict:
    """
    If inserted > 0  -> job completed with data (100%).
    If inserted == 0 -> still 'done' but inserted=0 (no rows on this page).
    """
    return _update_status(
        job_doc["_id"],
        "done",
    )

def mark_job_retry(job_doc: dict, error_msg: str | None = None) -> dict:
    """
    Retry = return the job to 'pending' so another worker can pick it up.
    Detailed error info lives in last_log_meta and the logs collection.
    """
    return _update_status(job_doc["_id"], "pending")

def mark_job_error(job_doc: dict, error_msg: str) -> dict:
    """
    Fatal error:
    - status in the DB returns to 'pending'
    - error details only live in log_meta and the logs collection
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
    Used when ctrl+C interrupts a job mid-processing.
    """
    return _update_status(job_doc["_id"], "pending")

def attach_last_log_meta(job_doc: dict, log_meta: dict) -> dict:
    """
    Attach the most recent log_meta (typically at 'done') to the job document.

    Field name: last_log_meta
    """
    coll = jobs_coll()
    job_id = job_doc.get("_id")
    return coll.find_one_and_update(
        {"_id": job_id},
        {"$set": {"last_log_meta": log_meta}},
        return_document=ReturnDocument.AFTER,
    )
