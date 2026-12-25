"""Server-side client for the Clothsy AI Virtual Try-On API (v1).

Only the server ever holds the API key (``CLOTHSY_API_KEY``).

Design notes
------------
* ``POST /images`` uploads a shopper photo once and returns an ``img_…`` id that
  can be reused for every try-on for 24 hours (free, no credits).
* ``POST /tryons`` starts an asynchronous try-on and returns ``202`` with an id;
  the caller polls ``GET /tryons/{id}`` every 2–3 s (the flow recommended for
  storefronts).
* Every start carries an ``Idempotency-Key``; retries reuse the same key so a
  try-on can never be charged twice.
* Retryable answers (429, 500, 502, 503, network errors) are retried with
  exponential backoff and ``Retry-After`` support.
* Errors are raised as :class:`ClothsyError` with the API's stable ``code``.
"""

from __future__ import annotations

import time
from typing import Any

import requests

DEFAULT_BASE_URL = "https://api.clothsyai.fabricvton.com/api/v1"
RETRYABLE_STATUS = {429, 500, 502, 503}
BACKOFF_SECONDS = (1.0, 2.0, 4.0)


class ClothsyError(Exception):
    def __init__(
        self,
        status: int | None,
        code: str,
        message: str,
        retry_after: float | None = None,
    ):
        super().__init__(f"{code} ({status}): {message}")
        self.status = status
        self.code = code
        self.message = message
        self.retry_after = retry_after


