from __future__ import annotations

import time
from datetime import datetime, timezone

from crawler.config import cfg
from crawler.jobs import (
    claim_next_job,
    mark_job_success,
    mark_job_retry,
    mark_job_error,
    reset_running_to_pending,
    reset_single_job_to_pending,
    attach_last_log_meta,
)
from crawler.logger import log_event
from crawler.engine import CrawlerEngine, BrowserClosedError

import socket

worker_ip = socket.gethostbyname(socket.gethostname())

def main():
    print("[INFO] Resilient Web Crawler starting...")
    print(f"[INFO] DB: {cfg.MONGO_DB} | Jobs Collection: {cfg.JOBS_COLL}")

    engine = CrawlerEngine()
    current_job = None
    job_start_time: datetime | None = None  # for computing duration_s

    try:
        while True:
            # 1) Claim one pending job -> running (atomic in the DB)
            job_doc, initial_status, current_status = claim_next_job()
            if not job_doc:
                print("[INFO] No pending jobs. Sleeping 10s...")
                time.sleep(10)
                continue

            current_job = job_doc
            job_start_time = datetime.now(timezone.utc)

            # attempts: pull from last_log_meta if present, then +1
            last_log_meta = job_doc.get("last_log_meta") or {}
            attempts = (last_log_meta.get("attempts") or 0) + 1

            # initial timeline when the job starts running
            timeline_start = {
                "last_running": job_start_time,
                "last_error": None,
                "updated_at": job_start_time,
                "duration_s": None,
                "heartbeat_last": job_start_time,
            }

            try:
                # ====== LOG START (pending -> running) ======
                log_meta = log_event(
                    job_doc,
                    initial_status=initial_status or "pending",
                    current_status=current_status or "running",
                    last_step="fetch",
                    attempts=attempts,
                    error=None,
                    data_inserted=None,
                    timeline=timeline_start,
                    extra={"event": "start"},
                )

                attach_last_log_meta(job_doc, log_meta)

                print(
                    f"[RUN] category={job_doc.get('category_name')} "
                    f"date={job_doc.get('date')} "
                    f"job_id={job_doc.get('job_id')} "
                    f"attempts={attempts}"
                )

                # ====== RUN THE ENGINE (Playwright + parsing + insert) ======
                result_status, inserted = engine.run_single_job(
                    {**job_doc, "attempts": attempts}
                )

                # job end time
                end_time = datetime.now(timezone.utc)
                if job_start_time is not None:
                    duration_s = (end_time - job_start_time).total_seconds()
                else:
                    duration_s = None

                # ====== HANDLE OUTCOME ======
                if result_status in ("success", "no-data"):
                    updated_job = mark_job_success(job_doc, inserted)
                    attempts = updated_job.get("attempts", attempts)

                    timeline_done = {
                        "last_running": job_start_time,
                        "last_error": None,
                        "updated_at": end_time,
                        "duration_s": duration_s,
                        "heartbeat_last": end_time,
                    }

                    log_meta = log_event(
                        updated_job,
                        initial_status="running",
                        current_status="done",
                        last_step=updated_job.get("last_step"),
                        attempts=attempts,
                        error=None,
                        data_inserted=inserted,
                        timeline=timeline_done,
                        extra={"event": "done"},
                    )

                    attach_last_log_meta(updated_job, log_meta)

                    print(
                        f"[DONE] job_id={updated_job.get('_id')} "
                        f"status={updated_job.get('status')} "
                        f"last_step={updated_job.get('last_step')} "
                        f"inserted={inserted}"
                    )

                elif result_status == "retry":
                    updated_job = mark_job_retry(
                        job_doc,
                        error_msg="retry requested by engine",
                    )
                    attempts = updated_job.get("attempts", attempts)

                    timeline_retry = {
                        "last_running": job_start_time,
                        "last_error": end_time,
                        "updated_at": end_time,
                        "duration_s": duration_s,
                        "heartbeat_last": end_time,
                    }

                    log_meta = log_event(
                        updated_job,
                        initial_status="running",
                        current_status="pending",
                        last_step="retry",
                        attempts=attempts,
                        error="retry requested by engine",
                        data_inserted=inserted,
                        timeline=timeline_retry,
                        extra={"event": "retry"},
                    )

                    attach_last_log_meta(updated_job, log_meta)

                    print(
                        f"[RETRY] job_id={updated_job.get('_id')} "
                        f"status={updated_job.get('status')} attempts={attempts}"
                    )

                else:  # result_status == "error"
                    updated_job = mark_job_error(
                        job_doc,
                        error_msg="engine error",
                    )
                    attempts = updated_job.get("attempts", attempts)

                    timeline_error = {
                        "last_running": job_start_time,
                        "last_error": end_time,
                        "updated_at": end_time,
                        "duration_s": duration_s,
                        "heartbeat_last": end_time,
                    }

                    log_meta = log_event(
                        updated_job,
                        initial_status="running",
                        current_status="error",
                        last_step="error",
                        attempts=attempts,
                        error="engine error",
                        data_inserted=inserted,
                        timeline=timeline_error,
                        extra={"event": "error"},
                    )

                    attach_last_log_meta(updated_job, log_meta)

                    print(
                        f"[ERROR] job_id={updated_job.get('_id')} "
                        f"status={updated_job.get('status')} attempts={attempts}"
                    )

            except BrowserClosedError as e:
                # User closed Chromium/tab -> treat as INTERRUPTED
                end_time = datetime.now(timezone.utc)

                updated_job = reset_single_job_to_pending(
                    current_job,
                    reason=str(e),
                )

                duration_s = (
                    (end_time - job_start_time).total_seconds()
                    if job_start_time is not None
                    else None
                )

                timeline_interrupt = {
                    "last_running": job_start_time,
                    "last_error": end_time,
                    "updated_at": end_time,
                    "duration_s": duration_s,
                    "heartbeat_last": end_time,
                }

                log_meta = log_event(
                    updated_job,
                    initial_status="running",
                    current_status="pending",
                    last_step="interrupted",
                    attempts=attempts,
                    error=str(e),
                    data_inserted=None,
                    timeline=timeline_interrupt,
                    extra={"event": "interrupted_browser"},
                )

                attach_last_log_meta(updated_job, log_meta)

                print(
                    f"[INTERRUPTED] job_id={updated_job.get('_id')} "
                    f"reset to pending (browser closed): {e}"
                )

            except KeyboardInterrupt:
                # ctrl+C must mark the in-flight job as INTERRUPTED before exiting
                end_time = datetime.now(timezone.utc)

                if current_job is not None:
                    updated_job = reset_single_job_to_pending(
                        current_job,
                        reason="KeyboardInterrupt / ctrl+C",
                    )

                    duration_s = (
                        (end_time - job_start_time).total_seconds()
                        if job_start_time is not None
                        else None
                    )

                    timeline_interrupt = {
                        "last_running": job_start_time,
                        "last_error": end_time,
                        "updated_at": end_time,
                        "duration_s": duration_s,
                        "heartbeat_last": end_time,
                    }

                    log_meta = log_event(
                        updated_job,
                        initial_status="running",
                        current_status="pending",
                        last_step="interrupted",
                        attempts=attempts,
                        error="KeyboardInterrupt / ctrl+C",
                        data_inserted=None,
                        timeline=timeline_interrupt,
                        extra={"event": "interrupted_ctrlc"},
                    )

                    attach_last_log_meta(updated_job, log_meta)

                    print(
                        f"[INTERRUPTED] job_id={updated_job.get('_id')} "
                        "reset to pending due to ctrl+C"
                    )

                # stop the worker immediately
                raise

            except Exception as e:
                # Unexpected bug: send the job back to pending and log the cause
                end_time = datetime.now(timezone.utc)

                updated_job = reset_single_job_to_pending(
                    current_job,
                    reason=f"unexpected error: {e}",
                )
                attempts = updated_job.get("attempts", attempts)

                if job_start_time is not None:
                    duration_s = (end_time - job_start_time).total_seconds()
                else:
                    duration_s = None

                timeline_exception = {
                    "last_running": job_start_time,
                    "last_error": end_time,
                    "updated_at": end_time,
                    "duration_s": duration_s,
                    "heartbeat_last": end_time,
                }

                log_meta = log_event(
                    updated_job,
                    initial_status="running",
                    current_status="pending",
                    last_step="error",
                    attempts=attempts,
                    error=str(e),
                    data_inserted=None,
                    timeline=timeline_exception,
                    extra={"event": "exception"},
                )

                attach_last_log_meta(updated_job, log_meta)

                print(
                    f"[EXCEPTION] job_id={updated_job.get('_id')} "
                    f"reset to pending due to unexpected error: {e}"
                )

            finally:
                # reset local worker state
                current_job = None
                job_start_time = None

    except KeyboardInterrupt:
        print("\n[WARN] Worker stopped by ctrl+C.")

if __name__ == "__main__":
    main()
