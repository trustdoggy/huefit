"""In-process mock of the Clothsy AI try-on API for offline development & tests.

Mirrors the public surface of :class:`huefit.clothsy.ClothsyClient` but never
touches the network and never spends credits.  The "result" image is a clearly
labelled placeholder composite (person photo + garment photo) so the whole UI
flow can be exercised offline.
"""

from __future__ import annotations

import io
import threading
import uuid
from datetime import datetime, timedelta, timezone

from PIL import Image, ImageDraw

from .clothsy import ClothsyError


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


class MockClothsyClient:
    is_mock = True

    def __init__(self, catalog_images: dict[str, str] | None = None, pending_polls: int = 2):
        self.catalog_images = catalog_images or {}
        self.pending_polls = pending_polls
        self._lock = threading.Lock()
        self._images: dict[str, dict] = {}
        self._tryons: dict[str, dict] = {}
        self._results: dict[str, bytes] = {}
        self.start_calls: list[dict] = []  # for assertions / credit accounting

    # -- images ------------------------------------------------------------
    def upload_image(self, data: bytes, content_type: str = "image/jpeg") -> dict:
        if not data:
            raise ClothsyError(400, "UNSUPPORTED_IMAGE", "Empty file")
        image_id = "img_mock_" + uuid.uuid4().hex[:16]
        with self._lock:
            self._images[image_id] = {"bytes": data, "expires": datetime.now(timezone.utc) + timedelta(hours=24)}
        return {"id": image_id, "expiresAt": _iso(self._images[image_id]["expires"])}

    # -- try-ons -----------------------------------------------------------
    def create_tryon(
        self,
        *,
        idempotency_key: str,
        person_image_id: str | None = None,
        person_image_url: str | None = None,
        garment_image_id: str | None = None,
        garment_image_url: str | None = None,
        title: str | None = None,
        consent: bool = True,
    ) -> dict:
        if not consent:
            raise ClothsyError(403, "CONSENT_REQUIRED", "consent must be true")
        with self._lock:
            for tid, t in self._tryons.items():
                if t["idempotency_key"] == idempotency_key:
                    return {"id": tid, "status": t["status"], "pollUrl": f"/api/v1/tryons/{tid}"}
            if not person_image_id or person_image_id not in self._images:
                raise ClothsyError(400, "INVALID_IMAGE_ID", "Unknown person image id")
            tid = str(uuid.uuid4())
            self._tryons[tid] = {
                "id": tid,
                "idempotency_key": idempotency_key,
                "person_image_id": person_image_id,
                "garment": garment_image_id or garment_image_url,
                "title": title,
                "polls": 0,
                "status": "pending",
                "result_url": None,
                "message": None,
            }
            self.start_calls.append({"idempotency_key": idempotency_key, "title": title})
        return {"id": tid, "status": "pending", "pollUrl": f"/api/v1/tryons/{tid}"}

    def get_tryon(self, tryon_id: str) -> dict:
        with self._lock:
            t = self._tryons.get(tryon_id)
            if not t:
                raise ClothsyError(404, "NOT_FOUND", "Unknown try-on.")
            if t["status"] == "pending":
                t["polls"] += 1
                if t["polls"] >= self.pending_polls:
                    t["status"] = "success"
                    t["result_url"] = f"mock://result/{tryon_id}"
                    self._results[t["result_url"]] = self._compose(t)
            return {
                "id": t["id"],
                "status": t["status"],
                "resultUrl": t["result_url"],
                **({"message": t["message"]} if t["message"] else {}),
            }

    def fetch_result(self, result_url: str) -> tuple[bytes, str]:
        data = self._results.get(result_url)
        if not data:
            raise ClothsyError(404, "RESULT_DOWNLOAD_FAILED", "No mock result")
        return data, "image/jpeg"

    def create_tryon_sync(self, *, idempotency_key: str, **kwargs) -> tuple[int, dict]:
        created = self.create_tryon(idempotency_key=idempotency_key, **kwargs)
        self.pending_polls = 0
        final = self.get_tryon(created["id"])
        return 200, final

    # -- fake result image -------------------------------------------------
    def _compose(self, t: dict) -> bytes:
        person = Image.open(io.BytesIO(self._images[t["person_image_id"]]["bytes"])).convert("RGB")
        w, h = person.size
        out = person.copy()
        gpath = self.catalog_images.get(t["garment"] or "")
        if gpath:
            try:
                g = Image.open(gpath).convert("RGB")
                # crude torso overlay: scale garment to 46% of the person's width
                gw = int(w * 0.46)
                gh = int(gw * g.height / g.width)
                g = g.resize((gw, gh))
                mask = g.convert("L").point(lambda v: 255 if v < 235 else 0)
                mask = mask.filter(__import__("PIL.ImageFilter", fromlist=["GaussianBlur"]).GaussianBlur(6))
                pos = (int(w * 0.27), int(h * 0.24))
                out.paste(g, pos, mask.point(lambda v: int(v * 0.88)))
            except Exception:  # pragma: no cover - mock-only best effort
                pass
        d = ImageDraw.Draw(out, "RGBA")
        d.rectangle([0, h - 56, w, h], fill=(20, 17, 15, 190))
        d.text((16, h - 40), "MOCK MODE — offline placeholder (no Clothsy call, 0 credits)", fill=(255, 255, 255, 255))
        buf = io.BytesIO()
        out.save(buf, format="JPEG", quality=86)
        return buf.getvalue()
