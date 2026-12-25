import io
import os
import shutil
import sys
import tempfile
import unittest

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, APP_DIR)

from huefit.app import create_app  # noqa: E402
from huefit.mock_clothsy import MockClothsyClient  # noqa: E402

SAMPLE_IMG = os.path.join(APP_DIR, "static", "img", "people", "model-a.jpg")
CATALOG = os.path.join(APP_DIR, "data", "catalog.json")


class AppTestBase(unittest.TestCase):
    overrides = {}
    make_client = None

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="huefit-test-")
        ov = {
            "mode": "mock",
            "data_dir": self.tmp,
            "db_path": os.path.join(self.tmp, "huefit.sqlite3"),
            "results_dir": os.path.join(self.tmp, "results"),
            "catalog_path": CATALOG,
            "showcase_path": os.path.join(self.tmp, "showcase.json"),
            "start_worker": False,
            "poll_interval": 0.01,
            "poll_timeout": 5.0,
            "worker_concurrency": 1,
            "live_tryon_limit": 10,
        }
        ov.update(self.overrides)
        injected = self.make_client() if self.make_client else None
        self.app = create_app(ov, client=injected)
        self.hf = self.app.extensions["huefit"]
        self.client = self.app.test_client()

    def tearDown(self):
        self.hf.store.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    # helpers
    def new_sample_session(self, sample="model-a"):
        r = self.client.post("/api/session", data={"sample": sample, "consent": "true"})
        self.assertEqual(r.status_code, 201, r.get_data(as_text=True))
        return r.get_json()

    def start_tryon(self, sid, garment="terracotta-linen-shirt", request_id="req-test-00000001"):
        return self.client.post("/api/tryons", json={"sessionId": sid, "garmentId": garment, "requestId": request_id})

    def run_worker(self, tid):
        self.hf.worker.process(tid)


