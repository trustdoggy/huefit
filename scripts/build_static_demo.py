"""Build the zero-cost static demo in `docs/` (served by GitHub Pages).

The static demo is the same single-page app, running without a server:

  * `docs/static/js/huefit-static.js` intercepts the app's /api/* fetch calls and
    runs the HueFit colour pipeline (12-season portrait analysis in CIELAB +
    CIEDE2000 palette scoring) entirely in the browser.
  * "Try on" replays the three real Clothsy AI results generated during the
    build with live credits — no API key, no network, no credits spent.
  * Screenshots (`docs/screenshots/`) and the live results (`docs/live/`) are
    copied from the build evidence so the README can show them.

Usage (from the app directory):
    python scripts/build_static_demo.py
"""

from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP_DIR))

from huefit.seasons import SEASONS, season_public  # noqa: E402
from huefit.app import SAMPLE_MODELS  # noqa: E402

DOCS = APP_DIR / "docs"
EVIDENCE = APP_DIR.parent / "evidence"

def static_url(path: str) -> str:
    """'/static/showcase/x.jpg' -> 'static/showcase/x.jpg' (relative to /huefit/index.html)."""
    p = str(path).lstrip("/")
    return p if p.startswith("static/") else "static/" + p


DEMO_BANNER = (
    '<p class="demo-banner"><strong>Static demo</strong> — the 12-season colour analysis and '
    'CIEDE2000 palette scoring run entirely in your browser. “Try on” replays the three real '
    'Clothsy AI results generated with live credits during the build; new live try-ons run in '
    'the server deployment (Dockerfile included in the repository).</p>'
)


def replace_once(text: str, old: str, new: str, label: str) -> str:
    count = text.count(old)
    if count != 1:
        raise SystemExit(f"[build] expected exactly 1 match for {label}, found {count}")
    return text.replace(old, new)


def build_index_html(boot: dict) -> str:
    html = (APP_DIR / "templates" / "index.html").read_text(encoding="utf-8")

    html = replace_once(html, 'href="/static/css/style.css"', 'href="static/css/style.css"', "css link")
    html = html.replace('="/static/', '="static/')
    if html.count('href="/privacy"') != 2:
        raise SystemExit("[build] expected 2 privacy links in index.html")
    html = html.replace('href="/privacy"', 'href="privacy.html"')
    html = replace_once(html, 'href="/" aria-label="HueFit home"', 'href="./" aria-label="HueFit home"', "brand link")
    html = replace_once(
        html,
        "<script>window.HUEFIT_BOOT = {{ boot|tojson }};</script>",
        "<script>window.HUEFIT_BOOT = " + json.dumps(boot, ensure_ascii=False) + ";</script>",
        "boot script",
    )
    html = replace_once(
        html,
        "<script src=\"static/js/app.js\"></script>",
        "<script src=\"static/js/huefit-static.js\"></script>\n  <script src=\"static/js/app.js\"></script>",
        "app script",
    )
    # A banner that is honest about what the static demo does
    html = replace_once(
        html,
        '<p class="eyebrow">Personal colour · Virtual try-on · HackTheFashion Global ’26</p>',
        '<p class="eyebrow">Personal colour · Virtual try-on · HackTheFashion Global ’26</p>\n          '
        + DEMO_BANNER,
        "hero banner",
    )
    # Photo step text: nothing is uploaded from the static demo
    html = replace_once(
        html,
        "Your photo is re-encoded in your browser-ready JPEG, stripped of camera metadata, sent to Clothsy AI to create your try-on and <strong>not stored</strong> on this site.",
        "In this static demo your photo never leaves your browser — the colour profile is analysed on your device and nothing is uploaded or stored. In the hosted app the photo is sent to Clothsy AI to create your try-on and is <strong>not stored</strong> on our server.",
        "photo privacy line",
    )
    html = replace_once(
        html,
        "I am 18 or older, the photo is mine (or of an adult who has agreed), and I consent to it being processed by\n              Clothsy AI’s virtual try-on service to create AI-generated try-on images.",
        "I am 18 or older, the photo is mine (or of an adult who has agreed), and I consent to it being processed for\n              colour analysis and AI try-on generation.",
        "consent text",
    )
    return html


