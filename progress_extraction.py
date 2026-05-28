from __future__ import annotations

from crawler.config import cfg
from progress_extraction.progress_service import load_jobs_snapshot, build_progress_rows
from progress_extraction.google_sheet_sync import sync_progress_to_sheet
from progress_extraction.csv_export import export_progress_csv


def main() -> None:
    print("[INFO] Starting progress extraction...")

    print(f"[INFO] Mongo DB  : {cfg.MONGO_DB}")
    print(f"[INFO] Jobs coll : {cfg.JOBS_COLL}")

    jobs = load_jobs_snapshot()
    total_jobs = len(jobs)
    print(f"[INFO] Total jobs found: {total_jobs}")

    if total_jobs == 0:
        print("[WARN] Tidak ada job di collection. Tidak ada data untuk diexport.")
        return

    rows = build_progress_rows(jobs)

    # Export ke CSV lokal
    csv_path = export_progress_csv(rows)
    print(f"[OK] CSV exported to: {csv_path}")

    # Sinkron ke Google Sheet
    try:
        sync_progress_to_sheet(rows)
        print(
            f"[OK] Google Sheet updated: sheet_id={cfg.PROGRESS_SHEET_ID}, "
            f"tab={cfg.TABNAME_SHEET or 'Crawler_Progress'}"
        )
    except Exception as e:
        print(f"[ERROR] Failed to sync Google Sheet: {e}")

    print("[DONE] progress_extraction complete.")


if __name__ == "__main__":
    main()