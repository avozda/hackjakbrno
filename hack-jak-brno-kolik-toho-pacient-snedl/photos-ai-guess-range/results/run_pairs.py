"""Runs each before/after pair through the real api flow N times and saves every response."""
import json, secrets, sys, time
from pathlib import Path
import requests

API = sys.argv[1]
PHOTOS = Path(sys.argv[2])
OUT = Path(sys.argv[3])
N = int(sys.argv[4])
PAIRS = sys.argv[5:] or sorted(p.stem for p in PHOTOS.glob("*.jpg") if not p.stem.endswith("-after"))


def poll(url, done=("completed", "failed"), timeout=240):
    t0 = time.time()
    while time.time() - t0 < timeout:
        r = requests.get(url, timeout=60).json()
        if r.get("status") in done:
            return r
        time.sleep(1.5)
    return {"status": "timeout"}


for pair in PAIRS:
    before, after = PHOTOS / f"{pair}.jpg", PHOTOS / f"{pair}-after.jpg"
    for i in range(1, N + 1):
        out = OUT / f"{pair}-{i:02d}.json"
        if out.exists() and json.loads(out.read_text()).get("leftovers", {}).get("status") == "completed":
            continue
        rec = {"pair": pair, "run": i}
        t0 = time.time()
        try:
            pat = requests.post(f"{API}/v1/patients/resolve", json={"code": secrets.token_hex(16)}, timeout=60).json()
            rec["patient_id"] = pat["patient_id"]
            up = requests.post(f"{API}/v1/patients/{pat['patient_id']}/photos",
                               files={"file": (before.name, before.read_bytes(), "image/jpeg")}, timeout=120).json()
            bid = up["document_reference_id"]
            rec["before_id"] = bid
            rec["tray"] = poll(f"{API}/v1/photos/{bid}/tray")
            rec["tray_s"] = round(time.time() - t0, 1)
            t1 = time.time()
            if rec["tray"].get("status") == "completed" and (rec["tray"].get("result") or {}).get("recipes"):
                au = requests.post(f"{API}/v1/photos/{bid}/after",
                                   files={"file": (after.name, after.read_bytes(), "image/jpeg")}, timeout=120)
                rec["after_http"] = au.status_code
                aj = au.json()
                if au.status_code < 300:
                    aid = aj["document_reference_id"]
                    rec["after_id"] = aid
                    rec["leftovers"] = poll(f"{API}/v1/photos/{aid}/leftovers")
                else:
                    rec["after_error"] = aj
                rec["leftovers_s"] = round(time.time() - t1, 1)
        except Exception as e:  # keep going, the record says what happened
            rec["error"] = repr(e)
        out.write_text(json.dumps(rec, ensure_ascii=False, indent=1))
        lo = rec.get("leftovers", {})
        print(pair, i, "tray:", rec.get("tray", {}).get("status"), "ok:", (rec.get("tray", {}).get("result") or {}).get("ok"),
              "leftovers:", lo.get("status"), rec.get("tray_s"), rec.get("leftovers_s"), rec.get("error", ""), flush=True)
