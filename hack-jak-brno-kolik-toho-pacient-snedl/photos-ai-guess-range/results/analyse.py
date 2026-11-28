"""Summarises the saved runs: per pair, per item and per nutrient ranges and spread."""
import csv, json, statistics as st, sys
from collections import defaultdict
from pathlib import Path

RUNS, OUT = Path(sys.argv[1]), Path(sys.argv[2])
recs = [json.loads(p.read_text()) for p in sorted(RUNS.glob("*.json"))]
by = defaultdict(list)
for r in recs:
    by[r["pair"]].append(r)


def stats(v):
    m = st.mean(v)
    sd = st.pstdev(v) if len(v) > 1 else 0.0
    return {"min": min(v), "med": st.median(v), "max": max(v), "mean": m, "sd": sd, "cv": (100 * sd / m) if m else 0.0}


rows, summary = [], {}
for pair, rs in by.items():
    ok = [r for r in rs if (r.get("leftovers") or {}).get("status") == "completed" and r["leftovers"].get("result")]
    tags = defaultdict(int)
    for r in rs:
        t = ((r.get("tray") or {}).get("result") or {}).get("tag") or {}
        tags[(t.get("diet"), t.get("meal"), t.get("date"), ((r.get("tray") or {}).get("result") or {}).get("ok"))] += 1
    items = defaultdict(lambda: {"g": [], "pct": [], "conf": defaultdict(int), "portion": None, "unit": "", "notes": defaultdict(int)})
    nut = defaultdict(list)
    served = None
    for r in ok:
        res = r["leftovers"]["result"]
        for it in res["items"]:
            d = items[it["name"]]
            eaten = 1 - it["fraction_left"]
            p = it.get("portion") or {}
            d["portion"], d["unit"] = p.get("amount"), p.get("unit", "")
            d["pct"].append(100 * eaten)
            d["g"].append(eaten * p["amount"] if p.get("amount") else None)
            d["conf"][it.get("confidence")] += 1
            d["notes"][it.get("note") or ""] += 1
            rows.append([pair, r["run"], it["name"], p.get("amount"), p.get("unit"), it["fraction_left"], round(100 * eaten, 1),
                         round(eaten * p["amount"], 1) if p.get("amount") else "", it.get("confidence"), it.get("spread"), it.get("note")])
        e = res["intake"]["eaten"]
        served = res["intake"]["served"]
        for k in ("energy_kcal", "protein_g", "carbs_g", "fat_g"):
            nut[k].append(e[k])
        nut["energy_pct"].append(res["intake"]["percent_eaten"]["energy"])
        nut["seconds"].append(r.get("leftovers_s") or 0)
    summary[pair] = {
        "runs": len(rs), "completed": len(ok), "tags": {str(k): v for k, v in tags.items()}, "served": served,
        "items": {n: {"portion": d["portion"], "unit": d["unit"], "pct": stats(d["pct"]),
                      "g": stats([x for x in d["g"] if x is not None]) if d["portion"] else None,
                      "conf": dict(d["conf"]), "notes": dict(sorted(d["notes"].items(), key=lambda kv: -kv[1])[:3])}
                  for n, d in items.items()},
        "nutrients": {k: stats(v) for k, v in nut.items()},
    }
OUT.mkdir(parents=True, exist_ok=True)
with open(OUT / "runs.csv", "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["pair", "run", "item", "portion", "unit", "fraction_left", "eaten_percent", "eaten_amount", "confidence", "sample_spread", "note"])
    w.writerows(rows)
(OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1))
for pair, s in summary.items():
    print(f"\n== {pair}: {s['completed']}/{s['runs']} completed; tags {s['tags']}")
    for n, d in s["items"].items():
        g = d["g"]
        print(f"  {n:38s} {d['portion']}{d['unit']:3s} eaten% {d['pct']['min']:.0f}-{d['pct']['max']:.0f} med {d['pct']['med']:.0f} sd {d['pct']['sd']:.1f}pp"
              + (f" | g {g['min']:.0f}-{g['max']:.0f} med {g['med']:.0f} cv {g['cv']:.0f}%" if g else "") + f" | {d['conf']} {d['notes']}")
    for k, d in s["nutrients"].items():
        print(f"  {k:12s} {d['min']:.1f}-{d['max']:.1f} med {d['med']:.1f} mean {d['mean']:.1f} cv {d['cv']:.1f}%")
    print("  served", s["served"])
