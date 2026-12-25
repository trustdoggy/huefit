"""End-to-end check of the static demo in docs/ (GitHub Pages build).

Serves `docs/` under the project-site path `/huefit/` (as GitHub Pages does), then
drives the real UI in Chromium: sample-model flow, palette scores, replay of the
three real Clothsy results, the static-demo notice for other pieces, season
override and photo upload. No network, no API key, no credits.

Usage:  python tests/e2e_static_demo.py [evidence_dir]
"""

from __future__ import annotations

import functools
import http.server
import os
import shutil
import sys
import tempfile
import threading

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCS = os.path.join(APP_DIR, "docs")
EVIDENCE = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(APP_DIR), "evidence", "static")
os.makedirs(EVIDENCE, exist_ok=True)


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):  # noqa: D401 - silence request log
        pass


def main() -> int:
    if not os.path.exists(os.path.join(DOCS, "index.html")):
        print("docs/index.html missing — run scripts/build_static_demo.py first")
        return 2

    tmp = tempfile.mkdtemp(prefix="huefit-static-")
    os.symlink(DOCS, os.path.join(tmp, "huefit"))
    handler = functools.partial(QuietHandler, directory=tmp)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}/huefit/"

    errors: list[str] = []
    console_errors: list[str] = []
    results: dict[str, object] = {}

    from playwright.sync_api import sync_playwright  # noqa: E402

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            ctx = browser.new_context(viewport={"width": 1440, "height": 960}, device_scale_factor=1)
            page = ctx.new_page()
            page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
            page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)

            page.goto(base, wait_until="networkidle")
            page.wait_for_selector(".step[data-goto='photo']")
            page.wait_for_function("document.querySelector('#statusChip').textContent.includes('Static demo')")
            results["status_chip"] = page.text_content("#statusChip").strip()
            results["showcase_cards"] = len(page.query_selector_all("#showcaseGrid li"))
            page.screenshot(path=os.path.join(EVIDENCE, "static-01-hero.png"))

            # --- Flow A: sample model A -----------------------------------
            page.click("#heroStart")
            page.wait_for_selector("#view-photo:not([hidden])")
            page.wait_for_selector(".sample-btn")
            page.click(".sample-btn[data-sample='model-a']")
            page.wait_for_selector("#view-profile:not([hidden])", timeout=20000)
            page.wait_for_function("document.querySelector('#seasonName').textContent.trim().length > 0")
            page.wait_for_timeout(400)
            results["model_a_season"] = page.text_content("#seasonName").strip()
            results["model_a_undertone"] = page.text_content("#traitUndertone").strip()
            results["model_a_depth"] = page.text_content("#traitDepth").strip()
            results["model_a_contrast"] = page.text_content("#traitContrast").strip()
            results["model_a_skin"] = page.text_content("#traitSkinHex").strip()
            results["model_a_confidence"] = page.text_content("#confidenceNote").strip()
            page.screenshot(path=os.path.join(EVIDENCE, "static-02-profile.png"))

            page.click("#toEdit")
            page.wait_for_selector("#view-edit:not([hidden])")
            page.wait_for_selector("#catalog .item")
            page.wait_for_timeout(300)
            results["edit_first_name"] = page.text_content("#catalog .item .item-name").strip()
            results["edit_first_badge"] = page.text_content("#catalog .item .match-badge").strip()
            results["edit_first_why"] = page.text_content("#catalog .item .item-why").strip()
            results["edit_item_count"] = len(page.query_selector_all("#catalog .item"))
            page.screenshot(path=os.path.join(EVIDENCE, "static-03-edit.png"))

            # replay the real Clothsy result for butter-yellow-sundress × model-a
            page.click("[data-tryon='butter-yellow-sundress']")
            page.wait_for_selector("#tryonDialog[open]")
            page.wait_for_selector("#stageResult:not([hidden])", timeout=20000)
            page.wait_for_timeout(500)
            results["result_src"] = page.get_attribute("#resultImg", "src")
            results["before_src"] = page.get_attribute("#beforeImg", "src")
            page.screenshot(path=os.path.join(EVIDENCE, "static-04-tryon-result.png"))
            page.click("#addToBoard")
            page.wait_for_timeout(200)
            page.click("#tryAnother")
            page.wait_for_timeout(200)

            # a piece without a build result -> honest static-demo notice
            page.click("[data-tryon='cobalt-silk-blouse']")
            page.wait_for_selector("#tryonDialog[open]")
            page.wait_for_selector("#stageError:not([hidden])", timeout=10000)
            results["static_demo_title"] = page.text_content("#errorTitle").strip()
            results["static_demo_see_examples_visible"] = page.is_visible("#seeExamples")
            page.screenshot(path=os.path.join(EVIDENCE, "static-05-static-demo-notice.png"))
            page.click("#seeExamples")
            page.wait_for_selector("#view-edit:not([hidden])")
            page.wait_for_timeout(400)

            # look board holds the saved look with its image
            page.click(".step[data-goto='looks']")
            page.wait_for_selector("#view-looks:not([hidden])")
            page.wait_for_timeout(300)
            results["looks_count"] = len(page.query_selector_all("#looksGrid .look"))
            results["look_img_src"] = page.get_attribute("#looksGrid .look img", "src") if results["looks_count"] else None
            results["harmony"] = page.text_content("#harmonyLine").strip()
            page.screenshot(path=os.path.join(EVIDENCE, "static-06-look-board.png"))

            # --- Flow B: season override ----------------------------------
            page.click(".step[data-goto='edit']")
            page.wait_for_selector("#view-edit:not([hidden])")
            page.select_option("#seasonSelect", "deep-autumn")
            page.wait_for_function("document.querySelector('#catalog .item .item-name').textContent.includes('Chocolate Wide-Leg Trousers')", timeout=10000)
            results["deep_autumn_first_name"] = page.text_content("#catalog .item .item-name").strip()
            results["deep_autumn_first_badge"] = page.text_content("#catalog .item .match-badge").strip()
            results["deep_autumn_first_why"] = page.text_content("#catalog .item .item-why").strip()

            # --- Flow C: uploaded photo (model-b) + override ---------------
            page.goto(base, wait_until="networkidle")
            page.click("#heroStart")
            page.wait_for_selector("#view-photo:not([hidden])")
            page.set_input_files("#photoInput", os.path.join(APP_DIR, "static", "img", "people", "model-b.jpg"))
            page.wait_for_selector("#photoPreview:not([hidden])")
            page.check("#consentBox")
            page.click("#photoSubmit")
            page.wait_for_selector("#view-profile:not([hidden])", timeout=20000)
            page.wait_for_function("document.querySelector('#seasonName').textContent.trim().length > 0")
            page.wait_for_timeout(400)
            results["model_b_upload_season"] = page.text_content("#seasonName").strip()
            results["model_b_upload_skin"] = page.text_content("#traitSkinHex").strip()
            page.click(".season-pick[data-season='deep-winter']")
            page.wait_for_function("document.querySelector('#seasonName').textContent.includes('Deep Winter')", timeout=10000)
            page.click("#toEdit")
            page.wait_for_selector("#catalog .item")
            page.wait_for_timeout(300)
            results["deep_winter_edit_sub"] = page.text_content("#editSub").strip()

            browser.close()
    finally:
        srv.shutdown()
        shutil.rmtree(tmp, ignore_errors=True)

    def hex_close(a, b, tol=1):
        """Allow ±1 per channel: canvas thumbnailing differs by a pixel from Pillow's."""
        try:
            pa = [int(str(a)[i:i + 2], 16) for i in (1, 3, 5)]
            pb = [int(str(b)[i:i + 2], 16) for i in (1, 3, 5)]
        except Exception:  # noqa: BLE001
            return False
        return all(abs(x - y) <= tol for x, y in zip(pa, pb))

    checks = {
        "status chip static": "Static demo" in str(results.get("status_chip")),
        "showcase 3 cards": results.get("showcase_cards") == 3,
        "model A -> Light Spring": results.get("model_a_season") == "Light Spring",
        "model A skin hex": hex_close(results.get("model_a_skin"), "#BB8F78"),
        "model A neutral/light/high": (results.get("model_a_undertone"), results.get("model_a_depth"), results.get("model_a_contrast")) == ("neutral", "light", "high"),
        "edit sorted: sundress 87%": results.get("edit_first_name") == "Butter Yellow Sundress" and results.get("edit_first_badge") == "87% · In your palette",
        "edit deltaE reason": "Buttercream" in str(results.get("edit_first_why")) and "6.7" in str(results.get("edit_first_why")),
        "11 items": results.get("edit_item_count") == 11,
        "result is real Clothsy image": str(results.get("result_src", "")).endswith("static/showcase/butter-yellow-sundress-model-a.jpg"),
        "before is model A photo": str(results.get("before_src", "")).endswith("static/img/people/model-a.jpg"),
        "static notice title": results.get("static_demo_title") == "Live AI try-on runs in the hosted app",
        "see examples shown": results.get("static_demo_see_examples_visible") is True,
        "look saved with image": results.get("looks_count") == 1 and str(results.get("look_img_src", "")).endswith("static/showcase/butter-yellow-sundress-model-a.jpg"),
        "deep autumn 89%": results.get("deep_autumn_first_name") == "Chocolate Wide-Leg Trousers" and results.get("deep_autumn_first_badge") == "89% · In your palette",
        "upload model B -> Soft Summer": results.get("model_b_upload_season") == "Soft Summer" and hex_close(results.get("model_b_upload_skin"), "#B0846F"),
        "override -> Deep Winter edit": "Deep Winter" in str(results.get("deep_winter_edit_sub")),
        "no page errors": not errors,
        "no console errors": not console_errors,
    }
    for k, v in results.items():
        print(f"  {k}: {v}")
    print("  page errors:", errors)
    print("  console errors:", console_errors[:5])
    failed = [k for k, ok in checks.items() if not ok]
    for k, ok in checks.items():
        print(("PASS " if ok else "FAIL ") + k)
    print("STATIC E2E:", "PASS" if not failed else f"FAIL ({failed})")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
