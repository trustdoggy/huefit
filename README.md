# HueFit — See it on you. In your colours.

**HackTheFashion Global '26 · Try-On Commerce track**

HueFit is a personal-colour fitting room for online fashion. One photo gives you an estimated
seasonal colour profile; every piece in the edit is scored against your palette with CIEDE2000
colour difference; and one tap shows the piece **on you**, rendered by the
**Clothsy AI Virtual Try-On API**.

| | |
|---|---|
| **Live static demo (no install)** | https://trustdoggy.github.io/huefit/ — the same app running entirely in your browser; see [Demo modes](#demo-modes) |
| **Source code** | https://github.com/trustdoggy/huefit (MIT) |
| **Demo video (2:01)** | https://youtu.be/lTgrIVsUN6A — HackTheFashion Global '26 submission video |
| **Track** | Try-On Commerce |
| **Tech** | Python 3.12 · Flask · vanilla JS SPA · Pillow + NumPy colour science · SQLite job store · Docker |

![HueFit hero](docs/screenshots/01-hero.png)

| Colour profile | The Edit (palette-scored) |
|---|---|
| ![Colour profile](docs/screenshots/03-profile.png) | ![The Edit](docs/screenshots/04-edit.png) |

| Try-on in progress | Real Clothsy AI outputs |
|---|---|
| ![Try-on progress](docs/screenshots/05-tryon-progress.png) | ![Showcase](docs/screenshots/04b-showcase.png) |

> Every try-on image is AI-generated and labelled: a visible "AI-generated try-on" caption,
> descriptive alt text, and the machine-readable XMP provenance label Clothsy embeds in the file.

---

## Contents

