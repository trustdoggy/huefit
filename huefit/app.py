"""HueFit web application (Flask).

Routes
------
GET  /                          single-page app
GET  /api/status                deployment mode + remaining live try-on slots
GET  /api/seasons               12 seasonal palettes
GET  /api/catalog?season=…      the edit, optionally scored against a season
POST /api/session               photo upload (or AI sample) -> colour profile + Clothsy image id
POST /api/session/<id>/season   override the estimated season
POST /api/tryons                queue a try-on {sessionId, garmentId, requestId?}
GET  /api/tryons/<id>           poll status / result
GET  /api/results/<id>          mirrored result bytes (survives Clothsy's 24h resultUrl TTL)
GET  /api/showcase              pre-generated real results for the gallery
"""

from __future__ import annotations

import json
import os
import re
import threading
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

from flask import Flask, abort, jsonify, render_template, request, send_file

from . import color
from .catalog import Catalog
from .clothsy import ClothsyClient, ClothsyError
from .config import APP_DIR, load_config
from .imaging import ImageError, MAX_UPLOAD_BYTES, open_image, prepare_photo
from .jobs import (
    ACTIVE,
    STATUS_FAILED,
    STATUS_PROCESSING,
    STATUS_QUEUED,
    STATUS_SUCCESS,
    JobStore,
    TryOnWorker,
    now_iso,
    parse_iso,
)
from .mock_clothsy import MockClothsyClient
from .seasons import SEASON_BY_ID, SEASONS, season_public

SAMPLE_MODELS = [
    {
        "id": "model-a",
        "label": "Sample model A",
        "note": "AI-generated adult · no real person",
        "image": "/static/img/people/model-a.jpg",
    },
    {
        "id": "model-b",
        "label": "Sample model B",
        "note": "AI-generated adult · no real person",
        "image": "/static/img/people/model-b.jpg",
    },
]
SAMPLE_BY_ID = {s["id"]: s for s in SAMPLE_MODELS}
_KEY_RE = re.compile(r"^[A-Za-z0-9_-]{8,128}$")


def _error(code: str, message: str, status: int):
    return jsonify({"ok": False, "code": code, "message": message}), status


