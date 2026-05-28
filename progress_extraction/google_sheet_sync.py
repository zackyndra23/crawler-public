from __future__ import annotations

from typing import List, Any

import gspread
from google.oauth2.service_account import Credentials

from crawler.config import cfg

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]


def _get_gspread_client() -> gspread.Client:
    """
    Build a gspread client from GOOGLE_SERVICE_ACCOUNT in the environment.
    """
    sa_info = cfg.GOOGLE_SERVICE_ACCOUNT
    if not sa_info:
        raise RuntimeError("GOOGLE_SERVICE_ACCOUNT is not configured in .env")

    creds = Credentials.from_service_account_info(sa_info, scopes=SCOPES)
    client = gspread.authorize(creds)
    return client


def sync_progress_to_sheet(rows: List[List[Any]]) -> None:
    """
    Update the progress sheet:
    - open the spreadsheet by PROGRESS_SHEET_ID
    - select the TABNAME_SHEET tab (create it if missing)
    - clear the tab, then write all rows starting at A1
    """
    client = _get_gspread_client()

    if not cfg.PROGRESS_SHEET_ID:
        raise RuntimeError("PROGRESS_SHEET_ID is not set in .env")

    sh = client.open_by_key(cfg.PROGRESS_SHEET_ID)

    tab_name = cfg.TABNAME_SHEET.strip() or "Crawler_Progress"
    try:
        ws = sh.worksheet(tab_name)
    except gspread.WorksheetNotFound:
        # create the worksheet if it does not exist yet
        ws = sh.add_worksheet(title=tab_name, rows="1000", cols="10")

    # Clear existing data
    ws.clear()

    # Write new data starting at A1.
    # rows is a list of lists; rows[0] is the header.
    ws.update("A1", rows)