- [What it does](#what-it-does)
- [Demo modes](#demo-modes)
- [Live results from the Clothsy API](#live-results-from-the-clothsy-api)
- [The 12-season colour analysis, step by step](#the-12-season-colour-analysis-step-by-step)
- [How the Clothsy AI Virtual Try-On API is integrated](#how-the-clothsy-ai-virtual-try-on-api-is-integrated)
- [Screenshots](#screenshots)
- [Run it locally](#run-it-locally)
- [Tests](#tests)
- [Deploy](#deploy)
- [Project layout](#project-layout)
- [Assets & provenance](#assets--provenance)
- [Privacy summary](#privacy-summary)
- [License](#license)

---

## What it does

1. **One photo → colour season.** The photo is re-encoded to a clean JPEG (camera metadata such
   as GPS is dropped), skin and hair tones are sampled in CIELAB, and HueFit estimates one of
   **12 seasonal palettes** with a confidence note. The estimate is guidance, not a professional
   draping test — users can override it in one tap.
2. **The Edit — scored for you.** Each garment's dominant colours are extracted with k-means in
   CIELAB (studio background removed) and compared with the season's curated anchor palette using
   **CIEDE2000**. You get a 0–100 % palette match, a label (*In your palette / Nearly there /
   Off-palette*) and the reason (nearest anchor + ΔE00).
3. **Try on with Clothsy AI.** A server-side job pipeline calls the Clothsy AI Virtual Try-On API,
   shows progress, and reveals the result with a before/after slider.
4. **Look board.** Save looks; HueFit shows the average palette match of your board.
5. **Showcase.** Real outputs generated with live Clothsy credits during the build.
6. **Privacy & consent.** Consent checkbox (18+, own photo or an adult who agreed), photos are not
   stored on our server, `/privacy` explains processing, retention (Clothsy keeps uploads up to
   35 days) and AI disclosure.

---

## Demo modes

HueFit ships in two shapes from the same code and assets:

| | Static demo (`docs/`, GitHub Pages) | Server app (`run.py` / Docker) |
|---|---|---|
| Colour analysis (12 seasons, CIEDE2000 scoring) | Runs in your browser (`static/js/huefit-static.js` is a JS port of `huefit/color.py`) | Runs in Flask (`huefit/color.py`) |
| Photo handling | Never leaves the browser | Re-encoded to an EXIF-free JPEG, uploaded once to Clothsy (free), not stored on the server |
| Try on | Replays the **three real Clothsy AI results** generated during the build (`static/data/live_results.json`); other pieces explain that live try-on needs the hosted app | Live: `POST /images` + `POST /tryons` → poll → mirror the result |
| API key / credits | None | `CLOTHSY_API_KEY` in the server environment; `HUEFIT_LIVE_TRYON_LIMIT` caps live try-ons |
| Offline mock mode | — | `HUEFIT_MODE=mock` (no network, 0 credits) |

The static demo is rebuilt from the app with:

```bash
cd app
python scripts/build_static_demo.py     # writes docs/ (index.html, static/js/huefit-static.js, data, images)
python tests/e2e_static_demo.py         # Playwright check of the static build (no network, no credits)
```

---

## Live results from the Clothsy API

Three try-ons were generated end-to-end with real Clothsy credits during the build
(`POST /images` → `POST /tryons` → 2.5 s polling → byte-for-byte mirror of `resultUrl`, XMP AI
label preserved). They are the app's Showcase and the static demo's "Try on" replays.

| Result | Person × garment | Time to render | Palette match |
|---|---|---|---|
| ![Terracotta Linen Shirt on model A](docs/live/live-01-terracotta-model-a.jpg) | Sample model A × **Terracotta Linen Shirt** | 15.3 s (5 polls) | 16 % · Off-palette for Light Spring — the honest answer |
| ![Lilac Knit Cardigan on model B](docs/live/live-02-lilac-cardigan-model-b.jpg) | Sample model B × **Lilac Knit Cardigan** | 12.7 s (4 polls) | 70 % · Nearly there for Soft Summer |
| ![Butter Yellow Sundress on model A](docs/live/live-03-butter-sundress-model-a.jpg) | Sample model A × **Butter Yellow Sundress** | 12.7 s (4 polls) | 87 % · In your palette for Light Spring |

All three results are 864 × 1152 JPEGs with `ai_label_in_file: true`
(`DigitalSourceType: compositeWithTrainedAlgorithmicMedia` in XMP).

---

## The 12-season colour analysis, step by step

Everything is plain calculation in `huefit/color.py` (the static demo runs the same steps in
`static/js/huefit-static.js`):

### 1. Portrait → traits (estimate)

1. The portrait is downscaled to ≤ 360 px and converted from sRGB to **CIELAB (D65)**.
2. **Skin**: within the upper-centre boxes (0.22–0.78 × 0.02–0.36 of the frame, widening if too few
   pixels), pixels inside the skin-like CIELAB region are collected:
   `L 25–85 · a 4–30 · b 6–34 · C 8–46 · hue 25–80°`. The median Lab of those pixels is the skin sample.
3. **Undertone** from the skin Lab hue angle: `≥ 56°` warm, `≤ 47°` cool, otherwise neutral.
4. **Depth** from skin lightness: `L ≥ 62` light, `L < 48` deep, otherwise medium.
5. **Contrast** from the lightness gap between skin and hair (hair = dark, low-chroma pixels,
   `L < 55`, chroma `< 18`, in the top 22 % of the photo): `|ΔL| ≥ 38` high, `≤ 22` low, else medium.
6. **Confidence** from how much skin was found: ≥ 800 px high, ≥ 250 px medium, less (or none) low.

### 2. Traits → one of 12 seasons

| Undertone | Light | Medium · low contrast | Medium · medium/high contrast | Deep |
|---|---|---|---|---|
| **Warm** | Light Spring | Soft Autumn | Warm Autumn | Deep Autumn |
| **Cool** | Light Summer | Soft Summer | Cool Summer (medium) · Clear Winter (high) | Cool Winter (not high) · Deep Winter (high) |
| **Neutral** | Light Spring | Soft Summer | Soft Autumn | Deep Autumn |

Each season (`huefit/seasons.py`) carries a **curated palette of 10 named anchors** (hex), a short
summary, a stylist tip and an accent colour. The palettes are styling guidance, not a clinical
draping result — the UI says so and lets the user override the estimate (any of the 12 seasons).

### 3. Garment colours → dominant palette (k-means in CIELAB)

Each catalogue image is downsampled, its studio-background colour is estimated from the image
border, pixels within **ΔE00 ≤ 9** of the background are dropped, and the rest are clustered with
deterministic **k-means (k = 3)** in Lab space. Each cluster keeps its share of the garment and its
mean sRGB colour (as hex).

### 4. Palette match (CIEDE2000)

For each dominant garment colour `c` and each season anchor `a`:

```
ΔE00(c, a)            # CIEDE2000 (Sharma et al. 2005 formulation)
score(c) = 100 · exp( − (ΔE00 / 16)² )     # ΔE00 16 → ~37 %
match    = Σ share(c) · score(c) / Σ share(c)
```

- `match ≥ 75` → **In your palette**; `≥ 52` → **Nearly there**; otherwise **Off-palette**.
- The headline reason is the **most dominant** garment colour's nearest anchor and its ΔE00
  (e.g. *Closest to Buttercream · ΔE00 6.7*).
- The Edit is sorted by `match`, and the same function scores the Look board's average harmony.

Examples (verified in `tests/test_color.py`, 10 tests):

| Garment × season | Match | Nearest anchor · ΔE00 |
|---|---|---|
| Butter Yellow Sundress × Light Spring | 87 % · In your palette | Buttercream · 6.7 |
| Chocolate Wide-Leg Trousers × Deep Autumn | 89 % · In your palette | Espresso · 4.4 |
| Terracotta Linen Shirt × Light Spring | 16 % · Off-palette | Light Coral · 21.3 |

---

## How the Clothsy AI Virtual Try-On API is integrated

All calls are made **server-side only** (`huefit/clothsy.py`); the key is read from
`CLOTHSY_API_KEY` and never reaches the browser or the repository.

| Step | API | Implementation notes |
|---|---|---|
| Shopper photo | `POST /images` (free) | Uploaded **once per session**, re-encoded to ≤1600 px JPEG, id reused for every try-on for its 24 h lifetime |
| Garment | `garmentImageUrl` or `POST /images` | Public HTTPS URL when `HUEFIT_PUBLIC_BASE_URL` is set; otherwise a free uploaded id (cached for 24 h) |
| Start try-on | `POST /tryons` | Async (202) — the storefront-friendly flow. Sends `Idempotency-Key`, `consent: true`, and the product `title` (improves placement) |
| Progress | `GET /tryons/{id}` | Polled every 2.5 s; UI shows step state + elapsed time; **most results in 12–15 s** in live tests |
| Result | `resultUrl` | Downloaded **byte-for-byte** and mirrored on our server (`/api/results/<id>`) so it outlives the 24-hour link and keeps Clothsy's embedded AI-content XMP label intact |
| Errors | JSON `{error, code}` | Codes mapped to user-facing messages: `INVALID_IMAGE_ID → PHOTO_EXPIRED`, `PERSON_PHOTO_REJECTED → PHOTO_REJECTED`, `GARMENT_REJECTED`, `INSUFFICIENT_CREDITS → NO_CREDITS`, `CONSENT_REQUIRED`, `RATE_LIMITED`, … |

Reliability details:

- **Retries**: 429 / 500 / 502 / 503 and network errors are retried with exponential backoff
  (1 s, 2 s, 4 s) honouring `Retry-After`, always with the **same `Idempotency-Key`** so a try-on
  is never charged twice. Non-retryable 4xx are surfaced immediately.
- **Rate limits**: starts pass through a token bucket at 12 per minute (Clothsy's account limit);
  a small worker pool (default 2) polls each try-on at 2.5 s (well inside 30 polls/min per try-on).
- **Idempotent clicks**: the browser sends a `requestId` that doubles as the `Idempotency-Key`;
  a double click or retry returns the same try-on.
- **Credit guard**: `HUEFIT_LIVE_TRYON_LIMIT` caps how many live (credit-spending) try-ons a
  deployment will start. When the cap is reached the API answers `429 DEMO_LIMIT` and the UI
  points to the Showcase. `HUEFIT_MODE=mock` runs the whole product offline with a mock client
  (0 credits, no network).
- **Image privacy**: `huefit/imaging.py` validates JPEG/PNG, applies EXIF orientation, flattens
  alpha, resizes to 1600 px and re-encodes to JPEG — dropping EXIF/GPS before anything is sent.

### Request flow

```
Browser ──photo+consent──▶ POST /api/session
                             ├─ prepare_photo()            (JPEG ≤1600px, no EXIF)
                             ├─ analyse_portrait()         (CIELAB → 12-season estimate)
                             └─ clothsy.upload_image()     (POST /images → img_… id, 24 h)
Browser ──{sessionId, garmentId, requestId}──▶ POST /api/tryons ──▶ queue (202)
Worker   ── TokenBucket(12/min) → POST /tryons (Idempotency-Key, consent, title)
         ── poll GET /tryons/{id} every 2.5 s
         ── fetch_result() → data/results/<id>.jpg (bytes untouched)
Browser ── poll GET /api/tryons/<id> ──▶ success → resultUrl = /api/results/<id>
```

---

## Screenshots

| | |
|---|---|
| ![Photo step](docs/screenshots/02-photo.png) Photo step (upload or AI sample model) | ![Profile](docs/screenshots/03-profile.png) Colour profile with override |
| ![The Edit](docs/screenshots/04-edit.png) The Edit, scored for the season | ![Winter edit](docs/screenshots/09-edit-winter.png) Season override → Deep Winter |
| ![Try-on progress](docs/screenshots/05-tryon-progress.png) Try-on in progress | ![Try-on result](docs/screenshots/06-tryon-result.png) Result + before/after slider |
| ![Look board](docs/screenshots/07-look-board.png) Look board + harmony | ![Showcase](docs/screenshots/04b-showcase.png) Real Clothsy results |
| ![Upload profile](docs/screenshots/08-upload-profile.png) Uploaded photo → profile | ![Mobile hero](docs/screenshots/10-mobile-hero.png) Mobile (390 px) |

The UI screenshots are from the mock-mode Playwright run (0 credits); the three live results are
the real Clothsy outputs in `docs/live/`.

---

## Run it locally

Requires Python 3.12.

```bash
cd app
pip install -r requirements.txt

# 1) Offline demo mode (mock Clothsy client — no network, no credits)
HUEFIT_MODE=mock python run.py           # http://127.0.0.1:7860

# 2) Live mode (spends Clothsy credits; needs a key)
export CLOTHSY_API_KEY=clothsy_live_...   # server-side only
export HUEFIT_MODE=live
export HUEFIT_LIVE_TRYON_LIMIT=10
export HUEFIT_PUBLIC_BASE_URL=https://<your-deployment>.hf.space   # optional
python run.py
```

Environment variables are documented in `.env.example`.

---

## Tests

```bash
cd app
python -m unittest discover -s tests -v       # 39 tests: colour science, API client vs a mock HTTP server, app flows
python tests/e2e_playwright.py                 # browser E2E in mock mode (needs playwright + chromium)
python tests/e2e_static_demo.py                # browser E2E of the static docs/ build (18 checks, no network)
python scripts/live_verify.py                  # live API check (spends exactly 1 credit)
```

- `tests/test_color.py` (10): CIELAB round-trip, CIEDE2000 against Sharma reference pairs,
  k-means dominant colours, portrait analysis, season scoring, season data integrity.
- `tests/test_clothsy.py` (11): upload / async create / poll / fetch, retries with the same
  `Idempotency-Key`, `Retry-After`, typed errors, failed try-on, sync endpoint — all against a
  local mock HTTP server (no credits).
- `tests/test_app.py` (18): API flows, consent, upload limits, season override, quota /
  idempotency, showcase, privacy page.
- `tests/e2e_playwright.py`: real browser run of both flows in mock mode and the README screenshots.
- `tests/e2e_static_demo.py`: serves `docs/` under `/huefit/` and checks sample-model flow,
  the three replayed live results, the static-demo notice, season override and photo upload.

---

## Deploy

### Static demo — GitHub Pages

`docs/` is a complete static site (`.nojekyll` included). In the repository: **Settings → Pages →
Deploy from a branch → `main` / `/docs`** → https://trustdoggy.github.io/huefit/.

### Full app — Docker (Hugging Face Spaces Docker SDK / any container host)

`Dockerfile` exposes port 7860 and runs a single gunicorn worker (`-w 1 --threads 8`) so the
in-process worker and rate limiter stay unique. `/data` holds the SQLite job store and mirrored
result images.

```bash
# Space secrets / variables (never commit them)
CLOTHSY_API_KEY=<secret>
HUEFIT_MODE=live
HUEFIT_PUBLIC_BASE_URL=https://<space-host>
HUEFIT_LIVE_TRYON_LIMIT=10
HUEFIT_DATA_DIR=/data
```

For a Hugging Face Space, the Space's `README.md` needs this YAML header:

```yaml
---
title: HueFit
emoji: 👗
colorFrom: yellow
colorTo: red
sdk: docker
app_port: 7860
pinned: false
---
```

Then `GET /api/healthz` → `{ok: true, mode: "live"}` and `GET /api/status` → `live: true`.

---

## Project layout

```
app/
  run.py                  entry point (Flask, port 7860)
  huefit/
    app.py                routes: pages + /api/{status,seasons,catalog,session,tryons,results,showcase}
    clothsy.py            Clothsy API client: upload, async create, poll, sync, fetch result; retries
    mock_clothsy.py       offline mock (same interface) for demos and tests
    jobs.py               SQLite job store, token bucket, worker, error-code mapping
    color.py              CIELAB, CIEDE2000, k-means dominant colours, portrait analysis, scoring
    seasons.py            12 curated seasonal palettes
    imaging.py            photo validation / EXIF-stripping JPEG re-encode
    catalog.py            catalogue + cached garment palettes
    config.py             env-driven configuration
  templates/              index.html (SPA), privacy.html
  static/                 css, js (app.js + huefit-static.js for the static demo), AI-generated
                          catalogue (11 items), AI sample models (2), showcase (3 real results)
  data/                   catalog.json, showcase.json, runtime sqlite/results (git-ignored)
  docs/                   GitHub Pages static demo (built by scripts/build_static_demo.py)
                          + screenshots/ (UI) + live/ (real Clothsy results)
  tests/                  unittest suites + Playwright E2E (mock app + static demo)
  scripts/                live_verify.py, live_tryon.py (1 credit per run), build_static_demo.py
  Dockerfile, requirements.txt, .env.example
```

---

## Assets & provenance

- Catalogue product images (11) and sample model photos (2) are **AI-generated for this project**
  — no third-party brands, logos or real people's photos. Sample models are synthetic adults.
- Showcase / live results (3) are real outputs of the Clothsy AI Virtual Try-On API generated during
  the build with live credits; each file carries Clothsy's XMP AI-content label.
- Seasonal palettes are curated styling guidance, not clinical colour analysis.

## Privacy summary

- No accounts, no cookies, no analytics.
- In the hosted app the uploaded photo is sent to Clothsy AI to create try-ons and is **not stored**
  by this app. In the static demo the photo never leaves the browser.
- The colour profile and try-on status are stored under a random session id for 24 hours.
- Mirrored try-on results and job records are kept for the judging period of HackTheFashion
  Global '26. See [`/privacy`](templates/privacy.html) in the running app.

## License

MIT — see [`LICENSE`](LICENSE).

Copyright (c) 2026 Myongho Lee