def create_app(overrides: dict | None = None, client=None) -> Flask:
    overrides = dict(overrides or {})
    cfg = load_config(overrides)
    app = Flask(
        __name__,
        static_folder=os.path.join(APP_DIR, "static"),
        template_folder=os.path.join(APP_DIR, "templates"),
    )
    app.config["MAX_CONTENT_LENGTH"] = 14 * 1024 * 1024
    app.json.ensure_ascii = False

    static_dir = os.path.join(APP_DIR, "static")
    catalog = Catalog(
        cfg.catalog_path, static_dir, cache_path=os.path.join(cfg.data_dir, "garment_palettes.json")
    )

    os.makedirs(cfg.results_dir, exist_ok=True)
    store = JobStore(cfg.db_path)

    if client is None:
        if cfg.mode == "live":
            client = ClothsyClient(cfg.api_key, cfg.base_url)
        else:
            client = MockClothsyClient(
                catalog_images={i: catalog.image_path(i) for i in catalog.ids()}, pending_polls=2
            )

    garment_upload_cache: dict[str, tuple[str, datetime]] = {}
    garment_lock = threading.Lock()

    def resolve_garment_ref(cl, item_id: str) -> dict:
        """Garment as public HTTPS URL when we have a public base, else a free uploaded id."""
        if getattr(cl, "is_mock", False):
            return {"garment_image_id": item_id}
        if cfg.public_base_url.startswith("https://"):
            return {"garment_image_url": cfg.public_base_url + catalog.image_static_path(item_id)}
        with garment_lock:
            cached = garment_upload_cache.get(item_id)
            if cached and cached[1] > datetime.now(timezone.utc):
                return {"garment_image_id": cached[0]}
        with open(catalog.image_path(item_id), "rb") as fh:
            data = fh.read()
        up = cl.upload_image(data, "image/jpeg")
        exp = parse_iso(up.get("expiresAt")) or datetime.now(timezone.utc)
        with garment_lock:
            garment_upload_cache[item_id] = (up["id"], exp)
        return {"garment_image_id": up["id"]}

    worker = TryOnWorker(store, client, cfg, catalog, resolve_garment_ref)
    if cfg.start_worker:
        worker.start()

    app.extensions["huefit"] = SimpleNamespace(
        config=cfg,
        catalog=catalog,
        store=store,
        client=client,
        worker=worker,
        resolve_garment_ref=resolve_garment_ref,
    )

    # ------------------------------------------------------------------ pages
    @app.get("/")
    def index():
        boot = {
            "mode": cfg.mode,
            "liveTryonLimit": cfg.live_tryon_limit if cfg.mode == "live" else None,
            "samples": SAMPLE_MODELS,
            "showcase": _load_showcase(cfg),
        }
        return render_template("index.html", boot=boot)

    @app.get("/privacy")
    def privacy():
        return render_template("privacy.html")

    # -------------------------------------------------------------------- api
    @app.get("/api/healthz")
    def healthz():
        return jsonify({"ok": True, "mode": cfg.mode, "time": now_iso()})

    @app.get("/api/status")
    def api_status():
        used = store.count_tryons() if cfg.mode == "live" else 0
        return jsonify(
            {
                "ok": True,
                "mode": cfg.mode,
                "live": cfg.mode == "live",
                "liveTryonLimit": cfg.live_tryon_limit if cfg.mode == "live" else None,
                "liveUsed": used,
                "liveRemaining": max(0, cfg.live_tryon_limit - used) if cfg.mode == "live" else None,
                "poweredBy": "Clothsy AI Virtual Try-On API",
            }
        )

    @app.get("/api/seasons")
    def api_seasons():
        return jsonify({"ok": True, "seasons": [season_public(s) for s in SEASONS]})

    @app.get("/api/catalog")
    def api_catalog():
        season_id = request.args.get("season")
        if season_id and season_id not in SEASON_BY_ID:
            return _error("UNKNOWN_SEASON", "Unknown season id.", 400)
        items = catalog.list_public(season_id)
        return jsonify(
            {
                "ok": True,
                "collection": catalog.collection,
                "currency": catalog.currency,
                "season": season_id,
                "items": items,
            }
        )

    @app.post("/api/session")
    def api_create_session():
        consent = (request.form.get("consent") or "").strip().lower() in ("1", "true", "yes", "on")
        if not consent:
            return _error(
                "CONSENT_REQUIRED",
                "Please confirm that the person in the photo is an adult who agrees to the photo being processed.",
                400,
            )
        sample_id = (request.form.get("sample") or "").strip()
        source = "upload"
        if sample_id:
            sample = SAMPLE_BY_ID.get(sample_id)
            if not sample:
                return _error("UNKNOWN_SAMPLE", "Unknown sample model.", 400)
            rel = sample["image"].lstrip("/")
            if rel.startswith("static/"):
                rel = rel[len("static/"):]
            with open(os.path.join(static_dir, rel), "rb") as fh:
                raw = fh.read()
            source = "sample"
        else:
            file = request.files.get("photo")
            if file is None:
                return _error("MISSING_PHOTO", "Please choose a photo first.", 400)
            raw = file.read(MAX_UPLOAD_BYTES + 1)
            if len(raw) > MAX_UPLOAD_BYTES:
                return _error("IMAGE_TOO_LARGE", "The photo is too large. Please choose one under 12 MB.", 413)

        try:
            jpeg = prepare_photo(raw)
        except ImageError as exc:
            return _error(exc.code, exc.message, 400)

        try:
            portrait = open_image(jpeg)
            profile = color.analyse_portrait(portrait)
        except Exception:  # noqa: BLE001
            return _error("UNSUPPORTED_IMAGE", "This file could not be read as an image.", 400)

        image_ready = True
        notice = None
        person_image_id = None
        image_expires_at = None
        try:
            up = client.upload_image(jpeg, "image/jpeg")
            person_image_id = up.get("id")
            image_expires_at = up.get("expiresAt")
        except ClothsyError as err:
            image_ready = False
            notice = "We couldn't prepare your photo for the virtual try-on service right now."
            app.logger.warning("Clothsy upload failed during session: %s %s", err.code, err.status)

        sid = store.create_session(
            person_image_id=person_image_id,
            image_expires_at=image_expires_at,
            profile=profile,
            source=source,
        )
        season = SEASON_BY_ID[profile["season"]]
        return (
            jsonify(
                {
                    "ok": True,
                    "sessionId": sid,
                    "source": source,
                    "profile": profile,
                    "season": season_public(season),
                    "imageReady": image_ready,
                    "imageExpiresAt": image_expires_at,
                    "notice": notice,
                }
            ),
            201,
        )

    @app.post("/api/session/<sid>/season")
    def api_set_season(sid: str):
        session = store.get_session(sid)
        if not session:
            return _error("SESSION_NOT_FOUND", "Session not found. Please start again.", 404)
        body = request.get_json(silent=True) or {}
        season_id = body.get("season")
        if season_id not in SEASON_BY_ID:
            return _error("UNKNOWN_SEASON", "Unknown season id.", 400)
        profile = session["profile"]
        profile["season"] = season_id
        profile["seasonName"] = SEASON_BY_ID[season_id]["name"]
        profile["overridden"] = True
        store.update_session_profile(sid, profile)
        return jsonify({"ok": True, "profile": profile, "season": season_public(SEASON_BY_ID[season_id])})

    @app.post("/api/tryons")
    def api_create_tryon():
        body = request.get_json(silent=True) or {}
        sid = body.get("sessionId")
        garment_id = body.get("garmentId")
        if not sid or not garment_id:
            return _error("MISSING_FIELDS", "sessionId and garmentId are required.", 400)
        session = store.get_session(sid)
        if not session:
            return _error("SESSION_NOT_FOUND", "Session not found. Please upload your photo again.", 404)
        item = catalog.get(garment_id)
        if not item:
            return _error("UNKNOWN_GARMENT", "Unknown garment.", 404)
        if not session.get("person_image_id"):
            return _error(
                "PHOTO_EXPIRED",
                "We don't have a usable photo for this session. Please upload your photo again.",
                409,
            )
        exp = parse_iso(session.get("image_expires_at"))
        if exp and exp <= datetime.now(timezone.utc):
            return _error(
                "PHOTO_EXPIRED",
                "Your photo session has expired (photos are kept for 24 hours). Please upload your photo again.",
                409,
            )

        request_id = body.get("requestId")
        if request_id:
            if not isinstance(request_id, str) or not _KEY_RE.match(request_id):
                return _error("INVALID_REQUEST_ID", "requestId must be 8–128 letters, digits, _ or -.", 400)
            existing = store.get_tryon_by_key(request_id)
            if existing:
                return jsonify({"ok": True, "tryonId": existing["id"], "status": existing["status"], "reused": True}), 200
            key = request_id
        else:
            key = uuid.uuid4().hex

        if cfg.mode == "live" and store.count_tryons() >= cfg.live_tryon_limit:
            return _error(
                "DEMO_LIMIT",
                "All live demo try-on slots have been used. Enjoy the example looks generated with Clothsy AI below.",
                429,
            )

        row = store.create_tryon(
            session_id=sid,
            garment_id=garment_id,
            title=item.get("title") or item["name"],
            idempotency_key=key,
        )
        worker.enqueue(row["id"])
        return jsonify({"ok": True, "tryonId": row["id"], "status": row["status"]}), 202

    @app.get("/api/tryons/<tid>")
    def api_get_tryon(tid: str):
        row = store.get_tryon(tid)
        if not row:
            return _error("NOT_FOUND", "Try-on not found.", 404)
        result_url = None
        if row["status"] == STATUS_SUCCESS:
            if row.get("local_file"):
                result_url = f"/api/results/{tid}"
            else:
                result_url = row.get("result_url")
        return jsonify(
            {
                "ok": True,
                "id": row["id"],
                "status": row["status"],
                "garmentId": row["garment_id"],
                "resultUrl": result_url,
                "message": row.get("message"),
                "errorCode": row.get("error_code"),
                "aiLabel": True,
                "createdAt": row["created_at"],
                "finishedAt": row.get("finished_at"),
            }
        )

    @app.get("/api/results/<tid>")
    def api_result_file(tid: str):
        row = store.get_tryon(tid)
        if not row or row["status"] != STATUS_SUCCESS:
            abort(404)
        name = row.get("local_file")
        if name:
            path = os.path.join(cfg.results_dir, os.path.basename(name))
            if os.path.exists(path):
                mimetype = "image/png" if path.lower().endswith(".png") else "image/jpeg"
                return send_file(path, mimetype=mimetype, max_age=3600)
        if row.get("result_url", "").startswith("http"):
            return jsonify({"ok": True, "url": row["result_url"]})
        abort(404)

    @app.get("/api/showcase")
    def api_showcase():
        return jsonify({"ok": True, "showcase": _load_showcase(cfg)})

    # ----------------------------------------------------------------- errors
    @app.errorhandler(404)
    def not_found(err):
        if request.path.startswith("/api/"):
            return _error("NOT_FOUND", "Not found.", 404)
        return err, 404

    @app.errorhandler(413)
    def too_large(err):
        return _error("IMAGE_TOO_LARGE", "The upload is larger than the 14 MB limit.", 413)

    return app


def _load_showcase(cfg) -> list[dict]:
    try:
        with open(cfg.showcase_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            data = data.get("items", [])
        return data
    except (OSError, ValueError):
        return []
