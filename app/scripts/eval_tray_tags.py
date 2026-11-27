from __future__ import annotations

import argparse
import csv
import io
import json
from collections import defaultdict
from pathlib import Path

from PIL import Image, ImageOps

from app.config import ROOT
from app.tray import fhir_store, menu
from app.tray.tag_reader import OllamaBackend, read_tag

DATA = ROOT / "hack-jak-brno-kolik-toho-pacient-snedl"
PHOTOS = DATA / "fotky"
TRAY_CODES = ["TRAY-001", "TRAY-002", "TRAY-003", "TRAY-004", "TRAY-005"]


def variant(im: Image.Image, name: str) -> Image.Image:
    if name == "orig":
        return im
    if name.startswith("rot"):
        return im.rotate(int(name[3:]), expand=True)
    if name == "small1000":
        s = 1000 / max(im.size)
        return im.resize((round(im.width * s), round(im.height * s)), Image.LANCZOS)
    if name == "jpeg60":
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=60)
        return Image.open(io.BytesIO(buf.getvalue())).convert("RGB")
    raise ValueError(name)


def ground_truth():
    prehled = list(csv.DictReader(open(DATA / "fotky-prehled.csv", encoding="utf-8")))
    doplneni = list(csv.DictReader(open(DATA / "nutricni-hodnoty-doplneni.csv", encoding="utf-8")))
    expected = defaultdict(set)
    for r in csv.DictReader(open(DATA / "fotky-parovani.csv", encoding="utf-8")):
        if r["na_fotce"] in ("ano", "jine"):
            expected[r["foto"]].add(r["receptura"])
        elif r["na_fotce"] == "navic":
            for d in doplneni:
                if d["datum"] == r["datum"] and d["dieta"] == r["jidelnicek_dieta"] and d["jidlo"] == r["jidlo"]:
                    expected[r["foto"]].add(d["receptura"])
    return prehled, expected


def fhir_round_trip(tag, recipes, totals, tray_code: str, image_bytes: bytes) -> tuple[bool, str]:
    s = fhir_store._session()
    patient = fhir_store.find_patient(tray_code, s)
    if patient is None:
        return False, "patient missing (run app.scripts.seed_tray_patients)"
    order = fhir_store.save_nutrition_order(patient["id"], tray_code, tag, recipes, totals, s)
    media = fhir_store.save_media(patient["id"], image_bytes, order["id"], f"eval {tray_code}", s)
    back = fhir_store.get("NutritionOrder", order["id"], s)
    media_back = fhir_store.get("Media", media["id"], s)
    want = {(r.meal, r.name) for r in recipes}
    got = {tuple(n["text"].split(" | ")[:2]) for n in back.get("note", [])}
    nut = {n["modifier"]["text"]: n["amount"]["value"] for n in back["oralDiet"]["nutrient"]}
    problems = []
    if want != got:
        problems.append(f"dishes differ {want ^ got}")
    if abs(nut["energy"] - totals["energy_kj"]) > 0.01 or abs(nut["protein"] - totals["protein_g"]) > 0.01:
        problems.append("totals differ")
    if back["oralDiet"]["type"][0]["coding"][0]["code"] != str(tag.diet):
        problems.append("diet differs")
    if media_back["subject"]["reference"] != f"Patient/{patient['id']}" or \
            media_back["partOf"][0]["reference"] != f"NutritionOrder/{order['id']}":
        problems.append("media links wrong")
    s.delete(fhir_store._url(f"Media/{media['id']}"))
    return not problems, "; ".join(problems) or f"NutritionOrder/{order['id']}"