def build_privacy_html() -> str:
    html = (APP_DIR / "templates" / "privacy.html").read_text(encoding="utf-8")
    html = replace_once(html, 'href="/static/css/style.css"', 'href="static/css/style.css"', "privacy css link")
    html = replace_once(html, 'href="/" aria-label="HueFit home"', 'href="./" aria-label="HueFit home"', "privacy brand link")
    html = html.replace('href="/"', 'href="./"')
    html = replace_once(
        html,
        '<p class="eyebrow">HueFit</p>',
        '<p class="eyebrow">HueFit</p>\n    '
        + DEMO_BANNER,
        "privacy banner",
    )
    return html


def build_app_js() -> str:
    js = (APP_DIR / "static" / "js" / "app.js").read_text(encoding="utf-8")

    js = replace_once(
        js,
        """    } else {
      chip.innerHTML = `<span class="live-dot"></span>Offline demo mode · mock try-on`;
      chip.classList.add('mock');
    }""",
        """    } else if (r.data.mode === 'static') {
      chip.innerHTML = `<span class="live-dot"></span>Static demo · colour analysis in your browser`;
      chip.classList.add('mock');
    } else {
      chip.innerHTML = `<span class="live-dot"></span>Offline demo mode · mock try-on`;
      chip.classList.add('mock');
    }""",
        "status chip branch",
    )
    js = replace_once(
        js,
        """  function showResult(t) {
    showStage('result');
    $('#resultImg').src = t.resultUrl;""",
        """  function showResult(t) {
    showStage('result');
    if (state.active) state.active.resultUrl = t.resultUrl;
    $('#resultImg').src = t.resultUrl;""",
        "showResult resultUrl",
    )
    js = replace_once(
        js,
        """    state.looks.unshift({
      tryonId: tid,""",
        """    state.looks.unshift({
      tryonId: tid,
      resultUrl: state.active.resultUrl || '',""",
        "look board resultUrl",
    )
    js = replace_once(
        js,
        '<img src="/api/results/${esc(l.tryonId)}" alt="AI-generated try-on: ${esc(l.name)}" loading="lazy">',
        '<img src="${esc(l.resultUrl || \'\')}" alt="AI-generated try-on: ${esc(l.name)}" loading="lazy">',
        "look board image src",
    )
    js = replace_once(
        js,
        """      GARMENT_REJECTED: 'This piece can’t be tried on',
    };""",
        """      GARMENT_REJECTED: 'This piece can’t be tried on',
      STATIC_DEMO: 'Live AI try-on runs in the hosted app',
    };""",
        "showError title",
    )
    js = replace_once(
        js,
        "const noRetry = ['DEMO_LIMIT', 'NO_CREDITS', 'PHOTO_EXPIRED'].includes(code);",
        "const noRetry = ['DEMO_LIMIT', 'NO_CREDITS', 'PHOTO_EXPIRED', 'STATIC_DEMO'].includes(code);",
        "noRetry list",
    )
    js = replace_once(
        js,
        "$('#seeExamples').hidden = !['DEMO_LIMIT', 'NO_CREDITS'].includes(code);",
        "$('#seeExamples').hidden = !['DEMO_LIMIT', 'NO_CREDITS', 'STATIC_DEMO'].includes(code);",
        "seeExamples list",
    )
    return js


EXTRA_CSS = """
/* ---- static demo banner (docs/ build only) ---- */
.demo-banner {
  margin: 0 0 20px;
  padding: 10px 14px;
  border: 1px solid var(--line);
  border-left: 3px solid var(--accent-deep);
  background: var(--card);
  color: var(--ink-soft);
  font-size: 13px;
  line-height: 1.5;
  border-radius: var(--radius-sm);
}
"""


