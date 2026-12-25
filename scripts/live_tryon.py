"""Live Clothsy API run — spends ONE try-on credit per invocation.

Usage:
  CLOTHSY_API_KEY=... python scripts/live_tryon.py \
      --person static/img/people/model-a.jpg \
      --garment static/img/catalog/butter-yellow-sundress.jpg \
      --title "butter yellow cotton sundress with puff sleeves and tiered skirt" \
      --out ../evidence/live/live-03-butter-sundress-model-a.jpg

Same client code the app uses (huefit.clothsy.ClothsyClient): upload person +
garment (free), POST /tryons with Idempotency-Key, poll every 2.5 s, download
the result bytes and check the embedded AI-content label.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import uuid

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, APP_DIR)

from huefit.clothsy import ClothsyClient, ClothsyError  # noqa: E402
from huefit.imaging import prepare_photo  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--person", default=os.path.join(APP_DIR, "static/img/people/model-a.jpg"))
    ap.add_argument("--garment", default=os.path.join(APP_DIR, "static/img/catalog/terracotta-linen-shirt.jpg"))
    ap.add_argument("--title", default="terracotta rust linen button-up shirt with chest pocket")
    ap.add_argument("--out", default=os.path.join(os.path.dirname(APP_DIR), "evidence/live/live-tryon.jpg"))
    args = ap.parse_args()

    person = args.person if os.path.isabs(args.person) else os.path.join(APP_DIR, args.person)
    garment = args.garment if os.path.isabs(args.garment) else os.path.join(APP_DIR, args.garment)
    out_path = args.out if os.path.isabs(args.out) else os.path.abspath(args.out)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)

    key = os.environ.get("CLOTHSY_API_KEY", "")
    if not key:
        print("CLOTHSY_API_KEY is not set")
        return 2
    client = ClothsyClient(key)

    with open(person, "rb") as fh:
        person_jpeg = prepare_photo(fh.read())
    with open(garment, "rb") as fh:
        garment_jpeg = prepare_photo(fh.read())

    up_person = client.upload_image(person_jpeg, "image/jpeg")
    up_garment = client.upload_image(garment_jpeg, "image/jpeg")
    idem = "huefit-live-" + uuid.uuid4().hex[:16]
    t0 = time.time()
    created = client.create_tryon(
        idempotency_key=idem,
        person_image_id=up_person["id"],
        garment_image_id=up_garment["id"],
        title=args.title[:120],
        consent=True,
    )
    start_s = round(time.time() - t0, 2)
    tid = created["id"]
    print("try-on", tid, "started in", start_s, "s")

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
    report = {
        "tryon_id": tid,
        "person": os.path.relpath(person, APP_DIR),
        "garment": os.path.relpath(garment, APP_DIR),
        "title": args.title,
        "start_seconds": start_s,
        "polls": polls,
        "poll_seconds": elapsed,
        "final_status": final.get("status") if final else "timeout",
        "message": (final or {}).get("message"),
    }
    print("final:", report["final_status"], "after", elapsed, "s /", polls, "polls")
    if final and final.get("status") == "success" and final.get("resultUrl"):
        data, ctype = client.fetch_result(final["resultUrl"])
        with open(out_path, "wb") as fh:
            fh.write(data)
        report.update(
            {
                "out": out_path,
                "bytes": len(data),
                "content_type": ctype,
                "ai_label_in_file": b"compositeWithTrainedAlgorithmicMedia" in data,
            }
        )
        print("saved", out_path, len(data), "bytes · AI label:", report["ai_label_in_file"])
    meta_path = os.path.join(os.path.dirname(out_path), "live-runs.jsonl")
    with open(meta_path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(report, ensure_ascii=False) + "\n")
    return 0 if report["final_status"] == "success" else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ClothsyError as err:
        print("ClothsyError:", err.status, err.code, err.message)
        raise SystemExit(1)
