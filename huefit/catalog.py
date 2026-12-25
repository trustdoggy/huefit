"""Catalogue loading + per-garment colour analysis (cached)."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone

from PIL import Image

from . import color


class Catalog:
    def __init__(self, catalog_path: str, static_dir: str, cache_path: str | None = None):
        self.static_dir = static_dir
        self.catalog_path = catalog_path
        self.cache_path = cache_path or os.path.join(os.path.dirname(catalog_path), "garment_palettes.json")
        with open(catalog_path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
        self.collection = raw.get("collection", "The Edit")
        self.currency = raw.get("currency", "USD")
        self._items = {it["id"]: it for it in raw["items"]}
        self._order = [it["id"] for it in raw["items"]]
        self._palettes: dict[str, list[dict]] = {}
        self._load_or_build_palettes()

    # -- paths -------------------------------------------------------------
    def image_path(self, item_id: str) -> str:
        return os.path.join(self.static_dir, self._items[item_id]["image"])

    def image_static_path(self, item_id: str) -> str:
        """URL path under /static, e.g. /static/img/catalog/foo.jpg"""
        return "/static/" + self._items[item_id]["image"].lstrip("/")

    def ids(self) -> list[str]:
        return list(self._order)

    def get(self, item_id: str) -> dict | None:
        return self._items.get(item_id)

    def palette(self, item_id: str) -> list[dict]:
        return self._palettes.get(item_id, [])

    # -- palette cache -----------------------------------------------------
    def _load_or_build_palettes(self) -> None:
        cache = {}
        if os.path.exists(self.cache_path):
            try:
                with open(self.cache_path, "r", encoding="utf-8") as fh:
                    cache = json.load(fh)
            except Exception:  # noqa: BLE001
                cache = {}
        changed = False
        for item_id in self._order:
            p = self.image_path(item_id)
            mtime = os.path.getmtime(p)
            entry = cache.get(item_id)
            if entry and abs(entry.get("mtime", 0) - mtime) < 1e-6:
                self._palettes[item_id] = entry["palette"]
                continue
            with Image.open(p) as im:
                pal = color.dominant_colors(im, k=3)
            self._palettes[item_id] = pal
            cache[item_id] = {"mtime": mtime, "palette": pal}
            changed = True
        if changed:
            try:
                os.makedirs(os.path.dirname(self.cache_path), exist_ok=True)
                with open(self.cache_path, "w", encoding="utf-8") as fh:
                    json.dump(cache, fh, ensure_ascii=False, indent=1)
            except OSError:
                pass

    # -- public shaping ----------------------------------------------------
    def public_item(self, item_id: str) -> dict:
        it = self._items[item_id]
        return {
            "id": it["id"],
            "name": it["name"],
            "price": it["price"],
            "currency": self.currency,
            "category": it["category"],
            "colorName": it["colorName"],
            "description": it["description"],
            "fabric": it["fabric"],
            "sizes": it["sizes"],
            "image": self.image_static_path(item_id),
            "alt": it["alt"],
            "palette": [{"hex": c["hex"], "share": c["share"]} for c in self.palette(item_id)],
        }

    def list_public(self, season_id: str | None = None) -> list[dict]:
        items = []
        for item_id in self._order:
            it = self.public_item(item_id)
            if season_id:
                sc = color.score_palette(self.palette(item_id), season_id)
                it["match"] = sc
            items.append(it)
        if season_id:
            items.sort(key=lambda x: -x["match"]["score"])
        return items


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