class MockModeTests(AppTestBase):
    def test_index_and_privacy_pages_render(self):
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        self.assertIn("HueFit", html)
        self.assertIn("Clothsy AI", html)
        r2 = self.client.get("/privacy")
        self.assertEqual(r2.status_code, 200)

    def test_health_and_status(self):
        r = self.client.get("/api/status")
        body = r.get_json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["mode"], "mock")
        self.assertFalse(body["live"])
        self.assertIsNone(body["liveTryonLimit"])

    def test_seasons_endpoint_lists_12(self):
        body = self.client.get("/api/seasons").get_json()
        self.assertEqual(len(body["seasons"]), 12)
        s = body["seasons"][0]
        self.assertIn("anchors", s)
        self.assertTrue(s["anchors"][0]["hex"].startswith("#"))

    def test_catalog_plain_and_scored(self):
        body = self.client.get("/api/catalog").get_json()
        self.assertEqual(len(body["items"]), 11)
        scored = self.client.get("/api/catalog?season=deep-autumn").get_json()
        scores = [i["match"]["score"] for i in scored["items"]]
        self.assertEqual(scores, sorted(scores, reverse=True))
        self.assertIn("terracotta", scored["items"][0]["id"] + scored["items"][1]["id"])
        bad = self.client.get("/api/catalog?season=nope")
        self.assertEqual(bad.status_code, 400)

    def test_session_requires_consent(self):
        r = self.client.post("/api/session", data={"sample": "model-a"})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.get_json()["code"], "CONSENT_REQUIRED")

    def test_session_with_sample_photo(self):
        body = self.new_sample_session()
        self.assertTrue(body["imageReady"])
        self.assertIn(body["profile"]["season"], [s["id"] for s in self.client.get("/api/seasons").get_json()["seasons"]])
        self.assertTrue(body["season"]["anchors"])
        session = self.hf.store.get_session(body["sessionId"])
        self.assertTrue(session["person_image_id"].startswith("img_mock_"))
        self.assertEqual(session["source"], "sample")

    def test_session_with_uploaded_photo(self):
        with open(SAMPLE_IMG, "rb") as fh:
            data = fh.read()
        r = self.client.post(
            "/api/session",
            data={"photo": (io.BytesIO(data), "me.jpg"), "consent": "true"},
            content_type="multipart/form-data",
        )
        self.assertEqual(r.status_code, 201)
        body = r.get_json()
        self.assertEqual(body["source"], "upload")
        self.assertTrue(body["profile"]["skinHex"].startswith("#"))

    def test_session_rejects_non_image(self):
        r = self.client.post(
            "/api/session",
            data={"photo": (io.BytesIO(b"hello world"), "note.txt"), "consent": "true"},
            content_type="multipart/form-data",
        )
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.get_json()["code"], "UNSUPPORTED_IMAGE")

    def test_season_override(self):
        body = self.new_sample_session()
        sid = body["sessionId"]
        r = self.client.post(f"/api/session/{sid}/season", json={"season": "deep-winter"})
        self.assertEqual(r.status_code, 200)
        out = r.get_json()
        self.assertEqual(out["profile"]["season"], "deep-winter")
        self.assertTrue(out["profile"]["overridden"])
        bad = self.client.post(f"/api/session/{sid}/season", json={"season": "nope"})
        self.assertEqual(bad.status_code, 400)

    def test_full_tryon_flow(self):
        body = self.new_sample_session()
        sid = body["sessionId"]
        r = self.start_tryon(sid, "terracotta-linen-shirt", "req-flow-00000001")
        self.assertEqual(r.status_code, 202)
        tid = r.get_json()["tryonId"]

        # queued before the worker runs
        t = self.client.get(f"/api/tryons/{tid}").get_json()
        self.assertEqual(t["status"], "queued")

        self.run_worker(tid)

        t = self.client.get(f"/api/tryons/{tid}").get_json()
        self.assertEqual(t["status"], "success", t)
        self.assertTrue(t["aiLabel"])
        self.assertEqual(t["resultUrl"], f"/api/results/{tid}")
        img = self.client.get(t["resultUrl"])
        self.assertEqual(img.status_code, 200)
        self.assertEqual(img.mimetype, "image/jpeg")
        self.assertGreater(len(img.data), 500)

        row = self.hf.store.get_tryon(tid)
        self.assertTrue(row["local_file"])
        self.assertTrue(os.path.exists(os.path.join(self.hf.config.results_dir, row["local_file"])))
        # garment title was passed to Clothsy (improves placement)
        calls = self.hf.client.start_calls
        self.assertEqual(calls[-1]["title"], "terracotta rust linen button-up shirt with chest pocket")
        self.assertEqual(calls[-1]["idempotency_key"], "req-flow-00000001")

    def test_request_id_is_idempotent(self):
        sid = self.new_sample_session()["sessionId"]
        a = self.start_tryon(sid, "camel-wool-coat", "req-idem-00000001")
        self.assertEqual(a.status_code, 202)
        tid = a.get_json()["tryonId"]
        b = self.start_tryon(sid, "camel-wool-coat", "req-idem-00000001")
        self.assertEqual(b.status_code, 200)
        self.assertTrue(b.get_json()["reused"])
        self.assertEqual(b.get_json()["tryonId"], tid)
        self.assertEqual(self.hf.store.count_tryons(), 1)

    def test_invalid_request_id_rejected(self):
        sid = self.new_sample_session()["sessionId"]
        r = self.start_tryon(sid, "camel-wool-coat", "bad id!")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.get_json()["code"], "INVALID_REQUEST_ID")

    def test_unknown_garment_and_session(self):
        sid = self.new_sample_session()["sessionId"]
        self.assertEqual(self.start_tryon(sid, "no-such-item").status_code, 404)
        r = self.client.post("/api/tryons", json={"sessionId": "nope", "garmentId": "camel-wool-coat"})
        self.assertEqual(r.status_code, 404)

    def test_expired_photo_session_returns_photo_expired(self):
        sid = self.new_sample_session()["sessionId"]
        self.hf.store._conn.execute(
            "UPDATE sessions SET image_expires_at = '2020-01-01T00:00:00Z' WHERE id = ?", (sid,)
        )
        self.hf.store._conn.commit()
        r = self.start_tryon(sid, "camel-wool-coat")
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.get_json()["code"], "PHOTO_EXPIRED")

    def test_mock_failure_maps_to_user_message(self):
        sid = self.new_sample_session()["sessionId"]
        tid = self.start_tryon(sid, "camel-wool-coat").get_json()["tryonId"]
        row = self.hf.store.get_tryon(tid)
        # simulate the person image expiring between start and create
        self.hf.store._conn.execute("UPDATE sessions SET person_image_id = 'img_gone' WHERE id = ?", (sid,))
        self.hf.store._conn.commit()
        self.run_worker(tid)
        t = self.client.get(f"/api/tryons/{tid}").get_json()
        self.assertEqual(t["status"], "failed")
        self.assertEqual(t["errorCode"], "PHOTO_EXPIRED")
        self.assertIn("upload your photo again", t["message"].lower())

    def test_result_file_404_for_unknown(self):
        self.assertEqual(self.client.get("/api/results/nope").status_code, 404)

    def test_showcase_endpoint_empty_by_default(self):
        body = self.client.get("/api/showcase").get_json()
        self.assertEqual(body["showcase"], [])


class LiveLimitTests(AppTestBase):
    overrides = {"mode": "live", "live_tryon_limit": 2}

    def make_client(self):
        return MockClothsyClient(catalog_images={}, pending_polls=2)

    def test_live_limit_caps_credit_spending(self):
        self.assertEqual(self.hf.config.mode, "live")
        sid = self.new_sample_session()["sessionId"]
        status = self.client.get("/api/status").get_json()
        self.assertTrue(status["live"])
        self.assertEqual(status["liveTryonLimit"], 2)
        self.assertEqual(status["liveRemaining"], 2)

        a = self.start_tryon(sid, "camel-wool-coat", "req-live-00000001")
        b = self.start_tryon(sid, "camel-wool-coat", "req-live-00000002")
        c = self.start_tryon(sid, "camel-wool-coat", "req-live-00000003")
        self.assertEqual(a.status_code, 202)
        self.assertEqual(b.status_code, 202)
        self.assertEqual(c.status_code, 429)
        self.assertEqual(c.get_json()["code"], "DEMO_LIMIT")
        status = self.client.get("/api/status").get_json()
        self.assertEqual(status["liveUsed"], 2)
        self.assertEqual(status["liveRemaining"], 0)


if __name__ == "__main__":
    unittest.main()