def main() -> None:
    ap = argparse.ArgumentParser(description="Evaluate tray tag reading on the kitchen photos")
    ap.add_argument("--model", default=None)
    ap.add_argument("--variants", default="orig,rot90,small1000")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--persist", action="store_true", help="also write and read back FHIR records (orig variant)")
    ap.add_argument("--out", default=str(ROOT / "eval_results"))
    args = ap.parse_args()

    backend = OllamaBackend(args.model)
    known_dates = menu.menu_dates()
    prehled, expected = ground_truth()
    if args.limit:
        prehled = prehled[: args.limit]
    variants = args.variants.split(",")

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    run_name = backend.name.replace(":", "_").replace("/", "_")
    rows, raw_f = [], open(out_dir / f"{run_name}.jsonl", "w", encoding="utf-8")

    print(f"{backend.name}  photos={len(prehled)}  variants={variants}")
    for gt in prehled:
        base = ImageOps.exif_transpose(Image.open(PHOTOS / gt["foto"])).convert("RGB")
        for v in variants:
            im = variant(base, v)
            reading = read_tag(im, backend=backend, known_dates=known_dates, meal_candidates=menu.meal_candidates)
            ok_d = reading.diet == int(gt["stitek_dieta"])
            ok_m = reading.meal == gt["stitek_jidlo"]
            ok_t = reading.date == gt["datum"]
            flagged = reading.needs_confirmation or not reading.valid
            got = {r.name for r in menu.lookup(reading.date, reading.diet, reading.meal)} if reading.valid else set()
            exp = expected[gt["foto"]]
            tp = len(got & exp)
            row = {
                "model": backend.name, "photo": gt["foto"], "variant": v,
                "gt_diet": gt["stitek_dieta"], "gt_meal": gt["stitek_jidlo"], "gt_date": gt["datum"],
                "diet": reading.diet, "meal": reading.meal, "date": reading.date,
                "diet_ok": ok_d, "meal_ok": ok_m, "date_ok": ok_t, "exact": ok_d and ok_m and ok_t,
                "flagged": flagged, "wrong_unflagged": not (ok_d and ok_m and ok_t) and not flagged,
                "source": reading.source, "crop_long_px": reading.crop_long_px, "plate_meal": reading.plate_meal,
                "recipe_precision": round(tp / len(got), 3) if got else 0.0,
                "recipe_recall": round(tp / len(exp), 3) if exp else 0.0,
                "seconds": reading.seconds, "notes": "; ".join(reading.errors + reading.notes), "fhir": "",
            }
            if args.persist and v == "orig" and reading.valid and not reading.needs_confirmation:
                recipes = menu.lookup(reading.date, reading.diet, reading.meal)
                buf = io.BytesIO()
                im.save(buf, "JPEG", quality=90)
                ok, msg = fhir_round_trip(reading, recipes, menu.totals(recipes),
                                          TRAY_CODES[len(rows) % len(TRAY_CODES)], buf.getvalue())
                row["fhir"] = ("ok " if ok else "FAIL ") + msg
            rows.append(row)
            raw_f.write(json.dumps({"photo": gt["foto"], "variant": v, "reading": reading.dict()},
                                   ensure_ascii=False) + "\n")
            mark = "✓" if row["exact"] else ("?" if flagged else "✗")
            print(f"  {mark} {gt['foto'][:24]:24} {v:9} gt={gt['stitek_dieta']}/{gt['stitek_jidlo']}/{gt['datum']}"
                  f"  got={reading.diet}/{reading.meal}/{reading.date}  {reading.seconds:5.1f}s  {reading.source}"
                  f"{'  ' + row['fhir'] if row['fhir'] else ''}{'  ' + row['notes'] if row['notes'] else ''}",
                  flush=True)
    raw_f.close()

    with open(out_dir / f"{run_name}.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

    print(f"\n{'variant':10} {'n':>3} {'diet':>6} {'meal':>6} {'date':>6} {'exact':>6} {'flagged':>8} "
          f"{'wrong':>6} {'recipeR':>8} {'s/img':>6}")
    for v in variants + ["ALL"]:
        sub = [r for r in rows if v == "ALL" or r["variant"] == v]
        n = len(sub)
        pct = lambda k: f"{100 * sum(r[k] for r in sub) / n:5.0f}%"
        print(f"{v:10} {n:3} {pct('diet_ok'):>6} {pct('meal_ok'):>6} {pct('date_ok'):>6} {pct('exact'):>6} "
              f"{sum(r['flagged'] for r in sub):8} {sum(r['wrong_unflagged'] for r in sub):6} "
              f"{sum(r['recipe_recall'] for r in sub) / n:8.2f} {sum(r['seconds'] for r in sub) / n:6.1f}")
    if args.persist:
        f_rows = [r for r in rows if r["fhir"]]
        print(f"FHIR round trip: {sum(r['fhir'].startswith('ok') for r in f_rows)}/{len(f_rows)} ok")
    print(f"\nwrote {out_dir / (run_name + '.csv')}")


if __name__ == "__main__":
    main()
