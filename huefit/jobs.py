"""SQLite-backed job store + background try-on worker with rate limiting."""

from __future__ import annotations

import os
import queue
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timezone

from .clothsy import ClothsyError

STATUS_QUEUED = "queued"
STATUS_STARTING = "starting"
STATUS_PROCESSING = "processing"
STATUS_SUCCESS = "success"
STATUS_FAILED = "failed"
ACTIVE = (STATUS_QUEUED, STATUS_STARTING, STATUS_PROCESSING)


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        v = value.replace("Z", "+00:00")
        dt = datetime.fromisoformat(v)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


# --------------------------------------------------------------------------
# Store
# --------------------------------------------------------------------------


class JobStore:
    def __init__(self, path: str):
        self.path = path
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(path, check_same_thread=False, timeout=30)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._init_schema()

    def _init_schema(self) -> None:
        c = self._conn
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS sessions (
                id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL,
                person_image_id TEXT,
                image_expires_at TEXT,
                profile_json TEXT NOT NULL,
                source TEXT DEFAULT 'upload'
            );
            CREATE TABLE IF NOT EXISTS tryons (
                id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                garment_id TEXT NOT NULL,
                title TEXT NOT NULL,
                idempotency_key TEXT NOT NULL UNIQUE,
                status TEXT NOT NULL,
                clothsy_id TEXT,
                result_url TEXT,
                local_file TEXT,
                message TEXT,
                error_code TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                started_at TEXT,
                finished_at TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_tryons_status ON tryons(status);
            """
        )
        c.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # -- sessions ----------------------------------------------------------
    def create_session(self, *, person_image_id: str | None, image_expires_at: str | None, profile: dict, source: str = "upload") -> str:
        sid = uuid.uuid4().hex
        import json

        with self._lock:
            self._conn.execute(
                "INSERT INTO sessions (id, created_at, person_image_id, image_expires_at, profile_json, source) VALUES (?,?,?,?,?,?)",
                (sid, now_iso(), person_image_id, image_expires_at, json.dumps(profile, ensure_ascii=False), source),
            )
            self._conn.commit()
        return sid

    def get_session(self, sid: str) -> dict | None:
        import json

        with self._lock:
            row = self._conn.execute("SELECT * FROM sessions WHERE id = ?", (sid,)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["profile"] = json.loads(d.pop("profile_json"))
        return d

    def update_session_profile(self, sid: str, profile: dict) -> None:
        import json

        with self._lock:
            self._conn.execute(
                "UPDATE sessions SET profile_json = ? WHERE id = ?", (json.dumps(profile, ensure_ascii=False), sid)
            )
            self._conn.commit()

    # -- try-ons -----------------------------------------------------------
    def create_tryon(self, *, session_id: str, garment_id: str, title: str, idempotency_key: str) -> dict:
        tid = uuid.uuid4().hex
        ts = now_iso()
        with self._lock:
            self._conn.execute(
                """INSERT INTO tryons (id, session_id, garment_id, title, idempotency_key, status, created_at, updated_at)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (tid, session_id, garment_id, title, idempotency_key, STATUS_QUEUED, ts, ts),
            )
            self._conn.commit()
        return self.get_tryon(tid)  # type: ignore[return-value]

    def get_tryon(self, tid: str) -> dict | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM tryons WHERE id = ?", (tid,)).fetchone()
        return dict(row) if row else None

    def get_tryon_by_key(self, key: str) -> dict | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM tryons WHERE idempotency_key = ?", (key,)).fetchone()
        return dict(row) if row else None

    def update_tryon(self, tid: str, **fields) -> None:
        if not fields:
            return
        fields["updated_at"] = now_iso()
        cols = ", ".join(f"{k} = ?" for k in fields)
        vals = list(fields.values()) + [tid]
        with self._lock:
            self._conn.execute(f"UPDATE tryons SET {cols} WHERE id = ?", vals)
            self._conn.commit()

    def count_tryons(self) -> int:
        with self._lock:
            row = self._conn.execute("SELECT COUNT(*) AS n FROM tryons").fetchone()
        return int(row["n"]) if row else 0

    def active_tryons(self) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM tryons WHERE status IN (?,?,?) ORDER BY created_at", ACTIVE
            ).fetchall()
        return [dict(r) for r in rows]