def build_live_results(showcase_items: list[dict]) -> dict:
    """Map 'sample-model|garment-id' → the real Clothsy result generated in the build."""
    timings = {}
    runs = EVIDENCE / "live" / "live-runs.jsonl"
    if runs.exists():
        for line in runs.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            garment = Path(row["garment"]).stem
            person = Path(row["person"]).stem  # model-a / model-b
            timings[f"{person}|{garment}"] = row.get("poll_seconds")
    report = EVIDENCE / "live" / "live-verify-report.json"
    if report.exists():
        try:
            timings["model-a|terracotta-linen-shirt"] = json.loads(report.read_text())["poll_seconds"]
        except Exception:  # noqa: BLE001
            pass

    out = {}
    for s in showcase_items:
        m = re.search(r"-(model-[ab])$", s["id"])
        person = m.group(1) if m else None
        garment = s.get("garmentId") or s["id"]
        if not person:
            continue
        key = f"{person}|{garment}"
        out[key] = {
            "image": static_url(s["image"]),
            "title": s.get("title"),
            "subtitle": s.get("subtitle"),
            "seconds": timings.get(key) or timings.get(f"model-a|{garment}"),
        }
    return out


def main() -> int:
    DOCS.mkdir(exist_ok=True)

    # ---- data ----------------------------------------------------------
    data_dir = DOCS / "static" / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    raw_showcase = json.loads((APP_DIR / "data" / "showcase.json").read_text(encoding="utf-8"))
    showcase_items = raw_showcase.get("items", raw_showcase)

    (data_dir / "seasons.json").write_text(
        json.dumps([season_public(s) for s in SEASONS], ensure_ascii=False, indent=1), encoding="utf-8"
    )
    shutil.copyfile(APP_DIR / "data" / "catalog.json", data_dir / "catalog.json")
    shutil.copyfile(APP_DIR / "data" / "garment_palettes.json", data_dir / "garment_palettes.json")
    shutil.copyfile(APP_DIR / "data" / "showcase.json", data_dir / "showcase.json")
    live_results = build_live_results(showcase_items)
    (data_dir / "live_results.json").write_text(json.dumps(live_results, ensure_ascii=False, indent=1), encoding="utf-8")

    # ---- html / js / css ----------------------------------------------
    boot = {
        "mode": "static",
        "liveTryonLimit": None,
        "samples": [
            {**s, "image": static_url(s["image"])} for s in SAMPLE_MODELS
        ],
        "showcase": [
            {**s, "image": static_url(s["image"])} for s in showcase_items
        ],
    }
    (DOCS / "index.html").write_text(build_index_html(boot), encoding="utf-8")
    (DOCS / "privacy.html").write_text(build_privacy_html(), encoding="utf-8")
    (DOCS / ".nojekyll").write_text("", encoding="utf-8")

    js_dir = DOCS / "static" / "js"
    css_dir = DOCS / "static" / "css"
    js_dir.mkdir(parents=True, exist_ok=True)
    css_dir.mkdir(parents=True, exist_ok=True)
    (js_dir / "app.js").write_text(build_app_js(), encoding="utf-8")
    shutil.copyfile(APP_DIR / "static" / "js" / "huefit-static.js", js_dir / "huefit-static.js")
    css = (APP_DIR / "static" / "css" / "style.css").read_text(encoding="utf-8") + EXTRA_CSS
    (css_dir / "style.css").write_text(css, encoding="utf-8")

    # ---- images ---------------------------------------------------------
    for sub in ("img/catalog", "img/people", "showcase"):
        src = APP_DIR / "static" / sub
        dst = DOCS / "static" / sub
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(src, dst)

    # ---- README screenshots + live results (from the build evidence) ----
    screenshots = DOCS / "screenshots"
    if screenshots.exists():
        shutil.rmtree(screenshots)
    ui = EVIDENCE / "ui"
    if ui.exists():
        shutil.copytree(ui, screenshots)
    live = DOCS / "live"
    if live.exists():
        shutil.rmtree(live)
    live_src = EVIDENCE / "live"
    if live_src.exists():
        live.mkdir(parents=True, exist_ok=True)
        for img in sorted(live_src.glob("*.jpg")):
            shutil.copyfile(img, live / img.name)

    print(f"[build] static demo written to {DOCS}")
    print(f"[build] live pairs: {sorted(live_results)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