class ClothsyClient:
    def __init__(
        self,
        api_key: str,
        base_url: str = DEFAULT_BASE_URL,
        session: requests.Session | None = None,
        sleep=time.sleep,
        timeout: float = 30.0,
        max_attempts: int = 4,
    ):
        if not api_key:
            raise ValueError("CLOTHSY_API_KEY is not set")
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.session = session or requests.Session()
        self.sleep = sleep
        self.timeout = timeout
        self.max_attempts = max_attempts

    # -- internals ---------------------------------------------------------
    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        h = {"Authorization": f"Bearer {self.api_key}", "Accept": "application/json"}
        if extra:
            h.update(extra)
        return h

    @staticmethod
    def _error_from_response(resp: requests.Response) -> ClothsyError:
        code = f"HTTP_{resp.status_code}"
        message = resp.reason or "Request failed"
        try:
            body = resp.json()
            if isinstance(body, dict):
                code = body.get("code") or code
                message = body.get("error") or message
        except ValueError:
            pass
        retry_after = None
        ra = resp.headers.get("Retry-After")
        if ra:
            try:
                retry_after = float(ra)
            except ValueError:
                retry_after = None
        return ClothsyError(resp.status_code, code, message, retry_after)

    def _request(self, method: str, path: str, *, headers=None, timeout: float | None = None, **kwargs) -> requests.Response:
        url = path if path.startswith("http") else f"{self.base_url}{path}"
        last_error: ClothsyError | None = None
        req_timeout = self.timeout if timeout is None else timeout
        for attempt in range(self.max_attempts):
            try:
                resp = self.session.request(
                    method, url, headers=self._headers(headers), timeout=req_timeout, **kwargs
                )
            except requests.RequestException as exc:
                last_error = ClothsyError(None, "NETWORK_ERROR", str(exc))
                if attempt < self.max_attempts - 1:
                    self.sleep(BACKOFF_SECONDS[min(attempt, len(BACKOFF_SECONDS) - 1)])
                    continue
                raise last_error from exc

            if resp.status_code >= 400:
                err = self._error_from_response(resp)
                retryable = resp.status_code in RETRYABLE_STATUS
                last_error = err
                if retryable and attempt < self.max_attempts - 1:
                    wait = err.retry_after if err.retry_after is not None else BACKOFF_SECONDS[min(attempt, len(BACKOFF_SECONDS) - 1)]
                    self.sleep(max(0.0, wait))
                    continue
                raise err
            return resp
        raise last_error or ClothsyError(None, "UNKNOWN", "request failed")

    @staticmethod
    def _json(resp: requests.Response) -> dict[str, Any]:
        try:
            data = resp.json()
        except ValueError as exc:
            raise ClothsyError(resp.status_code, "INVALID_RESPONSE", "Clothsy returned a non-JSON response.") from exc
        if not isinstance(data, dict):
            raise ClothsyError(resp.status_code, "INVALID_RESPONSE", "Unexpected response shape.")
        return data

    # -- API ---------------------------------------------------------------
    def upload_image(self, data: bytes, content_type: str = "image/jpeg") -> dict[str, Any]:
        """POST /images -> {"id": "img_…", "expiresAt": ISO8601}. Free, no credits."""
        files = {"file": ("photo.jpg" if content_type == "image/jpeg" else "photo.png", data, content_type)}
        resp = self._request("POST", "/images", files=files)
        body = self._json(resp)
        if "id" not in body:
            raise ClothsyError(resp.status_code, "INVALID_RESPONSE", "Clothsy response has no image id.")
        return body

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
    ) -> dict[str, Any]:
        """POST /tryons (async). Returns {"id", "status", "pollUrl"} (202)."""
        payload: dict[str, Any] = {"consent": bool(consent)}
        if person_image_id:
            payload["personImageId"] = person_image_id
        if person_image_url:
            payload["personImageUrl"] = person_image_url
        if garment_image_id:
            payload["garmentImageId"] = garment_image_id
        if garment_image_url:
            payload["garmentImageUrl"] = garment_image_url
        if title:
            payload["title"] = title[:120]
        resp = self._request(
            "POST",
            "/tryons",
            headers={"Idempotency-Key": idempotency_key, "Content-Type": "application/json"},
            json=payload,
        )
        body = self._json(resp)
        if "id" not in body:
            raise ClothsyError(resp.status_code, "INVALID_RESPONSE", "Clothsy response has no try-on id.")
        return body

    def get_tryon(self, tryon_id: str) -> dict[str, Any]:
        """GET /tryons/{id} -> {"id", "status", "resultUrl", "message"?}."""
        resp = self._request("GET", f"/tryons/{tryon_id}")
        return self._json(resp)

    def create_tryon_sync(
        self,
        *,
        idempotency_key: str,
        person_image_id: str | None = None,
        person_image_url: str | None = None,
        garment_image_id: str | None = None,
        garment_image_url: str | None = None,
        title: str | None = None,
        consent: bool = True,
    ) -> tuple[int, dict[str, Any]]:
        """POST /tryons/sync (waits up to ~45 s). Returns (http_status, body)."""
        payload: dict[str, Any] = {"consent": bool(consent)}
        if person_image_id:
            payload["personImageId"] = person_image_id
        if person_image_url:
            payload["personImageUrl"] = person_image_url
        if garment_image_id:
            payload["garmentImageId"] = garment_image_id
        if garment_image_url:
            payload["garmentImageUrl"] = garment_image_url
        if title:
            payload["title"] = title[:120]
        resp = self._request(
            "POST",
            "/tryons/sync",
            headers={"Idempotency-Key": idempotency_key, "Content-Type": "application/json"},
            json=payload,
            timeout=75.0,
        )
        return resp.status_code, self._json(resp)

    def fetch_result(self, result_url: str) -> tuple[bytes, str]:
        """Download the finished image bytes (public URL, no key). Kept byte-for-byte
        so the embedded AI-content XMP label survives."""
        for attempt in range(3):
            try:
                resp = self.session.get(result_url, timeout=60.0)
                if resp.status_code == 200 and resp.content:
                    return resp.content, resp.headers.get("Content-Type", "image/jpeg")
                if resp.status_code in RETRYABLE_STATUS and attempt < 2:
                    self.sleep(BACKOFF_SECONDS[attempt])
                    continue
                raise ClothsyError(resp.status_code, "RESULT_DOWNLOAD_FAILED", "Could not download the try-on image.")
            except requests.RequestException as exc:
                if attempt < 2:
                    self.sleep(BACKOFF_SECONDS[attempt])
                    continue
                raise ClothsyError(None, "RESULT_DOWNLOAD_FAILED", str(exc)) from exc
        raise ClothsyError(None, "RESULT_DOWNLOAD_FAILED", "Could not download the try-on image.")
