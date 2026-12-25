"""End-to-end UI verification with Playwright (mock Clothsy client, no credits).

Usage:  python tests/e2e_playwright.py [evidence_dir]
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
import time

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, APP_DIR)

from playwright.sync_api import sync_playwright  # noqa: E402
from werkzeug.serving import make_server  # noqa: E402

from huefit.app import create_app  # noqa: E402

EVIDENCE = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(APP_DIR), "evidence", "ui")
os.makedirs(EVIDENCE, exist_ok=True)


def main() -> int:
    tmp = tempfile.mkdtemp(prefix="huefit-e2e-")
    app = create_app(
        {
            "mode": "mock",
            "data_dir": tmp,
            "db_path": os.path.join(tmp, "huefit.sqlite3"),
            "results_dir": os.path.join(tmp, "results"),
            "catalog_path": os.path.join(APP_DIR, "data", "catalog.json"),
            "showcase_path": os.path.join(APP_DIR, "data", "showcase.json"),
            "start_worker": True,
            "poll_interval": 0.25,
            "poll_timeout": 20.0,
            "worker_concurrency": 2,
        }
    )
    srv = make_server("127.0.0.1", 0, app, threaded=True)
    port = srv.server_port
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    base = f"http://127.0.0.1:{port}"
    errors: list[str] = []
    console_msgs: list[str] = []

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            ctx = browser.new_context(viewport={"width": 1440, "height": 960}, device_scale_factor=1)
            page = ctx.new_page()
            page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
            page.on("console", lambda m: console_msgs.append(f"{m.type}: {m.text}") if m.type in ("error", "warning") else None)

            page.goto(base + "/", wait_until="networkidle")
            page.wait_for_selector(".step[data-goto='photo']")
            page.screenshot(path=os.path.join(EVIDENCE, "01-hero.png"), full_page=False)

            # --- Flow A: AI sample model -----------------------------------
            page.click("#heroStart")
            page.wait_for_selector("#view-photo:not([hidden])")
            page.wait_for_selector(".sample-btn")
            page.screenshot(path=os.path.join(EVIDENCE, "02-photo.png"))

            page.click(".sample-btn[data-sample='model-a']")
            page.wait_for_selector("#view-profile:not([hidden])", timeout=20000)
            page.wait_for_function("document.querySelector('#seasonName').textContent.trim().length > 0")
            page.wait_for_timeout(700)
            page.screenshot(path=os.path.join(EVIDENCE, "03-profile.png"), full_page=False)

            season_name = page.text_content("#seasonName").strip()
            page.click("#toEdit")
            page.wait_for_selector("#view-edit:not([hidden])")
            page.wait_for_selector("#catalog .item")
            page.wait_for_timeout(400)
            page.screenshot(path=os.path.join(EVIDENCE, "04-edit.png"), full_page=False)

            page.evaluate("document.querySelector('#showcaseSection').scrollIntoView()")
            page.wait_for_timeout(800)
            page.screenshot(path=os.path.join(EVIDENCE, "04b-showcase.png"), full_page=False)
            page.evaluate("window.scrollTo(0,0)")
            page.wait_for_timeout(200)

            first = page.query_selector("#catalog .item [data-tryon]")
            first.click()
            page.wait_for_selector("#tryonDialog[open]")
            page.wait_for_timeout(500)
            page.screenshot(path=os.path.join(EVIDENCE, "05-tryon-progress.png"))
            page.wait_for_selector("#stageResult:not([hidden])", timeout=30000)
            page.wait_for_timeout(600)
            page.screenshot(path=os.path.join(EVIDENCE, "06-tryon-result.png"))

            page.click("#addToBoard")
            page.wait_for_timeout(200)
            page.click("#tryAnother")
            page.wait_for_timeout(200)

            page.click(".step[data-goto='looks']")
            page.wait_for_selector("#view-looks:not([hidden])")
            page.wait_for_timeout(400)
            page.screenshot(path=os.path.join(EVIDENCE, "07-look-board.png"))
            looks_count = len(page.query_selector_all("#looksGrid .look"))

            # --- Flow B: uploaded photo + season override --------------------
            page.goto(base + "/", wait_until="networkidle")
            page.click("#heroStart")
            page.set_input_files("#photoInput", os.path.join(APP_DIR, "static", "img", "people", "model-b.jpg"))
            page.wait_for_selector("#photoPreview:not([hidden])")
            page.check("#consentBox")
            page.click("#photoSubmit")
            page.wait_for_selector("#view-profile:not([hidden])", timeout=20000)
            page.wait_for_function("document.querySelector('#seasonName').textContent.trim().length > 0")
            page.wait_for_timeout(700)
            page.screenshot(path=os.path.join(EVIDENCE, "08-upload-profile.png"))
            # override season -> Deep Winter
            page.click(".season-pick[data-season='deep-winter']")
            page.wait_for_function("document.querySelector('#seasonName').textContent.includes('Deep Winter')", timeout=10000)
            page.click("#toEdit")
            page.wait_for_selector("#catalog .item")
            page.wait_for_timeout(400)
            page.screenshot(path=os.path.join(EVIDENCE, "09-edit-winter.png"))

            # mobile viewport screenshot of edit
            mctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=1)
            mp = mctx.new_page()
            mp.goto(base + "/", wait_until="networkidle")
            mp.screenshot(path=os.path.join(EVIDENCE, "10-mobile-hero.png"))
            mctx.close()

            browser.close()
    finally:
        srv.shutdown()
        shutil.rmtree(tmp, ignore_errors=True)

    print("season shown:", season_name)
    print("looks saved:", looks_count)
    print("page errors:", errors)
    print("console:", console_msgs[:10])
    ok = not errors and looks_count == 1
    print("E2E:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
