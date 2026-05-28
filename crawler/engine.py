from __future__ import annotations

from typing import Tuple, List, Dict, Any
from datetime import datetime
import time

from playwright.sync_api import sync_playwright
from playwright._impl._errors import TargetClosedError
from bs4 import BeautifulSoup

from .config import cfg
from .db import data_coll

class BrowserClosedError(Exception):
    pass

class CrawlerEngine:
    def __init__(self):
        self._data_coll = data_coll()

    def _build_meta_from_job(self, job_doc: dict) -> dict:
        meta = job_doc.get("meta") or {}

        category_id = job_doc.get("category_id") or meta.get("category_id")
        category_name = job_doc.get("category_name") or meta.get("category_name")
        date_str = job_doc.get("date") or meta.get("date")

        url = meta.get("url")
        if not url and category_id and date_str:
            yyyy, mm, dd = date_str[:4], date_str[5:7], date_str[8:10]
            date_param = f"{dd}%2f{mm}%2f{yyyy}+00%3a00%3a00"
            # Illustrative URL pattern. Replace the host/path with the actual
            # public records portal you operate against.
            url = (
                "https://example.com/portal/SearchByDate.aspx"
                f"?CategoryID={category_id}&Date={date_param}"
            )

        meta.update(
            {
                "category_id": category_id,
                "category_name": category_name,
                "date": date_str,
                "url": url,
            }
        )
        return meta

    def _open_page_and_get_html(self, url: str) -> Tuple[str, bool]:
        """
        Launch Chromium (HEADLESS=0 in .env makes it visible),
        attach an optional proxy, open the URL, and if an interactive human
        challenge is present, wait for a human operator to clear it.

        Returns:
            (html, still_captcha)
            - still_captcha = False -> challenge gone / never appeared
            - still_captcha = True  -> challenge still visible after the timeout
        """
        with sync_playwright() as p:
            browser_type = getattr(p, cfg.PLAYWRIGHT_DRIVER)

            proxy_cfg = None
            if cfg.PROXIES and "http" in cfg.PROXIES:
                proxy_cfg = {"server": cfg.PROXIES["http"]}

            browser = None
            try:
                browser = browser_type.launch(
                    headless=cfg.HEADLESS,
                    proxy=proxy_cfg,
                    # IMPORTANT: let Python handle ctrl+C so we can reset job -> pending cleanly
                    handle_sigint=False,
                    handle_sigterm=False,
                    handle_sighup=False,
                )
                page = browser.new_page()

                print(f"[BROWSER] Opening URL: {url}")
                try:
                    page.goto(url, wait_until="networkidle", timeout=120_000)
                except TargetClosedError:
                    raise BrowserClosedError("Browser/Chromium was closed by user (during goto)")

                def has_visible_hcaptcha() -> bool:
                    """
                    Check the DOM for a visible hCaptcha widget.
                    If the element exists but is hidden (display:none / visibility:hidden /
                    opacity:0), treat the challenge as already resolved.
                    """
                    try:
                        return page.evaluate(
                            """
                            () => {
                                const el = document.querySelector(
                                'iframe[src*="hcaptcha.com"], \
                                iframe[src*="newassets.hcaptcha.com"], \
                                div[data-hcaptcha]'
                                );
                                if (!el) return false;
                                const style = window.getComputedStyle(el);
                                return style.display !== 'none'
                                    && style.visibility !== 'hidden'
                                    && style.opacity !== '0';
                            }
                            """
                        )
                    except TargetClosedError:
                        # Target/page closed while checking the challenge
                        raise BrowserClosedError("Browser/Chromium was closed by user")
                    except Exception:
                        # If evaluation errors out, do not block the worker -> treat as no challenge
                        return False

                # --- FIRST CHECK: is there an hCaptcha widget at all?
                if not has_visible_hcaptcha():
                    html = page.content()
                    print("[BROWSER] No visible hCaptcha widget detected, proceeding immediately.")
                    return html, False  # no challenge

                # --- IF PRESENT: wait for the human operator to clear it (bounded)
                print(
                    f"[BROWSER] hCaptcha detected. Please solve it in the browser window.\n"
                    f"[BROWSER] Will wait up to {cfg.CAPTCHA_MAX_WAIT_SEC}s, "
                    "but will continue as soon as captcha is cleared."
                )

                start = time.time()
                still_captcha = True

                while True:
                    try:
                        page.wait_for_timeout(2_000)  # 2 seconds
                        # If the user closes the tab/window, Playwright raises TargetClosedError
                        if page.is_closed():
                            raise BrowserClosedError("Browser/Chromium was closed by user")
                    except TargetClosedError:
                        raise BrowserClosedError("Browser/Chromium was closed by user")

                    still_captcha = has_visible_hcaptcha()

                    if not still_captcha:
                        elapsed = time.time() - start
                        print(f"[BROWSER] hCaptcha cleared after {elapsed:.1f}s, proceeding to parse.")
                        break

                    elapsed = time.time() - start
                    if elapsed >= cfg.CAPTCHA_MAX_WAIT_SEC:
                        print(
                            f"[BROWSER] Max wait {cfg.CAPTCHA_MAX_WAIT_SEC}s reached, "
                            "hCaptcha still visible. Will mark as retry/error."
                        )
                        still_captcha = True
                        break

                try:
                    html = page.content()
                except TargetClosedError:
                    raise BrowserClosedError("Browser/Chromium was closed by user")

                return html, still_captcha

            except KeyboardInterrupt:
                # ctrl+C must terminate the worker (handled in main.py)
                raise

            except TargetClosedError:
                # User closed the Chromium tab/window -> treat as interrupted
                raise BrowserClosedError("Browser/Chromium was closed by user")

            finally:
                if browser is not None:
                    try:
                        browser.close()
                    except Exception:
                        pass

    def _parse_html_to_rows(self, html: str, meta: dict) -> List[Dict[str, Any]]:
        """
        Parse the listing HTML and return a list of insert-ready documents.

        - Find the table whose header looks like a records listing (contains
          "Case" / "Hearing Date" or similar).
        - Map each column to a field such as:
            CaseNo, Source, HearingBefore, HearingType,
            Petition, Location, Applicant, Respondent, HearingDate
        """
        soup = BeautifulSoup(html, "html.parser")

        def norm(text: str) -> str:
            return " ".join(text.split()).strip().lower()

        tables = soup.find_all("table")
        target_table = None
        header_texts: List[str] = []

        # 1) Locate a table whose header looks like the listing
        for tbl in tables:
            header_row = tbl.find("tr")
            if not header_row:
                continue

            headers = [norm(th.get_text()) for th in header_row.find_all(["th", "td"])]
            if not headers:
                continue

            # heuristic: header contains 'case' / 'hearing date'
            if any("case" in h and "no" in h for h in headers) or any(
                "hearing" in h and "date" in h for h in headers
            ):
                target_table = tbl
                header_texts = headers
                break

        if not target_table or not header_texts:
            # no matching listing table found
            print("[PARSER] No matching records-listing table found.")
            return []

        # 2) Build the column -> field-name mapping
        key_map: List[str] = []
        for h in header_texts:
            if "case" in h and "no" in h:
                key_map.append("CaseNo")
            elif "source" in h or "category" in h:
                key_map.append("Source")
            elif "hearing" in h and "before" in h:
                key_map.append("HearingBefore")
            elif "hearing" in h and "type" in h:
                key_map.append("HearingType")
            elif "petition" in h or "subject" in h:
                key_map.append("Petition")
            elif "location" in h:
                key_map.append("Location")
            elif "applicant" in h or "petitioner" in h:
                key_map.append("Applicant")
            elif "respondent" in h:
                key_map.append("Respondent")
            elif "hearing" in h and "date" in h:
                key_map.append("HearingDate")
            else:
                # fallback: keep the original header text
                key_map.append(h or f"col_{len(key_map)}")

        rows: List[Dict[str, Any]] = []

        # 3) Iterate over data rows (skip the header row)
        for tr in target_table.find_all("tr")[1:]:
            tds = tr.find_all("td")
            if not tds:
                continue

            values = [td.get_text(strip=True) for td in tds]

            # === NO-DATA GUARD ===
            # The portal often renders "No records to display." as a single
            # spanned cell. That is not data, so skip it before insert.
            if len(values) == 1:
                msg = values[0].strip().lower()
                if (
                    "no records to display" in msg
                    or "no record" in msg
                ):
                    continue

            row_doc: Dict[str, Any] = {}
            for idx, val in enumerate(values):
                if idx < len(key_map):
                    key = key_map[idx]
                else:
                    key = f"col_{idx}"
                row_doc[key] = val

            # fallback Source if empty: use category_name from meta
            if not row_doc.get("Source") and meta.get("category_name"):
                row_doc["Source"] = meta["category_name"]

            rows.append(row_doc)

        print(f"[PARSER] Parsed {len(rows)} row(s) from HTML.")
        return rows

    def run_single_job(self, job_doc: dict) -> Tuple[str, int]:
        """
        Execute one job.
        Returns:
            (result_status, inserted_count)
            - result_status: "success" | "no-data" | "retry" | "error"
        """
        meta = self._build_meta_from_job(job_doc)
        url = meta.get("url")
        job_identity = str(job_doc.get("job_id") or job_doc.get("_id"))

        # attempts is populated by main.py before calling this method;
        # fall back to 1 if not provided.
        attempts = job_doc.get("attempts", 1)

        if not url:
            print("[ENGINE] No URL in job meta, marking as error.")
            return "error", 0

        try:
            html, still_captcha = self._open_page_and_get_html(url)

            def _should_retry(attempts: int) -> bool:
                # MAX_RETRIES=0 => infinite retry
                if cfg.MAX_RETRIES == 0:
                    return True
                return attempts < cfg.MAX_RETRIES

            if still_captcha:
                print("[ENGINE] hCaptcha still visible after wait window, will retry/error.")
                if _should_retry(attempts):
                    time.sleep(2)  # backoff
                    return "retry", 0
                return "error", 0

            # At this point the records listing should be rendered (empty or not)
            rows = self._parse_html_to_rows(html, meta)

            docs_to_insert = []
            now_str = datetime.now().strftime("%Y-%m-%dT%H:%M:%S%z")

            for row in rows:
                doc = {
                    **row,
                    "created_at": now_str,
                    "data_identity": {
                        "url": url,
                        "job_id": job_identity,
                    },
                }
                docs_to_insert.append(doc)

            inserted_count = 0
            if docs_to_insert:
                res = self._data_coll.insert_many(docs_to_insert)
                inserted_count = len(res.inserted_ids)

            if inserted_count > 0:
                return "success", inserted_count
            else:
                return "no-data", 0

        except (BrowserClosedError, KeyboardInterrupt):
            # propagate to main.py so the job can be reset -> pending consistently
            raise

        except Exception as e:
            print(f"[ENGINE] Exception while processing job {job_identity}: {e}")
            if _should_retry(attempts):
                time.sleep(2)  # backoff
                return "retry", 0
            return "error", 0