# --------------------------------------------------------------------------
# Token bucket (12 try-on starts / minute per Clothsy account)
# --------------------------------------------------------------------------


class TokenBucket:
    def __init__(self, rate: int, per: float = 60.0):
        self.capacity = max(1, rate)
        self.rate = rate / per  # tokens per second
        self.tokens = float(rate)
        self.updated = time.monotonic()
        self._lock = threading.Lock()

    def acquire(self, stop_event: threading.Event | None = None) -> None:
        while True:
            with self._lock:
                now = time.monotonic()
                self.tokens = min(self.capacity, self.tokens + (now - self.updated) * self.rate)
                self.updated = now
                if self.tokens >= 1:
                    self.tokens -= 1
                    return
                wait = (1 - self.tokens) / self.rate
            if stop_event is not None and stop_event.is_set():
                return
            time.sleep(min(wait, 1.0))


# --------------------------------------------------------------------------
# Error wording for shoppers
# --------------------------------------------------------------------------

ERROR_TEXT = {
    "PHOTO_EXPIRED": "Your photo session has expired (photos are kept for 24 hours). Please upload your photo again.",
    "NO_CREDITS": "The live demo has used up its Clothsy try-on credits for now — browse the example looks below.",
    "PHOTO_REJECTED": "Clothsy couldn't read that photo. Use a clear, full-length photo of one adult, facing the camera.",
    "IMAGE_REJECTED": "Clothsy couldn't use that photo. Try a different, well-lit photo of one adult.",
    "GARMENT_REJECTED": "This piece can't be tried on right now. Try another item from the edit.",
    "CONSENT_REQUIRED": "Please confirm the photo consent checkbox first.",
    "RATE_LIMITED": "Lots of try-ons in progress — please retry in a moment.",
    "TIMEOUT": "The studio is taking longer than usual. Please try again.",
    "TRYON_FAILED": "That try-on didn't finish. Your credit is refunded automatically — please try again.",
    "NETWORK_ERROR": "We couldn't reach the try-on service. Please try again shortly.",
}


def map_error(err: ClothsyError) -> tuple[str, str]:
    code = err.code
    mapped = {
        "INVALID_IMAGE_ID": "PHOTO_EXPIRED",
        "INSUFFICIENT_CREDITS": "NO_CREDITS",
        "PERSON_PHOTO_REJECTED": "PHOTO_REJECTED",
        "IMAGE_REJECTED": "IMAGE_REJECTED",
        "GARMENT_REJECTED": "GARMENT_REJECTED",
        "CONSENT_REQUIRED": "CONSENT_REQUIRED",
        "RATE_LIMITED": "RATE_LIMITED",
    }.get(code, "TRYON_FAILED")
    return mapped, ERROR_TEXT.get(mapped, ERROR_TEXT["TRYON_FAILED"])


# --------------------------------------------------------------------------
# Worker
# --------------------------------------------------------------------------


