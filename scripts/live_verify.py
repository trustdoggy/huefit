"""Live Clothsy API verification — spends exactly ONE try-on credit.

Steps (all through the same huefit.clothsy.ClothsyClient the app uses):
  1. upload the shopper photo (free)  -> personImageId
  2. upload the garment photo (free)  -> garmentImageId
  3. POST /tryons with Idempotency-Key + consent + title
  4. poll GET /tryons/{id} every 2.5 s until success / failed
  5. download the result bytes, check the embedded AI-content label, save to evidence

Usage:  CLOTHSY_API_KEY=... python scripts/live_verify.py <out_dir>
"""

from __future__ import annotations

import json
import os
import sys
import time
import uuid

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, APP_DIR)

from huefit.clothsy import ClothsyClient, ClothsyError  # noqa: E402
from huefit.imaging import prepare_photo  # noqa: E402

PERSON = os.path.join(APP_DIR, "static", "img", "people", "model-a.jpg")
GARMENT = os.path.join(APP_DIR, "static", "img", "catalog", "terracotta-linen-shirt.jpg")
TITLE = "terracotta rust linen button-up shirt with chest pocket"


def main() -> int:
    out_dir = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(APP_DIR), "evidence", "live")
    os.makedirs(out_dir, exist_ok=True)
    key = os.environ.get("CLOTHSY_API_KEY", "")
    if not key:
        print("CLOTHSY_API_KEY is not set")
        return 2

    client = ClothsyClient(key)
    report: dict = {"steps": []}

    with open(PERSON, "rb") as fh:
        person_jpeg = prepare_photo(fh.read())
    with open(GARMENT, "rb") as fh:
        garment_jpeg = prepare_photo(fh.read())
    report["person_bytes"] = len(person_jpeg)
    report["garment_bytes"] = len(garment_jpeg)

    t0 = time.time()
    up_person = client.upload_image(person_jpeg, "image/jpeg")
    report["steps"].append({"step": "upload_person", "seconds": round(time.time() - t0, 2), "id_prefix": up_person["id"][:10], "expiresAt": up_person.get("expiresAt")})
    print("person uploaded:", up_person["id"][:10] + "…", up_person.get("expiresAt"))

    t0 = time.time()
    up_garment = client.upload_image(garment_jpeg, "image/jpeg")
    report["steps"].append({"step": "upload_garment", "seconds": round(time.time() - t0, 2), "id_prefix": up_garment["id"][:10]})
    print("garment uploaded:", up_garment["id"][:10] + "…")

    idem = "huefit-live-verify-" + uuid.uuid4().hex[:12]
    t0 = time.time()
    created = client.create_tryon(
        idempotency_key=idem,
        person_image_id=up_person["id"],
        garment_image_id=up_garment["id"],
        title=TITLE,
        consent=True,
    )
    start_seconds = round(time.time() - t0, 2)
    tid = created["id"]
    report["steps"].append({"step": "create_tryon", "seconds": start_seconds, "status": created.get("status")})
    print("try-on created:", tid, created.get("status"), f"({start_seconds}s)")

    polls = 0
    t_start = time.time()
    final = None
    while time.time() - t_start < 180:
        time.sleep(2.5)
        polls += 1
        state = client.get_tryon(tid)
        if state.get("status") in ("success", "failed"):
            final = state
            break
    elapsed = round(time.time() - t_start, 1)
    report["polls"] = polls
    report["poll_seconds"] = elapsed
    report["final_status"] = final.get("status") if final else "timeout"
    print("final:", report["final_status"], "after", elapsed, "s /", polls, "polls")

    if final and final.get("status") == "success" and final.get("resultUrl"):
        data, ctype = client.fetch_result(final["resultUrl"])
        out_path = os.path.join(out_dir, "live-01-terracotta-model-a.jpg")
        with open(out_path, "wb") as fh:
            fh.write(data)
        has_label = b"compositeWithTrainedAlgorithmicMedia" in data
        has_clothsy = b"Clothsy" in data
        report["result"] = {
            "path": out_path,
            "bytes": len(data),
            "content_type": ctype,
            "ai_label_in_file": has_label,
            "clothsy_credit_in_file": has_clothsy,
            "result_url_prefix": final["resultUrl"][:60],
        }
        print("result saved:", out_path, len(data), "bytes · AI label in file:", has_label)

    with open(os.path.join(out_dir, "live-verify-report.json"), "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=1)
    return 0 if report.get("final_status") == "success" else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ClothsyError as err:
        print("ClothsyError:", err.status, err.code, err.message)
        raise SystemExit(1)
