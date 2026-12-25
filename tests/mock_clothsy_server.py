"""Tiny HTTP server that emulates the Clothsy AI try-on API for offline tests.

Implements: POST /api/v1/images, POST /api/v1/tryons, GET /api/v1/tryons/{id},
POST /api/v1/tryons/sync and GET /i/{id} (result image bytes).
"""

from __future__ import annotations

import io
import json
import threading
import uuid
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from PIL import Image


def _tiny_jpeg(colour=(192, 86, 59)) -> bytes:
    im = Image.new("RGB", (64, 80), colour)
    buf = io.BytesIO()
    im.save(buf, format="JPEG")
    return buf.getvalue()


class MockState:
    def __init__(self):
        self.lock = threading.Lock()
        self.images: dict[str, bytes] = {}
        self.tryons: dict[str, dict] = {}
        self.requests: list[dict] = []
        self.key_creates: dict[str, str] = {}  # idempotency key -> tryon id
        self.pending_polls = 2
        self.fail_next_creates: list[tuple[int, dict, dict]] = []  # (status, body, headers)
        self.sync_mode = "success"


class Handler(BaseHTTPRequestHandler):
    state: MockState = None  # type: ignore[assignment]
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):  # silence
        pass

    # -- helpers -----------------------------------------------------------
    def _send(self, status: int, body: dict | bytes | None = None, headers: dict | None = None, content_type="application/json"):
        if isinstance(body, dict):
            payload = json.dumps(body).encode()
        elif body is None:
            payload = b""
        else:
            payload = body
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if payload:
            self.wfile.write(payload)

    def _auth_ok(self) -> bool:
        return self.headers.get("Authorization", "").startswith("Bearer clothsy_test_")

    def _record(self, body_len: int = 0):
        with self.state.lock:
            self.state.requests.append(
                {
                    "method": self.command,
                    "path": self.path,
                    "authorization": self.headers.get("Authorization"),
                    "idempotency_key": self.headers.get("Idempotency-Key"),
                    "content_type": self.headers.get("Content-Type"),
                    "length": body_len,
                }
            )

    def _read_body(self) -> bytes:
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    # -- routes ------------------------------------------------------------
    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self._read_body()
        self._record(length)
        if not self._auth_ok():
            return self._send(401, {"error": "Missing, malformed or revoked API key.", "code": "INVALID_API_KEY"})

        if self.path == "/api/v1/images":
            if b"filename=" not in body:
                return self._send(400, {"error": "file field missing", "code": "UNSUPPORTED_IMAGE"})
            img_id = "img_test_" + uuid.uuid4().hex[:12]
            expires = (datetime.now(timezone.utc) + timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
            with self.state.lock:
                self.state.images[img_id] = body
            return self._send(201, {"id": img_id, "expiresAt": expires})

        if self.path in ("/api/v1/tryons", "/api/v1/tryons/sync"):
            key = self.headers.get("Idempotency-Key")
            if not key or not (8 <= len(key) <= 128):
                return self._send(400, {"error": "Idempotency-Key required", "code": "MISSING_IDEMPOTENCY_KEY"})
            with self.state.lock:
                if self.state.fail_next_creates:
                    status, err_body, hdrs = self.state.fail_next_creates.pop(0)
                    return self._send(status, err_body, hdrs)
            try:
                payload = json.loads(body or b"{}")
            except ValueError:
                return self._send(400, {"error": "bad json", "code": "BAD_REQUEST"})
            if payload.get("consent") is not True:
                return self._send(403, {"error": "consent must be true", "code": "CONSENT_REQUIRED"})
            if "personImageId" not in payload and "personImageUrl" not in payload:
                return self._send(400, {"error": "person image missing", "code": "INVALID_IMAGE_ID"})
            with self.state.lock:
                if key in self.state.key_creates:
                    tid = self.state.key_creates[key]
                    t = self.state.tryons[tid]
                    if self.path.endswith("/sync"):
                        return self._send(200, {"id": tid, "status": t["status"], "resultUrl": t.get("resultUrl")})
                    return self._send(202, {"id": tid, "status": t["status"], "pollUrl": f"/api/v1/tryons/{tid}"})
                tid = str(uuid.uuid4())
                self.state.tryons[tid] = {"id": tid, "polls": 0, "status": "pending", "payload": payload, "resultUrl": None}
                self.state.key_creates[key] = tid
            if self.path.endswith("/sync"):
                with self.state.lock:
                    t = self.state.tryons[tid]
                    t["status"] = "success"
                    t["resultUrl"] = f"/i/{tid}.jpg"
                return self._send(200, {"id": tid, "status": "success", "resultUrl": f"/i/{tid}.jpg"})
            return self._send(202, {"id": tid, "status": "pending", "pollUrl": f"/api/v1/tryons/{tid}"})

        return self._send(404, {"error": "Unknown endpoint.", "code": "NOT_FOUND"})

    def do_GET(self):
        self._record(0)
        if self.path.startswith("/i/"):
            return self._send(200, _tiny_jpeg(), content_type="image/jpeg")
        if self.path.startswith("/api/v1/tryons/"):
            if not self._auth_ok():
                return self._send(401, {"error": "Missing, malformed or revoked API key.", "code": "INVALID_API_KEY"})
            tid = self.path.rsplit("/", 1)[-1]
            with self.state.lock:
                t = self.state.tryons.get(tid)
                if not t:
                    return self._send(404, {"error": "Unknown try-on.", "code": "NOT_FOUND"})
                if t["status"] == "pending":
                    t["polls"] += 1
                    if t["polls"] >= self.state.pending_polls:
                        t["status"] = "success"
                        t["resultUrl"] = f"/i/{tid}.jpg"
            body = {"id": tid, "status": t["status"], "resultUrl": t.get("resultUrl")}
            if t["status"] == "failed":
                body["message"] = "That try-on did not finish. Your credit has been returned."
                body["resultUrl"] = None
            return self._send(200, body)
        return self._send(404, {"error": "Unknown endpoint.", "code": "NOT_FOUND"})


class MockClothsyServer:
    def __init__(self):
        self.state = MockState()
        handler = type("BoundHandler", (Handler,), {"state": self.state})
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/api/v1"

    @property
    def origin(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()
