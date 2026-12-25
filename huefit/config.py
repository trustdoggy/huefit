"""Runtime configuration for HueFit (env-driven, test-overridable)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field, replace

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@dataclass
class Config:
    mode: str = "mock"  # "live" | "mock"
    api_key: str = ""
    base_url: str = "https://api.clothsyai.fabricvton.com/api/v1"
    data_dir: str = os.path.join(APP_DIR, "data")
    results_dir: str = ""
    db_path: str = ""
    catalog_path: str = ""
    showcase_path: str = ""
    public_base_url: str = ""  # e.g. https://<space>.hf.space (public HTTPS for garment URLs)
    live_tryon_limit: int = 10  # hard cap of live (credit-spending) try-ons this deployment starts
    poll_interval: float = 2.5
    poll_timeout: float = 180.0
    rate_limit_per_min: int = 12  # Clothsy account limit for POST /tryons
    worker_concurrency: int = 2
    start_worker: bool = True
    meta: dict = field(default_factory=dict)

    def __post_init__(self):
        if not self.results_dir:
            self.results_dir = os.path.join(self.data_dir, "results")
        if not self.db_path:
            self.db_path = os.path.join(self.data_dir, "huefit.sqlite3")
        # catalog/showcase ship inside the code folder; data_dir stays writable runtime storage
        if not self.catalog_path:
            self.catalog_path = os.path.join(APP_DIR, "data", "catalog.json")
        if not self.showcase_path:
            self.showcase_path = os.path.join(APP_DIR, "data", "showcase.json")


def load_config(overrides: dict | None = None) -> Config:
    env = os.environ
    api_key = env.get("CLOTHSY_API_KEY", "")
    mode = env.get("HUEFIT_MODE", "live" if api_key else "mock").strip().lower()
    if mode not in ("live", "mock"):
        mode = "mock"
    cfg = Config(
        mode=mode,
        api_key=api_key if mode == "live" else "",
        base_url=env.get("CLOTHSY_BASE_URL", "https://api.clothsyai.fabricvton.com/api/v1"),
        data_dir=env.get("HUEFIT_DATA_DIR", os.path.join(APP_DIR, "data")),
        public_base_url=env.get("HUEFIT_PUBLIC_BASE_URL", "").rstrip("/"),
        live_tryon_limit=int(env.get("HUEFIT_LIVE_TRYON_LIMIT", "10")),
        poll_interval=float(env.get("HUEFIT_POLL_INTERVAL", "2.5")),
        poll_timeout=float(env.get("HUEFIT_POLL_TIMEOUT", "180")),
        rate_limit_per_min=int(env.get("HUEFIT_RATE_LIMIT_PER_MIN", "12")),
        worker_concurrency=int(env.get("HUEFIT_WORKER_CONCURRENCY", "2")),
    )
    if overrides:
        cfg = replace(cfg, **overrides)
        if "data_dir" in overrides and "results_dir" not in overrides:
            cfg.results_dir = os.path.join(cfg.data_dir, "results")
        if "data_dir" in overrides and "db_path" not in overrides:
            cfg.db_path = os.path.join(cfg.data_dir, "huefit.sqlite3")
    return cfg
