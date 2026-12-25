import io
import os
import sys
import unittest

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, APP_DIR)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PIL import Image  # noqa: E402

from huefit.clothsy import ClothsyClient, ClothsyError  # noqa: E402
from mock_clothsy_server import MockClothsyServer  # noqa: E402

API_KEY = "clothsy_test_abcdefghijklmnop"


def jpeg_bytes() -> bytes:
    im = Image.new("RGB", (48, 64), (120, 100, 90))
    buf = io.BytesIO()
    im.save(buf, format="JPEG")
    return buf.getvalue()


class ClothsyClientTests(unittest.TestCase):
    def setUp(self):
        self.server = MockClothsyServer()
        self.server.__enter__()
        self.sleeps = []
        self.client = ClothsyClient(
            API_KEY, base_url=self.server.base_url, sleep=self.sleeps.append, max_attempts=4
        )

    def tearDown(self):
        self.server.__exit__(None, None, None)

    def test_upload_image_returns_id_and_expiry(self):
        up = self.client.upload_image(jpeg_bytes(), "image/jpeg")
        self.assertTrue(up["id"].startswith("img_test_"))
        self.assertIn("expiresAt", up)
        req = self.server.state.requests[-1]
        self.assertEqual(req["path"], "/api/v1/images")
        self.assertEqual(req["authorization"], f"Bearer {API_KEY}")
        self.assertTrue(req["content_type"].startswith("multipart/form-data"))

    def test_create_poll_fetch_flow(self):
        up = self.client.upload_image(jpeg_bytes())
        created = self.client.create_tryon(
            idempotency_key="hf-00000000-0000-0000-0000-000000000001",
            person_image_id=up["id"],
            garment_image_id="img_garment_1",
            title="Terracotta Linen Shirt",
            consent=True,
        )
        self.assertEqual(created["status"], "pending")
        self.assertTrue(created["pollUrl"].endswith(created["id"]))
        state = None
        for _ in range(5):
            state = self.client.get_tryon(created["id"])
            if state["status"] != "pending":
                break
        self.assertEqual(state["status"], "success")
        self.assertTrue(state["resultUrl"].startswith("/i/"))
        data, ctype = self.client.fetch_result(self.server.origin + state["resultUrl"])
        self.assertEqual(ctype, "image/jpeg")
        self.assertGreater(len(data), 100)
        # the create request carried the idempotency key and consent
        create_req = [r for r in self.server.state.requests if r["method"] == "POST" and r["path"] == "/api/v1/tryons"][0]
        self.assertEqual(create_req["idempotency_key"], "hf-00000000-0000-0000-0000-000000000001")

    def test_same_idempotency_key_never_creates_two_tryons(self):
        up = self.client.upload_image(jpeg_bytes())
        key = "hf-same-key-12345678"
        a = self.client.create_tryon(idempotency_key=key, person_image_id=up["id"], garment_image_id="g1")
        b = self.client.create_tryon(idempotency_key=key, person_image_id=up["id"], garment_image_id="g1")
        self.assertEqual(a["id"], b["id"])
        self.assertEqual(len(self.server.state.tryons), 1)
        c = self.client.create_tryon(idempotency_key=key + "-other", person_image_id=up["id"], garment_image_id="g1")
        self.assertNotEqual(a["id"], c["id"])
        self.assertEqual(len(self.server.state.tryons), 2)

    def test_retries_429_with_retry_after_header(self):
        up = self.client.upload_image(jpeg_bytes())
        self.server.state.fail_next_creates.append(
            (429, {"error": "Too many requests", "code": "RATE_LIMITED"}, {"Retry-After": "3"})
        )
        created = self.client.create_tryon(idempotency_key="hf-rate-limit-0001", person_image_id=up["id"], garment_image_id="g1")
        self.assertEqual(created["status"], "pending")
        self.assertEqual(self.sleeps, [3.0])
        keys = [r["idempotency_key"] for r in self.server.state.requests if r["path"] == "/api/v1/tryons"]
        self.assertEqual(len(keys), 2)
        self.assertEqual(keys[0], keys[1])  # same key on retry

    def test_retries_500_with_backoff_and_same_key(self):
        up = self.client.upload_image(jpeg_bytes())
        self.server.state.fail_next_creates.append((500, {"error": "boom", "code": "INTERNAL_ERROR"}, {}))
        self.server.state.fail_next_creates.append((503, {"error": "busy", "code": "UNAVAILABLE"}, {}))
        created = self.client.create_tryon(idempotency_key="hf-retry-500-0001", person_image_id=up["id"], garment_image_id="g1")
        self.assertEqual(created["status"], "pending")
        self.assertEqual(self.sleeps, [1.0, 2.0])

    def test_does_not_retry_422_and_raises_typed_error(self):
        up = self.client.upload_image(jpeg_bytes())
        self.server.state.fail_next_creates.append(
            (422, {"error": "Please use a clear photo of one adult person.", "code": "PERSON_PHOTO_REJECTED"}, {})
        )
        with self.assertRaises(ClothsyError) as cm:
            self.client.create_tryon(idempotency_key="hf-reject-00001", person_image_id=up["id"], garment_image_id="g1")
        self.assertEqual(cm.exception.status, 422)
        self.assertEqual(cm.exception.code, "PERSON_PHOTO_REJECTED")
        self.assertEqual(self.sleeps, [])  # no retry

    def test_consent_false_is_rejected(self):
        up = self.client.upload_image(jpeg_bytes())
        with self.assertRaises(ClothsyError) as cm:
            self.client.create_tryon(idempotency_key="hf-consent-0001", person_image_id=up["id"], garment_image_id="g1", consent=False)
        self.assertEqual(cm.exception.code, "CONSENT_REQUIRED")

    def test_bad_key_raises_invalid_api_key(self):
        bad = ClothsyClient("nope", base_url=self.server.base_url, sleep=self.sleeps.append)
        with self.assertRaises(ClothsyError) as cm:
            bad.upload_image(jpeg_bytes())
        self.assertEqual(cm.exception.status, 401)
        self.assertEqual(cm.exception.code, "INVALID_API_KEY")

    def test_missing_idempotency_key_is_reported(self):
        up = self.client.upload_image(jpeg_bytes())
        with self.assertRaises(ClothsyError) as cm:
            self.client.create_tryon(idempotency_key="short", person_image_id=up["id"], garment_image_id="g1")
        self.assertEqual(cm.exception.code, "MISSING_IDEMPOTENCY_KEY")

    def test_failed_tryon_status(self):
        up = self.client.upload_image(jpeg_bytes())
        created = self.client.create_tryon(idempotency_key="hf-fail-000001", person_image_id=up["id"], garment_image_id="g1")
        self.server.state.tryons[created["id"]]["status"] = "failed"
        state = self.client.get_tryon(created["id"])
        self.assertEqual(state["status"], "failed")
        self.assertIsNone(state["resultUrl"])
        self.assertIn("credit has been returned", state["message"])

    def test_sync_endpoint(self):
        up = self.client.upload_image(jpeg_bytes())
        status, body = self.client.create_tryon_sync(
            idempotency_key="hf-sync-0000001", person_image_id=up["id"], garment_image_id="g1", title="Camel Wool Coat"
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "success")
        self.assertTrue(body["resultUrl"].endswith(".jpg"))


if __name__ == "__main__":
    unittest.main()
