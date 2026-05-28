from __future__ import annotations

from typing import List, Any

import gspread
from google.oauth2.service_account import Credentials

from crawler.config import cfg

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]


def _get_gspread_client() -> gspread.Client:
    """
    Build gspread client dari GOOGLE_SERVICE_ACCOUNT di .env
    """
    sa_info = cfg.GOOGLE_SERVICE_ACCOUNT
    if not sa_info:
        raise RuntimeError("GOOGLE_SERVICE_ACCOUNT tidak terkonfigurasi di .env")

    creds = Credentials.from_service_account_info(sa_info, scopes=SCOPES)
    client = gspread.authorize(creds)
    return client


def sync_progress_to_sheet(rows: List[List[Any]]) -> None:
    """
    Update sheet progress:
    - buka sheet berdasarkan PROGRESS_SHEET_ID
    - pakai tab TABNAME_SHEET (dibuat kalau belum ada)
    - clear isi tab, lalu tulis ulang semua rows
    """
    client = _get_gspread_client()

    if not cfg.PROGRESS_SHEET_ID:
        raise RuntimeError("PROGRESS_SHEET_ID belum di-set di .env")

    sh = client.open_by_key(cfg.PROGRESS_SHEET_ID)

    tab_name = cfg.TABNAME_SHEET.strip() or "Crawler_Progress"
    try:
        ws = sh.worksheet(tab_name)
    except gspread.WorksheetNotFound:
        # buat worksheet baru jika belum ada
        ws = sh.add_worksheet(title=tab_name, rows="1000", cols="10")

    # Clear semua data lama
    ws.clear()

    # Tulis data baru mulai A1
    # rows adalah list of list, row[0] header
    ws.update("A1", rows)