"""Does the local VLM answer the forced per-tray schema, and how close is it on synthetic pairs?

    .venv/Scripts/python.exe -m training.check_vlm_schema [--pairs 3] [--model qwen2.5vl:3b]

Local Ollama only (OLLAMA_URL), nothing is downloaded: exits if Ollama is down or the model is not
pulled. Uses data/fnusa_syntetika/ (synthetic "after" photos, labels = % of the portion left; NOT
evidence of accuracy against weight). One pair per source photo, first variants first. For each
pair: meal_context(datum, jidlo, dieta) -> vlm.estimate_tray (context block + schema in `format`)
-> validation. Prints schema errors and |estimate - label| per item; writes runs/vlm_schema_syntetika.csv.
"""

from __future__ import annotations

import argparse
import csv
import io
import time
from collections import defaultdict
from pathlib import Path

import requests
from PIL import Image

from app.vision import menu, vlm

REPO = Path(__file__).resolve().parents[1]
SYN = REPO / "data" / "fnusa_syntetika"
OUT = REPO / "runs" / "vlm_schema_syntetika.csv"


def jpeg(path: Path, max_side: int) -> bytes:
    img = Image.open(path).convert("RGB")
    img.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=88)
    return buf.getvalue()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pairs", type=int, default=3)
    ap.add_argument("--model", default=vlm.VLM_MODEL)
    ap.add_argument("--max-side", type=int, default=768)
    a = ap.parse_args()
    try:
        tags = requests.get(f"{vlm.OLLAMA_URL}/api/tags", timeout=5).json()
    except requests.RequestException:
        raise SystemExit(f"Ollama neběží na {vlm.OLLAMA_URL}; nic nespouštím") from None
    if a.model not in {m["name"] for m in tags.get("models", [])}:
        raise SystemExit(f"model {a.model} není stažený; nestahuji")

    labels: dict[str, dict[str, float]] = defaultdict(dict)
    meta: dict[str, tuple[str, str, str]] = {}
    with (SYN / "vahy.csv").open(encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            labels[r["id"]][r["receptura"]] = float(r["gramy_po"]) / float(r["gramy_pred"])
            meta[r["id"]] = (r["datum"], r["jidlo"], r["dieta"])
    chosen, seen = [], set()
    for pid in sorted(labels, key=lambda p: (p.rsplit("_v", 1)[1], p)):
        src = pid.rsplit("_v", 1)[0]
        if src not in seen and (SYN / f"{pid}_pred.jpg").exists() and (SYN / f"{pid}_po.jpg").exists():
            seen.add(src)
            chosen.append(pid)
        if len(chosen) == a.pairs:
            break

    rows = []
    for pid in chosen:
        datum, jidlo, dieta = meta[pid]
        comps = menu.meal_context(datum, jidlo, dieta)
        if not comps:
            print(f"{pid}: žádný kontext pro {datum} {jidlo} d{dieta}")
            continue
        t0 = time.time()
        try:
            ests, errors = vlm.estimate_tray(jpeg(SYN / f"{pid}_pred.jpg", a.max_side),
                                             jpeg(SYN / f"{pid}_po.jpg", a.max_side), comps, model=a.model)
        except requests.RequestException as e:
            print(f"{pid}: volání selhalo: {e}")
            continue
        sec = time.time() - t0
        print(f"{pid} ({datum} {jidlo} d{dieta}): {sec:.0f} s, chyb schématu {len(errors)}"
              + (f" ({errors[0][:160]})" if errors else ""))
        for c, e in zip(comps, ests, strict=True):
            truth = labels[pid].get(c.receptura)
            err = abs(e.fraction_left - truth) if e.fraction_left is not None and truth is not None else None
            print(f"  {c.receptura[:44]:44} odhad {e.fraction_left!s:>5} ({e.confidence:7}) štítek "
                  f"{'-' if truth is None else f'{truth:.2f}':>5}  |chyba| {'-' if err is None else f'{err:.2f}'}"
                  f"  „{e.note[:50]}“")
            rows.append({"id": pid, "receptura": c.receptura, "odhad": e.fraction_left, "jistota": e.confidence,
                         "stitek": truth, "chyba_abs": err, "pozorovani": e.note, "sekund": round(sec, 1),
                         "chyb_schematu": len(errors), "model": a.model})
    if rows:
        OUT.parent.mkdir(exist_ok=True)
        with OUT.open("w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
        errs = [r["chyba_abs"] for r in rows if r["chyba_abs"] is not None]
        print(f"{OUT.relative_to(REPO)}: {len(rows)} složek, MAE {sum(errs) / len(errs):.3f} ({len(errs)} se štítkem)"
              if errs else f"{OUT.relative_to(REPO)}: {len(rows)} složek, žádné se štítkem")


if __name__ == "__main__":
    main()
