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

        court_id = job_doc.get("court_id") or meta.get("court_id")
        court_name = job_doc.get("court_name") or meta.get("court_name")
        date_str = job_doc.get("date") or meta.get("date")

        url = meta.get("url")
        if not url and court_id and date_str:
            yyyy, mm, dd = date_str[:4], date_str[5:7], date_str[8:10]
            date_param = f"{dd}%2f{mm}%2f{yyyy}+00%3a00%3a00"
            url = (
                "https://efs.kehakiman.gov.my/efsweb/CauseList/Window/"
                f"SearchResultByHearingDate.aspx?CourtID={court_id}&Date={date_param}"
            )

        meta.update(
            {
                "court_id": court_id,
                "court_name": court_name,
                "date": date_str,
                "url": url,
            }
        )
        return meta

    def _open_page_and_get_html(self, url: str) -> Tuple[str, bool]:
        """
        Buka Chromium (HEADLESS=0 di .env biar kelihatan),
        pakai proxy kalau ada, buka URL, lalu kalau perlu tunggu human solve hCaptcha.

        Return:
            (html, still_captcha)
            - still_captcha = False → captcha sudah hilang / tidak ada
            - still_captcha = True  → sampai batas waktu masih ada captcha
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

                # proxy rotation checking
                # page.goto("https://api.ipify.org?format=json", timeout=30_000)
                # print("[PROXY CHECK] Browser IP:", page.content())

                print(f"[BROWSER] Opening URL: {url}")
                try:
                    page.goto(url, wait_until="networkidle", timeout=120_000)
                except TargetClosedError:
                    raise BrowserClosedError("Browser/Chromium was closed by user (during goto)")

                def has_visible_hcaptcha() -> bool:
                    """
                    Cek di DOM apakah masih ada widget hCaptcha yang *terlihat*.
                    Kalau elemen ada tapi di-hide (display:none / visibility:hidden / opacity:0),
                    kita anggap sudah aman (captcha selesai).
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
                        # Target/page closed while checking captcha
                        raise BrowserClosedError("Browser/Chromium was closed by user")
                    except Exception:
                        # Kalau evaluation error, jangan bikin macet → anggap tidak ada captcha
                        return False

                # --- CEK PERTAMA: ada widget hCaptcha atau tidak?
                if not has_visible_hcaptcha():
                    html = page.content()
                    print("[BROWSER] No visible hCaptcha widget detected, proceeding immediately.")
                    return html, False  # tidak ada captcha

                # --- KALAU ADA CAPTCHA: baru tunggu sampai hilang / max 120s
                print(
                    f"[BROWSER] hCaptcha detected. Please solve it in the browser window.\n"
                    f"[BROWSER] Will wait up to {cfg.CAPTCHA_MAX_WAIT_SEC}s, "
                    "but will continue as soon as captcha is cleared."
                )

                start = time.time()
                still_captcha = True

                while True:
                    try:
                        page.wait_for_timeout(2_000)  # 2 detik
                        # kalau user menutup tab/window, Playwright akan melempar TargetClosedError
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
                # ctrl+C harus terminate worker (handled in main.py)
                raise

            except TargetClosedError:
                # User menutup tab/window Chromium → kita anggap interrupted
                raise BrowserClosedError("Browser/Chromium was closed by user")

            finally:
                if browser is not None:
                    try:
                        browser.close()
                    except Exception:
                        pass

    def _parse_html_to_rows(self, html: str, meta: dict) -> List[Dict[str, Any]]:
        """
        Parse HTML halaman cause list EFS dan kembalikan list dokumen siap-insert.

        - Cari table yang header-nya mengandung "No Kes" / "Tarikh Pendengaran"
        - Map setiap kolom ke field seperti contoh:
            NoKes, Origin, Didengar / Didepan, Jenis Pendengaran,
            Kandungan Permohonan, Lokasi, Pemohon / Perayu, Responden,
            Tarikh Pendengaran
        """
        soup = BeautifulSoup(html, "html.parser")

        def norm(text: str) -> str:
            return " ".join(text.split()).strip().lower()

        tables = soup.find_all("table")
        target_table = None
        header_texts: List[str] = []

        # 1) Cari table dengan header yang nampak seperti cause list
        for tbl in tables:
            header_row = tbl.find("tr")
            if not header_row:
                continue

            headers = [norm(th.get_text()) for th in header_row.find_all(["th", "td"])]
            if not headers:
                continue

            # heuristik: ada 'no kes' atau 'tarikh pendengaran'
            if any("no kes" in h for h in headers) or any(
                "tarikh" in h and "pendengar" in h for h in headers
            ):
                target_table = tbl
                header_texts = headers
                break

        if not target_table or not header_texts:
            # tidak menemukan table yang cocok
            print("[PARSER] Tidak menemukan table cause list yang cocok.")
            return []

        # 2) Bangun mapping kolom → nama field
        key_map: List[str] = []
        for h in header_texts:
            if "no" in h and "kes" in h:
                key_map.append("NoKes")
            elif "origin" in h or "mahkamah" in h:
                key_map.append("Origin")
            elif "didengar" in h or "didepan" in h:
                key_map.append("Didengar / Didepan")
            elif "jenis" in h and "pendengaran" in h:
                key_map.append("Jenis Pendengaran")
            elif "kandungan" in h:
                key_map.append("Kandungan Permohonan")
            elif "lokasi" in h:
                key_map.append("Lokasi")
            elif "pemohon" in h or "perayu" in h:
                key_map.append("Pemohon / Perayu")
            elif "responden" in h:
                key_map.append("Responden")
            elif "tarikh" in h:
                key_map.append("Tarikh Pendengaran")
            else:
                # fallback: pakai header original
                key_map.append(h or f"col_{len(key_map)}")

        rows: List[Dict[str, Any]] = []

        # 3) Loop baris data (skip baris header pertama)
        for tr in target_table.find_all("tr")[1:]:
            tds = tr.find_all("td")
            if not tds:
                continue

            values = [td.get_text(strip=True) for td in tds]
            # # kalau semua kolom kosong, skip
            # if all(not v for v in values):
            #     continue
            # === NO-DATA GUARD ===
            # EFS sering menampilkan "No records to display." sebagai 1 row di table.
            # Itu bukan data, jadi harus di-skip agar tidak masuk Mongo.
            if len(values) == 1:
                msg = values[0].strip().lower()
                if (
                    "no records to display" in msg
                    or "tiada rekod" in msg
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

            # fallback Origin kalau kosong: isi dari court_name meta
            if not row_doc.get("Origin") and meta.get("court_name"):
                row_doc["Origin"] = meta["court_name"]

            rows.append(row_doc)

        print(f"[PARSER] Parsed {len(rows)} row(s) from HTML.")
        return rows

    def run_single_job(self, job_doc: dict) -> Tuple[str, int]:
        """
        Jalankan 1 job.
        Return:
            (result_status, inserted_count)
            - result_status: "success" | "no-data" | "retry" | "error"
        """
        meta = self._build_meta_from_job(job_doc)
        url = meta.get("url")
        job_identity = str(job_doc.get("job_id") or job_doc.get("_id"))

        # attempts sekarang akan diisi dari main.py (lihat perubahan di bawah),
        # jadi di sini boleh pakai fallback 1 kalau tidak dikirim.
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
                    time.sleep(2)  # anti spam
                    return "retry", 0
                return "error", 0

            # Di sini diasumsikan data cause list sudah tampil (baik kosong maupun ada data)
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
            # propagate to main.py so job can be reset -> pending consistently
            raise

        except Exception as e:
            print(f"[ENGINE] Exception while processing job {job_identity}: {e}")
            if _should_retry(attempts):
                time.sleep(2)  # anti spam
                return "retry", 0
            return "error", 0