class TryOnWorker:
    def __init__(self, store: JobStore, client, config, catalog, garment_ref_resolver):
        self.store = store
        self.client = client
        self.config = config
        self.catalog = catalog
        self.resolve_garment_ref = garment_ref_resolver  # (client, item_id) -> dict of garment kwargs
        self.bucket = TokenBucket(config.rate_limit_per_min, 60.0)
        self.q: queue.Queue[str] = queue.Queue()
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []

    # -- lifecycle ---------------------------------------------------------
    def start(self) -> None:
        for row in reversed(self.store.active_tryons()):
            if row["status"] == STATUS_STARTING:
                self.store.update_tryon(row["id"], status=STATUS_QUEUED)
            self.q.put(row["id"])
        for i in range(max(1, self.config.worker_concurrency)):
            t = threading.Thread(target=self._run, name=f"huefit-worker-{i}", daemon=True)
            t.start()
            self._threads.append(t)

    def stop(self) -> None:
        self._stop.set()

    def enqueue(self, tid: str) -> None:
        self.q.put(tid)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                tid = self.q.get(timeout=0.2)
            except queue.Empty:
                continue
            try:
                self.process(tid)
            except Exception as exc:  # noqa: BLE001 - keep the worker alive
                self._fail(tid, "TRYON_FAILED", f"Unexpected worker error: {exc}")
            finally:
                self.q.task_done()

    # -- one job -----------------------------------------------------------
    def process(self, tid: str) -> None:
        row = self.store.get_tryon(tid)
        if not row or row["status"] in (STATUS_SUCCESS, STATUS_FAILED):
            return

        if row["status"] in (STATUS_QUEUED, STATUS_STARTING):
            self.store.update_tryon(tid, status=STATUS_STARTING, started_at=row.get("started_at") or now_iso())
            self.bucket.acquire(self._stop)
            session = self.store.get_session(row["session_id"])
            if not session or not session.get("person_image_id"):
                self._fail(tid, "PHOTO_EXPIRED", ERROR_TEXT["PHOTO_EXPIRED"])
                return
            garment_kwargs = self.resolve_garment_ref(self.client, row["garment_id"])
            try:
                created = self.client.create_tryon(
                    idempotency_key=row["idempotency_key"],
                    person_image_id=session["person_image_id"],
                    title=row["title"],
                    consent=True,
                    **garment_kwargs,
                )
            except ClothsyError as err:
                code, msg = map_error(err)
                self._fail(tid, code, msg)
                return
            self.store.update_tryon(tid, status=STATUS_PROCESSING, clothsy_id=created.get("id"))
            row = self.store.get_tryon(tid)  # refresh
            if row["status"] == STATUS_SUCCESS:  # pragma: no cover - defensive
                return

        clothsy_id = row.get("clothsy_id")
        if not clothsy_id:
            self._fail(tid, "TRYON_FAILED", ERROR_TEXT["TRYON_FAILED"])
            return

        deadline = time.monotonic() + self.config.poll_timeout
        while time.monotonic() < deadline and not self._stop.is_set():
            time.sleep(self.config.poll_interval)
            try:
                state = self.client.get_tryon(clothsy_id)
            except ClothsyError as err:
                if err.code in ("NOT_FOUND",):
                    self._fail(tid, "TRYON_FAILED", ERROR_TEXT["TRYON_FAILED"])
                    return
                # transient (network / 5xx): keep polling until the deadline
                continue
            status = state.get("status")
            if status == STATUS_SUCCESS and state.get("resultUrl"):
                self._finish_success(tid, state["resultUrl"])
                return
            if status == STATUS_FAILED:
                self._fail(tid, "TRYON_FAILED", state.get("message") or ERROR_TEXT["TRYON_FAILED"])
                return
        self._fail(tid, "TIMEOUT", ERROR_TEXT["TIMEOUT"])

    def _finish_success(self, tid: str, result_url: str) -> None:
        local_name = None
        try:
            data, ctype = self.client.fetch_result(result_url)
            os.makedirs(self.config.results_dir, exist_ok=True)
            ext = ".png" if "png" in (ctype or "").lower() else ".jpg"
            local_name = f"{tid}{ext}"
            with open(os.path.join(self.config.results_dir, local_name), "wb") as fh:
                fh.write(data)  # byte-for-byte: keeps the embedded AI-content XMP label
        except Exception:  # noqa: BLE001 - still a success; remote URL works 24h
            local_name = None
        self.store.update_tryon(
            tid,
            status=STATUS_SUCCESS,
            result_url=result_url,
            local_file=local_name,
            finished_at=now_iso(),
        )

    def _fail(self, tid: str, code: str, message: str) -> None:
        row = self.store.get_tryon(tid)
        if not row or row["status"] in (STATUS_SUCCESS, STATUS_FAILED):
            return
        self.store.update_tryon(
            tid, status=STATUS_FAILED, error_code=code, message=message, finished_at=now_iso()
        )
